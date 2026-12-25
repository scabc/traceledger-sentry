#!/usr/bin/env python3
"""Generate and validate a source-policy patch using the bundled fixture workload.

The original code and trial policy are never changed. No live providers, no
shell commands from traces, and no execution of generated Python policy text.
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from agent_app.audit import audit
from agent_app.audit_cli import render_report
from agent_app.claims import EXPECTED_VERDICTS
from agent_app.repair import SCHEMA, configuration, decide, digest, parse_policy, plan

ROOT=Path(__file__).resolve().parent

def _write(path, value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

def _replay(policy_path, output, time_scale):
    # Only this trusted, bundled runner runs in the child. The policy is parsed
    # as literal data; Sentry ingest is explicitly disabled, even when set.
    from agent_app.runner import run_scenario
    from agent_app.tracing import TraceRecorder, init_tracing
    recorder=TraceRecorder()
    transport=init_tracing(recorder,mode="simulated",dsn="")
    source=Path(policy_path).read_text(encoding="utf-8")
    run=run_scenario("fixed",mode="simulated",config_override=configuration(source),
                     time_scale=time_scale,recorder=recorder,capture_transport=transport,out_dir=output)
    return run.trace_path

def _child(policy, work, time_scale):
    work.mkdir()
    path=work/"policy.py";path.write_text(policy,encoding="utf-8")
    config=work/"capture"
    # No inherited provider secrets, DSNs or Python startup injection variables.
    allowed=("PATH","SYSTEMROOT","WINDIR","TEMP","TMP","TMPDIR","LANG","LC_ALL","TZ")
    env={k:os.environ[k] for k in allowed if k in os.environ}
    env.update({"PYTHONDONTWRITEBYTECODE":"1","SENTRY_DSN":""})
    result=subprocess.run([sys.executable,str(ROOT/"run_repair.py"),"_replay",
                           "--policy",str(path),"--out-dir",str(config),
                           "--time-scale",str(time_scale)],cwd=work,env=env,
                          capture_output=True,text=True,timeout=120)
    if result.returncode!=0: raise RuntimeError("Fixture replay failed")
    return json.loads((config/"traces/fixed_spans.json").read_text(encoding="utf-8"))

def _patch_target(policy: Path) -> tuple[str,str]:
    """Return a relative diff target and a human-readable application base."""
    resolved=policy.resolve()
    if resolved == (ROOT/"repair_lab/policy.py").resolve():
        return "repair_lab/policy.py", "project root"
    try:
        return resolved.relative_to(Path.cwd().resolve()).as_posix(), "working directory at generation"
    except ValueError:
        return resolved.name, "selected policy's parent directory"


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command",choices=["repair","_replay"],nargs="?",default="repair")
    parser.add_argument("--policy",type=Path,default=ROOT/"repair_lab/policy.py",help="Literal policy file for bundled adapter; never executed")
    parser.add_argument("--out-dir",type=Path,default=Path("repair-output"),help="New directory; existing folders are not overwritten")
    parser.add_argument("--time-scale",type=float,default=.1)
    args=parser.parse_args(argv)
    if not math.isfinite(args.time_scale) or args.time_scale<0 or args.time_scale>1:parser.error("time scale must be 0–1")
    if args.command=="_replay":
        _replay(args.policy,args.out_dir,args.time_scale);return 0
    try:
        # Resolve paths before entering the temp workspace. Neither the source
        # path nor an existing output directory is written by this workflow.
        policy=args.policy.resolve()
        source=policy.read_bytes().decode("utf-8");parse_policy(source)
        label,patch_base=_patch_target(policy)
        out=args.out_dir.resolve();out.mkdir(parents=True,exist_ok=False)
        with tempfile.TemporaryDirectory(prefix="traceledger-repair-") as temp:
            sandbox=Path(temp)
            baseline_capture=_child(source,sandbox/"baseline",args.time_scale)
            baseline=audit(baseline_capture)
            proposed,patch,proposal=plan(source,baseline,source_label=label)
            proposal["patch_base"]=patch_base
            if not patch:
                decision={"status":"no_patch","reason":"No applicable allowlisted changes","gate":None}
                _write(out/"repair-report.json",{"schema":SCHEMA,"proposal":proposal,"decision":decision,"baseline":baseline})
                (out/"repair-report.html").write_text(render_report([baseline]),encoding="utf-8")
                print("No applicable repair. Review the report.");return 2
            candidate_capture=_child(proposed,sandbox/"candidate",args.time_scale)
            candidate=audit(candidate_capture)
            metrics=candidate_capture["metrics"]
            decision=decide(baseline,candidate,proposal,expected_verdicts=EXPECTED_VERDICTS,
                            captured_verdicts=metrics["verdicts"],finished=metrics["finish_reason"]=="complete")
            # Detect concurrent source change and refuse validated status.
            if digest(policy.read_bytes().decode("utf-8"))!=proposal["source_sha256"]:
                decision["status"]="rejected";decision["source_changed_during_replay"]=True
            filename="validated.patch" if decision["status"]=="validated" else "rejected.patch"
            (out/filename).write_text(patch,encoding="utf-8")
            _write(out/"repair-report.json",{"schema":SCHEMA,"proposal":proposal,"decision":decision,"baseline":baseline,"candidate":candidate,
                   "workload":"TraceLedger fixed planner, bundled fictional sources, simulated model, fresh backend each replay","time_scale":args.time_scale})
            html=render_report([baseline,candidate],decision["gate"])
            # The existing report HTML is escaped; add own static summary.
            from html import escape
            summary=f'<section class="panel"><div class="overline">Repair verdict</div><h2>{escape(decision["status"].upper())}</h2><p>Patch intentionally not applied. Review source hash and evidence before applying from the {escape(patch_base)}.</p><pre style="white-space:pre-wrap">{escape(patch)}</pre></section>'
            html=html.replace('<div class="filters"',summary+'<div class="filters"',1)
            (out/"repair-report.html").write_text(html,encoding="utf-8")
            # Captures contain only the known fictional corpus. Kept separately
            # so reviewers can reproduce the claims from the actual spans.
            _write(out/"baseline.capture.json",baseline_capture)
            _write(out/"candidate.capture.json",candidate_capture)
        print(f"Repair {decision['status']}; {len(proposal['changes'])} fields; actionable findings {decision['before_actionable']} → {decision['after_actionable']}")
        return 0 if decision["status"]=="validated" else 1
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired) as exc:
        print(f"Repair failed ({type(exc).__name__}); source was not changed.",file=sys.stderr);return 2

if __name__=="__main__":
    raise SystemExit(main())
