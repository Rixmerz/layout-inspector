"""Source hints: the CDP summary without a browser, then real pages in Chromium."""

import json

import pytest

from layout_inspector import server
from layout_inspector.source_hints import MAX_DECLARATIONS_PER_PROPERTY, summarize_matched_styles

SHEETS = {
    "s1": {"styleSheetId": "s1", "sourceURL": "https://x.test/app.css", "startLine": 0},
    "s2": {
        "styleSheetId": "s2",
        "sourceURL": "",
        "isInline": True,
        "startLine": 6,
        "sourceMapURL": "app.css.map",
    },
}


def prop(name, value, line, **extra):
    return {
        "name": name,
        "value": value,
        "range": {"startLine": line},
        "text": f"{name}: {value}",
        **extra,
    }


def rule(sheet, selector, props, origin="regular", media=None, matching=(0,), sel_range=0):
    return {
        "matchingSelectors": list(matching),
        "rule": {
            "origin": origin,
            "styleSheetId": sheet,
            "selectorList": {
                "text": selector,
                "selectors": [{"text": s} for s in selector.split(", ")],
            },
            "style": {"cssProperties": props, "range": {"startLine": sel_range}},
            "media": [{"text": m} for m in media or []],
        },
    }


def test_declarations_carry_their_stylesheet_and_one_based_line():
    matched = {"matchedCSSRules": [rule("s1", ".card", [prop("width", "300px", 2)])]}
    assert summarize_matched_styles(matched, SHEETS, "https://x.test/") == {
        "width": [
            {"value": "300px", "selector": ".card", "url": "https://x.test/app.css", "line": 3}
        ]
    }


def test_inline_style_sheets_add_their_offset_in_the_document_and_name_the_page():
    matched = {"matchedCSSRules": [rule("s2", ".a", [prop("height", "9px", 1)])]}
    entry = summarize_matched_styles(matched, SHEETS, "https://x.test/page")["height"][0]
    assert entry["url"] == "https://x.test/page"
    assert entry["line"] == 1 + 6 + 1
    assert entry["source_map"] == "app.css.map"


def test_only_author_rules_and_layout_properties_are_reported():
    matched = {
        "matchedCSSRules": [
            rule("", "div", [prop("display", "block", 0)], origin="user-agent"),
            rule("s1", ".a", [prop("color", "red", 1), prop("min-width", "10px", 2)]),
        ]
    }
    assert set(summarize_matched_styles(matched, SHEETS, "")) == {"min-width"}


def test_expanded_copies_without_a_range_are_not_listed_twice():
    expanded = {"name": "margin-top", "value": "0px"}
    matched = {"matchedCSSRules": [rule("s1", ".a", [prop("margin", "0 auto", 1), expanded])]}
    assert list(summarize_matched_styles(matched, SHEETS, "")) == ["margin"]


def test_declarations_come_in_cascade_order_and_important_is_flagged():
    matched = {
        "matchedCSSRules": [
            rule("s1", ".a", [prop("width", "1px", 1)]),
            rule("s1", "#b", [prop("width", "2px", 5, important=True)], media=["(min-width: 1px)"]),
        ],
        "inlineStyle": {"cssProperties": [prop("width", "3px", 0)]},
    }
    entries = summarize_matched_styles(matched, SHEETS, "")["width"]
    assert [e["value"] for e in entries] == ["1px", "2px", "3px"]
    assert entries[1]["important"] is True and entries[1]["media"] == ["(min-width: 1px)"]
    assert entries[2]["selector"] == "style attribute" and "url" not in entries[2]


def test_the_selector_that_matched_is_named_not_the_whole_list():
    matched = {"matchedCSSRules": [rule("s1", ".a, .b", [prop("top", "0", 1)], matching=(1,))]}
    assert summarize_matched_styles(matched, SHEETS, "")["top"][0]["selector"] == ".b"


def test_a_rule_from_an_unknown_sheet_is_still_reported_without_a_location():
    matched = {"matchedCSSRules": [rule("gone", ".a", [prop("top", "0", 1)])]}
    assert summarize_matched_styles(matched, SHEETS, "") == {
        "top": [{"value": "0", "selector": ".a"}]
    }


