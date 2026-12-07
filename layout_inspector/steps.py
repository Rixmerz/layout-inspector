"""Declarative interaction steps, run after the page loads and before measuring.

A step is a one-key object naming a single action. There is deliberately no
way to evaluate JavaScript: the vocabulary is closed so an agent cannot turn a
measuring tool into a scripting one.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from playwright.async_api import Error as PlaywrightError
from playwright.async_api import Page

MAX_STEPS = 50
MAX_WAIT_MS = 10_000
STEP_TIMEOUT_MS = 5_000
# CSS transitions started by the last step are not covered by reduced motion.
SETTLE_MS = 100

SELECTOR_ACTIONS = ("click", "hover", "wait_for", "fill")
ACTIONS = (*SELECTOR_ACTIONS, "press", "wait_ms")
_ALLOWED_KEYS = {"fill": {"fill", "value"}}


class StepError(ValueError):
    """A step is malformed, or failed while running. The message names the step."""


@dataclass(frozen=True)
class Step:
    index: int
    action: str
    target: str | int  # selector, key name or milliseconds, depending on the action
    value: str | None = None  # only for fill

    def describe(self) -> str:
        text = f"steps[{self.index}] ({self.action} {self.target!r}"
        if self.action == "fill":
            text += f", value {self.value!r}"
        return text + ")"


def parse_steps(raw: str | list[Any] | None) -> list[Step]:
    """Validate steps strictly. Accepts a list or its JSON text; None means no steps."""
    if raw is None:
        return []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise StepError(f"steps is not valid JSON: {exc}") from exc
    if not isinstance(raw, list):
        raise StepError(f"steps must be a list of single-action objects, got {type(raw).__name__}.")
    if len(raw) > MAX_STEPS:
        raise StepError(f"{len(raw)} steps given; the cap is {MAX_STEPS}.")
    return [_parse_step(i, item) for i, item in enumerate(raw)]


def _parse_step(index: int, item: Any) -> Step:
    where = f"steps[{index}]"
    if not isinstance(item, dict):
        raise StepError(f'{where} must be an object like {{"click": "#open"}}, got {item!r}.')
    present = [key for key in item if key in ACTIONS]
    if len(present) != 1:
        raise StepError(
            f"{where} must name exactly one action ({', '.join(ACTIONS)}); "
            f"got keys {sorted(item)!r}."
        )
    action = present[0]
    extra = set(item) - _ALLOWED_KEYS.get(action, {action})
    if extra:
        raise StepError(f"{where} ({action}): unexpected key(s) {sorted(extra)!r}.")

    target = item[action]
    if action == "wait_ms":
        if isinstance(target, bool) or not isinstance(target, int) or not 0 < target <= MAX_WAIT_MS:
            raise StepError(
                f"{where} (wait_ms): expected an integer from 1 to {MAX_WAIT_MS}, got {target!r}."
            )
        return Step(index, action, target)

    if not isinstance(target, str) or not target.strip():
        what = "key name such as 'Enter'" if action == "press" else "CSS selector"
        raise StepError(f"{where} ({action}): expected a non-empty {what}, got {target!r}.")

    value = None
    if action == "fill":
        value = item.get("value")
        if not isinstance(value, str):
            raise StepError(f"{where} (fill): 'value' is required and must be a string.")
    return Step(index, action, target, value)


async def run_steps(page: Page, steps: list[Step]) -> None:
    """Run the steps in order; the first failure aborts with the step named."""
    for step in steps:
        try:
            await _run(page, step)
        except PlaywrightError as exc:
            reason = str(exc).strip().splitlines()[0] if str(exc).strip() else "unknown error"
            hint = ""
            if "Timeout" in str(exc):
                reason = f"timed out after {STEP_TIMEOUT_MS}ms"
                hint = (
                    " The selector matched nothing usable (missing, hidden or covered). "
                    'Check it, or put {"wait_for": "<selector>"} before this step.'
                )
            raise StepError(f"{step.describe()} failed: {reason}.{hint}") from exc
    if steps:
        await page.wait_for_timeout(SETTLE_MS)


async def _run(page: Page, step: Step) -> None:
    target = step.target
    if step.action == "wait_ms":
        await page.wait_for_timeout(int(target))
        return
    assert isinstance(target, str)
    if step.action == "click":
        await page.click(target, timeout=STEP_TIMEOUT_MS)
    elif step.action == "hover":
        await page.hover(target, timeout=STEP_TIMEOUT_MS)
    elif step.action == "wait_for":
        await page.wait_for_selector(target, timeout=STEP_TIMEOUT_MS)
    elif step.action == "fill":
        await page.fill(target, step.value or "", timeout=STEP_TIMEOUT_MS)
    elif step.action == "press":
        await page.keyboard.press(target)
