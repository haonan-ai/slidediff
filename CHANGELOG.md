# Changelog

All notable changes to `slidediff` are documented in this file.

## [0.4.0] - 2026-12-28

### Added
- **PowerPoint Section Header extraction & diffing (`<p14:sectionLst>` / `<p14:section>`)**: Maps each slide to its presentation section and reports section renames or cross-section slide moves cleanly across terminal, JSON, Markdown, and offline HTML reports.

## [0.3.0] - 2026-12-28

### Added
- **Semantic superscript & subscript preservation (`<a:rPr baseline="...">`)**: Renders numeric/sign exponents and chemical subscripts as unambiguous Unicode (`10⁸`, `H₂O`, `x⁻¹`) and general runs as `^{...}` / `_{...}` so scientific edits like `10⁸` vs `108` or `H₂O` vs `H2O` are never silently flattened into false-zero diffs.
- **East Asian phonetic ruby annotation support (`<a:ruby>` / `<a:rubyBase>` + `<a:rt>`)**: Extracts furigana/pinyin annotations as `base(reading)` instead of silently dropping annotated CJK text.
- **Review strikethrough diff detection (`<a:rPr strike="sngStrike"|"dblStrike">`)**: Wraps struck-through runs in `~~...~~` so reviewer strike-out edits on prices, dates, or KPIs surface cleanly in semantic diffs.

## [0.2.0] - 2026-12-27

### Added
- **Native GitHub-Flavored Markdown export (`--markdown FILE` / `--md FILE`, plus `-` for stdout)**: Generates clean GFM slide overview tables, inline text/notes diffs, table cell changes, chart deltas (`Δ` and `%`), comments, and media updates ready for GitHub PR comments, `$GITHUB_STEP_SUMMARY`, Notion, Feishu, and Slack (also supported in `slidediff demo --markdown`).

## [0.1.2] - 2026-12-25

### Added
- **Official PyPI publication (`pip install slidediff` / `uvx slidediff`)**: Published via GitHub Actions OIDC Trusted Publishing with PyPI-ready absolute documentation asset URLs.

## [0.1.1] - 2026-12-25

### Added
- **Zero-install 100% local browser WebAssembly app (`web/index.html` + GitHub Pages)**: Drag-and-drop two `.pptx` decks in any browser with zero network uploads (enforced via browser `Content-Security-Policy: connect-src 'none'` once the local Python WebAssembly runtime loads).
- **Native PowerPoint math equation extraction (`<a14:m>` / `<m:oMath>`)**: Parses Office Math Markup Language equations (superscripts, subscripts, fractions, radicals, inline formulas) so formula edits in academic and engineering slides are caught cleanly.
- **Office 2016/365 Extended Charts (`chartEx`) support**: Parses `ppt/charts/chartEx*.xml` (`Waterfall`, `Funnel`, `Treemap`, `Sunburst`, `Histogram`, `Box & Whisker`, `Pareto`).
- **Automated release & CI lint workflows**: Added `.github/workflows/release.yml` (`.pyz`, wheel, sdist, `SHA256SUMS.txt`, optional OIDC PyPI publishing) and `ruff` static checking in CI.

### Fixed & Optimized
- **Inline `<script>` XSS / breakout hardening**: Escaped `<`, `>`, `&`, and line separators in `MD_SUMMARY` JSON serialization inside `render_html.py`, preventing premature `</script>` termination on malicious slide titles.
- **90% smaller & 2.3x faster `--visual` HTML reports**: Concurrent LibreOffice + `pdftoppm` rendering via `ThreadPoolExecutor` (`6.20s` → `2.66s` on a 25-slide deck) and skipping redundant 3x Base64 image payloads on unchanged slides (`2.91 MB` → `287 KB`).
- **Duplicate chart category disambiguation & smart multi-table/chart matching**: Multi-period charts with repeated category labels (e.g., `Q1, Q2, Q1, Q2`) no longer overwrite earlier points, and multi-table/chart slides align by title/header similarity.
- **Visual reading-order shape sorting (`bbox`)**: Eliminates false-positive diffs when shapes change Z-order (`Bring to Front` / `Send to Back`) without moving or changing text.
- **HTML report search, filter badges & Before/After slider**: Full-text search now indexes table cells, chart series/values, SmartArt, and media filenames; filter badges accurately count single-slide multi-table/chart changes and added/removed slide categories; Before/After slider uses `ResizeObserver` so switching tabs never leaves a `0px` before pane.
- **Safe `slidediff git-install --global`**: Preserves and appends to any pre-existing user `core.attributesfile` rather than overwriting it.

## [0.1.0] - 2026-12-25

### Added
- **Zero-dependency ISO/IEC 29500 OOXML parser** (`slidediff.ooxml`): extracts slides in authoritative `<p:sldIdLst>` order, titles, body text (with bullet levels & hyperlinks), nested grouped shapes, `<mc:AlternateContent>` deduplication, tables, embedded chart series/values, SmartArt diagrams, speaker notes (excluding slide-number placeholders), classic & modern threaded comments, media SHA-256 + image dimensions, hidden slide flags, layouts, and deck metadata.
- **Reorder-aware slide alignment** (`slidediff.align`): exact fingerprint matching + multi-signal Hungarian optimal pairing + Longest Increasing Subsequence (LIS) move detection so inserted slides never trigger false move cascades.
- **Fine-grained semantic diff engine** (`slidediff.diff`): CJK-aware inline word/character diffs, row-aligned table cell diffs, chart numeric deltas & percentage changes, speaker notes/comment/media/metadata diffs, and ignore flags (`--ignore-notes`, `--ignore-comments`, `--ignore-metadata`, `--ignore-media`, `--ignore-case`, `--ignore-whitespace`).
- **Progressive visual pixel diff** (`slidediff.visual`): renders `.pptx` slides via LibreOffice headless + Poppler `pdftoppm` + Pillow with automatic hidden-slide 1:1 page synchronization, WebP/PNG encoding, pixel-change ratio, and crimson diff overlays.
- **Four output modes**:
  - ANSI/plain terminal report (`slidediff old.pptx new.pptx`) with `--summary-only` and Unix `--exit-code`.
  - Self-contained, zero-CDN, XSS-safe **interactive offline HTML review report** (`--html`) with dark mode, sidebar filters, keyword search, visual Side-by-Side / Diff Highlight / Before-After Slider modes, local reviewer checkboxes, and one-click Markdown changelog copy.
  - Versioned structured JSON (`--json`).
  - Native Git diff driver (`slidediff textconv` and idempotent `slidediff git-install`).
- **Built-in `slidediff demo` & `slidediff check-env`** commands plus standalone single-file zipapp packaging (`scripts/build_zipapp.py`).
