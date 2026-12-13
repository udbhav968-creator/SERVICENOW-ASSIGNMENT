"""The command-line entry points people will actually run in a demo."""
from nexus import cli, evaluate, sn_demo


def test_cli_report_runs(capsys):
    assert cli.main(["0"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("Day 0: 6 failing") and "C-1042 Ananya Rao" in out


def test_cli_can_advance_days(capsys):
    assert cli.main(["4"]) == 0
    assert capsys.readouterr().out.startswith("Day 4:")


def test_servicenow_demo_runs_and_is_idempotent(capsys):
    assert sn_demo.main() == 0
    out = capsys.readouterr().out
    assert "38 cases" in out and "6 escalated" in out and "0 created, 0 updated, 0 escalated" in out


def test_evaluation_report_writes_markdown(tmp_path):
    md = tmp_path / "EVAL.md"
    assert evaluate.main(["--n", "8", "--md", str(md)]) == 0
    text = md.read_text(encoding="utf-8")
    assert text.startswith("# ECHO evaluation") and "## Fairness by cohort" in text and "| Learned weights |" in text
