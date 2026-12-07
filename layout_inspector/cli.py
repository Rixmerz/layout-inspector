"""`layout-inspector check`: the same issue detection as the MCP tool, with exit codes.

Exit codes: 0 no issues (with --baseline: no new issues), 1 issues found,
2 the check could not run.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import sys
from typing import Any

from fastmcp.exceptions import ToolError

from . import server
from .baseline import BaselineError, load_baseline, new_issues, save_baseline
from .browser import DEFAULT_LONG_TEXT_FACTOR, MAX_LONG_TEXT_FACTOR, pool
from .issues import SEVERITY_ORDER
from .steps import StepError, parse_steps

EXIT_CLEAN, EXIT_ISSUES, EXIT_ERROR = 0, 1, 2
DEFAULT_VIEWPORT = "1280x720"
# A hook relays this text; more than this is noise it will not read.
MAX_TEXT_ISSUES = 10
MAX_DESCRIPTION_CHARS = 160


class CheckError(RuntimeError):
    """The check could not run. Message is shown to the user."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="layout-inspector",
        description="Measure rendered layouts. Exit codes: 0 clean, 1 issues found, 2 could not run.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser(
        "check",
        help="detect layout issues in a page (same detection as the detect_issues tool)",
        description="Exit codes: 0 no issues (with --baseline: no new issues), "
        "1 issues found, 2 the check could not run.",
    )
    check.add_argument("url", help="http(s):// address or file:// path")
    check.add_argument(
        "--viewport",
        action="append",
        metavar="WxH",
        help=f"viewport size; repeat or comma-separate for several (default {DEFAULT_VIEWPORT})",
    )
    check.add_argument(
        "--steps",
        metavar="FILE_OR_JSON",
        help='interaction steps: a JSON file, or inline JSON such as \'[{"click": "#open"}]\'',
    )
    check.add_argument("--color-scheme", choices=("light", "dark"))
    check.add_argument("--zoom", type=float, default=1.0, help="browser zoom factor, e.g. 2.0")
    check.add_argument("--long-text", action="store_true", help="long-text stress mode")
    check.add_argument(
        "--long-text-factor",
        type=int,
        default=DEFAULT_LONG_TEXT_FACTOR,
        help=f"repetitions for --long-text, 2-{MAX_LONG_TEXT_FACTOR} (default %(default)s)",
    )
    check.add_argument("--json", action="store_true", help="print the full result as JSON")
    check.add_argument("--save-baseline", metavar="FILE", help="write the issues found to FILE")
    check.add_argument(
        "--baseline", metavar="FILE", help="report only issues that are not in this baseline file"
    )
    return parser


def _load_steps(value: str | None) -> list[Any] | None:
    if value is None:
        return None
    text = value.strip()
    if not text.startswith(("[", "{")):
        try:
            with open(text, encoding="utf-8") as fh:
                text = fh.read()
        except OSError as exc:
            raise CheckError(
                f"--steps {value!r} is neither inline JSON nor a readable file: "
                f"{exc.strerror or exc}"
            ) from exc
    try:
        parse_steps(text)  # fail on a bad step before any browser starts
        parsed = json.loads(text)
    except (StepError, json.JSONDecodeError) as exc:
        raise CheckError(str(exc)) from exc
    return parsed


def _conditions(args: argparse.Namespace, viewports: list[str], steps: list[Any] | None) -> dict:
    return {
        "viewports": viewports,
        "color_scheme": args.color_scheme,
        "zoom": args.zoom,
        "long_text": args.long_text_factor if args.long_text else None,
        "steps": steps or [],
    }


