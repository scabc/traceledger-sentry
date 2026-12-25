"""Measure offline audit throughput on replicated checked-in fixture traces.

The generated corpus tests analysis throughput, not agent speed or real-world
accuracy. Run repeatedly on your machine to compare implementation versions.
"""
from __future__ import annotations
import argparse
import json
from pathlib import Path
from time import perf_counter

from agent_app.audit import audit

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--copies",type=int,default=100)
    args=p.parse_args()
    if not 1<=args.copies<=10000:p.error("copies must be in [1, 10000]")
    root=Path(__file__).resolve().parent
    source=json.loads((root/"traces/buggy_spans.json").read_text())
    spans=[]
    for i in range(args.copies):
        trace_id=f"{i+1:032x}"
        spans.extend(dict(s,trace_id=trace_id) for s in source["spans"])
    capture=dict(source,spans=spans)
    t0=perf_counter()
    result=audit(capture)
    elapsed=perf_counter()-t0
    assert len(result["traces"])==args.copies
    expected={"high":5*args.copies,"medium":4*args.copies,"info":3*args.copies}
    assert result["finding_counts"]==expected
    print(json.dumps({"fixture_copies":args.copies,"spans":len(spans),"findings":result["finding_counts"],"elapsed_seconds":round(elapsed,6),"traces_per_second":round(args.copies/elapsed,1),"notice":"Replicated fixture throughput only; excludes disk load and report rendering, not an agent performance benchmark."},indent=2))

if __name__=="__main__":main()
