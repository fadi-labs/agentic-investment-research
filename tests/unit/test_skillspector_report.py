"""SkillSpector summary remains advisory for every scanner outcome."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
SCRIPT = ROOT / "scripts/summarize_skillspector_report.py"


def report(
    *,
    skills: list[dict[str, object]] | None = None,
    coverage_status: str = "complete",
    is_complete: bool = True,
) -> dict[str, object]:
    return {
        "execution_successful": True,
        "skills_scanned": len(skills or []),
        "skills_omitted": 0,
        "skills_output_omitted": 0,
        "skills": skills or [],
        "analysis_completeness": {
            "status": coverage_status,
            "is_complete": is_complete,
            "coverage_percent": 100 if is_complete else 50,
        },
    }


def skill(
    name: str,
    severity: str,
    issues: list[dict[str, object]],
    *,
    coverage_status: str = "complete",
    llm_requested: bool = False,
) -> dict[str, object]:
    return {
        "name": name,
        "issues": issues,
        "risk_assessment": {"max_issue_severity": severity},
        "analysis_completeness": {"status": coverage_status},
        "metadata": {"llm_requested": llm_requested},
    }


def finding(
    fingerprint: str,
    *,
    rule_id: str = "PE3",
    path: str = "SKILL.md",
    finding_id: str = "per-run-id",
) -> dict[str, object]:
    return {
        "id": rule_id,
        "finding_id": finding_id,
        "severity": "HIGH",
        "location": {"file": path},
        "match_fingerprint": fingerprint,
    }


def run_summary(
    tmp_path: Path,
    report_text: str | None,
    scanner_exit_code: int,
    summary_file: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    report_path = tmp_path / "report.json"
    if report_text is not None:
        report_path.write_text(report_text, encoding="utf-8")
    arguments = [
        sys.executable,
        str(SCRIPT),
        "--report",
        str(report_path),
        "--scanner-exit-code",
        str(scanner_exit_code),
    ]
    if summary_file is not None:
        arguments += ["--summary-file", str(summary_file)]
    return subprocess.run(
        arguments,
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def test_findings_of_every_severity_are_visible_and_non_blocking(
    tmp_path: Path,
) -> None:
    report_text = json.dumps(
        report(
            skills=[
                skill(
                    "good-skill",
                    "HIGH",
                    [
                        {"severity": "HIGH"},
                        {"severity": "CRITICAL"},
                        {"severity": "MEDIUM"},
                        {"severity": "LOW"},
                    ],
                )
            ]
        )
    )

    result = run_summary(tmp_path, report_text, 1)

    assert result.returncode == 0
    assert "Execution: `successful`" in result.stdout
    assert "CRITICAL 1, HIGH 1, MEDIUM 1, LOW 1" in result.stdout
    assert "| good-skill | HIGH | 4 | complete | no |" in result.stdout
    assert (
        "::warning::SkillSpector advisory scan: Active findings reported"
        in result.stdout
    )


def test_exact_suppressions_are_visible_and_leave_report_unchanged(
    tmp_path: Path,
) -> None:
    fingerprints = [
        "90db6f55d69f559161a2849fde8edffb507139938d60d5919717abb304e0abfe",
        "22d1ad71ef0cfc49dc4aab6d5f47693a91a50cd3db8f3a518bfba0ba4df4d86b",
        "14883fb854849dcb81ed03e7c9b31e64261a0d6165a5a776dbc43d7a344ad47d",
    ]
    issues = [
        finding(fingerprint, finding_id=f"per-run-{index}")
        for index, fingerprint in enumerate(fingerprints)
    ]
    issues.extend(
        [
            finding("changed-fingerprint"),
            finding(fingerprints[0], rule_id="OTHER"),
            finding(fingerprints[1], path="other.md"),
        ]
    )
    report_text = json.dumps(
        report(
            skills=[
                skill("speckit-implement", "HIGH", issues),
                skill(
                    "other-skill",
                    "HIGH",
                    [finding(fingerprints[2])],
                ),
            ]
        )
    )

    result = run_summary(tmp_path, report_text, 1)

    assert result.returncode == 0
    assert "- Active findings: HIGH 4" in result.stdout
    assert "- Suppressed findings: `3`" in result.stdout
    assert "| speckit-implement | HIGH | 3 | complete | no |" in result.stdout
    assert "| other-skill | HIGH | 1 | complete | no |" in result.stdout
    assert "### Suppressed findings" in result.stdout
    for fingerprint in fingerprints:
        assert fingerprint in result.stdout
    assert result.stdout.count("Documented ignore-file patterns only") == 3
    assert "per-run-" not in result.stdout
    assert (tmp_path / "report.json").read_bytes() == report_text.encode("utf-8")


def test_incomplete_coverage_and_scanner_error_are_reported(
    tmp_path: Path,
) -> None:
    report_text = json.dumps(
        report(
            skills=[skill("partial-skill", "NONE", [], coverage_status="partial")],
            coverage_status="partial",
            is_complete=False,
        )
    )

    result = run_summary(tmp_path, report_text, 2)

    assert result.returncode == 0
    assert "Scanner exit code: `2`" in result.stdout
    assert "Coverage: `partial` (50.0%)" in result.stdout
    assert "Scanner exited with code 2" in result.stdout
    assert "Scan coverage is partial" in result.stdout


def test_empty_collection_reports_missing_or_invalid_scan_scope(
    tmp_path: Path,
) -> None:
    result = run_summary(tmp_path, json.dumps(report()), 2)

    assert result.returncode == 0
    assert "Skills scanned: `0`; reported: `0`" in result.stdout
    assert "No skills were discovered; verify the scan scope." in result.stdout


def test_malformed_skill_data_is_reported_without_echoing_untrusted_text(
    tmp_path: Path,
) -> None:
    report_text = json.dumps(
        report(
            skills=[
                skill(
                    "bad|`name`",
                    "UNKNOWN",
                    [{"severity": "HIGH", "evidence": "untrusted details"}],
                    llm_requested=True,
                ),
                {"unexpected": "result"},
            ]
        )
    )

    result = run_summary(tmp_path, report_text, 0)

    assert result.returncode == 0
    assert "bad__name_" in result.stdout
    assert "untrusted details" not in result.stdout
    assert "One or more skill results are malformed." in result.stdout
    assert "LLM analysis was requested" in result.stdout


def test_missing_or_malformed_report_is_a_warning_not_a_gate(
    tmp_path: Path,
) -> None:
    missing = run_summary(tmp_path, None, 2)
    malformed = run_summary(tmp_path, "{", 1)

    assert missing.returncode == 0
    assert "FileNotFoundError" in missing.stdout
    assert "::warning::" in missing.stdout
    assert malformed.returncode == 0
    assert "JSONDecodeError" in malformed.stdout
    assert "::warning::" in malformed.stdout


def test_summary_is_appended_to_requested_file(tmp_path: Path) -> None:
    summary_path = tmp_path / "summary.md"

    result = run_summary(
        tmp_path,
        json.dumps(report()),
        0,
        summary_path,
    )

    assert result.returncode == 0
    assert "## SkillSpector advisory scan" in summary_path.read_text(encoding="utf-8")
    assert result.stdout.startswith("## SkillSpector advisory scan")
