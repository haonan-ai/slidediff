#!/usr/bin/env python3
"""Assemble the static GitHub Pages bundle (dist/web/) pairing web/index.html with slidediff.pyz."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_web(out_dir: Path | None = None) -> Path:
    target = out_dir or (ROOT / "dist" / "web")
    if target.exists():
        shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)

    subprocess.run([sys.executable, str(ROOT / "scripts" / "build_zipapp.py")], check=True)
    shutil.copy2(ROOT / "web" / "index.html", target / "index.html")
    shutil.copy2(ROOT / "dist" / "slidediff.pyz", target / "slidediff.pyz")
    (target / ".nojekyll").write_text("", encoding="utf-8")
    return target


if __name__ == "__main__":
    built = build_web()
    print(f"Built static web app at {built}")
