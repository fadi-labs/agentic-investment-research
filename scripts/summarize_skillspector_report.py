"""Summarize SkillSpector results without making them a CI gate."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "UNKNOWN")
_KNOWN_SEVERITIES = frozenset((*SEVERITIES, "NONE"))
_COVERAGE_STATUSES = frozenset(
    {"complete", "complete_with_caveats", "partial", "failed", "not_applicable"}
)
_SAFE_SKILL_NAME = re.compile(r"[^A-Za-z0-9._-]")
_SUPPRESSION_REASON = (
    "Documented ignore-file patterns only; the skill does not read or expose "
    "credential files."
)
_SUPPRESSION_REASONS = {
    (
        "speckit-implement",
        "SKILL.md",
        "PE3",
        "90db6f55d69f559161a2849fde8edffb507139938d60d5919717abb304e0abfe",
    ): _SUPPRESSION_REASON,
    (
        "speckit-implement",
        "SKILL.md",
        "PE3",
        "22d1ad71ef0cfc49dc4aab6d5f47693a91a50cd3db8f3a518bfba0ba4df4d86b",
    ): _SUPPRESSION_REASON,
    (
        "speckit-implement",
        "SKILL.md",
        "PE3",
        "14883fb854849dcb81ed03e7c9b31e64261a0d6165a5a776dbc43d7a344ad47d",
    ): _SUPPRESSION_REASON,
}


def _mapping(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        return {}
    return {key: item for key, item in value.items() if isinstance(key, str)}


def _choice(value: object, choices: frozenset[str]) -> str:
    if isinstance(value, str) and value.upper() in choices:
        return value.upper()
    return "UNKNOWN"


def _coverage_status(value: object) -> str:
    if isinstance(value, str) and value in _COVERAGE_STATUSES:
        return value
    return "unknown"


def _bool_label(value: object) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    return "unknown"


def _execution_label(value: object) -> str:
    if value is True:
        return "successful"
    if value is False:
        return "failed"
    return "unknown"


def _percentage(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool):
        return f"{value:.1f}%" if 0 <= value <= 100 else "unknown"
    if isinstance(value, float) and math.isfinite(value) and 0 <= value <= 100:
        return f"{value:.1f}%"
    return "unknown"


def _count(value: object) -> str:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return str(value)
    return "unknown"


def _skill_name(value: object) -> str:
    if not isinstance(value, str):
        return "unknown"
    return _SAFE_SKILL_NAME.sub("_", value)[:80] or "unknown"


def _suppression(
    skill_name: object,
    issue: dict[str, object],
) -> tuple[str, str, str, str, str] | None:
    location = _mapping(issue.get("location"))
    source_path = location.get("file")
    rule_id = issue.get("id")
    fingerprint = issue.get("match_fingerprint")
    if not isinstance(skill_name, str):
        return None
    if not isinstance(source_path, str):
        return None
    if not isinstance(rule_id, str):
        return None
    if not isinstance(fingerprint, str):
        return None
    identity = (skill_name, source_path, rule_id, fingerprint)
    reason = _SUPPRESSION_REASONS.get(identity)
    if reason is None:
        return None
    return (*identity, reason)


def summarize(
    report: object,
    scanner_exit_code: int,
    report_error: str | None = None,
) -> tuple[str, list[str]]:
    """Return a safe Markdown summary and warnings for a scanner result."""
    warnings: list[str] = []
    root = _mapping(report)
    skills_value = root.get("skills")
    skills = skills_value if isinstance(skills_value, list) else []
    completeness = _mapping(root.get("analysis_completeness"))
    coverage = _coverage_status(completeness.get("status"))
    execution = _execution_label(root.get("execution_successful"))
    skills_scanned = _count(root.get("skills_scanned"))
    skills_omitted = _count(root.get("skills_omitted"))
    skills_output_omitted = _count(root.get("skills_output_omitted"))
    coverage_percent = _percentage(completeness.get("coverage_percent"))

    if report_error:
        warnings.append(f"Report unavailable or invalid ({report_error}).")
    if not root or not isinstance(skills_value, list):
        warnings.append("Report does not contain a valid skills collection.")
    if scanner_exit_code != 0:
        warnings.append(f"Scanner exited with code {scanner_exit_code}.")
    if not skills:
        warnings.append("No skills were discovered; verify the scan scope.")
    if execution != "successful":
        warnings.append(f"Scanner execution status is {execution}.")
    if coverage != "complete" or completeness.get("is_complete") is not True:
        warnings.append(f"Scan coverage is {coverage} ({coverage_percent}).")
    if skills_omitted != "0":
        warnings.append(f"Skills omitted from scanning: {skills_omitted}.")
    if skills_output_omitted != "0":
        warnings.append(
            f"Skill results omitted from the report: {skills_output_omitted}."
        )

    issue_counts: Counter[str] = Counter()
    rows: list[str] = []
    suppressed_rows: list[str] = []
    malformed_skills = False
    llm_requested = False
    llm_unknown = False
    caveated_skill_coverage = False

    for skill_value in skills:
        skill = _mapping(skill_value)
        if not skill:
            malformed_skills = True
            continue
        assessment = _mapping(skill.get("risk_assessment"))
        detail = _mapping(skill.get("analysis_completeness"))
        detail_coverage = _coverage_status(detail.get("status"))
        if detail_coverage != "complete":
            caveated_skill_coverage = True
        metadata = _mapping(skill.get("metadata"))
        llm_value = metadata.get("llm_requested")
        if llm_value is True:
            llm_requested = True
        elif not isinstance(llm_value, bool):
            llm_unknown = True

        raw_issues = skill.get("issues")
        issues = raw_issues if isinstance(raw_issues, list) else []
        if not isinstance(raw_issues, list):
            malformed_skills = True
        active_issues: list[dict[str, object]] = []
        suppressed_in_skill = False
        for issue_value in issues:
            issue = _mapping(issue_value)
            if not issue:
                malformed_skills = True
            suppression = _suppression(skill.get("name"), issue)
            if suppression is not None:
                suppressed_skill, source_path, rule_id, fingerprint, reason = (
                    suppression
                )
                suppressed_rows.append(
                    f"- `{suppressed_skill}` / `{source_path}` - `{rule_id}` "
                    f"(fingerprint `{fingerprint}`): {reason}"
                )
                suppressed_in_skill = True
                continue
            active_issues.append(issue)
            severity = _choice(issue.get("severity"), _KNOWN_SEVERITIES)
            issue_counts[severity] += 1

        if isinstance(raw_issues, list):
            issue_count = str(len(active_issues))
            if suppressed_in_skill and active_issues:
                max_severity = max(
                    (
                        _choice(issue.get("severity"), _KNOWN_SEVERITIES)
                        for issue in active_issues
                    ),
                    key=SEVERITIES.index,
                )
            elif suppressed_in_skill:
                max_severity = "NONE"
            else:
                max_severity = _choice(
                    assessment.get("max_issue_severity"),
                    _KNOWN_SEVERITIES,
                )
                if not active_issues and max_severity == "UNKNOWN":
                    max_severity = "NONE"
        else:
            issue_count = "unknown"
            max_severity = _choice(
                assessment.get("max_issue_severity"),
                _KNOWN_SEVERITIES,
            )
            if max_severity == "UNKNOWN":
                max_severity = "NONE"
        rows.append(
            "| "
            + _skill_name(skill.get("name"))
            + f" | {max_severity} | {issue_count} | "
            + detail_coverage
            + f" | {_bool_label(llm_value)} |"
        )

    if malformed_skills:
        warnings.append("One or more skill results are malformed.")
    if llm_requested:
        warnings.append("LLM analysis was requested for one or more skills.")
    if llm_unknown:
        warnings.append("LLM analysis status is unavailable for one or more skills.")
    if caveated_skill_coverage:
        warnings.append("One or more skills have incomplete or caveated analysis.")

    if issue_counts:
        summary_counts = ", ".join(
            f"{severity} {issue_counts[severity]}"
            for severity in SEVERITIES
            if issue_counts[severity]
        )
        warnings.append(f"Active findings reported: {summary_counts}.")
    else:
        summary_counts = "none"

    lines = [
        "## SkillSpector advisory scan",
        "",
        f"- Scanner exit code: `{scanner_exit_code}`",
        f"- Execution: `{execution}`",
        f"- Coverage: `{coverage}` ({coverage_percent})",
        f"- Skills scanned: `{skills_scanned}`; reported: `{len(skills)}`; "
        f"scan-omitted: `{skills_omitted}`; output-omitted: `{skills_output_omitted}`",
        f"- Active findings: {summary_counts}",
        f"- Suppressed findings: `{len(suppressed_rows)}`",
    ]
    if report_error:
        lines.append(f"- Report: unavailable or invalid (`{report_error}`)")
    if warnings:
        lines.extend(["", "### Warnings", ""])
        lines.extend(f"- {warning}" for warning in warnings)
    if suppressed_rows:
        lines.extend(["", "### Suppressed findings", "", *suppressed_rows])
    if rows:
        lines.extend(
            [
                "",
                "| Skill | Highest severity | Active findings | Coverage | LLM requested |",
                "| --- | --- | ---: | --- | --- |",
                *rows,
            ]
        )
    return "\n".join(lines), warnings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--scanner-exit-code", type=int, required=True)
    parser.add_argument("--summary-file", type=Path)
    arguments = parser.parse_args(argv)

    report: object = {}
    report_error: str | None = None
    try:
        report = json.loads(arguments.report.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        report_error = type(error).__name__

    summary, warnings = summarize(
        report,
        arguments.scanner_exit_code,
        report_error,
    )
    print(summary)
    for warning in warnings:
        print(f"::warning::SkillSpector advisory scan: {warning}")

    if arguments.summary_file is not None:
        try:
            with arguments.summary_file.open("a", encoding="utf-8") as summary_file:
                summary_file.write(summary + "\n")
        except OSError:
            print(
                "::warning::SkillSpector summary could not be written to the "
                "GitHub Actions step summary.",
                file=sys.stderr,
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())
