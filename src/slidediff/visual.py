"""Progressive visual pixel-diff engine using LibreOffice headless + Poppler pdftoppm + Pillow."""

from __future__ import annotations

import base64
import io
import re
import shutil
import subprocess
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from slidediff.models import DeckDiff, VisualDiffResult

_PAGE_NUM_RE = re.compile(r"(\d+)\.png$")
_SLIDE_SHOW_ATTR_RE = re.compile(rb'(<(?:[A-Za-z0-9_]+:)?sld\b[^>]*?)\s+show=(["\'])(?:0|false)\2', re.IGNORECASE)


def _prepare_renderable_pptx(pptx_path: Path, work_dir: Path) -> Path:
    """Create a temporary copy with hidden slides unhidden so LibreOffice renders 1:1 PDF pages."""
    with zipfile.ZipFile(pptx_path, "r") as zin:
        has_hidden = False
        for name in zin.namelist():
            if (
                name.startswith("ppt/slides/slide")
                and name.endswith(".xml")
                and _SLIDE_SHOW_ATTR_RE.search(zin.read(name))
            ):
                has_hidden = True
                break
        if not has_hidden:
            return pptx_path

        out_pptx = work_dir / f"unhidden_{pptx_path.name}"
        with zipfile.ZipFile(out_pptx, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                data = zin.read(item.filename)
                if item.filename.startswith("ppt/slides/slide") and item.filename.endswith(".xml"):
                    data = _SLIDE_SHOW_ATTR_RE.sub(rb"\1", data, count=1)
                zout.writestr(item, data)
        return out_pptx


@dataclass
class VisualToolchain:
    """Detected availability of external visual rendering helpers."""

    soffice: str | None
    pdftoppm: str | None
    has_pillow: bool

    @property
    def ready(self) -> bool:
        return bool(self.soffice and self.pdftoppm and self.has_pillow)

    def missing_components(self) -> list[str]:
        missing: list[str] = []
        if not self.soffice:
            missing.append("LibreOffice (`soffice` / `libreoffice`)")
        if not self.pdftoppm:
            missing.append("Poppler (`pdftoppm`)")
        if not self.has_pillow:
            missing.append("Pillow (`pip install slidediff[visual]`)")
        return missing


def detect_visual_toolchain() -> VisualToolchain:
    """Check whether LibreOffice, pdftoppm, and Pillow are available."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    pdftoppm = shutil.which("pdftoppm")
    try:
        import PIL.Image  # noqa: F401

        has_pillow = True
    except ImportError:
        has_pillow = False
    return VisualToolchain(soffice=soffice, pdftoppm=pdftoppm, has_pillow=has_pillow)


def _render_deck_to_pngs(
    pptx_path: Path,
    work_dir: Path,
    toolchain: VisualToolchain,
    *,
    dpi: int = 120,
    timeout_s: int = 120,
) -> list[Path]:
    """Convert a .pptx file to one PNG per slide using an isolated LibreOffice profile."""
    assert toolchain.soffice and toolchain.pdftoppm
    profile_dir = work_dir / "lo_profile"
    pdf_dir = work_dir / "pdf"
    png_dir = work_dir / "png"
    profile_dir.mkdir(parents=True, exist_ok=True)
    pdf_dir.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)

    render_src = _prepare_renderable_pptx(pptx_path, work_dir)
    profile_uri = profile_dir.resolve().as_uri()
    cmd_lo = [
        toolchain.soffice,
        "--headless",
        "--norestore",
        "--nolockcheck",
        f"-env:UserInstallation={profile_uri}",
        "--convert-to",
        "pdf",
        "--outdir",
        str(pdf_dir),
        str(render_src.resolve()),
    ]
    proc = subprocess.run(cmd_lo, capture_output=True, text=True, timeout=timeout_s, check=False)
    if proc.returncode != 0:
        raise RuntimeError(f"LibreOffice PDF conversion failed ({proc.returncode}): {proc.stderr.strip()[:300]}")

    pdfs = list(pdf_dir.glob("*.pdf"))
    if not pdfs:
        raise RuntimeError(f"LibreOffice produced no PDF for {pptx_path.name}")

    prefix = png_dir / "slide"
    cmd_ppm = [
        toolchain.pdftoppm,
        "-png",
        "-r",
        str(dpi),
        str(pdfs[0]),
        str(prefix),
    ]
    proc2 = subprocess.run(cmd_ppm, capture_output=True, text=True, timeout=timeout_s, check=False)
    if proc2.returncode != 0:
        raise RuntimeError(f"pdftoppm failed ({proc2.returncode}): {proc2.stderr.strip()[:300]}")

    pngs = list(png_dir.glob("slide-*.png"))

    def _page_key(p: Path) -> int:
        m = _PAGE_NUM_RE.search(p.name)
        return int(m.group(1)) if m else 0

    pngs.sort(key=_page_key)
    return pngs


def _encode_image_b64(img: Any, *, max_width: int = 960) -> tuple[str, str]:
    from PIL import Image, features

    if img.width > max_width:
        ratio = max_width / float(img.width)
        new_h = max(1, int(img.height * ratio))
        img = img.resize((max_width, new_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    if features.check("webp"):
        img.save(buf, format="WEBP", quality=86, method=4)
        mime = "image/webp"
    else:
        img.save(buf, format="PNG", optimize=True)
        mime = "image/png"
    return base64.b64encode(buf.getvalue()).decode("ascii"), mime


def _compute_pixel_diff(
    old_png: Path | None,
    new_png: Path | None,
    *,
    channel_threshold: int = 14,
    max_width: int = 960,
    encode_unchanged: bool = False,
) -> VisualDiffResult:
    from PIL import Image, ImageChops

    if old_png is None and new_png is None:
        return VisualDiffResult(available=False)

    if old_png is None and new_png is not None:
        with Image.open(new_png) as im_new:
            rgb_new = im_new.convert("RGB")
            total = rgb_new.width * rgb_new.height
            b64, mime = _encode_image_b64(rgb_new, max_width=max_width)
            return VisualDiffResult(
                available=True,
                diff_ratio=1.0,
                changed_pixels=total,
                total_pixels=total,
                new_image_b64=b64,
                mime_type=mime,
            )

    if new_png is None and old_png is not None:
        with Image.open(old_png) as im_old:
            rgb_old = im_old.convert("RGB")
            total = rgb_old.width * rgb_old.height
            b64, mime = _encode_image_b64(rgb_old, max_width=max_width)
            return VisualDiffResult(
                available=True,
                diff_ratio=1.0,
                changed_pixels=total,
                total_pixels=total,
                old_image_b64=b64,
                mime_type=mime,
            )

    assert old_png is not None and new_png is not None
    with Image.open(old_png) as im_old, Image.open(new_png) as im_new:
        rgb_old = im_old.convert("RGB")
        rgb_new = im_new.convert("RGB")
        if rgb_old.size != rgb_new.size:
            rgb_new_cmp = rgb_new.resize(rgb_old.size, Image.Resampling.LANCZOS)
        else:
            rgb_new_cmp = rgb_new

        diff = ImageChops.difference(rgb_old, rgb_new_cmp)
        r_ch, g_ch, b_ch = diff.split()
        max_diff = ImageChops.lighter(ImageChops.lighter(r_ch, g_ch), b_ch)
        mask = max_diff.point(lambda px: 255 if px > channel_threshold else 0)

        hist = mask.histogram()
        changed_pixels = hist[255] if len(hist) > 255 else 0
        total_pixels = max(1, rgb_old.width * rgb_old.height)
        diff_ratio = round(changed_pixels / total_pixels, 6)

        if not encode_unchanged and diff_ratio < 0.0002:
            return VisualDiffResult(
                available=True,
                diff_ratio=diff_ratio,
                changed_pixels=changed_pixels,
                total_pixels=total_pixels,
            )

        # Build crisp visual diff overlay: muted grayscale base + vivid crimson highlight
        gray_base = rgb_new_cmp.convert("L").convert("RGB")
        faded = Image.blend(gray_base, Image.new("RGB", rgb_old.size, (255, 255, 255)), 0.35)
        highlight = Image.new("RGB", rgb_old.size, (235, 38, 86))
        overlay = Image.composite(highlight, faded, mask)

        old_b64, mime = _encode_image_b64(rgb_old, max_width=max_width)
        new_b64, _ = _encode_image_b64(rgb_new, max_width=max_width)
        diff_b64, _ = _encode_image_b64(overlay, max_width=max_width)
        return VisualDiffResult(
            available=True,
            diff_ratio=diff_ratio,
            changed_pixels=changed_pixels,
            total_pixels=total_pixels,
            old_image_b64=old_b64,
            new_image_b64=new_b64,
            diff_image_b64=diff_b64,
            mime_type=mime,
        )


def attach_visual_diffs(
    deck_diff: DeckDiff,
    *,
    dpi: int = 120,
    max_width: int = 960,
    require: bool = False,
) -> DeckDiff:
    """Render both decks and attach pixel-level visual diffs onto DeckDiff in-place."""
    tc = detect_visual_toolchain()
    if not tc.ready:
        missing = ", ".join(tc.missing_components())
        msg = f"Visual diff skipped — missing dependencies: {missing}."
        if require:
            raise RuntimeError(msg)
        deck_diff.visual_warnings.append(msg)
        return deck_diff

    try:
        with tempfile.TemporaryDirectory(prefix="slidediff_vis_") as tmp:
            tmp_path = Path(tmp)
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_old = pool.submit(_render_deck_to_pngs, Path(deck_diff.old_path), tmp_path / "old", tc, dpi=dpi)
                fut_new = pool.submit(_render_deck_to_pngs, Path(deck_diff.new_path), tmp_path / "new", tc, dpi=dpi)
                old_pngs = fut_old.result()
                new_pngs = fut_new.result()

            if len(old_pngs) != deck_diff.summary.old_slide_count:
                deck_diff.visual_warnings.append(
                    f"Rendered {len(old_pngs)} pages for before deck (expected {deck_diff.summary.old_slide_count})."
                )
            if len(new_pngs) != deck_diff.summary.new_slide_count:
                deck_diff.visual_warnings.append(
                    f"Rendered {len(new_pngs)} pages for after deck (expected {deck_diff.summary.new_slide_count})."
                )

            deck_diff.visual_enabled = True
            visual_changed_count = 0

            for sd in deck_diff.slides:
                old_png = (
                    old_pngs[sd.old_index - 1]
                    if sd.old_index is not None and 1 <= sd.old_index <= len(old_pngs)
                    else None
                )
                new_png = (
                    new_pngs[sd.new_index - 1]
                    if sd.new_index is not None and 1 <= sd.new_index <= len(new_pngs)
                    else None
                )
                vis = _compute_pixel_diff(
                    old_png,
                    new_png,
                    max_width=max_width,
                    encode_unchanged=(sd.status != "unchanged"),
                )
                sd.visual = vis
                if vis.available and sd.old_index is not None and sd.new_index is not None and vis.diff_ratio >= 0.0002:
                    visual_changed_count += 1
                    # Catch pure-layout/styling changes even when text was identical!
                    if sd.status == "unchanged":
                        sd.status = "modified"
                        deck_diff.summary.unchanged = max(0, deck_diff.summary.unchanged - 1)
                        deck_diff.summary.modified += 1
                        sd.metadata_changes.append(
                            f"Visual/layout change detected ({vis.diff_ratio * 100:.2f}% pixels changed)"
                        )
                    elif sd.status == "moved":
                        sd.status = "moved_modified"
                        deck_diff.summary.moved = max(0, deck_diff.summary.moved - 1)
                        deck_diff.summary.moved_modified += 1
                        sd.metadata_changes.append(
                            f"Visual/layout change detected ({vis.diff_ratio * 100:.2f}% pixels changed)"
                        )

            deck_diff.summary.visual_changed_slides = visual_changed_count
    except Exception as exc:
        if require:
            raise
        deck_diff.visual_warnings.append(f"Visual diff failed and fell back to semantic diff: {exc}")

    return deck_diff
