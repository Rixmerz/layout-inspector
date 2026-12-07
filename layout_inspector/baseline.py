"""Issue identity and baseline files, for "report only what is new".

An issue's identity is what it is about, never how big it is: viewport, type
and the selectors involved. Pixel magnitudes (overflow, overlap area) are left
out on purpose, so a 40px overflow that becomes 43px after an unrelated change
is still the same, already known issue.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import Any

BASELINE_VERSION = 1
# Page-level symptoms name the widest culprit as `element`, which can change
# between runs while the problem stays the same; identify them by the page.
_PAGE_LEVEL = {"horizontal_scroll": "document"}
# Overlap is symmetric: which of the two comes first depends on DOM order only.
_SYMMETRIC = {"overlap"}


class BaselineError(ValueError):
    """The baseline file cannot be used."""


def issue_key(issue: dict) -> str:
    """Stable identity of an issue record (an issue plus its `viewport`)."""
    kind = issue["type"]
    element = _PAGE_LEVEL.get(kind, issue["element"])
    other = (issue.get("details") or {}).get("other") or ""
    if kind in _SYMMETRIC:
        element, other = sorted((element, other))
    return json.dumps([issue.get("viewport", ""), kind, element, other], ensure_ascii=False)


def new_issues(current: list[dict], baseline_keys: list[str]) -> list[dict]:
    """Issues of `current` the baseline does not account for.

    Counted as a multiset: if the baseline knew one occurrence of a key and the
    page now has two, the second is new.
    """
    known = Counter(baseline_keys)
    fresh = []
    for issue in current:
        key = issue_key(issue)
        if known[key] > 0:
            known[key] -= 1
        else:
            fresh.append(issue)
    return fresh


def baseline_document(issues: list[dict], conditions: dict[str, Any]) -> dict:
    return {
        "version": BASELINE_VERSION,
        "conditions": conditions,
        "issues": [
            {
                "key": issue_key(i),
                "viewport": i.get("viewport", ""),
                "type": i["type"],
                "severity": i["severity"],
                "element": i["element"],
            }
            for i in issues
        ],
    }


def save_baseline(path: str, issues: list[dict], conditions: dict[str, Any]) -> None:
    try:
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(baseline_document(issues, conditions), fh, indent=2, ensure_ascii=False)
            fh.write("\n")
    except OSError as exc:
        raise BaselineError(f"Cannot write baseline {path!r}: {exc.strerror or exc}") from exc


def load_baseline(path: str) -> tuple[list[str], dict[str, Any]]:
    """Return the known issue keys and the conditions the baseline was saved under."""
    try:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except OSError as exc:
        raise BaselineError(f"Cannot read baseline {path!r}: {exc.strerror or exc}") from exc
    except json.JSONDecodeError as exc:
        raise BaselineError(f"Baseline {path!r} is not valid JSON: {exc}") from exc
    if not isinstance(doc, dict) or doc.get("version") != BASELINE_VERSION:
        raise BaselineError(
            f"Baseline {path!r} is not a version {BASELINE_VERSION} layout-inspector baseline."
        )
    entries = doc.get("issues")
    if not isinstance(entries, list) or not all(
        isinstance(e, dict) and isinstance(e.get("key"), str) for e in entries
    ):
        raise BaselineError(f"Baseline {path!r} has a malformed 'issues' list.")
    conditions = doc.get("conditions")
    return [e["key"] for e in entries], conditions if isinstance(conditions, dict) else {}
