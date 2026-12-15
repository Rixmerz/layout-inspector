# Changelog

All notable changes to this project are documented here.
This project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.8.0]

### Fixed — correct layouts no longer reported

- The body of a closed `<details>` (an FAQ answer, a collapsed mobile menu)
  is no longer measured as if it rendered.
- Descendants of a screen-reader-only box are hidden with it, so its
  children no longer come back as `clipped_by_ancestor`.
- An element inside a fixed or sticky element (the icon of a floating chat
  button) is treated as deliberately stacked, like the element itself:
  its overlaps are `info`, not `warning`.
- Shapes inside one `<svg>` are not reported as overlapping each other.
- Only the topmost element that is completely off-screen is reported, not
  every descendant. An off-screen element that is fixed, absolute,
  transformed, inert, `aria-hidden` or an in-page skip link is `info`
  (`parked: true`) rather than `error`. An element whose right edge is
  exactly at 0 now counts as off-screen instead of clipped on the left.
- An element with `pointer-events: none` (a badge over a video poster) is no
  longer reported as painted over by what lies beneath it.
- Content below the fold of a scroll container (`overflow: auto` or
  `scroll`) is no longer reported as clipped: it is reachable by scrolling.

### Fixed — robustness

- `root_selector` with a selector list (`"header, footer"`) scans every
  match instead of only the first.
- When the Playwright driver dies, the next call relaunches it instead of
  every call failing with "Connection closed while reading from the driver"
  until the server restarts. A call that loses the browser mid-measure says
  so and that a retry will relaunch it.

### Added

- `min_severity` (`error`, `warning` or `info`) on `detect_issues` and
  `compare_viewports`. The default, `info`, returns every issue as before.

## [0.7.0]

### Added — command line with exit codes

- `layout-inspector check URL`, a second console script next to
  `layout-inspector-mcp`: the `detect_issues` detection with `--viewport`
  (repeatable), `--steps`, `--color-scheme`, `--zoom`, `--long-text`,
  `--json`, `--save-baseline` and `--baseline`. Exit 0 when clean (with a
  baseline: nothing new), 1 when issues are found, 2 when the check could
  not run. Default output is one line when clean, otherwise one capped line
  per issue.
- `--min-severity {info,warning,error}` (default `warning`): issues below it
  are not listed and do not affect the exit code, so `info` overlaps the
  detector calls "likely intentional" no longer fail a hook. A trailing line
  reports how many were hidden, also on a clean result. With `--baseline` it
  decides which new issues count; `--save-baseline` still saves every issue.
  `--json` keeps all issues and adds `min_severity`; its summary and exit
  code follow the threshold.
- Baselines identify an issue by viewport, type and selectors, ignoring
  pixel magnitudes, so only genuinely new issues are reported.

### Added — source hints

- `element_context` returns `source_hints`: the matched author CSS rules for
  the layout-relevant properties (stylesheet URL, line, media, `!important`,
  in cascade order, from CDP `CSS.getMatchedStylesForNode`) and, when a
  dev-mode framework or source plugin exposes it, the component name and
  source location (React fiber, Vue, Svelte, Angular, `data-*` attributes).
  Absent data is omitted, never guessed. `detect_issues` adds a `source` to
  issues whose element exposes one.

### Added — render conditions

- `color_scheme` (`light`/`dark`), `zoom` and `long_text`/`long_text_factor` on
  the same six tools. `zoom` emulates browser zoom by shrinking the CSS
  viewport by the factor and raising the device pixel ratio by it, so media
  queries and viewport units respond as they do in a zoomed browser.
  `long_text` repeats visible text and input placeholders to expose overflow
  and truncation. Defaults leave existing behaviour unchanged.

### Added — interaction steps

- `steps` on `detect_issues`, `inspect_layout`, `element_context`,
  `compare_viewports`, `accessibility_spatial` and `check_design_system`: an
  ordered list of single-action objects (`click`, `hover`, `fill` with
  `value`, `press`, `wait_for`, `wait_ms`) run after the page loads and
  before measuring, to reach states behind an interaction such as an open
  modal or a validation error. Validated strictly, no JavaScript evaluation;
  a bad or timed-out step errors with its index and action.

