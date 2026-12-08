"""The `layout-inspector check` command: argument handling and output without a
browser, then real exit codes from a subprocess."""

import asyncio
import json
import os
import pathlib
import socket
import subprocess
import sys

import pytest

from layout_inspector import cli
from layout_inspector.baseline import issue_key


def result(issues=(), baseline=None, notes=(), viewports=("1280x720",), min_severity=None):
    return {
        **({"min_severity": min_severity} if min_severity else {}),
        "issues": list(issues),
        "viewports": [{"viewport": v} for v in viewports],
        "notes": list(notes),
        **({"baseline": baseline} if baseline else {}),
    }


def item(severity="warning", n=0, description="Something is wrong.", **extra):
    return {
        "viewport": "1280x720",
        "type": "clipped_right",
        "severity": severity,
        "element": f"div.d{n}",
        "description": description,
        **extra,
    }


# ── Text output ──────────────────────────────────────────────────


def test_a_clean_run_is_one_line():
    text = cli.format_text(result())
    assert text == "layout-inspector: no layout issues at 1280x720"


def test_a_clean_run_against_a_baseline_says_so():
    text = cli.format_text(result(baseline={"file": "b.json", "known_issues": 4}))
    assert text == "layout-inspector: no new layout issues vs baseline at 1280x720 (4 known)"


def test_each_issue_is_one_line_and_the_rest_is_counted():
    issues = [item(n=i) for i in range(cli.MAX_TEXT_ISSUES + 7)]
    lines = cli.format_text(result(issues)).splitlines()
    assert lines[0].startswith(f"layout-inspector: {len(issues)} layout issues (")
    assert len(lines) == 1 + cli.MAX_TEXT_ISSUES + 1
    assert lines[-1] == "... and 7 more (use --json for all)"
    assert lines[1] == "[warning] 1280x720 clipped_right div.d0: Something is wrong."


def test_exactly_the_cap_has_no_remainder_line():
    lines = cli.format_text(result([item(n=i) for i in range(cli.MAX_TEXT_ISSUES)])).splitlines()
    assert not any("more" in line for line in lines)


def test_a_multiline_or_long_description_stays_on_one_line():
    long = "word " * 200
    line = cli.format_text(result([item(description=f"first\nsecond {long}")])).splitlines()[1]
    assert len(line) < 260 and "\n" not in line and line.endswith("…")


def test_a_single_new_issue_is_singular_and_names_the_baseline():
    header = cli.format_text(result([item()], baseline={"known_issues": 1})).splitlines()[0]
    assert header.startswith("layout-inspector: 1 new layout issue (1 warning)")


def test_source_hints_are_shown_when_present():
    source = {"component": "PricingCard", "source": {"file": "src/Pricing.tsx", "line": 12}}
    line = cli.format_text(result([item(source=source)])).splitlines()[1]
    assert line.endswith("[PricingCard @ src/Pricing.tsx:12]")


def test_notes_are_appended_even_when_clean():
    text = cli.format_text(result(notes=["scan stopped"]))
    assert text.splitlines()[-1] == "note: scan stopped"


# ── Severity threshold ───────────────────────────────────────────


def test_issues_below_the_threshold_are_not_listed_or_counted():
    issues = [item("error", 0), item("warning", 1), item("info", 2), item("info", 3)]
    lines = cli.format_text(result(issues)).splitlines()
    assert lines[0].startswith("layout-inspector: 2 layout issues (1 error, 1 warning)")
    assert len(lines) == 4 and not any("div.d2" in line for line in lines)
    assert lines[-1] == "2 info issues not shown (--min-severity info)"


def test_a_clean_result_still_says_what_was_hidden():
    text = cli.format_text(result([item("info")]))
    assert text.splitlines() == [
        "layout-inspector: no layout issues at 1280x720",
        "1 info issue not shown (--min-severity info)",
    ]


def test_hidden_counts_are_named_per_severity_and_point_at_the_lowest():
    issues = [item("warning", 0), item("info", 1), item("info", 2), item("error", 3)]
    text = cli.format_text(result(issues, min_severity="error"))
    assert text.splitlines()[-1] == "1 warning, 2 info issues not shown (--min-severity info)"
    text = cli.format_text(result([item("warning")], min_severity="error"))
    assert text.splitlines()[-1] == "1 warning issue not shown (--min-severity warning)"


def test_a_lower_threshold_shows_everything_and_hides_nothing():
    text = cli.format_text(result([item("info")], min_severity="info"))
    assert "[info] 1280x720" in text and "not shown" not in text


def test_the_default_threshold_is_warning():
    args = cli.build_parser().parse_args(["check", "http://x.test"])
    assert args.min_severity == "warning"
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["check", "u", "--min-severity", "fatal"])


# ── Could-not-run, no browser involved ───────────────────────────


def run_main(*argv):
    return cli.main(["check", *argv])