def test_each_property_keeps_only_its_last_declarations():
    rules = [rule("s1", f".r{i}", [prop("width", f"{i}px", i)]) for i in range(10)]
    entries = summarize_matched_styles({"matchedCSSRules": rules}, SHEETS, "")["width"]
    assert len(entries) == MAX_DECLARATIONS_PER_PROPERTY
    assert entries[-1]["value"] == "9px"


def test_nothing_matched_is_an_empty_result():
    assert summarize_matched_styles({}, SHEETS, "") == {}


# ── Real browser ─────────────────────────────────────────────────

integration = pytest.mark.integration


async def context(url, selector):
    return json.loads(await server.element_context(url, selector))


@integration
async def test_css_rules_name_the_stylesheet_and_line(browser_pool, hints_page):
    hints = (await context(hints_page, "#plain"))["source_hints"]["css_rules"]
    widths = hints["width"]
    assert [w["value"] for w in widths] == ["300px", "200px !important"]
    assert widths[0]["url"].endswith("/hints/card.css") and widths[0]["line"] == 3
    assert widths[1]["selector"] == "#plain" and widths[1]["line"] == 9
    assert widths[1]["important"] is True
    # The <style> element in the page itself: URL is the page, line is in the document.
    padding = hints["padding"][0]
    assert padding["url"] == hints_page and padding["line"] == 8
    assert hints["max-width"][0]["media"] == ["(min-width: 100px)"]
    assert hints["height"] == [{"value": "40px", "selector": "style attribute"}]


@integration
async def test_react_dev_fiber_gives_component_and_jsx_location(browser_pool, hints_page):
    hints = (await context(hints_page, "#react-like"))["source_hints"]["framework_source"]
    assert hints["framework"] == "react"
    assert hints["component"] == "PricingTable"
    assert hints["source"] == {"file": "/src/App.tsx", "line": 42, "column": 7}


@integration
async def test_a_production_react_fiber_is_not_reported(browser_pool, hints_page):
    # The fiber lacks the debug fields, so its minified name would be a guess.
    assert "framework_source" not in (await context(hints_page, "#plain"))["source_hints"]


@integration
@pytest.mark.parametrize(
    ("selector", "expected"),
    [
        ("#vue-like", {"source": {"file": "src/components/Card.vue", "line": 12, "column": 5}}),
        (
            "#svelte-like",
            {"framework": "svelte", "source": {"file": "src/Card.svelte", "line": 9, "column": 2}},
        ),
        ("#sentry", {"component": "PricingCard", "source": {"file": "PricingCard.tsx"}}),
    ],
)
async def test_plugin_attributes_and_svelte_meta(browser_pool, hints_page, selector, expected):
    hints = (await context(hints_page, selector))["source_hints"]["framework_source"]
    assert {k: v for k, v in hints.items() if k != "via"} == expected
    assert hints["via"]


@integration
async def test_an_element_with_no_source_has_no_hint_fields(browser_pool, edge_page):
    payload = await context(edge_page, ".ellipsis-fits")
    assert "framework_source" not in payload.get("source_hints", {})
    assert "frameworkSource" not in payload


@integration
async def test_issues_carry_a_source_when_the_page_exposes_one(browser_pool, hints_page):
    payload = json.loads(await server.detect_issues(hints_page))
    by_element = {i["element"]: i for i in payload["issues"] if i["type"] == "text_truncated"}
    react = next(i for e, i in by_element.items() if "react-like" in e)
    assert react["source"]["component"] == "PricingTable"
    sentry = next(i for e, i in by_element.items() if "sentry" in e)
    assert sentry["source"]["component"] == "PricingCard"


@integration
async def test_issues_on_plain_pages_have_no_source_field(browser_pool, edge_page):
    payload = json.loads(await server.detect_issues(edge_page))
    assert payload["issues"] and not any("source" in i for i in payload["issues"])