### Changed

- The manifest's words for locks are under `locks`, the name locks reads first,
  in place of `cauce`, its name before the rename (locks still reads that one).

## [0.6.0]

### Added — check against the design system

- `check_design_system`: reads the design system's tokens from the page
  itself (the CSS custom properties its stylesheets define, optionally only
  those with a prefix such as `--cds-` or `--md-sys-`), adds the values a
  brand overlay passes in `extra_tokens`, and reports every computed text
  color, background, border color, font size, corner radius and spacing no
  token resolves to (warnings, with the selectors that use it). Text
  contrast is measured on the real render against the painted background,
  WCAG 1.4.3 (errors); text over an image or gradient is counted as not
  measured, never passed.
- The plugin manifest names the tool for cauce and locks.

## [0.5.0]

### Added — layout-inspector tells cauce how to use it

- `.claude-plugin/plugin.json` carries a `cauce` block (format 1): what each
  tool is for, the line a cauce worker gets, and what each tool measures for
  cauce's independent check. cauce reads it from the installed plugin when it
  plans a task, so a layout-inspector update changes what its workers are told
  with no cauce release. Words only: when a worker gets the server stays in
  cauce. Claude Code ignores the key (`claude plugin validate` warns about it).

## [0.4.0]

A correctness release. Every detector produced false positives or false
negatives that a real page would hit; the fixture pages in `tests/pages/` now
pin each one.

### Fixed — detection

- **Text truncation fired on text that fits.** `overflow: hidden` plus
  `text-overflow: ellipsis` was enough to report a defect. Truncation now
  requires the content to actually exceed the box, and reports how many pixels
  are lost. A `white-space: nowrap` carousel of element children is no longer
  read as cut-off text.
- **Screen-reader-only elements were reported as `offscreen_horizontal` errors.**
  The `.sr-only` family (1×1 box, `clip: rect(0,0,0,0)`, parked off-screen) is
  now recognised and skipped.
- **Content clipped by an ancestor was reported as escaping the viewport.** All
  edge checks now run on the element's *visible* rect after every clipping
  ancestor, tracked separately for static, absolute and fixed positioning.
- **A fixed header wider than the viewport was blamed for horizontal scroll.**
  `clipped_right` now carries `causes_page_scroll`, and fixed elements — which
  do not contribute to document scroll width — are excluded from the culprits.
- **Horizontal overflow past element 500 was invisible.** `horizontal_scroll` is
  now a page-level finding derived from the document's own scroll width, with
  culprits scanned across the whole page rather than only the returned elements.
- **Overlap severity ignored inherited stacking.** A paragraph inside a
  `z-index: 50` modal was reported as an accidental collision. Elements now
  carry an effective z-index from the nearest ancestor that set one, and
  `fixed`/`sticky` positioning counts as deliberate stacking on its own.
- **z-index conflicts were never detected**, despite being documented. A new
  `z_index_conflict` error fires when an element with the higher z-index is
  painted over anyway, because an ancestor's `transform`, `filter`, `opacity`,
  `will-change`, `contain` or `isolation` trapped it in a stacking context.
- **Occlusion was not measured at all.** `occluded_content` reports content
  painted over by another element, probed with `elementFromPoint` at nine points
  rather than inferred from pairwise z-index.
- **`root_selector` matching nothing returned an empty, clean-looking scan.** It
  is now an error that says so.
- **Selectors containing Tailwind or BEM class names threw when reused.** Every
  class is escaped with `CSS.escape`, and each selector is verified against
  `querySelectorAll` before being returned, so a reported selector resolves to
  exactly one element.
- **`opacity: 0` on an ancestor did not hide its children**, and a zero-size
  wrapper pruned its entire subtree — an absolutely positioned child of a
  zero-height wrapper was never measured. Both are fixed.
