"""The offline dashboard reflects the same captured metrics and verdicts."""

from agent_app.dashboard import render_dashboard
from agent_app.reporting import write_results


def test_dashboard_generated_from_captures(both_runs, tmp_path):
    for name, run in both_runs.items():
        run.trace_path = tmp_path / f"{name}.json"
    data = write_results(both_runs, tmp_path)
    html = (tmp_path / "results" / "dashboard.html").read_text()
    assert "<!doctype html>" in html
    assert "One timeline, two profiles" in html
    assert "6 / 6" in html
    assert data["comparison"]["by_key"]["claims_correct"]["after"] == 6
    assert all(run.capture["trace_id"] in html for run in both_runs.values())
    assert "HTTP attempts" in html and "NOT a Sentry UI screenshot" in html
    assert (tmp_path / "results" / "fixed_citation_report.txt").exists()
    assert "<script" not in html


def test_single_profile_and_html_escaping(both_runs):
    run = both_runs["fixed"]
    run.result.final_answer = "<script>alert('unsafe')</script>"
    html = render_dashboard({"fixed": run})
    assert "Measured changes" not in html
    assert "&lt;script&gt;" in html and "<script>" not in html
