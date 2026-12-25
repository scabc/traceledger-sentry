"""Trace-linked, allowlisted repair planning. No model or generated code execution."""
from __future__ import annotations

import ast
from collections import Counter
from dataclasses import replace
import difflib
import hashlib
import math
from pathlib import PurePosixPath
from typing import Any

from .audit import compare
from .config import FIXED_CONFIG

SCHEMA = "traceledger.repair.v1"
SOURCE_LABEL = "repair_lab/policy.py"
FIELDS = ("normalize_urls", "cache_ttl_s", "retry_mode", "compact_tool_result", "classify_errors")
# Recipes are intentionally tied to the bundled, read-only fixture adapter.
RECIPE_FIELDS = {
    "duplicate-read": {"normalize_urls": True, "cache_ttl_s": 300.0},
    "persistent-retry": {"retry_mode": "transient_only", "classify_errors": True},
    "large-result": {"compact_tool_result": True},
    "context-expansion": {"compact_tool_result": True},
}
RECIPE_NAMES = {
    "duplicate-read": "fixture-canonical-read-cache",
    "persistent-retry": "bounded-transient-only-retry",
    "large-result": "focused-tool-excerpts",
    "context-expansion": "focused-tool-excerpts",
}

def digest(source: str) -> str:
    return hashlib.sha256(source.encode("utf-8")).hexdigest()

def parse_policy(source: str) -> dict[str, Any]:
    """Accept only a single POLICY dictionary literal with exact known fields.

    This is a data parser, not an evaluator for general Python programs.
    """
    if len(source.encode("utf-8")) > 16384:
        raise ValueError("Policy exceeds maximum size")
    try:
        module = ast.parse(source)
        if len(module.body) != 1:
            raise ValueError("Expected one POLICY assignment")
        node = module.body[0]
        if not isinstance(node, ast.Assign) or len(node.targets)!=1 or not isinstance(node.targets[0], ast.Name) or node.targets[0].id!="POLICY" or not isinstance(node.value, ast.Dict):
            raise ValueError("Expected literal POLICY dictionary")
        keys=[ast.literal_eval(k) for k in node.value.keys]
        if len(keys)!=len(set(keys)) or set(keys)!=set(FIELDS):
            raise ValueError("Unknown, missing or duplicate policy fields")
        values = ast.literal_eval(node.value)
    except (SyntaxError, TypeError, RecursionError, ValueError) as exc:
        raise ValueError("Invalid policy literal") from exc
    for k in ("normalize_urls","compact_tool_result","classify_errors"):
        if type(values[k]) is not bool: raise ValueError("Boolean field expected")
    ttl=values["cache_ttl_s"]
    if type(ttl) not in (int,float) or not math.isfinite(ttl) or not 0<=ttl<=3600:
        raise ValueError("Cache TTL must be between 0 and 3600")
    if values["retry_mode"] not in ("blind","transient_only"):
        raise ValueError("Unknown retry mode")
    return values

def configuration(source: str):
    # Keep the same planner, workload, model and turn limits for both runs;
    # only audited web-tool policy fields may change.
    return replace(FIXED_CONFIG, **parse_policy(source))

def _replace_literals(source: str, changes: dict[str, Any]) -> str:
    """Replace only the literal AST value spans, preserving comments/formatting."""
    node=ast.parse(source).body[0]
    raw=source.encode("utf-8")
    lines=raw.splitlines(keepends=True)
    offsets=[0]
    for line in lines: offsets.append(offsets[-1]+len(line))
    replacements=[]
    for key,val in zip(node.value.keys,node.value.values):
        name=ast.literal_eval(key)
        if name not in changes: continue
        start=offsets[val.lineno-1]+val.col_offset
        end=offsets[val.end_lineno-1]+val.end_col_offset
        # repr produces valid Python literals for the built-in approved values.
        replacements.append((start,end,repr(changes[name]).encode("utf-8")))
    for start,end,value in sorted(replacements,reverse=True):
        raw=raw[:start]+value+raw[end:]
    candidate=raw.decode("utf-8")
    expected={**parse_policy(source),**changes}
    if parse_policy(candidate)!=expected: raise ValueError("Patch verification failed")
    return candidate

def plan(source: str, baseline: dict, *, source_label: str = SOURCE_LABEL):
    path=PurePosixPath(source_label)
    if path.is_absolute() or not path.parts or any(part in (".","..") for part in path.parts) or any(ord(c)<32 or c=="\\" for c in source_label):
        raise ValueError("Repair patch path must be a safe relative file path")
    values=parse_policy(source)
    changes={}
    recipes=[]
    unsupported=set()
    for trace in baseline["traces"]:
        for f in trace["findings"]:
            rule=f["rule"]
            if rule not in RECIPE_FIELDS:
                if f["severity"] in {"high","medium"}: unsupported.add(rule)
                continue
            proposed={k:v for k,v in RECIPE_FIELDS[rule].items() if values[k]!=v}
            # Do not lower an already positive configured cache TTL; the
            # required improvement is enabling cache + canonical identity.
            if values["cache_ttl_s"]>0: proposed.pop("cache_ttl_s",None)
            if not proposed:
                unsupported.add(rule);continue
            changes.update(proposed)
            recipes.append({"rule":rule,"recipe":RECIPE_NAMES[rule],"trace_id":trace["trace_id"],"span_ids":f["span_ids"],"fields":sorted(proposed)})
    candidate=_replace_literals(source,changes) if changes else source
    chunks=difflib.unified_diff(source.splitlines(keepends=True),candidate.splitlines(keepends=True),fromfile="a/"+source_label,tofile="b/"+source_label)
    patch="".join(line if line.endswith("\n") else line+"\n\\ No newline at end of file\n" for line in chunks)
    return candidate,patch,{"source":source_label,"source_sha256":digest(source),"candidate_sha256":digest(candidate),"changes":[{"field":k,"before":values[k],"after":v} for k,v in sorted(changes.items())],"recipes":recipes,"no_direct_recipe":sorted(unsupported)}

def _actionable(report):
    return Counter(f["rule"] for t in report["traces"] for f in t["findings"] if f["severity"] in {"high","medium"})

def decide(baseline: dict, candidate: dict, proposal: dict, *, expected_verdicts: dict, captured_verdicts: dict, finished: bool, max_latency_growth=.30):
    gate=compare(baseline,candidate,max_token_growth=0,max_cost_growth=0,max_latency_growth=max_latency_growth)
    before,after=_actionable(baseline),_actionable(candidate)
    targets={r["rule"] for r in proposal["recipes"]}
    resolved=sorted(rule for rule in targets if after[rule]==0)
    unresolved=sorted(targets-set(resolved))
    new={k:n-before[k] for k,n in after.items() if n>before[k]}
    # An improvement alone isn't sufficient: targeted findings must disappear,
    # no new actionable findings may appear, all expected verdicts must match,
    # and the model/tool workflow must actually complete.
    accepted=bool(proposal["changes"]) and bool(targets) and not unresolved and not new and gate["status"]=="pass" and captured_verdicts==expected_verdicts and finished
    return {"status":"validated" if accepted else "rejected","gate":gate,"resolved_rules":resolved,"unresolved_rules":unresolved,"new_actionable_findings":new,"expected_verdict_match":captured_verdicts==expected_verdicts,"candidate_completed":finished,"before_actionable":sum(before.values()),"after_actionable":sum(after.values())}
