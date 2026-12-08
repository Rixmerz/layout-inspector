"""Best-effort answers to "which stylesheet rule produces this?".

Asks Chromium itself (CDP `CSS.getMatchedStylesForNode`), so the rules are
the ones the engine matched, not a guess from class names. Anything the
browser does not report is left out of the result.
"""

from __future__ import annotations

import logging
from typing import Any

from playwright.async_api import Page

log = logging.getLogger("layout_inspector")

# Properties that decide where a box sits and how big it is. A declared
# property is relevant when it is one of these or a longhand of one
# (`margin-left`, `flex-grow`, `overflow-x`).
RELEVANT_PROPERTIES = (
    "position", "display", "z-index", "top", "right", "bottom", "left", "inset",
    "width", "height", "min-width", "min-height", "max-width", "max-height",
    "margin", "padding", "gap", "flex", "grid", "float", "box-sizing", "aspect-ratio",
    "overflow", "text-overflow", "white-space", "word-break", "overflow-wrap",
    "transform", "translate", "scale", "rotate", "opacity", "contain", "isolation",
    "will-change", "font-size", "line-height", "letter-spacing", "order", "align",
    "justify", "place",
)  # fmt: skip
MAX_DECLARATIONS_PER_PROPERTY = 6


def _is_relevant(name: str) -> bool:
    return any(name == key or name.startswith(key + "-") for key in RELEVANT_PROPERTIES)


def _source(sheet: dict | None, range_: dict | None, page_url: str) -> dict:
    """Stylesheet URL and 1-based line for a CDP source range."""
    out: dict[str, Any] = {}
    if sheet:
        url = sheet.get("sourceURL") or (page_url if sheet.get("isInline") else "")
        if url:
            out["url"] = url
        if sheet.get("sourceMapURL"):
            # Not resolved: reading the map is left to the caller.
            out["source_map"] = sheet["sourceMapURL"]
        if range_ is not None:
            # Ranges are relative to the sheet text; an inline <style> starts
            # at startLine within the document.
            out["line"] = range_["startLine"] + sheet.get("startLine", 0) + 1
    return out


def _authored(style: dict) -> list[dict]:
    """The declarations as written. Chromium appends an expanded copy of each
    without a source range (longhands of shorthands included); counting those
    would list every declaration twice."""
    props = style.get("cssProperties") or []
    return [p for p in props if p.get("range")] or props


def summarize_matched_styles(matched: dict, sheets: dict[str, dict], page_url: str) -> dict:
    """Author declarations of layout-relevant properties, in cascade order.

    Chromium lists matched rules from lowest to highest precedence and the style
    attribute last, so the last declaration of a property normally wins. The
    exception is `!important`, which is flagged and beats an earlier normal one.
    Returns `{property: [{value, selector, url, line, ...}, ...]}`.
    """
    result: dict[str, list[dict]] = {}

    def add(prop: dict, source: dict, extra: dict) -> None:
        name = prop.get("name", "")
        if prop.get("implicit") or prop.get("disabled") or not _is_relevant(name):
            return
        if prop.get("parsedOk") is False:
            return
        entry = {"value": prop.get("value", ""), **extra, **source}
        if prop.get("important"):
            entry["important"] = True
        result.setdefault(name, []).append(entry)

    for match in matched.get("matchedCSSRules") or []:
        rule = match.get("rule") or {}
        if rule.get("origin") != "regular":
            continue
        sheet = sheets.get(rule.get("styleSheetId", ""))
        selectors = (rule.get("selectorList") or {}).get("selectors") or []
        matching = [
            selectors[i]["text"] for i in match.get("matchingSelectors", []) if i < len(selectors)
        ]
        selector_text = ", ".join(matching) or (rule.get("selectorList") or {}).get("text", "")
        extra: dict[str, Any] = {"selector": selector_text}
        media = [m["text"] for m in rule.get("media") or [] if m.get("text")]
        if media:
            extra["media"] = media
        style = rule.get("style") or {}
        for prop in _authored(style):
            range_ = prop.get("range") or style.get("range")
            add(prop, _source(sheet, range_, page_url), extra)

    inline = matched.get("inlineStyle") or {}
    for prop in _authored(inline):
        add(prop, {}, {"selector": "style attribute"})

    return {
        name: entries[-MAX_DECLARATIONS_PER_PROPERTY:]
        for name, entries in result.items()
        if entries
    }


async def css_rule_hints(page: Page, selector: str) -> dict:
    """Matched author rules for the first element matching `selector`, or {}.

    Never raises: this is supplementary context, and an unsupported page (or
    browser) must not fail the measurement it decorates.
    """
    try:
        session = await page.context.new_cdp_session(page)
    except Exception:
        log.debug("CDP session unavailable", exc_info=True)
        return {}
    sheets: dict[str, dict] = {}
    session.on(
        "CSS.styleSheetAdded",
        lambda event: sheets.__setitem__(event["header"]["styleSheetId"], event["header"]),
    )
    try:
        await session.send("DOM.enable")
        await session.send("CSS.enable")
        document = await session.send("DOM.getDocument", {"depth": 0})
        node = await session.send(
            "DOM.querySelector", {"nodeId": document["root"]["nodeId"], "selector": selector}
        )
        if not node.get("nodeId"):
            return {}
        matched = await session.send("CSS.getMatchedStylesForNode", {"nodeId": node["nodeId"]})
        return summarize_matched_styles(matched, sheets, page.url)
    except Exception:
        log.debug("CSS rule hints failed", exc_info=True)
        return {}
    finally:
        try:
            await session.detach()
        except Exception:
            log.debug("CDP detach failed", exc_info=True)
