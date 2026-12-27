"""GitHub-Flavored Markdown (GFM) renderer for DeckDiff (PR comments, CI summaries, Notion/Feishu)."""

from __future__ import annotations

from pathlib import Path

from slidediff.models import DeckDiff, InlineSpan, SlideDiff, TextLineDiff


def _escape_cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\r\n", " ").replace("\n", " ").strip()


def _render_inline_md(spans: list[InlineSpan]) -> str:
    parts: list[str] = []
    for sp in spans:
        if sp.tag == "equal":
            parts.append(sp.text)
        elif sp.tag == "delete":
            parts.append(f"~~{sp.text}~~")
        elif sp.tag == "insert":
            parts.append(f"**{sp.text}**")
    return "".join(parts)


def _render_line_diffs_md(diffs: list[TextLineDiff]) -> list[str]:
    lines: list[str] = []
    for d in diffs:
        if d.kind == "equal":
            continue
        if d.kind == "delete":
            lines.append(f"- `-` ~~{d.old_text}~~")
        elif d.kind == "insert":
            lines.append(f"- `+` **{d.new_text}**")
        elif d.kind == "replace":
            lines.append(f"- `~` {_render_inline_md(d.spans)}")
    return lines


def _slide_pos_label(sd: SlideDiff) -> str:
    if sd.old_index is not None and sd.new_index is not None:
        return f"{sd.old_index} → {sd.new_index}" if sd.old_index != sd.new_index else str(sd.new_index)
    if sd.new_index is not None:
        return f"+{sd.new_index}"
    return f"-{sd.old_index}"