@pytest.mark.parametrize(
    "argv",
    [
        ["not-a-url"],
        ["http://x.test", "--viewport", "wide"],
        ["http://x.test", "--steps", "[{bad"],
        ["http://x.test", "--steps", '[{"click": ""}]'],
        ["http://x.test", "--steps", "/no/such/steps.json"],
        ["http://x.test", "--zoom", "99"],
        ["http://x.test", "--long-text", "--long-text-factor", "1"],
        ["http://x.test", "--baseline", "/no/such/baseline.json"],
    ],
)
def test_arguments_that_cannot_work_exit_2(argv, capsys):
    assert run_main(*argv) == cli.EXIT_ERROR
    err = capsys.readouterr().err
    assert err.startswith("layout-inspector: could not run the check:")


def test_json_mode_reports_errors_as_json(capsys):
    assert run_main("not-a-url", "--json") == cli.EXIT_ERROR
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "error" and out["exit_code"] == 2 and "not-a-url" in out["error"]


@pytest.mark.parametrize("argv", [[], ["check"], ["check", "u", "--color-scheme", "sepia"]])
def test_argparse_failures_exit_2(argv):
    with pytest.raises(SystemExit) as exc:
        cli.main(argv)
    assert exc.value.code == 2


def test_steps_come_from_a_file_or_inline_json(tmp_path):
    path = tmp_path / "steps.json"
    path.write_text('[{"click": "#a"}]')
    assert cli._load_steps(str(path)) == [{"click": "#a"}]
    assert cli._load_steps('  [{"click": "#a"}]') == [{"click": "#a"}]
    assert cli._load_steps(None) is None


def test_the_check_command_is_installed_next_to_the_mcp_entry():
    import tomllib
    from pathlib import Path

    scripts = tomllib.loads((Path(__file__).parents[1] / "pyproject.toml").read_text())["project"][
        "scripts"
    ]
    assert scripts["layout-inspector"] == "layout_inspector.cli:main"
    assert scripts["layout-inspector-mcp"] == "layout_inspector.server:main"


# ── Real exit codes ──────────────────────────────────────────────

integration = pytest.mark.integration


async def check(*argv, env=None):
    proc = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "layout_inspector.cli", "check", *argv],
        capture_output=True,
        text=True,
        env={**os.environ, **(env or {})},
        timeout=120,
    )
    return proc.returncode, proc.stdout, proc.stderr


def url(name):
    from conftest import page_url

    return page_url(name)


@integration
async def test_a_clean_page_exits_0_with_one_line(browser_pool):
    code, out, err = await check(url("clean.html"))
    assert (code, out.strip().count("\n"), err) == (0, 0, "")
    assert out.startswith("layout-inspector: no layout issues")


@integration
async def test_a_broken_page_exits_1_and_lists_issues(browser_pool):
    code, out, _ = await check(url("test_page.html"), "--viewport", "1280x720")
    assert code == 1
    assert "horizontal_scroll" in out and "div.wide-box" in out
    assert len(out.splitlines()) <= 1 + cli.MAX_TEXT_ISSUES + 1


@integration
async def test_json_output_is_the_full_result(browser_pool):
    code, out, _ = await check(url("test_page.html"), "--min-severity", "info", "--json")
    payload = json.loads(out)
    assert code == 1 and payload["status"] == "issues" and payload["exit_code"] == 1
    assert payload["issues_count"] == len(payload["issues"]) > cli.MAX_TEXT_ISSUES - 1
    assert payload["viewports"][0]["viewport"] == "1280x720"


@integration
async def test_several_viewports_are_checked_and_labelled(browser_pool):
    code, out, _ = await check(
        url("test_page.html"), "--viewport", "375x667", "--viewport", "1280x720,768x1024", "--json"
    )
    payload = json.loads(out)
    assert code == 1
    assert [v["viewport"] for v in payload["viewports"]] == ["375x667", "1280x720", "768x1024"]
    assert {i["viewport"] for i in payload["issues"]} >= {"375x667", "1280x720"}


@integration
async def test_baseline_reports_only_new_issues_and_tolerates_pixel_shifts(browser_pool, tmp_path):
    baseline = str(tmp_path / "base.json")
    code, out, _ = await check(url("shifting.html"), "--save-baseline", baseline)
    assert code == 1 and "baseline saved" in out
    assert json.loads(pathlib.Path(baseline).read_text())["issues"]

    # Same problem, 30px wider: nothing new.
    code, out, _ = await check(url("shifting.html") + "?w=1530", "--baseline", baseline)
    assert (code, out.strip()) == (
        0,
        "layout-inspector: no new layout issues vs baseline at 1280x720 (2 known)",
    )

    # An additional, different problem: only that one is reported.
    code, out, _ = await check(
        url("shifting.html") + "?extra=1", "--baseline", baseline, "--min-severity", "info"
    )
    assert code == 1
    lines = out.strip().splitlines()
    assert lines[0].startswith("layout-inspector: 1 new layout issue")
    assert len(lines) == 2 and "text_truncated" in lines[1] and "div.extra" in lines[1]


