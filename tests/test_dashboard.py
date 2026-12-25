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


def test_zero_baseline_displays_absolute_difference(both_runs, tmp_path, capsys):
    from agent_app.reporting import print_summary

    both_runs["buggy"].metrics["cache_hits"] = 0
    both_runs["fixed"].metrics["cache_hits"] = 2
    for name, run in both_runs.items():
        run.trace_path = tmp_path / f"{name}.json"

    write_results(both_runs, tmp_path)
    html = (tmp_path / "results" / "dashboard.html").read_text()
    markdown = (tmp_path / "results" / "before_after_report.md").read_text()
    print_summary(both_runs)
    summary = capsys.readouterr().out
    assert "<td>+2 calls (absolute)</td>" in html
    assert "| Cache hits | 0 | 2 | +2 calls (absolute) |" in markdown
    assert "+2 calls (absolute)" in summary


def test_offline_report_documents_share_escaped_shell():
    from agent_app.html_ui import COMMON_CSS, DASHBOARD_CSS, AUDIT_CSS, document_start
    from agent_app.audit_cli import render_report

    assert COMMON_CSS.strip() in DASHBOARD_CSS
    assert COMMON_CSS.strip() in AUDIT_CSS
    head = document_start("<title>Injected</title>", AUDIT_CSS)
    assert "<title>&lt;title&gt;Injected&lt;/title&gt;</title>" in head
    assert "</style></head><body>" in head
    report = render_report([])
    assert report.endswith("</body></html>")
    assert "https://" not in report and "<link" not in report
    assert "data-filter" in report