def render_markdown(deck_diff: DeckDiff, *, show_unchanged: bool = False) -> str:
    """Render a DeckDiff as clean GitHub-Flavored Markdown suitable for PR comments & CI summaries."""
    s = deck_diff.summary
    old_name = Path(deck_diff.old_path).name
    new_name = Path(deck_diff.new_path).name

    out: list[str] = [
        "# PowerPoint Diff Report (`slidediff`)",
        "",
        f"- **Before**: `{old_name}` ({s.old_slide_count} slides)",
        f"- **After**: `{new_name}` ({s.new_slide_count} slides)",
        (
            f"- **Summary**: **{s.modified}** modified · **{s.added}** added · "
            f"**{s.removed}** removed · **{s.moved + s.moved_modified}** moved · "
            f"{s.unchanged} unchanged"
        ),
    ]

    categories: list[str] = []
    if s.tables_changed_slides:
        categories.append(f"tables ({s.tables_changed_slides})")
    if s.charts_changed_slides:
        categories.append(f"charts ({s.charts_changed_slides})")
    if s.notes_changed_slides:
        categories.append(f"notes ({s.notes_changed_slides})")
    if s.comments_changed_slides:
        categories.append(f"comments ({s.comments_changed_slides})")
    if s.media_changed_slides:
        categories.append(f"media ({s.media_changed_slides})")
    if deck_diff.visual_enabled:
        categories.append(f"visual ({s.visual_changed_slides})")
    if categories:
        out.append(f"- **Categories**: {', '.join(categories)}")

    if deck_diff.deck_metadata_changes:
        out.append("")
        out.append("## Deck Metadata Changes")
        out.append("")
        for item in deck_diff.deck_metadata_changes:
            out.append(f"- {item}")

    if s.total_changed == 0 and not deck_diff.deck_metadata_changes:
        out.append("")
        out.append("No differences detected.")
        return "\n".join(out) + "\n"

    visible_slides = [sd for sd in deck_diff.slides if show_unchanged or sd.status != "unchanged"]
    if visible_slides:
        out.extend(
            [
                "",
                "## Slide Overview",
                "",
                "| Slide | Status | Title | Details |",
                "| :---: | :---: | :--- | :--- |",
            ]
        )
        for sd in visible_slides:
            title = _escape_cell(sd.new_title or sd.old_title or "(Untitled Slide)")
            tags: list[str] = []
            if sd.title_diff or any(d.kind != "equal" for d in sd.text_diffs):
                tags.append("text")
            if sd.table_diffs:
                tags.append(f"tables:{len(sd.table_diffs)}")
            if sd.chart_diffs:
                tags.append(f"charts:{len(sd.chart_diffs)}")
            if any(d.kind != "equal" for d in sd.notes_diffs):
                tags.append("notes")
            if sd.comment_changes:
                tags.append(f"comments:{len(sd.comment_changes)}")
            if sd.media_changes:
                tags.append(f"media:{len(sd.media_changes)}")
            if sd.metadata_changes:
                tags.append("meta")
            if sd.visual and sd.visual.available and sd.visual.diff_ratio >= 0.0002:
                tags.append(f"visual:{sd.visual.diff_ratio * 100:.2f}%")
            out.append(f"| `{_slide_pos_label(sd)}` | `{sd.status.upper()}` | {title} | {', '.join(tags) or '—'} |")

        out.extend(["", "## Slide Details"])
        for sd in visible_slides:
            if sd.status == "unchanged":
                continue
            title = sd.new_title or sd.old_title or "(Untitled Slide)"
            out.append("")
            out.append(f"### Slide {_slide_pos_label(sd)} — `{sd.status.upper()}`: {title}")

            if sd.title_diff:
                out.append(f"- **Title**: {_render_inline_md(sd.title_diff.spans)}")

            text_lines = _render_line_diffs_md(sd.text_diffs)
            if text_lines:
                out.append("")
                out.append("**Text Changes**")
                out.extend(text_lines)

            smartart_lines = _render_line_diffs_md(sd.smartart_diffs)
            if smartart_lines:
                out.append("")
                out.append("**SmartArt Changes**")
                out.extend(smartart_lines)

            if sd.table_diffs:
                out.append("")
                out.append("**Table Changes**")
                for td in sd.table_diffs:
                    out.append(f"- Table `{td.name}` ({td.kind})")
                    for rd in td.rows:
                        if rd.kind == "added":
                            out.append(f"  - `+ Row {rd.new_row_index}`: `{' | '.join(rd.new_cells)}`")
                        elif rd.kind == "removed":
                            out.append(f"  - `- Row {rd.old_row_index}`: `{' | '.join(rd.old_cells)}`")
                        elif rd.kind == "modified":
                            for cc in rd.cell_changes:
                                out.append(
                                    f"  - `~ (R{cc.row}, C{cc.col})`: ~~{cc.old_value}~~ → **{cc.new_value}**"
                                )

            if sd.chart_diffs:
                out.append("")
                out.append("**Chart Changes**")
                for cd in sd.chart_diffs:
                    out.append(f"- Chart `{cd.title or '(Untitled Chart)'}` ({cd.kind})")
                    for sname in cd.added_series:
                        out.append(f"  - `+ Series`: `{sname}`")
                    for sname in cd.removed_series:
                        out.append(f"  - `- Series`: `{sname}`")
                    for vc in cd.value_changes:
                        delta_txt = ""
                        if vc.delta is not None:
                            sign = "+" if vc.delta >= 0 else ""
                            pct = f", {sign}{vc.pct_change:.1f}%" if vc.pct_change is not None else ""
                            delta_txt = f" (`Δ {sign}{vc.delta:g}{pct}`)"
                        out.append(
                            f"  - `{vc.series_name}` / `{vc.category}`: "
                            f"~~{vc.old_value}~~ → **{vc.new_value}**{delta_txt}"
                        )

            notes_lines = _render_line_diffs_md(sd.notes_diffs)
            if notes_lines:
                out.append("")
                out.append("**Speaker Notes**")
                out.extend(notes_lines)

            if sd.comment_changes:
                out.append("")
                out.append("**Comments**")
                for cc in sd.comment_changes:
                    prefix = "+" if cc.kind == "added" else "-"
                    out.append(f"- `{prefix}` **{cc.author}** ({cc.date}): {cc.text}")

            if sd.media_changes:
                out.append("")
                out.append("**Media**")
                for mc in sd.media_changes:
                    out.append(f"- `{mc.kind.upper()}` `{mc.filename}` — {mc.detail}")

            if sd.metadata_changes:
                out.append("")
                out.append("**Slide Metadata**")
                for mc_line in sd.metadata_changes:
                    out.append(f"- {mc_line}")

    return "\n".join(out) + "\n"