- **Touch-target checks used the wrong criterion.** They called 44px the "WCAG
  minimum"; SC 2.5.8 (level AA) is 24px, with inline-in-text and 24px-spacing
  exceptions, and 44px is SC 2.5.5 (AAA). Both are now reported at their real
  levels, and disabled, `inert`, `pointer-events: none` and screen-reader-only
  controls are excluded.
- **Missing `<meta name="viewport">` is now reported** at phone widths, where it
  invalidates every other measurement.

### Added

- `check_environment` tool: reports the Playwright version, whether a usable
  Chromium is installed, and the exact command to install it.
- `compare_viewports` now diffs findings across viewports
  (`breakpoint_specific` vs `at_every_viewport`) instead of returning bare
  counts, and measures viewports in parallel — about 2x faster on four sizes.
- `element_context` reports every clipping ancestor, what paints over the
  element's centre, `scrollWidth`/`clientWidth`, and names the CSS property that
  makes each ancestor a stacking context. It now covers `isolation`,
  `will-change`, `backdrop-filter`, `mix-blend-mode`, `contain`, `perspective`
  and `clip-path`, and returns the sizing, flex, grid and wrapping styles the
  diagnostic loop actually needs.
- `accessibility_spatial` accepts `root_selector` and `wait_for`.
- Per-call `wait_until`, `timeout_ms`, `max_elements`, `max_issues`, `verbose`,
  `full_page` (scroll once to trigger lazy loading), `scroll_y` (measure at an
  offset) and `mobile` (full phone emulation).
- Page diagnostics on every result: HTTP status, console errors, page errors,
  failed requests, and notes such as a `networkidle` fallback — a 404 no longer
  measures as a clean page.
- Environment configuration: `LAYOUT_INSPECTOR_CHROMIUM`,
  `MAX_CONCURRENCY`, `IDLE_SHUTDOWN`, `NO_SANDBOX`, `STORAGE_STATE`,
  `BASIC_AUTH`, `HTTP_HEADERS`, `LOG_LEVEL`. Credentials come from the
  environment, never from tool arguments.
- 75 tests, up from 3: unit tests for geometry, detection and argument parsing,
  plus browser-backed integration tests over two fixture pages.
- CI running ruff, ruff format, mypy, the unit tests on Python 3.11–3.13, the
  integration tests, a clean wheel install, and a check that the three declared
  versions agree.
- `LICENSE` — the MIT licence the README and plugin manifest already claimed.

### Changed

- The single `server.py` module is now the `layout_inspector` package, with the
  browser-side JavaScript in `layout_inspector/js/*.js` rather than embedded in
  doubly-escaped Python strings. Installing no longer places a module named
  `server` on the import path.
- `inspect_layout` output is about 64% smaller on a 500-element page (roughly
  54k tokens to 19.5k): compact JSON, omitted default values, and a `verbose`
  flag for the fields most callers never read.
- Errors are `ToolError`s that name the remedy — a missing browser, a refused
  connection, an invalid selector, a timeout — instead of raw Playwright
  tracebacks or, for `compare_viewports` alone, an `{"error": ...}` object.
- Web fonts are awaited and `prefers-reduced-motion` is emulated before
  measuring, so text metrics and entrance animations no longer vary between
  runs.
- Narrow viewports get touch input semantics so `pointer: coarse` applies;
  full phone emulation, which rewrites the layout viewport, is opt-in via
  `mobile=true`.
- Chromium is launched with `--no-sandbox` only when running as root or when
  asked, and closes after 5 minutes idle.
- `test_page.html` moved to `tests/pages/`.
- `fastmcp` is pinned `>=2.0,<4`.

## [0.3.0]

- Shipped the `layout-inspection` skill and the `layout-inspector` subagent.
- Moved the MCP manifest out of the repository root.

## [0.2.1]

- Fixed overlap detection, which keyed on equal DOM depth and was wrong in both
  directions: it missed real collisions across depths and flagged deliberate
  same-depth stacking.
- Made the package installable and shipped it as a Claude Code plugin.
