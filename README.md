# `slidediff`

**Local-first, zero-dependency semantic & visual PowerPoint (`.pptx`) diff, offline interactive HTML review report, and native Git diff CLI.**

[English](https://github.com/haonan-ai/slidediff/blob/main/README.md) | [简体中文](https://github.com/haonan-ai/slidediff/blob/main/README_ZH.md) | [Zero-Upload Browser App](https://haonan-ai.github.io/slidediff/) · [PyPI](https://pypi.org/project/slidediff/) · [Releases (.pyz)](https://github.com/haonan-ai/slidediff/releases) · [Discussions](https://github.com/haonan-ai/slidediff/discussions)

[![PyPI](https://img.shields.io/pypi/v/slidediff.svg)](https://pypi.org/project/slidediff/)
[![CI](https://github.com/haonan-ai/slidediff/actions/workflows/ci.yml/badge.svg)](https://github.com/haonan-ai/slidediff/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/haonan-ai/slidediff)](https://github.com/haonan-ai/slidediff/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](https://github.com/haonan-ai/slidediff/blob/main/LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](https://pypi.org/project/slidediff/)
[![Zero Core Dependencies](https://img.shields.io/badge/Core%20Dependencies-0%20(stdlib%20only)-10B981.svg)](https://pypi.org/project/slidediff/)

---

## Why `slidediff`?

Microsoft **permanently retired the built-in Compare and Merge feature** from Microsoft 365 PowerPoint for Windows starting in **Version 2502** (and it was never available on macOS, Web, Google Slides, or LibreOffice Impress).

When confidential decks (`Board_Deck_v2_final_edits.pptx`) cannot be uploaded to cloud SaaS tools or forced into OneDrive co-authoring, reviewers are stuck squinting at two windows side-by-side or exporting PDFs that silently drop **speaker notes, embedded chart data, comments, hidden slides, and slide reordering**.

`slidediff` runs **100% locally and offline** on **Linux, macOS, and Windows**:

- **Zero external runtime dependencies for semantic diffing**: parses ISO/IEC 29500 OOXML (`.pptx`) directly with Python's standard library — no PowerPoint, no LibreOffice, no cloud API required.
- **Reorder-aware slide alignment (Hungarian + LIS)**: inserting a cover slide at position 1 won't cascade into false diffs or mark 20 slides as "moved". Only genuinely reordered slides are flagged as `MOVED`.
- **Deep semantic extraction**: catches edits across **titles, bullets/hyperlinks, native PowerPoint math equations (`<a14:m>`/`<m:oMath>`), nested grouped shapes, SmartArt diagrams, tables (row-aligned & cell-level), standard & Office 365 extended charts (`Waterfall`, `Funnel`, `Treemap` with numeric `Δ` & `%`), speaker notes, classic & modern threaded comments, media/image SHA-256 swaps, hidden slide toggles, and deck metadata** — with full CJK (Chinese/Japanese/Korean) inline word/character diffing and spatial reading-order stabilization.
- **Shareable offline HTML review report (`--html`)**: generates a **single self-contained `.html` file** (zero external CDN links, XSS-safe) with dark mode, sidebar filters, search, reviewer checkboxes, and one-click Markdown changelog export.
- **Progressive visual pixel diff (`--visual`)**: automatically uses LibreOffice headless + Poppler `pdftoppm` + Pillow when installed to embed **Side-by-Side**, **Crimson Diff Highlight**, and **Interactive Before/After Slider** views — including automatic 1:1 page synchronization for hidden slides!
- **Native Git integration (`git diff`)**: run `slidediff git-install` once and inspect `.pptx` changes directly inside `git diff` and `git log -p`.

![slidediff offline interactive HTML review report preview](https://raw.githubusercontent.com/haonan-ai/slidediff/main/assets/html-report-preview.png)

---

## QuickStart (≤ 3 Steps)

> **Zero-Install Browser Option (No Python / No Terminal Needed)**: Open **[haonan-ai.github.io/slidediff](https://haonan-ai.github.io/slidediff/)** and drop two `.pptx` files — runs `slidediff` 100% locally in WebAssembly with browser-enforced `CSP connect-src 'none'` (zero bytes uploaded).

### 1. Install CLI (or run without installing)

```bash
# Option A: Run instantly via uvx or install from PyPI (zero core dependencies)
uvx slidediff demo --html demo_report.html
pip install slidediff          # or: pipx install slidediff

# Option B: Include Pillow for optional --visual pixel-diff rendering
pip install "slidediff[visual]"

# Option C: Standalone single-file executable (50 KB, requires only Python 3.10+)
curl -fsSLO https://github.com/haonan-ai/slidediff/releases/latest/download/slidediff.pyz
python3 slidediff.pyz demo --html demo_report.html
```

### 2. Compare two `.pptx` decks

```bash
# Terminal summary + inline semantic diff
slidediff before.pptx after.pptx

# Generate a shareable offline HTML review report (+ optional visual pixel diff)
slidediff before.pptx after.pptx --html review.html --visual

# Export GitHub-Flavored Markdown for PR comments, CI summaries, or Notion/Feishu (`-` for stdout)
slidediff before.pptx after.pptx --markdown diff.md

# CI / automation gate (exit code 1 on diff, 0 on identical) + structured JSON
slidediff before.pptx after.pptx --json diff.json --exit-code
```

### 3. Enable native `git diff` for `.pptx` files

```bash
slidediff git-install          # inside a repo (or pass --global)
git diff presentation.pptx
```

---

## Sample Terminal Output

```text
slidediff — PowerPoint Comparison Report
  Before: v1_quarterly_review.pptx (6 slides)
  After : v2_quarterly_review.pptx (6 slides)
  Summary: 4 modified, 1 added, 1 removed, 1 moved, 0 unchanged
  Categories: tables:1 | charts:1 | notes:3 | comments:2 | media:1 | visual:4

[MODIFIED] Slide 1: Q3 Product & Revenue Review (季度复盘 - Final)  [visual: 1.36% px]
  Title:
    ~ Q3 Product & Revenue Review (季度复盘{+ - Final+})
  Body Text:
    ~ Prepared for Executive Leadership — [-Draft-]{+Board+} [-v1-]{+Final v2+}
    ~ 目标：回顾 Q3 {+超预期+}增长[-指标-]并[-确认-]{+锁定+} Q4 重点[-投入-]{+预算+}

[MODIFIED] Slide 2: Key Performance Indicators  [visual: 0.71% px]
  Tables:
    Table 'KPI Table' [modified] (4x4 -> 5x4):
      ~ (R2, C4): [-15.8-]{+16.9+}
      + Row 5: Gross Margin | 78% | 80% | 81.5%

[MODIFIED] Slide 3: Quarterly Revenue Growth  [visual: 0.25% px]
  Charts:
    Chart 'Revenue by Segment ($M)' [modified] (Bar Chart):
      ~ [Enterprise / Q3]: 11.2 -> 12.1 (+0.9, +8.04%)
      ~ [Enterprise / Q4 Est]: (none) -> 14.5

[MOVED + MODIFIED] Slide 4 -> 6: 2027 Platform Architecture Roadmap
  Body Text:
    ~   Automated failover drills every [-30-]{+14+} days
```

Try it yourself in 2 seconds with zero external files:

```bash
slidediff demo --html demo_report.html
```

---

## CLI Reference

| Command / Flag | Purpose |
| :--- | :--- |
| `slidediff old.pptx new.pptx` | Compare two `.pptx` decks and print colored inline diff |
| `--html report.html` | Export standalone, zero-CDN interactive HTML review report |
| `--json diff.json` (or `-`) | Export versioned `schema_version: "1.0"` JSON report |
| `--visual` / `--require-visual` | Render pixel diffs (Side-by-Side, Diff Overlay, Slider) via LibreOffice + `pdftoppm` + Pillow |
| `--dpi 120` | Slide rendering resolution for `--visual` (default: `120`) |
| `--threshold 0.35` | Slide alignment similarity threshold in `[0.0, 1.0]` |
| `--summary-only` / `--show-unchanged` | Control terminal verbosity |
| `--exit-code` | Exit `0` if identical, `1` if different, `2` on error (Unix `diff` / CI convention) |
| `--ignore-notes` / `--ignore-comments` / `--ignore-metadata` / `--ignore-media` | Filter specific diff categories |
| `--ignore-case` / `--ignore-whitespace` | Normalize text before diffing |
| `slidediff textconv file.pptx` | Deterministic canonical text dump for Git `textconv` |
| `slidediff git-install [--global] [--dry-run]` | Idempotently configure `git diff` for `*.pptx` |
| `slidediff demo [--html FILE] [--visual]` | Generate two rich sample decks and diff them immediately |
| `slidediff check-env` | Inspect Python & optional visual diff toolchain readiness |

---

## How `slidediff` Compares

| Capability | `slidediff` | PowerPoint 365 (v2502+) | PDF Export + `diff-pdf` | Cloud SaaS (Draftable) |
| :--- | :---: | :---: | :---: | :---: |
| 100% Local / Zero Upload (NDA-safe) | Yes | Local compare removed | Yes | No (paid/cloud) |
| Linux / macOS / Windows Cross-Platform | Yes | No (Mac never had it) | Yes | Web / Windows |
| Reorder-Aware Slide Alignment (LIS) | Yes | N/A | No (shifts all pages) | Yes |
| Tables, Embedded Chart Data & SmartArt | Yes | N/A | Pixels only | Partial |
| Speaker Notes, Comments & Hidden Slides | Yes | N/A | Lost in PDF export | Partial |
| Shareable Offline Single-File HTML Report | Yes | No | Static PDF | No |
| Native `git diff` + CI JSON / Exit Codes | Yes | No | No | No |

---

## Optional Visual Diff Setup

Core semantic diffing, HTML reports, JSON output, and Git integration require **only Python 3.10+**. To enable `--visual` pixel overlays and before/after sliders:

- **Ubuntu / Debian**: `sudo apt install libreoffice-impress poppler-utils && pip install "slidediff[visual]"`
- **macOS**: `brew install --cask libreoffice && brew install poppler && pip install "slidediff[visual]"`
- Verify with `slidediff check-env`.

---

## Development & Testing

```bash
python3 -m compileall -q src tests scripts
PYTHONPATH=src python3 -W error -m unittest discover -s tests -v
python3 scripts/build_zipapp.py
```

See [CONTRIBUTING.md](https://github.com/haonan-ai/slidediff/blob/main/CONTRIBUTING.md) and [CHANGELOG.md](https://github.com/haonan-ai/slidediff/blob/main/CHANGELOG.md).

## License

MIT © [haonan-ai](https://github.com/haonan-ai)
