"""Self-contained, offline, zero-CDN interactive HTML review report renderer."""

from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path

from slidediff import __version__
from slidediff.models import (
    ChartDiff,
    DeckDiff,
    InlineSpan,
    SlideDiff,
    TableDiff,
    TextLineDiff,
)


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _json_for_inline_script(value: object) -> str:
    """Serialize JSON safely for embedding inside an HTML <script> block (prevents </script> XSS breakout)."""
    return (
        json.dumps(value, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


def _render_spans_html(spans: list[InlineSpan]) -> str:
    out: list[str] = []
    for sp in spans:
        t = _esc(sp.text)
        if sp.tag == "equal":
            out.append(t)
        elif sp.tag == "delete":
            out.append(f'<del class="tok-del">{t}</del>')
        elif sp.tag == "insert":
            out.append(f'<ins class="tok-ins">{t}</ins>')
    return "".join(out)


def _render_text_diffs_html(diffs: list[TextLineDiff]) -> str:
    rows: list[str] = []
    for d in diffs:
        if d.kind == "equal":
            rows.append(f'<div class="diff-line diff-eq"><span class="gutter">=</span><span class="line-body">{_esc(d.new_text)}</span></div>')
        elif d.kind == "delete":
            rows.append(f'<div class="diff-line diff-del"><span class="gutter">-</span><span class="line-body">{_esc(d.old_text)}</span></div>')
        elif d.kind == "insert":
            rows.append(f'<div class="diff-line diff-ins"><span class="gutter">+</span><span class="line-body">{_esc(d.new_text)}</span></div>')
        elif d.kind == "replace":
            rows.append(f'<div class="diff-line diff-mod"><span class="gutter">~</span><span class="line-body">{_render_spans_html(d.spans)}</span></div>')
    return f'<div class="diff-block">{"".join(rows)}</div>'


def _render_table_diff_html(td: TableDiff) -> str:
    shape_str = ""
    if td.old_shape and td.new_shape:
        shape_str = f" ({td.old_shape[0]}×{td.old_shape[1]} → {td.new_shape[0]}×{td.new_shape[1]})"
    elif td.new_shape:
        shape_str = f" ({td.new_shape[0]}×{td.new_shape[1]})"
    elif td.old_shape:
        shape_str = f" ({td.old_shape[0]}×{td.old_shape[1]})"

    trs: list[str] = []
    for rd in td.rows:
        if rd.kind == "equal":
            cells = "".join(f"<td>{_esc(c)}</td>" for c in rd.new_cells)
            trs.append(f'<tr class="tbl-eq"><td class="row-num">{rd.new_row_index or ""}</td>{cells}</tr>')
        elif rd.kind == "added":
            cells = "".join(f"<td>{_esc(c)}</td>" for c in rd.new_cells)
            trs.append(f'<tr class="tbl-add"><td class="row-num">+{rd.new_row_index or ""}</td>{cells}</tr>')
        elif rd.kind == "removed":
            cells = "".join(f"<td>{_esc(c)}</td>" for c in rd.old_cells)
            trs.append(f'<tr class="tbl-rem"><td class="row-num">-{rd.old_row_index or ""}</td>{cells}</tr>')
        elif rd.kind == "modified":
            change_by_col = {cc.col - 1: cc for cc in rd.cell_changes}
            max_cols = max(len(rd.old_cells), len(rd.new_cells))
            tds: list[str] = []
            for c_idx in range(max_cols):
                if c_idx in change_by_col:
                    cc = change_by_col[c_idx]
                    tds.append(f'<td class="cell-mod">{_render_spans_html(cc.spans)}</td>')
                else:
                    val = rd.new_cells[c_idx] if c_idx < len(rd.new_cells) else ""
                    tds.append(f"<td>{_esc(val)}</td>")
            trs.append(f'<tr class="tbl-mod"><td class="row-num">~{rd.new_row_index or ""}</td>{"".join(tds)}</tr>')

    return (
        f'<div class="subcard">'
        f'<div class="subcard-head"><strong>{_esc(td.name)}</strong> '
        f'<span class="pill pill-{_esc(td.kind)}">{_esc(td.kind)}</span>'
        f'<span class="muted">{_esc(shape_str)}</span></div>'
        f'<div class="table-wrap"><table class="diff-table"><tbody>{"".join(trs)}</tbody></table></div>'
        f"</div>"
    )


def _render_chart_diff_html(cd: ChartDiff) -> str:
    type_str = (
        f"{cd.old_type} → {cd.new_type}"
        if cd.old_type and cd.new_type and cd.old_type != cd.new_type
        else (cd.new_type or cd.old_type)
    )
    meta_bits: list[str] = []
    if cd.added_series:
        meta_bits.append(f'<div class="chip-row">Added series: {", ".join(_esc(s) for s in cd.added_series)}</div>')
    if cd.removed_series:
        meta_bits.append(f'<div class="chip-row">Removed series: {", ".join(_esc(s) for s in cd.removed_series)}</div>')

    table_html = ""
    if cd.value_changes:
        rows: list[str] = []
        for vc in cd.value_changes:
            delta_cell = "—"
            delta_cls = ""
            if vc.delta is not None:
                sign = "+" if vc.delta > 0 else ""
                pct = f" ({sign}{vc.pct_change}%)" if vc.pct_change is not None else ""
                delta_cell = f"{sign}{vc.delta:g}{pct}"
                delta_cls = "delta-pos" if vc.delta > 0 else ("delta-neg" if vc.delta < 0 else "")
            rows.append(
                f"<tr>"
                f"<td>{_esc(vc.series_name)}</td>"
                f"<td>{_esc(vc.category)}</td>"
                f'<td class="num-old">{_esc(vc.old_value or "—")}</td>'
                f'<td class="num-new">{_esc(vc.new_value or "—")}</td>'
                f'<td class="{delta_cls}">{_esc(delta_cell)}</td>'
                f"</tr>"
            )
        table_html = (
            '<div class="table-wrap"><table class="diff-table">'
            "<thead><tr><th>Series</th><th>Category</th><th>Before</th><th>After</th><th>Delta</th></tr></thead>"
            f'<tbody>{"".join(rows)}</tbody></table></div>'
        )

    return (
        f'<div class="subcard">'
        f'<div class="subcard-head"><strong>{_esc(cd.title)}</strong> '
        f'<span class="pill pill-{_esc(cd.kind)}">{_esc(cd.kind)}</span> '
        f'<span class="muted">{_esc(type_str)}</span></div>'
        f'{"".join(meta_bits)}{table_html}'
        f"</div>"
    )


def _render_visual_section(sd: SlideDiff, card_id: str) -> str:
    vis = sd.visual
    if not vis or not vis.available:
        return ""
    pct = f"{vis.diff_ratio * 100:.2f}%"
    old_uri = f"data:{vis.mime_type};base64,{vis.old_image_b64}" if vis.old_image_b64 else ""
    new_uri = f"data:{vis.mime_type};base64,{vis.new_image_b64}" if vis.new_image_b64 else ""
    diff_uri = f"data:{vis.mime_type};base64,{vis.diff_image_b64}" if vis.diff_image_b64 else ""

    if old_uri and new_uri and diff_uri:
        return f"""
        <div class="section">
          <div class="section-head">
            <span>Visual Diff <span class="muted">({pct} pixels changed)</span></span>
            <div class="vis-tabs" data-target="{card_id}">
              <button type="button" class="vis-tab active" data-mode="sbs">Side-by-Side</button>
              <button type="button" class="vis-tab" data-mode="overlay">Diff Highlight</button>
              <button type="button" class="vis-tab" data-mode="slider">Before / After Slider</button>
            </div>
          </div>
          <div class="vis-panel" id="vis-{card_id}" data-active="sbs">
            <div class="vis-mode vis-sbs">
              <figure><figcaption>Before (Slide {sd.old_index})</figcaption><img src="{old_uri}" alt="Before slide {sd.old_index}" loading="lazy"/></figure>
              <figure><figcaption>After (Slide {sd.new_index})</figcaption><img src="{new_uri}" alt="After slide {sd.new_index}" loading="lazy"/></figure>
            </div>
            <div class="vis-mode vis-overlay">
              <figure><figcaption>Changed pixels highlighted in crimson ({pct})</figcaption><img src="{diff_uri}" alt="Visual diff overlay" loading="lazy"/></figure>
            </div>
            <div class="vis-mode vis-slider">
              <div class="slider-stage">
                <img class="slider-after" src="{new_uri}" alt="After slide" loading="lazy"/>
                <div class="slider-before-wrap" style="width:50%;">
                  <img class="slider-before" src="{old_uri}" alt="Before slide" loading="lazy"/>
                </div>
                <div class="slider-divider" style="left:50%;"></div>
                <input class="slider-range" type="range" min="0" max="100" value="50" aria-label="Before and after comparison slider"/>
              </div>
              <div class="slider-labels"><span>◀ Before (Slide {sd.old_index})</span><span>After (Slide {sd.new_index}) ▶</span></div>
            </div>
          </div>
        </div>"""
    if new_uri:
        return f"""
        <div class="section">
          <div class="section-head"><span>Visual Preview (Added Slide {sd.new_index})</span></div>
          <figure class="vis-single"><img src="{new_uri}" alt="Added slide {sd.new_index}" loading="lazy"/></figure>
        </div>"""
    if old_uri:
        return f"""
        <div class="section">
          <div class="section-head"><span>Visual Preview (Removed Slide {sd.old_index})</span></div>
          <figure class="vis-single"><img src="{old_uri}" alt="Removed slide {sd.old_index}" loading="lazy"/></figure>
        </div>"""
    return ""


def _slide_pos_label(sd: SlideDiff) -> str:
    if sd.old_index is not None and sd.new_index is not None:
        return f"{sd.old_index} → {sd.new_index}" if sd.old_index != sd.new_index else f"Slide {sd.new_index}"
    if sd.new_index is not None:
        return f"+Slide {sd.new_index}"
    return f"-Slide {sd.old_index}"


def _status_label(status: str) -> str:
    return {
        "unchanged": "Unchanged",
        "modified": "Modified",
        "added": "Added",
        "removed": "Removed",
        "moved": "Moved",
        "moved_modified": "Moved + Modified",
    }.get(status, status)


def render_html(deck_diff: DeckDiff) -> str:
    """Render a standalone, offline, interactive HTML review report."""
    s = deck_diff.summary
    old_name = Path(deck_diff.old_path).name
    new_name = Path(deck_diff.new_path).name
    report_key = hashlib.sha256(f"{old_name}|{new_name}|{s.old_slide_count}|{s.new_slide_count}".encode()).hexdigest()[:12]

    sidebar_items: list[str] = []
    slide_cards: list[str] = []
    data_tag_count = 0
    notes_tag_count = 0
    md_summary_lines: list[str] = [
        f"# Presentation Diff: {old_name} -> {new_name}",
        (
            f"- Slides: {s.old_slide_count} -> {s.new_slide_count} "
            f"({s.modified} modified, {s.added} added, {s.removed} removed, {s.moved + s.moved_modified} moved, {s.unchanged} unchanged)"
        ),
        "",
    ]

    for idx, sd in enumerate(deck_diff.slides, start=1):
        card_id = f"slide-card-{idx}"
        pos_label = _slide_pos_label(sd)
        title_display = sd.new_title or sd.old_title or "(Untitled Slide)"
        has_notes = any(d.kind != "equal" for d in sd.notes_diffs)
        has_data = bool(sd.table_diffs or sd.chart_diffs)
        has_visual = bool(sd.visual and sd.visual.available and sd.visual.diff_ratio >= 0.001)
        is_changed = sd.status != "unchanged"

        tags = [sd.status]
        if is_changed:
            tags.append("changed")
        if sd.status in ("moved", "moved_modified"):
            tags.append("moved-any")
        if has_notes:
            tags.append("notes")
            notes_tag_count += 1
        if has_data:
            tags.append("data")
            data_tag_count += 1
        if has_visual:
            tags.append("visual")
        tags_str = " ".join(tags)

        if is_changed:
            md_summary_lines.append(f"- **[{_status_label(sd.status)}]** {pos_label}: {title_display}")

        sidebar_items.append(
            f'<a href="#{card_id}" class="nav-item status-{_esc(sd.status)}" data-tags="{_esc(tags_str)}" data-card="{card_id}">'
            f'<span class="nav-dot dot-{_esc(sd.status)}"></span>'
            f'<span class="nav-pos">{_esc(pos_label)}</span>'
            f'<span class="nav-title">{_esc(title_display)}</span>'
            f"</a>"
        )

        sections: list[str] = []
        vis_html = _render_visual_section(sd, card_id)
        if vis_html:
            sections.append(vis_html)

        if sd.title_diff:
            sections.append(
                '<div class="section"><div class="section-head"><span>Title Change</span></div>'
                f'<div class="diff-block"><div class="diff-line diff-mod"><span class="gutter">~</span>'
                f'<span class="line-body">{_render_spans_html(sd.title_diff.spans)}</span></div></div></div>'
            )

        if any(d.kind != "equal" for d in sd.text_diffs):
            sections.append(
                '<div class="section"><div class="section-head"><span>Body Text</span></div>'
                f"{_render_text_diffs_html(sd.text_diffs)}</div>"
            )

        if any(d.kind != "equal" for d in sd.smartart_diffs):
            sections.append(
                '<div class="section"><div class="section-head"><span>SmartArt Diagram</span></div>'
                f"{_render_text_diffs_html(sd.smartart_diffs)}</div>"
            )

        if sd.table_diffs:
            tbls = "".join(_render_table_diff_html(td) for td in sd.table_diffs)
            sections.append(f'<div class="section"><div class="section-head"><span>Tables ({len(sd.table_diffs)})</span></div>{tbls}</div>')

        if sd.chart_diffs:
            chs = "".join(_render_chart_diff_html(cd) for cd in sd.chart_diffs)
            sections.append(f'<div class="section"><div class="section-head"><span>Embedded Charts ({len(sd.chart_diffs)})</span></div>{chs}</div>')

        if has_notes:
            sections.append(
                '<div class="section"><div class="section-head"><span>Speaker Notes</span></div>'
                f"{_render_text_diffs_html(sd.notes_diffs)}</div>"
            )

        if sd.comment_changes:
            cm_rows = "".join(
                f'<div class="diff-line {"diff-ins" if cc.kind == "added" else "diff-del"}">'
                f'<span class="gutter">{"+" if cc.kind == "added" else "-"}</span>'
                f'<span class="line-body"><strong>{_esc(cc.author)}</strong>'
                f'{(" <span class=muted>(" + _esc(cc.date[:10]) + ")</span>") if cc.date else ""}: '
                f"{_esc(cc.text)}</span></div>"
                for cc in sd.comment_changes
            )
            sections.append(
                f'<div class="section"><div class="section-head"><span>Reviewer Comments</span></div>'
                f'<div class="diff-block">{cm_rows}</div></div>'
            )

        if sd.media_changes:
            m_rows = "".join(
                f'<div class="diff-line {"diff-ins" if mc.kind == "added" else ("diff-del" if mc.kind == "removed" else "diff-mod")}">'
                f'<span class="gutter">{"+" if mc.kind == "added" else ("-" if mc.kind == "removed" else "~")}</span>'
                f'<span class="line-body"><strong>{_esc(mc.filename)}</strong> ({_esc(mc.kind)}): {_esc(mc.detail)}</span></div>'
                for mc in sd.media_changes
            )
            sections.append(
                f'<div class="section"><div class="section-head"><span>Media &amp; Images</span></div>'
                f'<div class="diff-block">{m_rows}</div></div>'
            )

        if sd.metadata_changes:
            meta_rows = "".join(
                f'<div class="diff-line diff-mod"><span class="gutter">~</span><span class="line-body">{_esc(m)}</span></div>'
                for m in sd.metadata_changes
            )
            sections.append(
                f'<div class="section"><div class="section-head"><span>Slide Properties</span></div>'
                f'<div class="diff-block">{meta_rows}</div></div>'
            )

        if not sections:
            sections.append('<div class="unchanged-body">No semantic or visual differences on this slide.</div>')

        table_search_parts: list[str] = []
        for td in sd.table_diffs:
            table_search_parts.append(td.name)
            for rd in td.rows:
                table_search_parts.extend(rd.old_cells)
                table_search_parts.extend(rd.new_cells)

        chart_search_parts: list[str] = []
        for cd in sd.chart_diffs:
            chart_search_parts.extend([cd.title, cd.old_type, cd.new_type, *cd.added_series, *cd.removed_series])
            for vc in cd.value_changes:
                chart_search_parts.extend([vc.series_name, vc.category, vc.old_value, vc.new_value])

        searchable_text = " ".join(
            [
                pos_label,
                sd.old_title,
                sd.new_title,
                *(d.old_text + " " + d.new_text for d in sd.text_diffs),
                *(d.old_text + " " + d.new_text for d in sd.smartart_diffs),
                *table_search_parts,
                *chart_search_parts,
                *(d.old_text + " " + d.new_text for d in sd.notes_diffs),
                *(c.author + " " + c.text for c in sd.comment_changes),
                *(mc.filename + " " + mc.detail for mc in sd.media_changes),
                *sd.metadata_changes,
            ]
        ).lower()

        slide_cards.append(
            f'<article class="slide-card status-{_esc(sd.status)}" id="{card_id}" '
            f'data-tags="{_esc(tags_str)}" data-search="{_esc(searchable_text[:8000])}">'
            f'<header class="card-head">'
            f'<div class="card-head-left">'
            f'<span class="pill pill-{_esc(sd.status)}">{_esc(_status_label(sd.status))}</span>'
            f'<span class="card-pos">{_esc(pos_label)}</span>'
            f'<h2 class="card-title">{_esc(title_display)}</h2>'
            f"</div>"
            f'<label class="review-check" title="Mark slide reviewed (saved locally in browser)">'
            f'<input type="checkbox" class="review-box" data-card="{card_id}"/> Reviewed'
            f"</label>"
            f"</header>"
            f'<div class="card-body">{"".join(sections)}</div>'
            f"</article>"
        )

    deck_meta_html = ""
    if deck_diff.deck_metadata_changes:
        items = "".join(f"<li>{_esc(m)}</li>" for m in deck_diff.deck_metadata_changes)
        deck_meta_html = f'<div class="meta-banner"><strong>Deck Metadata Changes:</strong><ul>{items}</ul></div>'

    warnings_html = ""
    if deck_diff.visual_warnings:
        w_items = "".join(f"<div>{_esc(w)}</div>" for w in deck_diff.visual_warnings)
        warnings_html = f'<div class="warn-banner">{w_items}</div>'

    md_summary_json = _json_for_inline_script("\n".join(md_summary_lines))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>slidediff — {_esc(old_name)} vs {_esc(new_name)}</title>
<style>
:root {{
  --bg: #f8fafc; --surface: #ffffff; --surface-2: #f1f5f9; --border: #e2e8f0;
  --text: #0f172a; --muted: #64748b; --accent: #2563eb;
  --add-bg: #ecfdf5; --add-fg: #047857; --add-bd: #a7f3d0;
  --del-bg: #fef2f2; --del-fg: #b91c1c; --del-bd: #fecaca;
  --mod-bg: #fffbeb; --mod-fg: #b45309; --mod-bd: #fde68a;
  --mov-bg: #f5f3ff; --mov-fg: #6d28d9; --mov-bd: #ddd6fe;
  --shadow: 0 1px 3px rgba(15, 23, 42, .06), 0 1px 2px rgba(15, 23, 42, .04);
}}
html.dark {{
  --bg: #0b1120; --surface: #111827; --surface-2: #1e293b; --border: #273449;
  --text: #e2e8f0; --muted: #94a3b8; --accent: #60a5fa;
  --add-bg: #064e3b66; --add-fg: #6ee7b7; --add-bd: #059669;
  --del-bg: #7f1d1d66; --del-fg: #fca5a5; --del-bd: #dc2626;
  --mod-bg: #78350f66; --mod-fg: #fcd34d; --mod-bd: #d97706;
  --mov-bg: #4c1d9566; --mov-fg: #c4b5fd; --mov-bd: #7c3aed;
  --shadow: 0 1px 3px rgba(0,0,0,.4);
}}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
.topbar {{ position: sticky; top: 0; z-index: 20; background: var(--surface); border-bottom: 1px solid var(--border); padding: 12px 20px; display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }}
.brand {{ display: flex; align-items: center; gap: 10px; }}
.brand h1 {{ margin: 0; font-size: 16px; letter-spacing: -.01em; }}
.brand .files {{ font-size: 13px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
.actions {{ display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
button {{ font: inherit; cursor: pointer; border: 1px solid var(--border); background: var(--surface-2); color: var(--text); border-radius: 8px; padding: 6px 12px; font-size: 13px; transition: .15s; }}
button:hover {{ border-color: var(--accent); }}
button.primary {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.layout {{ display: grid; grid-template-columns: 280px 1fr; min-height: calc(100vh - 58px); }}
@media (max-width: 900px) {{ .layout {{ grid-template-columns: 1fr; }} .sidebar {{ position: static !important; max-height: none !important; border-right: none !important; border-bottom: 1px solid var(--border); }} }}
.sidebar {{ position: sticky; top: 58px; max-height: calc(100vh - 58px); overflow-y: auto; background: var(--surface); border-right: 1px solid var(--border); padding: 14px; }}
.search-input {{ width: 100%; padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg); color: var(--text); font-size: 13px; margin-bottom: 10px; }}
.filters {{ display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }}
.filter-btn {{ padding: 4px 9px; font-size: 12px; border-radius: 999px; }}
.filter-btn.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.nav-item {{ display: flex; align-items: center; gap: 8px; padding: 7px 9px; border-radius: 8px; text-decoration: none; color: var(--text); font-size: 12.5px; margin-bottom: 3px; }}
.nav-item:hover {{ background: var(--surface-2); }}
.nav-item.reviewed {{ opacity: .55; text-decoration: line-through; }}
.nav-dot {{ width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }}
.dot-added {{ background: var(--add-fg); }} .dot-removed {{ background: var(--del-fg); }} .dot-modified {{ background: var(--mod-fg); }} .dot-moved, .dot-moved_modified {{ background: var(--mov-fg); }} .dot-unchanged {{ background: var(--muted); opacity: .45; }}
.nav-pos {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; color: var(--muted); flex-shrink: 0; }}
.nav-title {{ white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.main {{ padding: 20px 24px 60px; max-width: 1200px; width: 100%; }}
.stats-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 10px; margin-bottom: 16px; }}
.stat {{ background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; box-shadow: var(--shadow); }}
.stat .num {{ font-size: 22px; font-weight: 700; line-height: 1.1; }}
.stat .lbl {{ font-size: 12px; color: var(--muted); margin-top: 3px; }}
.meta-banner, .warn-banner {{ background: var(--surface); border: 1px solid var(--border); border-left: 4px solid var(--accent); border-radius: 8px; padding: 10px 14px; margin-bottom: 14px; font-size: 13px; }}
.warn-banner {{ border-left-color: var(--mod-fg); background: var(--mod-bg); color: var(--mod-fg); }}
.meta-banner ul {{ margin: 6px 0 0 18px; padding: 0; }}
.slide-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: 12px; margin-bottom: 16px; box-shadow: var(--shadow); overflow: hidden; }}
.slide-card.reviewed {{ opacity: .68; }}
.card-head {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 16px; background: var(--surface-2); border-bottom: 1px solid var(--border); }}
.card-head-left {{ display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }}
.card-pos {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; color: var(--muted); font-weight: 600; }}
.card-title {{ margin: 0; font-size: 15px; font-weight: 600; }}
.review-check {{ font-size: 12.5px; color: var(--muted); display: inline-flex; align-items: center; gap: 5px; cursor: pointer; user-select: none; }}
.pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; text-transform: uppercase; letter-spacing: .03em; border: 1px solid transparent; }}
.pill-added {{ background: var(--add-bg); color: var(--add-fg); border-color: var(--add-bd); }}
.pill-removed {{ background: var(--del-bg); color: var(--del-fg); border-color: var(--del-bd); }}
.pill-modified {{ background: var(--mod-bg); color: var(--mod-fg); border-color: var(--mod-bd); }}
.pill-moved, .pill-moved_modified {{ background: var(--mov-bg); color: var(--mov-fg); border-color: var(--mov-bd); }}
.pill-unchanged {{ background: var(--surface); color: var(--muted); border-color: var(--border); }}
.card-body {{ padding: 14px 16px; }}
.section {{ margin-bottom: 14px; }}
.section:last-child {{ margin-bottom: 0; }}
.section-head {{ display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; font-size: 12.5px; font-weight: 600; color: var(--muted); text-transform: uppercase; letter-spacing: .04em; margin-bottom: 8px; }}
.diff-block {{ border: 1px solid var(--border); border-radius: 8px; overflow: hidden; font-size: 13.5px; }}
.diff-line {{ display: flex; gap: 10px; padding: 6px 10px; border-bottom: 1px solid var(--border); white-space: pre-wrap; word-break: break-word; }}
.diff-line:last-child {{ border-bottom: none; }}
.gutter {{ width: 16px; flex-shrink: 0; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-weight: 700; text-align: center; opacity: .75; }}
.diff-eq {{ background: var(--surface); color: var(--muted); }}
.diff-del {{ background: var(--del-bg); color: var(--del-fg); }}
.diff-ins {{ background: var(--add-bg); color: var(--add-fg); }}
.diff-mod {{ background: var(--surface); }}
.tok-del {{ background: var(--del-bg); color: var(--del-fg); text-decoration: line-through; padding: 0 3px; border-radius: 4px; }}
.tok-ins {{ background: var(--add-bg); color: var(--add-fg); text-decoration: none; font-weight: 600; padding: 0 3px; border-radius: 4px; }}
.subcard {{ border: 1px solid var(--border); border-radius: 8px; margin-bottom: 10px; overflow: hidden; }}
.subcard-head {{ background: var(--surface-2); padding: 7px 12px; font-size: 13px; border-bottom: 1px solid var(--border); display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }}
.table-wrap {{ overflow-x: auto; }}
.diff-table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
.diff-table th, .diff-table td {{ border-bottom: 1px solid var(--border); border-right: 1px solid var(--border); padding: 6px 10px; text-align: left; vertical-align: top; }}
.diff-table th:last-child, .diff-table td:last-child {{ border-right: none; }}
.diff-table th {{ background: var(--surface-2); font-weight: 600; font-size: 12px; color: var(--muted); }}
.row-num {{ width: 40px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 11px; color: var(--muted); }}
.tbl-add {{ background: var(--add-bg); color: var(--add-fg); }}
.tbl-rem {{ background: var(--del-bg); color: var(--del-fg); }}
.cell-mod {{ background: var(--mod-bg); }}
.num-old {{ color: var(--del-fg); }} .num-new {{ color: var(--add-fg); font-weight: 600; }}
.delta-pos {{ color: var(--add-fg); font-weight: 600; }} .delta-neg {{ color: var(--del-fg); font-weight: 600; }}
.muted {{ color: var(--muted); font-weight: 400; text-transform: none; letter-spacing: 0; }}
.unchanged-body {{ font-size: 13px; color: var(--muted); font-style: italic; }}
.vis-tabs {{ display: inline-flex; gap: 4px; }}
.vis-tab {{ padding: 3px 9px; font-size: 11.5px; border-radius: 6px; }}
.vis-tab.active {{ background: var(--accent); color: #fff; border-color: var(--accent); }}
.vis-mode {{ display: none; }}
.vis-panel[data-active="sbs"] .vis-sbs {{ display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }}
.vis-panel[data-active="overlay"] .vis-overlay {{ display: block; }}
.vis-panel[data-active="slider"] .vis-slider {{ display: block; }}
.vis-panel figure, .vis-single {{ margin: 0; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; background: #fff; }}
.vis-panel figcaption {{ background: var(--surface-2); color: var(--muted); font-size: 12px; padding: 5px 10px; border-bottom: 1px solid var(--border); }}
.vis-panel img, .vis-single img {{ display: block; width: 100%; height: auto; }}
.slider-stage {{ position: relative; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; background: #fff; user-select: none; }}
.slider-after {{ display: block; width: 100%; height: auto; }}
.slider-before-wrap {{ position: absolute; top: 0; left: 0; bottom: 0; overflow: hidden; }}
.slider-before {{ display: block; height: 100%; max-width: none; width: auto; }}
.slider-divider {{ position: absolute; top: 0; bottom: 0; width: 2px; background: var(--accent); pointer-events: none; }}
.slider-range {{ position: absolute; inset: 0; width: 100%; height: 100%; margin: 0; opacity: 0; cursor: ew-resize; }}
.slider-labels {{ display: flex; justify-content: space-between; font-size: 12px; color: var(--muted); margin-top: 6px; }}
.hidden {{ display: none !important; }}
.footer {{ margin-top: 24px; font-size: 12px; color: var(--muted); text-align: center; }}
</style>
</head>
<body>
<header class="topbar">
  <div class="brand">
    <h1>slidediff</h1>
    <span class="files">{_esc(old_name)} → {_esc(new_name)}</span>
  </div>
  <div class="actions">
    <button type="button" id="btn-copy-md">Copy Markdown Changelog</button>
    <button type="button" id="btn-theme">Toggle Dark Mode</button>
  </div>
</header>
<div class="layout">
  <aside class="sidebar">
    <input type="search" id="search-box" class="search-input" placeholder="Search slide text, notes, comments..."/>
    <div class="filters">
      <button type="button" class="filter-btn active" data-filter="changed">Changed ({s.total_changed})</button>
      <button type="button" class="filter-btn" data-filter="all">All ({len(deck_diff.slides)})</button>
      <button type="button" class="filter-btn" data-filter="added">Added ({s.added})</button>
      <button type="button" class="filter-btn" data-filter="removed">Removed ({s.removed})</button>
      <button type="button" class="filter-btn" data-filter="moved-any">Moved ({s.moved + s.moved_modified})</button>
      <button type="button" class="filter-btn" data-filter="data">Tables/Charts ({data_tag_count})</button>
      <button type="button" class="filter-btn" data-filter="notes">Notes ({notes_tag_count})</button>
    </div>
    <nav id="slide-nav">{"".join(sidebar_items)}</nav>
  </aside>
  <main class="main">
    <div class="stats-grid">
      <div class="stat"><div class="num">{s.old_slide_count} → {s.new_slide_count}</div><div class="lbl">Slides</div></div>
      <div class="stat"><div class="num" style="color:var(--mod-fg)">{s.modified}</div><div class="lbl">Modified</div></div>
      <div class="stat"><div class="num" style="color:var(--add-fg)">+{s.added}</div><div class="lbl">Added</div></div>
      <div class="stat"><div class="num" style="color:var(--del-fg)">-{s.removed}</div><div class="lbl">Removed</div></div>
      <div class="stat"><div class="num" style="color:var(--mov-fg)">{s.moved + s.moved_modified}</div><div class="lbl">Moved</div></div>
      <div class="stat"><div class="num" style="color:var(--muted)">{s.unchanged}</div><div class="lbl">Unchanged</div></div>
    </div>
    {warnings_html}
    {deck_meta_html}
    <section id="cards">{"".join(slide_cards)}</section>
    <footer class="footer">Generated offline by slidediff v{_esc(__version__)} · Zero external requests · 100% local</footer>
  </main>
</div>
<script>
(function() {{
  const STORAGE_KEY = "slidediff-reviewed-{report_key}";
  const MD_SUMMARY = {md_summary_json};
  let activeFilter = {json.dumps("changed" if s.total_changed > 0 else "all")};

  function applyFilters() {{
    const q = (document.getElementById("search-box").value || "").trim().toLowerCase();
    document.querySelectorAll(".slide-card").forEach(card => {{
      const tags = (card.dataset.tags || "").split(" ");
      const matchesFilter = activeFilter === "all" || tags.includes(activeFilter);
      const matchesSearch = !q || (card.dataset.search || "").includes(q);
      card.classList.toggle("hidden", !(matchesFilter && matchesSearch));
    }});
    document.querySelectorAll(".nav-item").forEach(item => {{
      const tags = (item.dataset.tags || "").split(" ");
      const card = document.getElementById(item.dataset.card);
      const matchesFilter = activeFilter === "all" || tags.includes(activeFilter);
      const visible = matchesFilter && card && !card.classList.contains("hidden");
      item.classList.toggle("hidden", !visible);
    }});
  }}

  document.querySelectorAll(".filter-btn").forEach(btn => {{
    if (btn.dataset.filter === activeFilter) {{
      document.querySelectorAll(".filter-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
    }}
    btn.addEventListener("click", () => {{
      activeFilter = btn.dataset.filter;
      document.querySelectorAll(".filter-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      applyFilters();
    }});
  }});
  document.getElementById("search-box").addEventListener("input", applyFilters);

  // Interactive before/after slider
  const sliderSyncFns = [];
  document.querySelectorAll(".slider-stage").forEach(stage => {{
    const range = stage.querySelector(".slider-range");
    const wrap = stage.querySelector(".slider-before-wrap");
    const divider = stage.querySelector(".slider-divider");
    const beforeImg = stage.querySelector(".slider-before");
    const syncWidth = () => {{
      if (beforeImg && stage.clientWidth > 0) {{
        beforeImg.style.width = stage.clientWidth + "px";
      }}
    }};
    sliderSyncFns.push(syncWidth);
    window.addEventListener("resize", syncWidth);
    if (window.ResizeObserver) {{
      new ResizeObserver(syncWidth).observe(stage);
    }}
    syncWidth();
    if (range && wrap && divider) {{
      range.addEventListener("input", () => {{
        syncWidth();
        const pct = range.value + "%";
        wrap.style.width = pct;
        divider.style.left = pct;
      }});
    }}
  }});

  // Visual diff mode tabs
  document.querySelectorAll(".vis-tabs").forEach(group => {{
    const target = document.getElementById("vis-" + group.dataset.target);
    group.querySelectorAll(".vis-tab").forEach(btn => {{
      btn.addEventListener("click", () => {{
        group.querySelectorAll(".vis-tab").forEach(b => b.classList.remove("active"));
        btn.classList.add("active");
        if (target) {{
          target.dataset.active = btn.dataset.mode;
          if (btn.dataset.mode === "slider") {{
            requestAnimationFrame(() => sliderSyncFns.forEach(fn => fn()));
          }}
        }}
      }});
    }});
  }});

  // Reviewer checkboxes persisted locally
  let reviewed = {{}};
  try {{ reviewed = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{{}}"); }} catch (e) {{}}
  document.querySelectorAll(".review-box").forEach(box => {{
    const cid = box.dataset.card;
    const setState = (checked) => {{
      const card = document.getElementById(cid);
      const nav = document.querySelector('.nav-item[data-card="' + cid + '"]');
      if (card) card.classList.toggle("reviewed", checked);
      if (nav) nav.classList.toggle("reviewed", checked);
    }};
    if (reviewed[cid]) {{ box.checked = true; setState(true); }}
    box.addEventListener("change", () => {{
      reviewed[cid] = box.checked;
      setState(box.checked);
      try {{ localStorage.setItem(STORAGE_KEY, JSON.stringify(reviewed)); }} catch (e) {{}}
    }});
  }});

  // Dark mode toggle
  document.getElementById("btn-theme").addEventListener("click", () => {{
    document.documentElement.classList.toggle("dark");
  }});

  // Copy Markdown summary
  document.getElementById("btn-copy-md").addEventListener("click", async (e) => {{
    const btn = e.currentTarget;
    try {{
      await navigator.clipboard.writeText(MD_SUMMARY);
      const orig = btn.textContent;
      btn.textContent = "Copied!";
      setTimeout(() => {{ btn.textContent = orig; }}, 1500);
    }} catch (err) {{
      prompt("Copy Markdown changelog:", MD_SUMMARY);
    }}
  }});

  applyFilters();
}})();
</script>
</body>
</html>"""