@integration
async def test_baseline_of_a_clean_page_makes_every_issue_new(browser_pool, tmp_path):
    baseline = str(tmp_path / "clean.json")
    assert (await check(url("clean.html"), "--save-baseline", baseline))[0] == 0
    code, out, _ = await check(url("shifting.html"), "--baseline", baseline)
    assert code == 1 and "2 new layout issues" in out


@integration
async def test_conditions_and_steps_reach_the_check(browser_pool, tmp_path):
    assert (await check(url("conditions.html")))[0] == 0
    assert (await check(url("conditions.html"), "--color-scheme", "dark"))[0] == 1
    assert (await check(url("conditions.html"), "--zoom", "2"))[0] == 1
    assert (await check(url("conditions.html"), "--long-text", "--min-severity", "info"))[0] == 1

    steps = tmp_path / "steps.json"
    steps.write_text('[{"click": "#open-modal"}]')
    assert (await check(url("steps.html")))[0] == 0
    code, out, _ = await check(
        url("steps.html"), "--steps", str(steps), "--long-text", "--min-severity", "info"
    )
    assert code == 1 and "modal-body" in out
    code, out, _ = await check(
        url("steps.html"), "--steps", '[{"click": "#open-modal"}]', "--min-severity", "info"
    )
    assert code == 1 and "modal-body" in out


@integration
async def test_a_step_that_fails_exits_2_naming_it(browser_pool):
    code, out, err = await check(url("steps.html"), "--steps", '[{"click": "#nope"}]')
    assert code == 2 and out == ""
    assert "steps[0] (click '#nope')" in err


@integration
async def test_a_page_that_does_not_load_exits_2(browser_pool, tmp_path):
    code, _, err = await check((tmp_path / "missing.html").as_uri())
    assert code == 2 and "No such file" in err
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        free_port = sock.getsockname()[1]
    code, _, err = await check(f"http://127.0.0.1:{free_port}/")
    assert code == 2 and "Nothing is listening" in err


@integration
async def test_an_unavailable_browser_exits_2(browser_pool):
    code, out, err = await check(
        url("clean.html"), env={"LAYOUT_INSPECTOR_CHROMIUM": "/no/such/chromium"}
    )
    assert code == 2 and out == "" and "could not run the check" in err


@integration
async def test_baseline_file_errors_exit_2_before_the_browser_starts(browser_pool, tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("{}")
    code, _, err = await check(url("clean.html"), "--baseline", str(bad))
    assert code == 2 and "baseline" in err.lower()
    code, _, err = await check(url("clean.html"), "--save-baseline", str(tmp_path / "x" / "y.json"))
    assert code == 2 and "Cannot write" in err


@integration
async def test_min_severity_filters_exit_code_text_and_json(browser_pool):
    page = url("test_page.html")
    everything = json.loads((await check(page, "--min-severity", "info", "--json"))[1])
    severities = {i["severity"] for i in everything["issues"]}
    assert {"info", "error"} <= severities  # the fixture must exercise the threshold
    assert everything["min_severity"] == "info"
    assert everything["issues_count"] == len(everything["issues"])

    code, out, _ = await check(page, "--json")  # default: warning
    default = json.loads(out)
    visible = [i for i in default["issues"] if i["severity"] != "info"]
    assert code == 1 and default["min_severity"] == "warning"
    assert len(default["issues"]) == len(everything["issues"])  # JSON keeps every issue
    assert default["issues_count"] == len(visible) < len(everything["issues"])
    assert sum(v["issues_count"] for v in default["viewports"]) == len(visible)

    code, out, _ = await check(page)
    assert code == 1 and "[info]" not in out
    assert out.splitlines()[-1].endswith("not shown (--min-severity info)")

    errors = [i for i in everything["issues"] if i["severity"] == "error"]
    code, out, _ = await check(page, "--min-severity", "error")
    assert code == 1 and out.count("[error]") == len(errors) and "[warning]" not in out


@integration
async def test_save_baseline_keeps_every_issue_whatever_the_threshold(browser_pool, tmp_path):
    page = url("test_page.html")
    full = tmp_path / "full.json"
    narrow = tmp_path / "narrow.json"
    await check(page, "--min-severity", "info", "--save-baseline", str(full))
    code, out, _ = await check(page, "--min-severity", "error", "--save-baseline", str(narrow))
    assert code == 1
    saved = json.loads(narrow.read_text())["issues"]
    assert saved == json.loads(full.read_text())["issues"]
    assert {i["severity"] for i in saved} >= {"info", "error"}
    # Lowering the threshold later finds nothing new.
    code, out, _ = await check(page, "--min-severity", "info", "--baseline", str(narrow))
    assert code == 0 and "no new layout issues" in out


def test_issue_keys_in_saved_baselines_match_the_runtime_identity():
    # Guards the contract between the file format and issue_key().
    sample = {"viewport": "1x1", "type": "overlap", "element": "b", "details": {"other": "a"}}
    assert issue_key(sample) == json.dumps(["1x1", "overlap", "a", "b"])
