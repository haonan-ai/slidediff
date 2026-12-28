"""Fine-grained semantic diff engine for aligned PowerPoint presentations."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass

from slidediff.align import align_slides
from slidediff.models import (
    ChartData,
    ChartDiff,
    ChartValueChange,
    CommentChange,
    CommentItem,
    DeckDiff,
    DeckMetadata,
    DiffSummary,
    InlineSpan,
    MediaChange,
    MediaItem,
    PresentationData,
    SlideData,
    SlideDiff,
    TableCellChange,
    TableData,
    TableDiff,
    TableRowDiff,
    TextLineDiff,
)
from slidediff.ooxml import parse_pptx

# Tokenizer preserving spaces, punctuation, English words/numbers, and individual CJK characters
_INLINE_TOKEN_RE = re.compile(
    r"\s+|[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]|"
    r"[A-Za-z0-9_]+(?:[.'/-][A-Za-z0-9_]+)*|[^\s]"
)

_NUM_RE = re.compile(r"^[\s$€£¥+-]*([+-]?\d{1,3}(?:,\d{3})*(?:\.\d+)?|[+-]?\d+(?:\.\d+)?)\s*(%?)\s*$")


@dataclass
class DiffOptions:
    """Configurable diff filters and matching thresholds."""

    similarity_threshold: float = 0.35
    ignore_notes: bool = False
    ignore_comments: bool = False
    ignore_metadata: bool = False
    ignore_media: bool = False
    ignore_case: bool = False
    ignore_whitespace: bool = False


def _normalize_text(text: str, opts: DiffOptions) -> str:
    out = text
    if opts.ignore_whitespace:
        out = re.sub(r"\s+", " ", out).strip()
    if opts.ignore_case:
        out = out.lower()
    return out


def _tokenize_inline(text: str) -> list[str]:
    return _INLINE_TOKEN_RE.findall(text)


def compute_inline_spans(old_text: str, new_text: str, opts: DiffOptions) -> list[InlineSpan]:
    """Compute merged token-level inline diff spans."""
    old_toks = _tokenize_inline(old_text)
    new_toks = _tokenize_inline(new_text)
    old_cmp = [_normalize_text(t, opts) for t in old_toks]
    new_cmp = [_normalize_text(t, opts) for t in new_toks]

    sm = difflib.SequenceMatcher(None, old_cmp, new_cmp, autojunk=False)
    spans: list[InlineSpan] = []

    def _push(tag: str, chunk: str) -> None:
        if not chunk:
            return
        if spans and spans[-1].tag == tag:
            spans[-1].text += chunk
        else:
            spans.append(InlineSpan(tag=tag, text=chunk))

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            _push("equal", "".join(new_toks[j1:j2]))
        elif tag == "delete":
            _push("delete", "".join(old_toks[i1:i2]))
        elif tag == "insert":
            _push("insert", "".join(new_toks[j1:j2]))
        elif tag == "replace":
            _push("delete", "".join(old_toks[i1:i2]))
            _push("insert", "".join(new_toks[j1:j2]))
    return spans


def diff_line_list(old_lines: list[str], new_lines: list[str], opts: DiffOptions) -> list[TextLineDiff]:
    """Diff two lists of paragraphs/lines with smart replace pairing."""
    old_cmp = [_normalize_text(line, opts) for line in old_lines]
    new_cmp = [_normalize_text(line, opts) for line in new_lines]

    sm = difflib.SequenceMatcher(None, old_cmp, new_cmp, autojunk=False)
    results: list[TextLineDiff] = []

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                txt = new_lines[j1 + offset]
                results.append(
                    TextLineDiff(
                        kind="equal",
                        old_text=old_lines[i1 + offset],
                        new_text=txt,
                        spans=[InlineSpan(tag="equal", text=txt)],
                    )
                )
        elif tag == "delete":
            for idx in range(i1, i2):
                txt = old_lines[idx]
                results.append(
                    TextLineDiff(
                        kind="delete",
                        old_text=txt,
                        spans=[InlineSpan(tag="delete", text=txt)],
                    )
                )
        elif tag == "insert":
            for idx in range(j1, j2):
                txt = new_lines[idx]
                results.append(
                    TextLineDiff(
                        kind="insert",
                        new_text=txt,
                        spans=[InlineSpan(tag="insert", text=txt)],
                    )
                )
        elif tag == "replace":
            old_chunk = old_lines[i1:i2]
            new_chunk = new_lines[j1:j2]
            # Pair similar lines inside a replace block so edits show crisp inline highlights
            pair_count = min(len(old_chunk), len(new_chunk))
            for k in range(pair_count):
                o_txt = old_chunk[k]
                n_txt = new_chunk[k]
                ratio = difflib.SequenceMatcher(
                    None,
                    _normalize_text(o_txt, opts),
                    _normalize_text(n_txt, opts),
                ).ratio()
                if ratio >= 0.3:
                    results.append(
                        TextLineDiff(
                            kind="replace",
                            old_text=o_txt,
                            new_text=n_txt,
                            spans=compute_inline_spans(o_txt, n_txt, opts),
                        )
                    )
                else:
                    results.append(
                        TextLineDiff(
                            kind="delete",
                            old_text=o_txt,
                            spans=[InlineSpan(tag="delete", text=o_txt)],
                        )
                    )
                    results.append(
                        TextLineDiff(
                            kind="insert",
                            new_text=n_txt,
                            spans=[InlineSpan(tag="insert", text=n_txt)],
                        )
                    )
            for k in range(pair_count, len(old_chunk)):
                o_txt = old_chunk[k]
                results.append(
                    TextLineDiff(
                        kind="delete",
                        old_text=o_txt,
                        spans=[InlineSpan(tag="delete", text=o_txt)],
                    )
                )
            for k in range(pair_count, len(new_chunk)):
                n_txt = new_chunk[k]
                results.append(
                    TextLineDiff(
                        kind="insert",
                        new_text=n_txt,
                        spans=[InlineSpan(tag="insert", text=n_txt)],
                    )
                )

    return results


def _diff_single_table(old_tbl: TableData, new_tbl: TableData, opts: DiffOptions) -> TableDiff | None:
    old_keys = [tuple(_normalize_text(c, opts) for c in row) for row in old_tbl.rows]
    new_keys = [tuple(_normalize_text(c, opts) for c in row) for row in new_tbl.rows]

    sm = difflib.SequenceMatcher(None, old_keys, new_keys, autojunk=False)
    row_diffs: list[TableRowDiff] = []
    has_change = False

    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                row_diffs.append(
                    TableRowDiff(
                        kind="equal",
                        old_row_index=i1 + offset + 1,
                        new_row_index=j1 + offset + 1,
                        old_cells=old_tbl.rows[i1 + offset],
                        new_cells=new_tbl.rows[j1 + offset],
                    )
                )
        elif tag == "delete":
            has_change = True
            for i in range(i1, i2):
                row_diffs.append(
                    TableRowDiff(
                        kind="removed",
                        old_row_index=i + 1,
                        old_cells=old_tbl.rows[i],
                    )
                )
        elif tag == "insert":
            has_change = True
            for j in range(j1, j2):
                row_diffs.append(
                    TableRowDiff(
                        kind="added",
                        new_row_index=j + 1,
                        new_cells=new_tbl.rows[j],
                    )
                )
        elif tag == "replace":
            has_change = True
            old_slice = list(range(i1, i2))
            new_slice = list(range(j1, j2))
            pair_n = min(len(old_slice), len(new_slice))
            for k in range(pair_n):
                oi = old_slice[k]
                nj = new_slice[k]
                o_row = old_tbl.rows[oi]
                n_row = new_tbl.rows[nj]
                max_c = max(len(o_row), len(n_row))
                changes: list[TableCellChange] = []
                for c in range(max_c):
                    ov = o_row[c] if c < len(o_row) else ""
                    nv = n_row[c] if c < len(n_row) else ""
                    if _normalize_text(ov, opts) != _normalize_text(nv, opts):
                        changes.append(
                            TableCellChange(
                                row=nj + 1,
                                col=c + 1,
                                old_value=ov,
                                new_value=nv,
                                spans=compute_inline_spans(ov, nv, opts),
                            )
                        )
                row_diffs.append(
                    TableRowDiff(
                        kind="modified" if changes else "equal",
                        old_row_index=oi + 1,
                        new_row_index=nj + 1,
                        old_cells=o_row,
                        new_cells=n_row,
                        cell_changes=changes,
                    )
                )
            for k in range(pair_n, len(old_slice)):
                oi = old_slice[k]
                row_diffs.append(
                    TableRowDiff(kind="removed", old_row_index=oi + 1, old_cells=old_tbl.rows[oi])
                )
            for k in range(pair_n, len(new_slice)):
                nj = new_slice[k]
                row_diffs.append(
                    TableRowDiff(kind="added", new_row_index=nj + 1, new_cells=new_tbl.rows[nj])
                )

    if not has_change:
        return None
    return TableDiff(
        kind="modified",
        name=new_tbl.name or old_tbl.name,
        old_shape=(old_tbl.num_rows, old_tbl.num_cols),
        new_shape=(new_tbl.num_rows, new_tbl.num_cols),
        rows=row_diffs,
    )


def _table_pair_score(old_tbl: TableData, new_tbl: TableData, opts: DiffOptions) -> float:
    score = 0.0
    oname = _normalize_text(old_tbl.name, opts)
    nname = _normalize_text(new_tbl.name, opts)
    if oname and nname and oname == nname and not oname.startswith("table "):
        score += 0.6
    if old_tbl.rows and new_tbl.rows:
        ohdr = [_normalize_text(c, opts) for c in old_tbl.rows[0] if c.strip()]
        nhdr = [_normalize_text(c, opts) for c in new_tbl.rows[0] if c.strip()]
        if ohdr and nhdr:
            overlap = len(set(ohdr) & set(nhdr)) / max(1, len(set(ohdr) | set(nhdr)))
            score += 0.6 * overlap
    return min(1.0, score)


def _diff_tables(old_tables: list[TableData], new_tables: list[TableData], opts: DiffOptions) -> list[TableDiff]:
    if not old_tables and not new_tables:
        return []
    diffs: list[TableDiff] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[int, int]] = []

    if len(old_tables) == 1 and len(new_tables) == 1:
        pairs.append((0, 0))
        matched_old.add(0)
        matched_new.add(0)
    else:
        candidates: list[tuple[float, int, int]] = []
        for i, ot in enumerate(old_tables):
            for j, nt in enumerate(new_tables):
                sc = _table_pair_score(ot, nt, opts)
                if i == j:
                    sc += 0.05
                if sc >= 0.35:
                    candidates.append((sc, -abs(i - j), i * 1000 + j))
        candidates.sort(reverse=True)
        for _, _, packed in candidates:
            i, j = divmod(packed, 1000)
            if i not in matched_old and j not in matched_new:
                matched_old.add(i)
                matched_new.add(j)
                pairs.append((i, j))
        # Positional fallback only if both sides had generic headers/names and same count
        if not pairs and len(old_tables) == len(new_tables):
            for idx in range(len(old_tables)):
                matched_old.add(idx)
                matched_new.add(idx)
                pairs.append((idx, idx))

    pairs.sort(key=lambda p: p[1])
    for i, j in pairs:
        td = _diff_single_table(old_tables[i], new_tables[j], opts)
        if td is not None:
            diffs.append(td)
    for i, t in enumerate(old_tables):
        if i not in matched_old:
            diffs.append(
                TableDiff(
                    kind="removed",
                    name=t.name,
                    old_shape=(t.num_rows, t.num_cols),
                    rows=[TableRowDiff(kind="removed", old_row_index=r + 1, old_cells=row) for r, row in enumerate(t.rows)],
                )
            )
    for j, t in enumerate(new_tables):
        if j not in matched_new:
            diffs.append(
                TableDiff(
                    kind="added",
                    name=t.name,
                    new_shape=(t.num_rows, t.num_cols),
                    rows=[TableRowDiff(kind="added", new_row_index=r + 1, new_cells=row) for r, row in enumerate(t.rows)],
                )
            )
    return diffs


def _parse_number(raw: str) -> float | None:
    m = _NUM_RE.match(raw)
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _disambiguate_categories(cats: list[str], dup_keys: set[str]) -> list[str]:
    seen: dict[str, int] = {}
    out: list[str] = []
    for c in cats:
        if c in dup_keys:
            idx = seen.get(c, 0) + 1
            seen[c] = idx
            out.append(f"{c} (#{idx})")
        else:
            out.append(c)
    return out


def _diff_single_chart(old_ch: ChartData, new_ch: ChartData, opts: DiffOptions) -> ChartDiff | None:
    old_map = {s.name: s for s in old_ch.series}
    new_map = {s.name: s for s in new_ch.series}

    added_series = [s.name for s in new_ch.series if s.name not in old_map]
    removed_series = [s.name for s in old_ch.series if s.name not in new_map]
    value_changes: list[ChartValueChange] = []

    for ser_name, new_ser in new_map.items():
        old_ser = old_map.get(ser_name)
        if old_ser is None:
            continue
        dup_keys = {
            c
            for c in (set(old_ser.categories) | set(new_ser.categories))
            if old_ser.categories.count(c) > 1 or new_ser.categories.count(c) > 1
        }
        old_cats = _disambiguate_categories(old_ser.categories, dup_keys)
        new_cats = _disambiguate_categories(new_ser.categories, dup_keys)
        old_pairs = dict(zip(old_cats, old_ser.values))
        new_pairs = dict(zip(new_cats, new_ser.values))
        ordered_cats: list[str] = []
        for c in old_cats + new_cats:
            if c not in ordered_cats:
                ordered_cats.append(c)
        for cat in ordered_cats:
            ov = old_pairs.get(cat, "")
            nv = new_pairs.get(cat, "")
            if _normalize_text(ov, opts) == _normalize_text(nv, opts):
                continue
            o_num = _parse_number(ov)
            n_num = _parse_number(nv)
            delta: float | None = None
            pct: float | None = None
            if o_num is not None and n_num is not None:
                delta = round(n_num - o_num, 6)
                if o_num != 0:
                    pct = round(((n_num - o_num) / abs(o_num)) * 100.0, 2)
            value_changes.append(
                ChartValueChange(
                    series_name=ser_name,
                    category=cat,
                    old_value=ov,
                    new_value=nv,
                    delta=delta,
                    pct_change=pct,
                )
            )

    type_changed = old_ch.chart_type != new_ch.chart_type
    title_changed = _normalize_text(old_ch.title, opts) != _normalize_text(new_ch.title, opts)
    if not (added_series or removed_series or value_changes or type_changed or title_changed):
        return None
    return ChartDiff(
        kind="modified",
        title=new_ch.title or old_ch.title,
        old_type=old_ch.chart_type,
        new_type=new_ch.chart_type,
        added_series=added_series,
        removed_series=removed_series,
        value_changes=value_changes,
    )


def _diff_charts(old_charts: list[ChartData], new_charts: list[ChartData], opts: DiffOptions) -> list[ChartDiff]:
    if not old_charts and not new_charts:
        return []
    diffs: list[ChartDiff] = []
    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[int, int]] = []

    if len(old_charts) == 1 and len(new_charts) == 1:
        pairs.append((0, 0))
        matched_old.add(0)
        matched_new.add(0)
    else:
        candidates: list[tuple[float, int, int]] = []
        for i, oc in enumerate(old_charts):
            for j, nc in enumerate(new_charts):
                sc = 0.0
                ot = _normalize_text(oc.title, opts)
                nt = _normalize_text(nc.title, opts)
                if ot and nt and ot == nt and not ot.startswith("chart"):
                    sc += 0.65
                os_names = {_normalize_text(s.name, opts) for s in oc.series}
                ns_names = {_normalize_text(s.name, opts) for s in nc.series}
                if os_names and ns_names:
                    sc += 0.5 * (len(os_names & ns_names) / max(1, len(os_names | ns_names)))
                if i == j:
                    sc += 0.05
                if sc >= 0.35:
                    candidates.append((sc, -abs(i - j), i * 1000 + j))
        candidates.sort(reverse=True)
        for _, _, packed in candidates:
            i, j = divmod(packed, 1000)
            if i not in matched_old and j not in matched_new:
                matched_old.add(i)
                matched_new.add(j)
                pairs.append((i, j))
        if not pairs and len(old_charts) == len(new_charts):
            for idx in range(len(old_charts)):
                matched_old.add(idx)
                matched_new.add(idx)
                pairs.append((idx, idx))

    pairs.sort(key=lambda p: p[1])
    for i, j in pairs:
        cd = _diff_single_chart(old_charts[i], new_charts[j], opts)
        if cd is not None:
            diffs.append(cd)
    for i, c in enumerate(old_charts):
        if i not in matched_old:
            diffs.append(ChartDiff(kind="removed", title=c.title, old_type=c.chart_type))
    for j, c in enumerate(new_charts):
        if j not in matched_new:
            diffs.append(ChartDiff(kind="added", title=c.title, new_type=c.chart_type))
    return diffs


def _diff_comments(old_comments: list[CommentItem], new_comments: list[CommentItem], opts: DiffOptions) -> list[CommentChange]:
    if opts.ignore_comments:
        return []
    old_keys = {(_normalize_text(c.author, opts), _normalize_text(c.text, opts)): c for c in old_comments}
    new_keys = {(_normalize_text(c.author, opts), _normalize_text(c.text, opts)): c for c in new_comments}
    changes: list[CommentChange] = []
    for k, c in old_keys.items():
        if k not in new_keys:
            changes.append(CommentChange(kind="removed", author=c.author, date=c.date, text=c.text))
    for k, c in new_keys.items():
        if k not in old_keys:
            changes.append(CommentChange(kind="added", author=c.author, date=c.date, text=c.text))
    return changes


def _fmt_media_info(m: MediaItem) -> str:
    dims = f"{m.width}x{m.height}, " if m.width and m.height else ""
    kb = m.size_bytes / 1024.0
    return f"{m.kind} ({dims}{kb:.1f} KB, sha256:{m.sha256[:10]})"


def _diff_media(old_media: list[MediaItem], new_media: list[MediaItem], opts: DiffOptions) -> list[MediaChange]:
    if opts.ignore_media:
        return []
    old_by_hash = {m.sha256: m for m in old_media}
    new_by_hash = {m.sha256: m for m in new_media}

    removed = [m for m in old_media if m.sha256 not in new_by_hash]
    added = [m for m in new_media if m.sha256 not in old_by_hash]

    changes: list[MediaChange] = []
    used_added: set[int] = set()
    used_removed: set[int] = set()

    # Match same-filename replacements first
    for ri, rm in enumerate(removed):
        for ai, am in enumerate(added):
            if ai in used_added:
                continue
            if rm.filename == am.filename and rm.kind == am.kind:
                used_removed.add(ri)
                used_added.add(ai)
                changes.append(
                    MediaChange(
                        kind="replaced",
                        filename=am.filename,
                        detail=f"{_fmt_media_info(rm)} -> {_fmt_media_info(am)}",
                        old_sha256=rm.sha256,
                        new_sha256=am.sha256,
                    )
                )
                break

    # If exactly one image removed and one image added on the same slide, treat as replaced
    rem_left = [(ri, removed[ri]) for ri in range(len(removed)) if ri not in used_removed]
    add_left = [(ai, added[ai]) for ai in range(len(added)) if ai not in used_added]
    if len(rem_left) == 1 and len(add_left) == 1 and rem_left[0][1].kind == add_left[0][1].kind:
        rm = rem_left[0][1]
        am = add_left[0][1]
        changes.append(
            MediaChange(
                kind="replaced",
                filename=f"{rm.filename} -> {am.filename}" if rm.filename != am.filename else am.filename,
                detail=f"{_fmt_media_info(rm)} -> {_fmt_media_info(am)}",
                old_sha256=rm.sha256,
                new_sha256=am.sha256,
            )
        )
        return changes

    for _, rm in rem_left:
        changes.append(
            MediaChange(
                kind="removed",
                filename=rm.filename,
                detail=_fmt_media_info(rm),
                old_sha256=rm.sha256,
            )
        )
    for _, am in add_left:
        changes.append(
            MediaChange(
                kind="added",
                filename=am.filename,
                detail=_fmt_media_info(am),
                new_sha256=am.sha256,
            )
        )
    return changes


def _diff_deck_metadata(old_m: DeckMetadata, new_m: DeckMetadata, opts: DiffOptions) -> list[str]:
    if opts.ignore_metadata:
        return []
    changes: list[str] = []
    fields = [
        ("Title", old_m.title, new_m.title),
        ("Author", old_m.author, new_m.author),
        ("Last Modified By", old_m.last_modified_by, new_m.last_modified_by),
        ("Application", old_m.application, new_m.application),
    ]
    for label, ov, nv in fields:
        if ov != nv and (ov or nv):
            changes.append(f"{label}: '{ov or '(empty)'}' -> '{nv or '(empty)'}'")
    if (
        (old_m.slide_width_emu, old_m.slide_height_emu) != (new_m.slide_width_emu, new_m.slide_height_emu)
        and old_m.slide_width_emu
        and new_m.slide_width_emu
    ):
        ow = round(old_m.slide_width_emu / 914400, 2)
        oh = round((old_m.slide_height_emu or 0) / 914400, 2)
        nw = round(new_m.slide_width_emu / 914400, 2)
        nh = round((new_m.slide_height_emu or 0) / 914400, 2)
        changes.append(f"Slide Size: {ow}x{oh} in -> {nw}x{nh} in")
    return changes


def _non_title_paragraphs(slide: SlideData) -> list[str]:
    lines: list[str] = []
    skipped_title = False
    for blk in slide.text_blocks:
        if blk.role == "title" and not skipped_title:
            skipped_title = True
            continue
        for p in blk.paragraphs:
            if p.text.strip():
                prefix = "  " * p.level if p.level > 0 else ""
                link_suffix = f" ({', '.join(p.links)})" if p.links else ""
                lines.append(f"{prefix}{p.text}{link_suffix}")
    return lines


def diff_presentations(
    old_pres: PresentationData,
    new_pres: PresentationData,
    options: DiffOptions | None = None,
) -> DeckDiff:
    """Run alignment and full semantic diff between two parsed presentations."""
    opts = options or DiffOptions()
    alignments = align_slides(
        old_pres.slides,
        new_pres.slides,
        similarity_threshold=opts.similarity_threshold,
        ignore_notes=opts.ignore_notes,
        ignore_media=opts.ignore_media,
    )

    slide_diffs: list[SlideDiff] = []
    summary = DiffSummary(
        old_slide_count=len(old_pres.slides),
        new_slide_count=len(new_pres.slides),
    )

    def _record_category_counts(sd_item: SlideDiff) -> None:
        if any(d.kind != "equal" for d in sd_item.notes_diffs):
            summary.notes_changed_slides += 1
        if sd_item.table_diffs:
            summary.tables_changed_slides += 1
        if sd_item.chart_diffs:
            summary.charts_changed_slides += 1
        if sd_item.table_diffs or sd_item.chart_diffs:
            summary.data_changed_slides += 1
        if sd_item.comment_changes:
            summary.comments_changed_slides += 1
        if sd_item.media_changes:
            summary.media_changed_slides += 1

    for al in alignments:
        if al.old_index is None and al.new_index is not None:
            ns = new_pres.slides[al.new_index]
            body = _non_title_paragraphs(ns)
            notes_d = (
                []
                if opts.ignore_notes
                else [TextLineDiff(kind="insert", new_text=line, spans=[InlineSpan("insert", line)]) for line in ns.notes]
            )
            sd = SlideDiff(
                status="added",
                old_index=None,
                new_index=ns.index,
                new_title=ns.title,
                similarity=0.0,
                text_diffs=[TextLineDiff(kind="insert", new_text=line, spans=[InlineSpan("insert", line)]) for line in body],
                smartart_diffs=[
                    TextLineDiff(kind="insert", new_text=item, spans=[InlineSpan("insert", item)])
                    for item in ns.smartart_items
                ],
                table_diffs=[
                    TableDiff(
                        kind="added",
                        name=t.name,
                        new_shape=(t.num_rows, t.num_cols),
                        rows=[TableRowDiff(kind="added", new_row_index=r + 1, new_cells=row) for r, row in enumerate(t.rows)],
                    )
                    for t in ns.tables
                ],
                chart_diffs=[ChartDiff(kind="added", title=c.title, new_type=c.chart_type) for c in ns.charts],
                notes_diffs=notes_d,
                comment_changes=[]
                if opts.ignore_comments
                else [CommentChange(kind="added", author=c.author, date=c.date, text=c.text) for c in ns.comments],
                media_changes=[]
                if opts.ignore_media
                else [MediaChange(kind="added", filename=m.filename, detail=_fmt_media_info(m), new_sha256=m.sha256) for m in ns.media],
            )
            summary.added += 1
            _record_category_counts(sd)
            slide_diffs.append(sd)
            continue

        if al.new_index is None and al.old_index is not None:
            os_slide = old_pres.slides[al.old_index]
            body = _non_title_paragraphs(os_slide)
            notes_d = (
                []
                if opts.ignore_notes
                else [TextLineDiff(kind="delete", old_text=line, spans=[InlineSpan("delete", line)]) for line in os_slide.notes]
            )
            sd = SlideDiff(
                status="removed",
                old_index=os_slide.index,
                new_index=None,
                old_title=os_slide.title,
                similarity=0.0,
                text_diffs=[TextLineDiff(kind="delete", old_text=line, spans=[InlineSpan("delete", line)]) for line in body],
                smartart_diffs=[
                    TextLineDiff(kind="delete", old_text=item, spans=[InlineSpan("delete", item)])
                    for item in os_slide.smartart_items
                ],
                table_diffs=[
                    TableDiff(
                        kind="removed",
                        name=t.name,
                        old_shape=(t.num_rows, t.num_cols),
                        rows=[TableRowDiff(kind="removed", old_row_index=r + 1, old_cells=row) for r, row in enumerate(t.rows)],
                    )
                    for t in os_slide.tables
                ],
                chart_diffs=[ChartDiff(kind="removed", title=c.title, old_type=c.chart_type) for c in os_slide.charts],
                notes_diffs=notes_d,
                comment_changes=[]
                if opts.ignore_comments
                else [CommentChange(kind="removed", author=c.author, date=c.date, text=c.text) for c in os_slide.comments],
                media_changes=[]
                if opts.ignore_media
                else [MediaChange(kind="removed", filename=m.filename, detail=_fmt_media_info(m), old_sha256=m.sha256) for m in os_slide.media],
            )
            summary.removed += 1
            _record_category_counts(sd)
            slide_diffs.append(sd)
            continue

        assert al.old_index is not None and al.new_index is not None
        os_slide = old_pres.slides[al.old_index]
        ns_slide = new_pres.slides[al.new_index]

        # Title diff
        title_diff: TextLineDiff | None = None
        if _normalize_text(os_slide.title, opts) != _normalize_text(ns_slide.title, opts):
            title_diff = TextLineDiff(
                kind="replace",
                old_text=os_slide.title,
                new_text=ns_slide.title,
                spans=compute_inline_spans(os_slide.title, ns_slide.title, opts),
            )

        text_diffs = diff_line_list(_non_title_paragraphs(os_slide), _non_title_paragraphs(ns_slide), opts)
        smartart_diffs = diff_line_list(os_slide.smartart_items, ns_slide.smartart_items, opts)
        table_diffs = _diff_tables(os_slide.tables, ns_slide.tables, opts)
        chart_diffs = _diff_charts(os_slide.charts, ns_slide.charts, opts)
        notes_diffs = [] if opts.ignore_notes else diff_line_list(os_slide.notes, ns_slide.notes, opts)
        comment_changes = _diff_comments(os_slide.comments, ns_slide.comments, opts)
        media_changes = _diff_media(os_slide.media, ns_slide.media, opts)

        meta_changes: list[str] = []
        if os_slide.hidden != ns_slide.hidden:
            meta_changes.append(
                "Slide visibility: Visible -> Hidden" if ns_slide.hidden else "Slide visibility: Hidden -> Visible"
            )
        if (
            not opts.ignore_metadata
            and os_slide.layout_name != ns_slide.layout_name
            and (os_slide.layout_name or ns_slide.layout_name)
        ):
            meta_changes.append(
                f"Layout: '{os_slide.layout_name or '(none)'}' -> '{ns_slide.layout_name or '(none)'}'"
            )
        if os_slide.section_name != ns_slide.section_name and (os_slide.section_name or ns_slide.section_name):
            meta_changes.append(
                f"Section: '{os_slide.section_name or '(none)'}' -> '{ns_slide.section_name or '(none)'}'"
            )

        sd = SlideDiff(
            status="unchanged",
            old_index=os_slide.index,
            new_index=ns_slide.index,
            old_title=os_slide.title,
            new_title=ns_slide.title,
            similarity=al.similarity,
            title_diff=title_diff,
            text_diffs=text_diffs,
            smartart_diffs=smartart_diffs,
            table_diffs=table_diffs,
            chart_diffs=chart_diffs,
            notes_diffs=notes_diffs,
            comment_changes=comment_changes,
            media_changes=media_changes,
            metadata_changes=meta_changes,
        )

        changed = sd.has_semantic_changes
        if al.moved and changed:
            sd.status = "moved_modified"
            summary.moved_modified += 1
        elif al.moved:
            sd.status = "moved"
            summary.moved += 1
        elif changed:
            sd.status = "modified"
            summary.modified += 1
        else:
            sd.status = "unchanged"
            summary.unchanged += 1

        _record_category_counts(sd)

        slide_diffs.append(sd)

    deck_meta_changes = _diff_deck_metadata(old_pres.metadata, new_pres.metadata, opts)
    return DeckDiff(
        old_path=old_pres.path,
        new_path=new_pres.path,
        old_metadata=old_pres.metadata,
        new_metadata=new_pres.metadata,
        deck_metadata_changes=deck_meta_changes,
        slides=slide_diffs,
        summary=summary,
    )


def diff_pptx_files(
    old_path: str,
    new_path: str,
    options: DiffOptions | None = None,
) -> DeckDiff:
    """Convenience helper: parse two .pptx files and diff them."""
    old_pres = parse_pptx(old_path)
    new_pres = parse_pptx(new_path)
    return diff_presentations(old_pres, new_pres, options=options)
