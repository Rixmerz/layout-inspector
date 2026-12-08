"""Render conditions: color scheme, browser zoom and the long-text stress mode."""

import json

import pytest
from fastmcp.exceptions import ToolError

from layout_inspector import server
from layout_inspector.browser import effective_viewport, pool

# ── Validation, no browser ───────────────────────────────────────


@pytest.mark.parametrize(
    ("width", "height", "zoom", "expected"),
    [(1280, 720, 1.0, (1280, 720)), (1280, 720, 2.0, (640, 360)), (1000, 700, 3.0, (333, 233))],
)
def test_zoom_shrinks_the_css_viewport(width, height, zoom, expected):
    assert effective_viewport(width, height, zoom) == expected


def test_defaults_leave_everything_unset():
    options = server._render_options(None, None, 1.0, False, 3)
    assert options == {"steps": [], "color_scheme": None, "zoom": 1.0, "long_text_factor": None}


def test_long_text_factor_only_applies_when_asked_for():
    assert server._render_options(None, None, 1.0, True, 5)["long_text_factor"] == 5
    assert server._render_options(None, None, 1.0, False, 5)["long_text_factor"] is None


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"color_scheme": "sepia"}, "color_scheme"),
        ({"color_scheme": "Dark"}, "color_scheme"),
        ({"zoom": 0}, "zoom"),
        ({"zoom": -1.0}, "zoom"),
        ({"zoom": 9.0}, "zoom"),
        ({"long_text": True, "long_text_factor": 1}, "long_text_factor"),
        ({"long_text": True, "long_text_factor": 500}, "long_text_factor"),
    ],
)
def test_bad_conditions_are_tool_errors(kwargs, message):
    args = {"steps": None, "color_scheme": None, "zoom": 1.0, "long_text": False}
    args.update(kwargs)
    args.setdefault("long_text_factor", 3)
    with pytest.raises(ToolError, match=message):
        server._render_options(**args)


# ── Real browser ─────────────────────────────────────────────────

integration = pytest.mark.integration


async def detect(url, **kwargs):
    return json.loads(await server.detect_issues(url, **kwargs))


def kinds(payload, needle):
    return {i["type"] for i in payload["issues"] if needle in i["element"]}


@integration
async def test_dark_mode_breaks_only_in_dark(browser_pool, conditions_page):
    light = await detect(conditions_page)
    assert "horizontal_scroll" not in {i["type"] for i in light["issues"]}
    assert "horizontal_scroll" not in {
        i["type"] for i in (await detect(conditions_page, color_scheme="light"))["issues"]
    }

    dark = await detect(conditions_page, color_scheme="dark")
    scroll = [i for i in dark["issues"] if i["type"] == "horizontal_scroll"]
    assert scroll and "theme-box" in json.dumps(scroll[0]["details"]["culprits"])


@integration
async def test_zoom_shrinks_the_viewport_and_applies_its_media_queries(
    browser_pool, conditions_page
):
    plain = await detect(conditions_page)
    assert plain["viewport"]["w"] == 1280
    assert "zoom-box" not in json.dumps(plain["issues"])

    zoomed = await detect(conditions_page, zoom=2.0)
    assert zoomed["viewport"]["w"] == 640
    assert zoomed["viewport"]["h"] == 360
    assert "zoom 2" in json.dumps(zoomed["page"]["notes"])
    scroll = [i for i in zoomed["issues"] if i["type"] == "horizontal_scroll"]
    assert scroll and "zoom-box" in json.dumps(scroll[0]["details"]["culprits"])


@integration
async def test_zoom_reports_the_device_pixel_ratio_a_zoomed_browser_has(
    browser_pool, conditions_page
):
    async with pool.page(conditions_page, zoom=2.0) as (page, _):
        assert await page.evaluate("devicePixelRatio") == 2
        assert await page.evaluate("innerWidth") == 640


@integration
async def test_long_text_truncates_what_fits_today(browser_pool, conditions_page):
    plain = await detect(conditions_page)
    assert "text_truncated" not in kinds(plain, "chip")

    stressed = await detect(conditions_page, long_text=True)
    assert "text_truncated" in kinds(stressed, "chip")
    # Text the CSS lets wrap is not a defect, however long it gets.
    assert "text_truncated" not in kinds(stressed, "wraps")


@integration
async def test_long_text_factor_and_placeholders(browser_pool, conditions_page):
    async with pool.page(conditions_page, long_text_factor=4) as (page, _):
        assert await page.inner_text(".chip") == "Save Save Save Save"
        assert await page.get_attribute(".search", "placeholder") == "Search Search Search Search"


@integration
async def test_long_text_reaches_text_revealed_by_steps(browser_pool, steps_page):
    payload = await detect(
        steps_page, steps=[{"click": "#open-modal"}], long_text=True, long_text_factor=2
    )
    assert any(
        i["type"] == "text_truncated" and "modal-body" in i["element"] for i in payload["issues"]
    )


@integration
async def test_conditions_work_for_the_other_tools(browser_pool, conditions_page):
    options = {"color_scheme": "dark", "zoom": 2.0, "long_text": True}
    json.loads(await server.inspect_layout(conditions_page, **options))
    context = json.loads(await server.element_context(conditions_page, ".chip", **options))
    assert context["viewport"]["w"] == 640
    assert json.loads(await server.accessibility_spatial(conditions_page, **options))[
        "viewport"
    ] == {
        "w": 640,
        "h": 360,
    }
    design = json.loads(await server.check_design_system(conditions_page, **options))
    assert design["viewport"] == {"w": 640, "h": 360}
    compared = json.loads(await server.compare_viewports(conditions_page, "1280x720", **options))
    assert "1280x720" in compared["summary"]


@integration
async def test_color_scheme_is_visible_to_the_page(browser_pool, conditions_page):
    async with pool.page(conditions_page, color_scheme="dark") as (page, _):
        assert await page.inner_text("#scheme") == "dark"
