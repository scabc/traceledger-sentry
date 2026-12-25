import copy
import json
from pathlib import Path
import subprocess
import sys

import pytest

from agent_app.audit import audit
from agent_app.claims import EXPECTED_VERDICTS
from agent_app.repair import configuration, decide, parse_policy, plan

ROOT=Path(__file__).resolve().parents[1]
SOURCE=(ROOT/"repair_lab/policy.py").read_text()

def canonical(name):
    return audit(json.loads((ROOT/"traces"/f"{name}_spans.json").read_text()))

def test_recipe_is_evidence_bound_and_minimal():
    baseline=canonical("buggy")
    result,diff,proposal=plan(SOURCE,baseline)
    assert len(proposal["changes"])==5
    assert "+    \"retry_mode\": 'transient_only'," in diff
    assert configuration(result).cache_ttl_s==300.0
    assert parse_policy(result)["compact_tool_result"]
    assert all(r["span_ids"] for r in proposal["recipes"])
    assert parse_policy(SOURCE)["retry_mode"]=="blind"
    assert "quality-gap" in proposal["no_direct_recipe"]

def test_only_retry_recipe_does_not_change_other_fields():
    baseline=canonical("buggy")
    baseline["traces"][0]["findings"]=[f for f in baseline["traces"][0]["findings"] if f["rule"]=="persistent-retry"]
    result,_,proposal=plan(SOURCE,baseline)
    assert {c["field"] for c in proposal["changes"]}=={"retry_mode","classify_errors"}
    assert parse_policy(result)["cache_ttl_s"]==0

def test_invalid_literal_never_executes(tmp_path):
    marker=tmp_path/"touched"
    malicious=f"from pathlib import Path\nPath({str(marker)!r}).touch()\n"+SOURCE
    with pytest.raises(ValueError):parse_policy(malicious)
    assert not marker.exists()
    with pytest.raises(ValueError):parse_policy(SOURCE.replace("0.0","float('nan')"))
    with pytest.raises(ValueError):parse_policy(SOURCE.replace('"retry_mode": "blind",','"retry_mode": "blind", "retry_mode": "transient_only",'))
    with pytest.raises(ValueError):parse_policy(SOURCE.replace("False","1",1))

def test_clean_trace_no_patch_proposed():
    candidate,diff,proposal=plan(SOURCE,canonical("fixed"))
    assert candidate==SOURCE and diff=="" and proposal["changes"]==[]

def test_repair_rejects_even_if_metrics_improve_when_evidence_wrong():
    b,c=canonical("buggy"),canonical("fixed")
    _,_,p=plan(SOURCE,b)
    assert decide(b,c,p,expected_verdicts=EXPECTED_VERDICTS,captured_verdicts=EXPECTED_VERDICTS,finished=True)["status"]=="validated"
    assert decide(b,c,p,expected_verdicts=EXPECTED_VERDICTS,captured_verdicts={},finished=True)["status"]=="rejected"
    assert decide(b,c,p,expected_verdicts=EXPECTED_VERDICTS,captured_verdicts=EXPECTED_VERDICTS,finished=False)["status"]=="rejected"

def test_repair_rejects_new_actionable_findings_and_unresolved_targets():
    b,c=canonical("buggy"),canonical("fixed")
    _,_,p=plan(SOURCE,b)
    c=copy.deepcopy(c)
    c["traces"][0]["findings"].append({"rule":"incomplete","severity":"high"})
    d=decide(b,c,p,expected_verdicts=EXPECTED_VERDICTS,captured_verdicts=EXPECTED_VERDICTS,finished=True)
    assert d["status"]=="rejected" and d["new_actionable_findings"]=={"incomplete":1}
    d=decide(b,b,p,expected_verdicts=EXPECTED_VERDICTS,captured_verdicts=EXPECTED_VERDICTS,finished=True)
    assert d["status"]=="rejected" and d["unresolved_rules"]

def test_real_offline_replay_and_patch_check(tmp_path,monkeypatch):
    monkeypatch.setenv("SENTRY_DSN","https://not-a-real-key@invalid.example/1")
    monkeypatch.setenv("OPENAI_API_KEY","must-not-be-used")
    out=tmp_path/"result"
    command=[sys.executable,str(ROOT/"run_repair.py"),"--out-dir",str(out),"--time-scale","0.1"]
    result=subprocess.run(command,capture_output=True,text=True,cwd=ROOT,timeout=60)
    assert result.returncode==0,result.stderr
    report=json.loads((out/"repair-report.json").read_text())
    assert report["decision"]["status"]=="validated"
    assert report["decision"]["after_actionable"]==0
    assert report["decision"]["expected_verdict_match"]
    before=json.loads((out/"baseline.capture.json").read_text())
    after=json.loads((out/"candidate.capture.json").read_text())
    assert before["trace_id"]!=after["trace_id"]
    assert before["capture_transport"].startswith("local-capture only")
    assert after["metrics"]["claims_correct"]==6
    assert (ROOT/"repair_lab/policy.py").read_text()==SOURCE
    assert subprocess.run(["git","apply","--check",str(out/"validated.patch")],cwd=ROOT,capture_output=True).returncode==0
    assert subprocess.run(command,capture_output=True,cwd=ROOT).returncode==2

def test_existing_cache_ttl_not_reduced_and_unicode_comments_preserved():
    source=SOURCE.replace("0.0","900.0").replace("Deliberately","故障演示 — Deliberately")
    proposed,_,_=plan(source,canonical("buggy"))
    assert parse_policy(proposed)["cache_ttl_s"]==900.0
    assert "故障演示" in proposed

def test_custom_policy_patch_uses_actual_relative_target(tmp_path):
    folder=tmp_path/"custom configs";folder.mkdir()
    source=folder/"custom policy.py"
    # A real custom file, including CRLF and no final newline.
    source.write_bytes(SOURCE.rstrip("\n").replace("\n","\r\n").encode("utf-8"))
    original=source.read_bytes()
    out=tmp_path/"custom-output"
    cmd=[sys.executable,str(ROOT/"run_repair.py"),"--policy",str(source),"--out-dir",str(out),"--time-scale","0.1"]
    result=subprocess.run(cmd,cwd=tmp_path,capture_output=True,text=True,timeout=60)
    assert result.returncode==0,result.stderr
    report=json.loads((out/"repair-report.json").read_text())
    assert report["proposal"]["source"]=="custom configs/custom policy.py"
    assert report["proposal"]["patch_base"]=="working directory at generation"
    assert source.read_bytes()==original
    assert subprocess.run(["git","apply","--check",str(out/"validated.patch")],cwd=tmp_path,capture_output=True).returncode==0
    assert not (tmp_path/"repair_lab/policy.py").exists()