async def run_check(args: argparse.Namespace) -> dict:
    """Run the check and return the result document. Raises CheckError if it cannot run."""
    try:
        pairs = server._parse_viewports(",".join(args.viewport or [DEFAULT_VIEWPORT]))
        server._validate_url(args.url)
        steps = _load_steps(args.steps)
        server._render_options(
            steps, args.color_scheme, args.zoom, args.long_text, args.long_text_factor
        )
        known_keys, baseline_conditions = (
            load_baseline(args.baseline) if args.baseline else ([], {})
        )
    except (ToolError, BaselineError) as exc:
        raise CheckError(str(exc)) from exc

    labels = [f"{w}x{h}" for w, h in pairs]
    conditions = _conditions(args, labels, steps)
    issues: list[dict] = []
    summaries: list[dict] = []
    notes: list[str] = []
    try:
        for (width, height), label in zip(pairs, labels, strict=True):
            payload = json.loads(
                await server.detect_issues(
                    args.url,
                    viewport_width=width,
                    viewport_height=height,
                    steps=steps,
                    color_scheme=args.color_scheme,
                    zoom=args.zoom,
                    long_text=args.long_text,
                    long_text_factor=args.long_text_factor,
                )
            )
            page = payload["page"]
            if page.get("http_ok") is False:
                raise CheckError(f"{args.url} answered HTTP {page.get('http_status')}.")
            issues.extend({"viewport": label, **issue} for issue in payload["issues"])
            summaries.append(
                {
                    "viewport": label,
                    "issues_count": payload["issues_count"],
                    "by_severity": payload["by_severity"],
                }
            )
            if payload.get("element_cap_reached"):
                notes.append(
                    f"{label}: scan stopped at the element cap; later findings are missing."
                )
    except ToolError as exc:
        raise CheckError(str(exc)) from exc
    finally:
        await pool.shutdown()

    if args.save_baseline:
        try:
            save_baseline(args.save_baseline, issues, conditions)
        except BaselineError as exc:
            raise CheckError(str(exc)) from exc

    reported = new_issues(issues, known_keys) if args.baseline else issues
    result: dict[str, Any] = {
        "status": "issues" if reported else "clean",
        "exit_code": EXIT_ISSUES if reported else EXIT_CLEAN,
        "url": args.url,
        "conditions": conditions,
        "viewports": summaries,
        "issues_count": len(reported),
        "issues": sorted(reported, key=lambda i: SEVERITY_ORDER.get(i["severity"], 3)),
        "notes": notes,
    }
    if args.baseline:
        result["baseline"] = {"file": args.baseline, "known_issues": len(known_keys)}
        changed = sorted(k for k in conditions if conditions[k] != baseline_conditions.get(k))
        if changed:
            result["notes"].append(
                "baseline was saved under different conditions (" + ", ".join(changed) + "); "
                "differences may come from that."
            )
    if args.save_baseline:
        result["baseline_saved"] = {"file": args.save_baseline, "issues": len(issues)}
    return result


def _one_line(text: str) -> str:
    text = " ".join(text.split())
    if len(text) > MAX_DESCRIPTION_CHARS:
        text = text[: MAX_DESCRIPTION_CHARS - 1] + "…"
    return text


def _source_suffix(issue: dict) -> str:
    source = issue.get("source") or {}
    where = source.get("source") or {}
    parts: list[str] = []
    if source.get("component"):
        parts.append(source["component"])
    if where.get("file"):
        parts.append(f"{where['file']}:{where['line']}" if where.get("line") else where["file"])
    return f" [{' @ '.join(parts)}]" if parts else ""


def format_text(result: dict) -> str:
    """Short plain text for a hook: one line per issue, capped, a count of the rest."""
    viewports = ", ".join(v["viewport"] for v in result["viewports"])
    baseline = result.get("baseline")
    lines: list[str] = []
    if not result["issues"]:
        scope = "no new layout issues vs baseline" if baseline else "no layout issues"
        known = f" ({baseline['known_issues']} known)" if baseline else ""
        lines.append(f"layout-inspector: {scope} at {viewports}{known}")
    else:
        counts: dict[str, int] = {}
        for issue in result["issues"]:
            counts[issue["severity"]] = counts.get(issue["severity"], 0) + 1
        breakdown = ", ".join(f"{n} {sev}" for sev, n in counts.items())
        total = len(result["issues"])
        noun = "new layout issue" if baseline else "layout issue"
        lines.append(
            f"layout-inspector: {total} {noun}{'' if total == 1 else 's'} ({breakdown}) "
            f"at {viewports}"
        )
        for issue in result["issues"][:MAX_TEXT_ISSUES]:
            lines.append(
                f"[{issue['severity']}] {issue['viewport']} {issue['type']} {issue['element']}: "
                f"{_one_line(issue['description'])}{_source_suffix(issue)}"
            )
        rest = total - MAX_TEXT_ISSUES
        if rest > 0:
            lines.append(f"... and {rest} more (use --json for all)")
    lines.extend(f"note: {note}" for note in result["notes"])
    if result.get("baseline_saved"):
        saved = result["baseline_saved"]
        lines.append(f"baseline saved to {saved['file']} ({saved['issues']} issues)")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)  # argparse exits 2 on bad arguments
    logging.basicConfig(
        level=os.environ.get("LAYOUT_INSPECTOR_LOG_LEVEL", "WARNING").upper(),
        format="%(levelname)s %(name)s: %(message)s",
    )
    try:
        result = asyncio.run(run_check(args))
    except CheckError as exc:
        if args.json:
            print(json.dumps({"status": "error", "exit_code": EXIT_ERROR, "error": str(exc)}))
        else:
            print(f"layout-inspector: could not run the check: {exc}", file=sys.stderr)
        return EXIT_ERROR
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else format_text(result))
    return int(result["exit_code"])


if __name__ == "__main__":
    sys.exit(main())
