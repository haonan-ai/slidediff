"""Native Git diff textconv driver and idempotent repository configuration."""

from __future__ import annotations

import subprocess
from pathlib import Path

from slidediff.ooxml import parse_pptx


def render_textconv(pptx_path: str | Path) -> str:
    """Render a deterministic, human-readable canonical text representation for `git diff`."""
    pres = parse_pptx(pptx_path)
    out: list[str] = []

    if pres.metadata.title:
        out.append(f"# Presentation: {pres.metadata.title}")
    if pres.metadata.author or pres.metadata.last_modified_by:
        out.append(f"Author: {pres.metadata.author} | Last Modified By: {pres.metadata.last_modified_by}")

    for slide in pres.slides:
        out.append("")
        hidden_tag = " [HIDDEN]" if slide.hidden else ""
        title = slide.title or "(Untitled Slide)"
        out.append(f"=== Slide {slide.index}: {title}{hidden_tag} ===")
        if slide.layout_name:
            out.append(f"Layout: {slide.layout_name}")

        # Body paragraphs
        skipped_title = False
        for blk in slide.text_blocks:
            if blk.role == "title" and not skipped_title:
                skipped_title = True
                continue
            for p in blk.paragraphs:
                if p.text.strip():
                    indent = "  " * p.level
                    links = f" ({', '.join(p.links)})" if p.links else ""
                    out.append(f"{indent}- {p.text}{links}")

        if slide.smartart_items:
            out.append("[SmartArt]")
            for item in slide.smartart_items:
                out.append(f"  * {item}")

        for tbl in slide.tables:
            out.append(f"[Table: {tbl.name}]")
            for r_idx, row in enumerate(tbl.rows):
                out.append("| " + " | ".join(c.replace("\n", " / ") for c in row) + " |")
                if r_idx == 0:
                    out.append("| " + " | ".join("---" for _ in row) + " |")

        for ch in slide.charts:
            out.append(f"[Chart: {ch.title} ({ch.chart_type})]")
            for ser in ch.series:
                pairs = ", ".join(f"{c}={v}" for c, v in zip(ser.categories, ser.values))
                out.append(f"  {ser.name}: {pairs}")

        if slide.notes:
            out.append("[Speaker Notes]")
            for line in slide.notes:
                out.append(f"  {line}")

        if slide.comments:
            out.append("[Comments]")
            for cm in slide.comments:
                out.append(f"  - {cm.author} ({cm.date[:10]}): {cm.text}")

        if slide.media:
            out.append("[Media]")
            for m in slide.media:
                dims = f" {m.width}x{m.height}" if m.width and m.height else ""
                out.append(f"  - {m.filename} ({m.kind}{dims}, sha256:{m.sha256[:12]})")

    return "\n".join(out) + "\n"


def install_git_driver(
    *,
    repo_dir: str | Path = ".",
    global_scope: bool = False,
    dry_run: bool = False,
    command: str = "slidediff textconv",
) -> list[str]:
    """Configure Git `diff.pptx.textconv` and `.gitattributes` idempotently."""
    actions: list[str] = []
    cwd = Path(repo_dir).resolve()

    set_global_attr_cfg = False
    if global_scope:
        git_cfg_cmd = ["git", "config", "--global", "diff.pptx.textconv", command]
        existing_attr = subprocess.run(
            ["git", "config", "--global", "--get", "core.attributesfile"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        configured_path = existing_attr.stdout.strip() if existing_attr.returncode == 0 else ""
        if configured_path:
            attrs_path = Path(configured_path).expanduser()
            actions.append(f"git config --global diff.pptx.textconv \"{command}\"")
            actions.append(f"Using existing global core.attributesfile: \"{attrs_path}\"")
        else:
            attrs_path = Path.home() / ".config" / "git" / "attributes"
            set_global_attr_cfg = True
            actions.append(f"git config --global diff.pptx.textconv \"{command}\"")
            actions.append(f"git config --global core.attributesfile \"{attrs_path}\"")
    else:
        # Verify inside git repo
        chk = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=False,
        )
        if chk.returncode != 0:
            raise RuntimeError(
                f"'{cwd}' is not inside a Git repository. Pass --global to configure Git globally."
            )
        repo_root = Path(chk.stdout.strip())
        git_cfg_cmd = ["git", "config", "--local", "diff.pptx.textconv", command]
        attrs_path = repo_root / ".gitattributes"
        actions.append(f"git config --local diff.pptx.textconv \"{command}\"")

    attr_line = "*.pptx diff=pptx"
    existing_lines: list[str] = []
    if attrs_path.exists():
        existing_lines = attrs_path.read_text(encoding="utf-8").splitlines()
    needs_attr = not any(line.strip() == attr_line for line in existing_lines)
    if needs_attr:
        actions.append(f"Append '{attr_line}' to {attrs_path}")
    else:
        actions.append(f"Already present in {attrs_path}: '{attr_line}'")

    if dry_run:
        return actions

    proc = subprocess.run(git_cfg_cmd, cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"git config failed: {proc.stderr.strip()}")

    if global_scope and set_global_attr_cfg:
        subprocess.run(
            ["git", "config", "--global", "core.attributesfile", str(attrs_path)],
            cwd=cwd,
            capture_output=True,
            text=True,
            check=True,
        )

    if needs_attr:
        attrs_path.parent.mkdir(parents=True, exist_ok=True)
        prefix = "\n" if existing_lines and not attrs_path.read_text(encoding="utf-8").endswith("\n") else ""
        with attrs_path.open("a", encoding="utf-8") as fh:
            fh.write(f"{prefix}{attr_line}\n")

    return actions
