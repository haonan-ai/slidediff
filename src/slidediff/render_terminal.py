"""ANSI-colored and plain-text terminal renderer for DeckDiff."""

from __future__ import annotations

import os
import sys

from slidediff.models import DeckDiff, InlineSpan, SlideDiff, TextLineDiff


class _Style:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def wrap(self, code: str, text: str) -> str:
        if not self.enabled or not text:
            return text
        return f"\033[{code}m{text}\033[0m"

    def bold(self, s: str) -> str:
        return self.wrap("1", s)

    def dim(self, s: str) -> str:
        return self.wrap("2", s)

    def red(self, s: str) -> str:
        return self.wrap("31", s)

    def green(self, s: str) -> str:
        return self.wrap("32", s)

    def yellow(self, s: str) -> str:
        return self.wrap("33", s)

    def blue(self, s: str) -> str:
        return self.wrap("34", s)

    def magenta(self, s: str) -> str:
        return self.wrap("35", s)

    def cyan(self, s: str) -> str:
        return self.wrap("36", s)

    def bg_del(self, s: str) -> str:
        return self.wrap("9;31", s)

    def bg_ins(self, s: str) -> str:
        return self.wrap("1;32", s)


def should_use_color(no_color: bool = False) -> bool:
    if no_color or os.environ.get("NO_COLOR") is not None:
        return False
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def _render_spans(spans: list[InlineSpan], st: _Style) -> str:
    parts: list[str] = []
    for sp in spans:
        if sp.tag == "equal":
            parts.append(sp.text)
        elif sp.tag == "delete":
            parts.append(st.bg_del(f"[-{sp.text}-]") if not st.enabled else st.bg_del(sp.text))
        elif sp.tag == "insert":
            parts.append(st.bg_ins(f"{{+{sp.text}+}}") if not st.enabled else st.bg_ins(sp.text))
    return "".join(parts)


def _slide_header(sd: SlideDiff, st: _Style) -> str:
    badge_map = {
        "added": st.green("[ADDED]"),
        "removed": st.red("[REMOVED]"),
        "modified": st.yellow("[MODIFIED]"),
        "moved": st.magenta("[MOVED]"),
        "moved_modified": st.magenta("[MOVED + MODIFIED]"),
        "unchanged": st.dim("[UNCHANGED]"),
    }
    badge = badge_map.get(sd.status, f"[{sd.status.upper()}]")
    if sd.old_index is not None and sd.new_index is not None:
        pos = (
            f"Slide {sd.old_index} -> {sd.new_index}"
            if sd.old_index != sd.new_index
            else f"Slide {sd.new_index}"
        )
    elif sd.new_index is not None:
        pos = f"Slide +{sd.new_index}"
    else:
        pos = f"Slide -{sd.old_index}"

    title = sd.new_title or sd.old_title or "(Untitled Slide)"
    vis_note = ""
    if sd.visual and sd.visual.available and sd.old_index is not None and sd.new_index is not None and sd.visual.diff_ratio >= 0.0002:
        vis_note = f"  {st.cyan(f'[visual: {sd.visual.diff_ratio * 100:.2f}% px]')}"
    return f"{badge} {st.bold(pos)}: {title}{vis_note}"


def _render_line_diffs(diffs: list[TextLineDiff], st: _Style, indent: str = "    ") -> list[str]:
    lines: list[str] = []
    for d in diffs:
        if d.kind == "equal":
            continue
        if d.kind == "delete":
            lines.append(f"{indent}{st.red('- ' + d.old_text)}")
        elif d.kind == "insert":
            lines.append(f"{indent}{st.green('+ ' + d.new_text)}")
        elif d.kind == "replace":
            lines.append(f"{indent}{st.yellow('~')} {_render_spans(d.spans, st)}")
    return lines


