---
name: Bug report
about: Report a parsing, alignment, visual diff, or CLI issue in slidediff
title: "[Bug] "
labels: bug
---

## Description
A clear and concise description of what happened vs. what you expected.

## Environment
- **OS**: (e.g., Ubuntu 24.04, macOS 15, Windows 11)
- **Python version**: (`python3 --version`)
- **slidediff version**: (`slidediff --version`)
- **Source app that created the `.pptx`**: (e.g., Microsoft PowerPoint 365, Keynote, Google Slides, LibreOffice Impress, WPS)
- **Output of `slidediff check-env`**:
```text
(paste output here)
```

## Steps to Reproduce
1. Command run:
```bash
slidediff ...
```
2. If possible, attach a minimal non-confidential `.pptx` pair (or describe the slide elements involved: table, chart, SmartArt, hidden slide, CJK text, etc.).
