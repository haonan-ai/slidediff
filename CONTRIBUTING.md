# Contributing to `slidediff`

Thank you for your interest in contributing to `slidediff`!

## Design Principles
1. **Zero external runtime dependencies for core features**: Semantic parsing, alignment, diffing, terminal/JSON/HTML rendering, Git integration, and `demo` must run on Python 3.10+ standard library alone.
2. **100% local & offline**: Never add telemetry, cloud uploads, or external CDN links inside generated HTML reports.
3. **Verifiable fixtures**: Every OOXML edge case or bug fix should come with a deterministic unit test in `tests/`.

## Local Development

```bash
git clone https://github.com/haonan-ai/slidediff.git
cd slidediff

# Bytecode check + full test suite with strict warnings
python3 -m compileall -q src tests scripts
PYTHONPATH=src python3 -W error -m unittest discover -s tests -v

# Editable install (optional)
pip install -e ".[visual]"
slidediff check-env
slidediff demo --html demo_report.html --visual
```

## Submitting a Pull Request
- Keep changes focused and well-tested.
- Ensure all unit tests pass under `python3 -W error -m unittest discover -s tests -v`.
- Never commit confidential `.pptx` files — construct synthetic minimal OOXML fixtures via `slidediff.demo.build_pptx` or `zipfile.ZipFile`.