def render_terminal(
    deck_diff: DeckDiff,
    *,
    color: bool = True,
    summary_only: bool = False,
    show_unchanged: bool = False,
) -> str:
    """Format a DeckDiff as crisp terminal output."""
    st = _Style(color)
    out: list[str] = []

    s = deck_diff.summary
    out.append(st.bold("slidediff — PowerPoint Comparison Report"))
    out.append(f"  Before: {deck_diff.old_path} ({s.old_slide_count} slides)")
    out.append(f"  After : {deck_diff.new_path} ({s.new_slide_count} slides)")
    out.append(
        "  Summary: "
        + ", ".join(
            [
                st.yellow(f"{s.modified} modified"),
                st.green(f"{s.added} added"),
                st.red(f"{s.removed} removed"),
                st.magenta(f"{s.moved + s.moved_modified} moved"),
                st.dim(f"{s.unchanged} unchanged"),
            ]
        )
    )
    detail_bits: list[str] = []
    if s.tables_changed_slides:
        detail_bits.append(f"tables:{s.tables_changed_slides}")
    if s.charts_changed_slides:
        detail_bits.append(f"charts:{s.charts_changed_slides}")
    if s.notes_changed_slides:
        detail_bits.append(f"notes:{s.notes_changed_slides}")
    if s.comments_changed_slides:
        detail_bits.append(f"comments:{s.comments_changed_slides}")
    if s.media_changed_slides:
        detail_bits.append(f"media:{s.media_changed_slides}")
    if deck_diff.visual_enabled:
        detail_bits.append(f"visual:{s.visual_changed_slides}")
    if detail_bits:
        out.append("  Categories: " + " | ".join(detail_bits))

    for w in deck_diff.visual_warnings:
        out.append(st.yellow(f"  Warning: {w}"))

    if deck_diff.deck_metadata_changes:
        out.append("")
        out.append(st.bold("Deck Metadata Changes:"))
        for item in deck_diff.deck_metadata_changes:
            out.append(f"  ~ {item}")

    if s.total_changed == 0 and not deck_diff.deck_metadata_changes:
        out.append("")
        out.append(st.green("No differences detected."))
        return "\n".join(out)

    if summary_only:
        out.append("")
        for sd in deck_diff.slides:
            if sd.status == "unchanged" and not show_unchanged:
                continue
            out.append("  " + _slide_header(sd, st))
        return "\n".join(out)

    for sd in deck_diff.slides:
        if sd.status == "unchanged" and not show_unchanged:
            continue
        out.append("")
        out.append(_slide_header(sd, st))

        if sd.title_diff:
            out.append(f"  {st.cyan('Title:')}")
            out.append(f"    {st.yellow('~')} {_render_spans(sd.title_diff.spans, st)}")

        body_lines = _render_line_diffs(sd.text_diffs, st)
        if body_lines:
            out.append(f"  {st.cyan('Body Text:')}")
            out.extend(body_lines)

        sa_lines = _render_line_diffs(sd.smartart_diffs, st)
        if sa_lines:
            out.append(f"  {st.cyan('SmartArt:')}")
            out.extend(sa_lines)

        if sd.table_diffs:
            out.append(f"  {st.cyan('Tables:')}")
            for td in sd.table_diffs:
                shape_info = ""
                if td.old_shape and td.new_shape and td.old_shape != td.new_shape:
                    shape_info = f" ({td.old_shape[0]}x{td.old_shape[1]} -> {td.new_shape[0]}x{td.new_shape[1]})"
                out.append(f"    Table '{td.name}' [{td.kind}]{shape_info}:")
                for rd in td.rows:
                    if rd.kind == "added":
                        out.append(f"      {st.green('+ Row ' + str(rd.new_row_index) + ': ' + ' | '.join(rd.new_cells))}")
                    elif rd.kind == "removed":
                        out.append(f"      {st.red('- Row ' + str(rd.old_row_index) + ': ' + ' | '.join(rd.old_cells))}")
                    elif rd.kind == "modified":
                        for cc in rd.cell_changes:
                            out.append(
                                f"      {st.yellow('~')} (R{cc.row}, C{cc.col}): {_render_spans(cc.spans, st)}"
                            )

        if sd.chart_diffs:
            out.append(f"  {st.cyan('Charts:')}")
            for cd in sd.chart_diffs:
                type_str = (
                    f" ({cd.old_type} -> {cd.new_type})"
                    if cd.old_type and cd.new_type and cd.old_type != cd.new_type
                    else f" ({cd.new_type or cd.old_type})"
                )
                out.append(f"    Chart '{cd.title}' [{cd.kind}]{type_str}:")
                for sname in cd.added_series:
                    out.append(f"      {st.green('+ Series: ' + sname)}")
                for sname in cd.removed_series:
                    out.append(f"      {st.red('- Series: ' + sname)}")
                for vc in cd.value_changes:
                    delta_txt = ""
                    if vc.delta is not None:
                        sign = "+" if vc.delta > 0 else ""
                        pct_txt = f", {sign}{vc.pct_change}%" if vc.pct_change is not None else ""
                        delta_txt = st.cyan(f" ({sign}{vc.delta:g}{pct_txt})")
                    out.append(
                        f"      {st.yellow('~')} [{vc.series_name} / {vc.category}]: "
                        f"{st.red(vc.old_value or '(none)')} -> {st.green(vc.new_value or '(none)')}{delta_txt}"
                    )

        notes_lines = _render_line_diffs(sd.notes_diffs, st)
        if notes_lines:
            out.append(f"  {st.cyan('Speaker Notes:')}")
            out.extend(notes_lines)

        if sd.comment_changes:
            out.append(f"  {st.cyan('Comments:')}")
            for cc in sd.comment_changes:
                prefix = st.green("+") if cc.kind == "added" else st.red("-")
                date_part = f" ({cc.date[:10]})" if cc.date else ""
                out.append(f"    {prefix} [{cc.author}{date_part}]: {cc.text}")

        if sd.media_changes:
            out.append(f"  {st.cyan('Media / Images:')}")
            for mc in sd.media_changes:
                if mc.kind == "added":
                    out.append(f"    {st.green('+')} {mc.filename}: {mc.detail}")
                elif mc.kind == "removed":
                    out.append(f"    {st.red('-')} {mc.filename}: {mc.detail}")
                else:
                    out.append(f"    {st.yellow('~')} {mc.filename} (replaced): {mc.detail}")

        if sd.metadata_changes:
            out.append(f"  {st.cyan('Slide Properties:')}")
            for item in sd.metadata_changes:
                out.append(f"    ~ {item}")

    return "\n".join(out)
