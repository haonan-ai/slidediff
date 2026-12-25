# Changelog

All notable changes to `slidediff` are documented in this file.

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
