"""Interaction steps: strict parsing without a browser, then real states in Chromium."""

import json

import pytest
from fastmcp.exceptions import ToolError

from layout_inspector import server
from layout_inspector.steps import MAX_STEPS, MAX_WAIT_MS, StepError, parse_steps


def test_no_steps_is_an_empty_list():
    assert parse_steps(None) == []
    assert parse_steps([]) == []


def test_every_action_parses():
    steps = parse_steps(
        [
            {"click": "#a"},
            {"hover": ".b"},
            {"fill": "input", "value": "x"},
            {"press": "Enter"},
            {"wait_for": "#late"},
            {"wait_ms": 300},
        ]
    )
    assert [s.action for s in steps] == ["click", "hover", "fill", "press", "wait_for", "wait_ms"]
    assert [s.index for s in steps] == list(range(6))
    assert steps[2].value == "x"
    assert steps[5].target == 300


def test_fill_may_clear_a_field():
    assert parse_steps([{"fill": "input", "value": ""}])[0].value == ""


def test_steps_accept_their_json_text():
    assert parse_steps('[{"click": "#a"}]')[0].target == "#a"


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        ("not json", "not valid JSON"),
        ({"click": "#a"}, "must be a list"),
        (["click #a"], r"steps\[0\] must be an object"),
        ([{}], r"steps\[0\] must name exactly one action"),
        ([{"click": "#a", "hover": "#b"}], r"steps\[0\] must name exactly one action"),
        ([{"clik": "#a"}], r"steps\[0\] must name exactly one action"),
        ([{"eval": "alert(1)"}], r"steps\[0\] must name exactly one action"),
        ([{"click": "#a"}, {"click": ""}], r"steps\[1\] \(click\): expected a non-empty"),
        ([{"click": 5}], r"steps\[0\] \(click\): expected a non-empty"),
        ([{"click": "#a", "value": "x"}], r"steps\[0\] \(click\): unexpected key"),
        ([{"fill": "#a"}], r"steps\[0\] \(fill\): 'value' is required"),
        ([{"fill": "#a", "value": 3}], r"steps\[0\] \(fill\): 'value' is required"),
        ([{"press": " "}], r"steps\[0\] \(press\): expected a non-empty key"),
        ([{"wait_ms": 0}], r"steps\[0\] \(wait_ms\)"),
        ([{"wait_ms": MAX_WAIT_MS + 1}], r"steps\[0\] \(wait_ms\)"),
        ([{"wait_ms": 1.5}], r"steps\[0\] \(wait_ms\)"),
        ([{"wait_ms": True}], r"steps\[0\] \(wait_ms\)"),
    ],
)
def test_bad_steps_name_their_index_and_action(raw, message):
    with pytest.raises(StepError, match=message):
        parse_steps(raw)


def test_too_many_steps_is_an_error():
    with pytest.raises(StepError, match="cap is"):
        parse_steps([{"wait_ms": 1}] * (MAX_STEPS + 1))


async def test_a_bad_step_is_a_tool_error_before_any_browser_work():
    with pytest.raises(ToolError, match=r"steps\[0\]"):
        await server.detect_issues("file:///nonexistent.html", steps=[{"nope": "x"}])


# ── Real browser ─────────────────────────────────────────────────

integration = pytest.mark.integration


async def detect(url, **kwargs):
    return json.loads(await server.detect_issues(url, **kwargs))


def truncated(payload):
    return {i["element"] for i in payload["issues"] if i["type"] == "text_truncated"}


@integration
async def test_the_modal_only_breaks_after_it_is_opened(browser_pool, steps_page):
    before = await detect(steps_page)
    assert not any("modal" in e for e in truncated(before))

    after = await detect(steps_page, steps=[{"click": "#open-modal"}, {"wait_for": "#modal.open"}])
    assert any("modal-body" in e for e in truncated(after))


@integration
async def test_fill_reaches_the_validation_error_state(browser_pool, steps_page):
    clean = await detect(steps_page, steps=[{"fill": "#email", "value": "a@b.co"}])
    assert not any("email-error" in e for e in truncated(clean))
    broken = await detect(steps_page, steps=[{"fill": "#email", "value": "nope"}])
    assert any("email-error" in e for e in truncated(broken))


@integration
async def test_press_acts_on_the_focused_field(browser_pool, steps_page):
    payload = await detect(
        steps_page, steps=[{"click": "#email"}, {"press": "Enter"}, {"wait_for": "#toast.shown"}]
    )
    assert any("toast" in e for e in truncated(payload))


@integration
async def test_hover_reveals_a_menu(browser_pool, steps_page):
    payload = await detect(steps_page, steps=[{"hover": ".has-menu"}])
    assert any("menu" in e for e in truncated(payload))


@integration
async def test_wait_for_and_wait_ms_let_late_content_arrive(browser_pool, steps_page):
    assert not any("late" in e for e in truncated(await detect(steps_page)))
    for step in ({"wait_for": "#late"}, {"wait_ms": 3000}):
        payload = await detect(steps_page, steps=[step])
        assert any("late" in e for e in truncated(payload)), step


@integration
async def test_steps_work_for_the_other_tools(browser_pool, steps_page):
    steps = [{"click": "#open-modal"}]
    context = json.loads(await server.element_context(steps_page, "#modal", steps=steps))
    assert context["element"]["computedStyle"]["display"] == "block"
    tree = json.loads(await server.inspect_layout(steps_page, steps=steps))
    assert any("modal" in e["selector"] for e in tree["elements"])
    compared = json.loads(await server.compare_viewports(steps_page, "800x600", steps=steps))
    assert compared["summary"]["800x600"]["total_issues"] > 0
    json.loads(await server.accessibility_spatial(steps_page, steps=steps))
    json.loads(await server.check_design_system(steps_page, steps=steps))


@integration
async def test_a_missing_selector_names_the_step(browser_pool, steps_page):
    steps = [{"click": "#open-modal"}, {"click": "#does-not-exist"}]
    with pytest.raises(ToolError, match=r"steps\[1\] \(click '#does-not-exist'\).*timed out"):
        await server.detect_issues(steps_page, steps=steps)


@integration
async def test_an_unknown_key_name_names_the_step(browser_pool, steps_page):
    with pytest.raises(ToolError, match=r"steps\[0\] \(press 'NoSuchKey'\) failed"):
        await server.detect_issues(steps_page, steps=[{"press": "NoSuchKey"}])
