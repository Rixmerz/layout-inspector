# layout-inspector

Spatial inspection of rendered web pages for AI agents. Drives a headless browser (Playwright), extracts the **computed** layout — bounding rects, clipping, stacking — and reports layout problems as measured geometry.

## Why

An agent that changes CSS has no way to know whether the result overlaps, clips, or truncates. Screenshots are the obvious answer and the wrong one: judging overlap by looking at pixels is probabilistic — subtle collisions get missed, and legitimate overlays get reported as bugs.

This measures instead. `getBoundingClientRect()` on every element, cross-referenced for intersections, with the overlap area in px². Deterministic, reproducible, and it tells you *which* two elements collide rather than "something looks off". Use a screenshot afterwards to confirm a finding looks wrong to a human — not to find it.

## Requirements

- Python 3.11+
- [`uv`](https://docs.astral.sh/uv/) — used by the plugin launch path
- **Playwright's Chromium**, installed into the same environment that runs the server:

```bash
uv run --project <plugin-or-repo-root> playwright install chromium
```

A bare `playwright install chromium` from some other environment installs a build this one will refuse — Playwright pins an exact browser revision per wheel. If a tool call fails to launch a browser, call `check_environment`; it reports the expected build, whether it is present, and the command to fix it.

To reuse a Chromium you already have, point `LAYOUT_INSPECTOR_CHROMIUM` at its executable instead.

## Install as plugin

```bash
claude plugin install layout-inspector --marketplace Rixmerz/claude-plugins
uv run --project ~/.claude/plugins/cache/rixmerz/layout-inspector/0.4.0 playwright install chromium
```

**First-launch timeout risk:** a cold `uv` cache downloads the Playwright wheel (~45MB) plus its deps before the server reports ready, which can exceed Claude Code's default 30s MCP startup timeout. Warm it once:

```bash
uv sync --project ~/.claude/plugins/cache/rixmerz/layout-inspector/0.4.0
```

The cache path uses the **plugin** name (`layout-inspector`), not the repo name.

## Manual install

```bash
git clone https://github.com/Rixmerz/layout-inspector.git
cd layout-inspector
uv sync
uv run playwright install chromium
claude mcp add layout-inspector -- uv run --project "$PWD" layout-inspector-mcp
```

## Tools

Every tool takes a `url` — an `http(s)://` address or a `file://` path.

| Tool | Purpose |
| --- | --- |
| `detect_issues` | The main one. Horizontal scroll, overlaps, off-screen elements, clipping, truncated text, occluded content, trapped z-indexes — each with severity and quantified detail. |
| `inspect_layout` | Full computed layout tree: bounding rects, visible rects after clipping, z-index, position, overflow per element. |
| `element_context` | Deep dive on one element: computed styles, parent layout, siblings, the stacking-context chain and every clipping ancestor. |
| `compare_viewports` | Same page across breakpoints, with the findings **diffed** so responsive regressions are named rather than left for you to spot. |
| `accessibility_spatial` | WCAG 2.2 target sizes and interactive elements covered by something else. |
| `check_design_system` | The rendered page against its design system: colors, font sizes, radii and spacing that no token (read from the page's CSS custom properties, optionally by prefix) or brand-overlay value defines, and text contrast measured on the real render. |
| `check_environment` | Whether the browser this server needs is installed, and how to install it. |

Shared arguments: `viewport_width`, `viewport_height`, `root_selector` (scope to a subtree; a selector list scans every match — errors if nothing matches), `wait_for` (block on a selector for late content), `wait_until` (`networkidle`, `load`, `domcontentloaded`, `commit`), `timeout_ms`, `full_page` (scroll once to trigger lazy loading), `scroll_y` (measure at an offset, for sticky behaviour), and `mobile` (full phone emulation, opt-in). `detect_issues` and `compare_viewports` also take `min_severity` (`error`, `warning` or `info`; default `info`, every issue).

### Interaction steps

Every measuring tool (`detect_issues`, `inspect_layout`, `element_context`, `compare_viewports`, `accessibility_spatial`, `check_design_system`) takes an optional `steps` list, run after the page loads and before it is measured. It reaches states a plain URL never shows: an open modal, a validation error, a filled form.

```json
"steps": [
  {"click": "#open-modal"},
  {"wait_for": "#modal.open"},
  {"fill": "#email", "value": "not-an-email"},
  {"press": "Enter"},
  {"hover": ".has-menu"},
  {"wait_ms": 300}
]
```

Each step is an object with exactly one action: `click`, `hover` and `wait_for` take a selector; `fill` takes a selector plus `value` (a string, `""` clears the field); `press` takes a key name (`Enter`, `Escape`, `Control+A`) and acts on the focused element; `wait_ms` takes 1 to 10000. Selectors are Playwright selectors (CSS, `text=...`). There is no way to run JavaScript, and at most 50 steps are accepted.

Steps are validated before the browser starts. A malformed step, or one that fails or times out (5s each), aborts the call with an error naming it, e.g. ``steps[1] (click '#does-not-exist') failed: timed out after 5000ms``. Steps run in a single page, so a state reached by one step is the state the next one sees; `compare_viewports` replays them at every viewport.

### Render conditions

The same tools take three optional conditions, so a page is checked in more than its default rendering. All default to off, which leaves measurements unchanged.

- `color_scheme` (`"light"` or `"dark"`): emulates `prefers-color-scheme`, to catch a layout that only breaks in dark mode.
- `zoom` (a factor from 0.25 to 5, e.g. `2.0`): simulates browser zoom. It is emulated the way Chromium does it: the window stays `viewport_width` x `viewport_height`, the CSS viewport shrinks to that divided by the factor and `devicePixelRatio` grows by it. So at `zoom: 2.0` a 1280x720 window is measured as a 640x360 CSS px viewport, and media queries, `vw`/`vh` and `innerWidth` all see 640. CSS `zoom` or a page scale factor would leave media queries untouched, which is not what browser zoom does; the reported `viewport` and a `page.notes` entry state the effective size. This is the WCAG 1.4.4 / 1.4.10 case (200% zoom, 320px reflow).
- `long_text` (with `long_text_factor`, 2 to 10, default 3): repeats every visible text node and every input placeholder that many times, separated by spaces, after any `steps` have run. Text the CSS lets wrap just wraps; a box with `nowrap`, `text-overflow` or a fixed size shows the truncation or overflow a real long translation or username would cause. Capped at 4000 characters per node.

### Source hints

`element_context` answers "which source produces this?" in a `source_hints` object. It is best-effort, and a field the page does not expose is left out rather than guessed.

- `css_rules`: the author CSS declarations that set the element's layout properties (`width`, `margin`, `overflow`, `position`, `z-index`, flex/grid, ...), read from Chromium's own matched rules (CDP `CSS.getMatchedStylesForNode`). Per property, a list in cascade order, the last normally winning: `value`, `selector` (the one that matched, or `style attribute`), stylesheet `url` and 1-based `line` (for an inline `<style>`, the page URL and the line in the document), `media` when the rule sits in an `@media`, and `important` for `!important`. Source maps are not resolved; when a stylesheet declares one, its URL is given as `source_map`. User-agent rules are excluded.
- `framework_source`: `component` and `source` (`file`, `line`, `column`) with `via` naming where each came from. Read from React dev-build fibers (`_debugSource` on the element's fiber, nearest component name; production builds are skipped because their names are minified), Vue 2/3 (`__file`, component name), Svelte dev (`__svelte_meta`), Angular dev (`ng.getOwningComponent`), and the `data-*` attributes of common dev plugins (`data-v-inspector`, `data-insp-path`, `data-inspector-*`, `data-sentry-component`/`data-sentry-source-file`). React 19 no longer records `_debugSource`, so there only the component name appears.

`detect_issues` attaches `framework_source`'s `component`/`source`/`via` to an issue as `source` when the element exposes them (first 25 issues). CSS rules are not looked up per issue; call `element_context` on the reported selector for those.

### Example

`detect_issues` at `375x667` against a page with a 1500px box and a fixed header:

```json
{
  "viewport": { "w": 375, "h": 667, "scrollW": 1520, "scrollH": 667 },
  "issues_count": 18,
  "by_severity": { "error": 1, "warning": 4, "info": 13 },
  "issues": [
    {
      "type": "horizontal_scroll",
      "severity": "error",
      "element": "div.wide-box",
      "description": "The page scrolls horizontally: content is 1145px wider than the 375px viewport. Widest culprit: div.wide-box.",
      "details": { "overflow_px": 1145.0, "culprits": [ { "selector": "div.wide-box", "overflow_px": 1145 } ] }
    },
    {
      "type": "clipped_right",
      "severity": "warning",
      "element": "div.header:nth-of-type(1)",
      "description": "Element extends 40px past the right edge but does not widen the document (fixed or clipped).",
      "details": { "overflow_px": 40.0, "causes_page_scroll": false, "position": "fixed" }
    }
  ]
}
```

Both elements stick past the right edge. Only one of them causes the scrollbar, and the report says which.

## Command line

The package also installs `layout-inspector`, for hooks and CI that need a command with an exit code (`layout-inspector-mcp`, the server, is unchanged). It runs the same detection as `detect_issues`:

```bash
layout-inspector check URL [--viewport WxH ...] [--steps FILE_OR_JSON]
                           [--color-scheme light|dark] [--zoom FACTOR]
                           [--long-text [--long-text-factor N]]
                           [--min-severity info|warning|error] [--json]
                           [--save-baseline FILE] [--baseline FILE]
```

| Exit code | Meaning |
| --- | --- |
| `0` | No issue at or above `--min-severity`. With `--baseline`: none that is new compared to the baseline. |
| `1` | Issues found at or above `--min-severity` (default `warning`). |
| `2` | The check could not run: bad arguments, an invalid steps or baseline file, a step that failed, Chromium unavailable, the page did not load or answered an HTTP error. Nothing was measured. |

`--viewport` repeats (or takes a comma list) and defaults to `1280x720`; `--steps` takes a JSON file or inline JSON in the format described under [Interaction steps](#interaction-steps); `--color-scheme`, `--zoom` and `--long-text` are the [render conditions](#render-conditions).

`--min-severity` (`info`, `warning` or `error`, default `warning`) is the lowest severity that is listed and counts toward the exit code. `info` findings, such as overlaps the detector labels "likely intentional", no longer fail a hook by default; pass `--min-severity info` to see them. When issues were hidden, the last line of the text output says so, also on a clean result: `3 info issues not shown (--min-severity info)`. With `--baseline` the threshold decides which new issues count.

The default output is meant to be relayed by a hook: one line when clean, otherwise a header with the counts, one line per issue worst-first (capped at 10, then `... and N more`), and the component or source file when the page exposes one.

```
layout-inspector: 3 layout issues (1 error, 1 warning, 1 info) at 1280x720
[error] 1280x720 horizontal_scroll #wide: The page scrolls horizontally: content is 220px wider than the 1280px viewport. Widest culprit: #wide.
[warning] 1280x720 clipped_right #wide: Element extends 220px past the right edge and widens the document, causing horizontal scroll.
[info] 1280x720 text_truncated div.extra:nth-of-type(2): Text is cut off: content is 191px wider than the box (ellipsis or nowrap overflow).
```

`--json` prints the whole result instead (`status`, `exit_code`, `min_severity`, `viewports`, every issue with its `viewport`). It keeps issues below the threshold in `issues`, while `status`, `exit_code`, `issues_count` and the per-viewport summaries count only issues at or above it; errors are printed as JSON on stdout in that mode, as plain text on stderr otherwise.

### Baselines

`--save-baseline FILE` writes the issues found; a later run with `--baseline FILE` reports only the ones that are not in it, so a hook can gate on what a change introduced without first fixing the whole page. Saving does not change the exit code, and it always saves every issue whatever `--min-severity` is, so lowering the threshold later does not make known issues look new.

An issue is identified by its viewport, type and the selectors involved, never by its size: `clipped_right` on `div.card` stays the same issue when it overflows by 43px instead of 40px. Overlaps are the same issue whichever element is named first, and `horizontal_scroll` is identified by the page, since its widest culprit can change while the problem stays. If the baseline knew one occurrence and the page now has two, the second is new. Selectors are built from ids, classes and `:nth-of-type()`, so renaming a class or reordering siblings makes its issues look new. A baseline saved under other viewports, steps or conditions is noted in the output, since differences may come from that.

## What it detects

- **`horizontal_scroll`** — `error`. The document is wider than the viewport. Culprits are found across the *whole* page, not just the elements returned, so a wide footer past the element cap is still named.
- **`overlap`** — two elements intersect and neither contains the other. Severity splits signal from noise:
  - **`warning`** — neither is deliberately stacked. Probably a bug: an element escaping its container onto a neighbour.
  - **`info`** — one has an explicit z-index, or is `fixed`/`sticky`. The author stacked them on purpose. A child inherits its stacking ancestor's z-index, so a paragraph inside a `z-index: 50` modal counts as deliberate too.
- **`z_index_conflict`** — `error`. An element with the *higher* z-index is painted over anyway, because an ancestor with `transform`, `filter`, `opacity` or `will-change` trapped it in its own stacking context. `element_context` names the property responsible.
- **`occluded_content`** — content painted over by another element, measured with `elementFromPoint` rather than guessed from z-index.
- **`clipped_right` / `clipped_left` / `offscreen_*`** — an element past a viewport edge, with `causes_page_scroll` saying whether it actually widens the document.
- **`clipped_by_ancestor`** — content entirely inside an ancestor's hidden overflow.
- **`text_truncated`** — `info`, with how many pixels are lost. Only fires when the content genuinely exceeds the box, so `text-overflow: ellipsis` on text that fits is not reported.
- **`missing_viewport_meta`** — `error` at phone widths. Without it a phone lays the page out at ~980px, so every measurement understates the real mobile layout.
- Touch targets under WCAG 2.2 SC 2.5.8 (24px, level AA) with its inline-in-text and 24px-spacing exceptions, SC 2.5.5 (44px, AAA) as info, and interactive elements covered by something else.

Nesting is never reported — a child always intersects its container. Intersections under 100px² and elements under 5px are skipped so hairline offsets do not drown the signal. Screen-reader-only elements (`.sr-only` and friends) are recognised and never reported as off-screen defects.

## Configuration

All optional, read from the environment:

| Variable | Effect |
| --- | --- |
| `LAYOUT_INSPECTOR_CHROMIUM` | Path to a Chromium executable, instead of Playwright's bundled build. |
| `LAYOUT_INSPECTOR_MAX_CONCURRENCY` | Concurrent pages (default 4). |
| `LAYOUT_INSPECTOR_IDLE_SHUTDOWN` | Seconds of inactivity before the browser closes (default 300; `0` disables). |
| `LAYOUT_INSPECTOR_NO_SANDBOX` | Force `--no-sandbox`. Already implied when running as root. |
| `LAYOUT_INSPECTOR_STORAGE_STATE` | Playwright storage-state file, for pages behind a login. |
| `LAYOUT_INSPECTOR_BASIC_AUTH` | `user:password` for HTTP basic auth. |
| `LAYOUT_INSPECTOR_HTTP_HEADERS` | JSON object of extra request headers. |
| `LAYOUT_INSPECTOR_LOG_LEVEL` | Server log level (default `WARNING`). |

Credentials are read from the environment rather than passed as tool arguments, so an agent never has to handle them.

## Development

```bash
uv sync --all-groups
uv run pytest -m "not integration"     # unit tests, no browser needed
uv run playwright install chromium
uv run pytest                          # everything, including the browser tests
uv run ruff check . && uv run ruff format --check . && uv run mypy
```

Fixture pages live in `tests/pages/`. `edge_cases.html` exists to pin the false positives this server used to produce: a screen-reader link read as off-screen, a `nowrap` carousel read as truncated text, a Tailwind class name producing a selector that throws.

## Skill and subagent

The plugin ships two components beyond the MCP server, both loaded automatically when it is installed.

### Skill: `layout-inspection`

Triggers on layout symptoms — "se superpone", "se corta en mobile", "horizontal scroll", "revisa el layout", or any CSS change that needs verifying. It carries what the raw tool schemas cannot: what each severity means, the measurement gotchas, a symptom → measurement → usual-cause table, and the diagnose/fix/re-measure loop.

### Subagent: `layout-inspector`

Delegate a whole layout investigation to it and get back findings rather than a JSON dump. It baselines, triages by severity, root-causes every finding with `element_context` before touching CSS, applies the minimal fix, and re-measures at all four breakpoints. It reports in a fixed `FINDING / MEASURED / CAUSE / FIX / VERIFIED` form and will not claim a fix works without the re-measurement that proves it.

```
> ask the layout-inspector agent why the pricing cards overflow on mobile
```

**Model and effort: `sonnet` at `effort: high`.** The measurement is deterministic — the browser does it — so the hard part is not raw model capability but the diagnostic loop: hypothesise a cause from a stacking chain, verify it, fix, re-measure, check the other breakpoints. That is what a high effort budget buys, and it buys it more cheaply here than a larger model would.

## Limitations

- Reports geometry, not intent. An overlap can be a correct modal, tooltip, or sticky header — the tool quantifies, you judge.
- Chromium only. Firefox/WebKit differences are not covered.
- Needs the page to be reachable from this machine (local dev server, static file, or public URL).
- Occlusion is probed with `elementFromPoint`, which ignores elements with `pointer-events: none`. A decorative overlay that paints over content but does not receive clicks is not reported as covering it.
- Content inside a closed shadow root or a cross-origin iframe is not measured.

## License

MIT — see [LICENSE](LICENSE).
