"""Reorder-aware slide alignment using exact fingerprints, Hungarian matching, and LIS move detection."""

from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass

from slidediff.models import SlideData

# CJK Unified Ideographs, Hiragana, Katakana, Hangul, or alphanumeric words
_TOKEN_RE = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\u3040-\u30ff\uac00-\ud7af]|[A-Za-z0-9_]+(?:[.'-][A-Za-z0-9_]+)*"
)


@dataclass
class SlideAlignment:
    """Single alignment entry between old and new presentation slides."""

    old_index: int | None  # 0-based index into old_slides
    new_index: int | None  # 0-based index into new_slides
    similarity: float
    moved: bool = False


def tokenize_semantic(text: str) -> list[str]:
    """CJK-aware semantic tokenizer for similarity and alignment."""
    return [m.group(0).lower() for m in _TOKEN_RE.finditer(text)]


def _slide_body_text(slide: SlideData) -> str:
    parts: list[str] = []
    if slide.title:
        parts.append(slide.title)
    parts.extend(slide.all_paragraphs)
    parts.extend(slide.smartart_items)
    for tbl in slide.tables:
        for row in tbl.rows:
            parts.append(" | ".join(row))
    for ch in slide.charts:
        parts.append(ch.title)
        for ser in ch.series:
            parts.append(f"{ser.name}: " + ", ".join(ser.values))
    return "\n".join(p for p in parts if p)


def slide_exact_fingerprint(slide: SlideData, *, ignore_notes: bool = False, ignore_media: bool = False) -> str:
    """Deterministic SHA-256 fingerprint for exact slide equality detection."""
    h = hashlib.sha256()
    h.update(f"title:{slide.title}\n".encode("utf-8"))
    h.update(f"hidden:{slide.hidden}\n".encode("utf-8"))
    for p in slide.all_paragraphs:
        h.update(f"p:{p}\n".encode("utf-8"))
    for sa in slide.smartart_items:
        h.update(f"sa:{sa}\n".encode("utf-8"))
    for tbl in slide.tables:
        h.update(f"tbl:{tbl.name}\n".encode("utf-8"))
        for row in tbl.rows:
            h.update(("r:" + "\x1f".join(row) + "\n").encode("utf-8"))
    for ch in slide.charts:
        h.update(f"ch:{ch.title}|{ch.chart_type}\n".encode("utf-8"))
        for ser in ch.series:
            h.update(f"ser:{ser.name}|{'|'.join(ser.categories)}|{'|'.join(ser.values)}\n".encode("utf-8"))
    if not ignore_notes:
        h.update(f"notes:{slide.notes_text}\n".encode("utf-8"))
    if not ignore_media:
        for m in slide.media:
            h.update(f"m:{m.sha256}\n".encode("utf-8"))
    return h.hexdigest()


def _dice_similarity(a: list[str], b: list[str]) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    sa = set(a)
    sb = set(b)
    inter = len(sa & sb)
    return (2.0 * inter) / (len(sa) + len(sb))


def compute_slide_similarity(
    old_slide: SlideData,
    new_slide: SlideData,
    old_pos_norm: float,
    new_pos_norm: float,
) -> float:
    """Compute multi-signal similarity score in [0.0, 1.0] between two slides."""
    old_title_toks = tokenize_semantic(old_slide.title)
    new_title_toks = tokenize_semantic(new_slide.title)

    old_body = _slide_body_text(old_slide)
    new_body = _slide_body_text(new_slide)
    old_body_toks = tokenize_semantic(old_body)
    new_body_toks = tokenize_semantic(new_body)

    old_notes_toks = tokenize_semantic(old_slide.notes_text)
    new_notes_toks = tokenize_semantic(new_slide.notes_text)

    old_media = {m.sha256 for m in old_slide.media}
    new_media = {m.sha256 for m in new_slide.media}

    weighted_sum = 0.0
    weight_total = 0.0

    # Title signal
    if old_title_toks or new_title_toks:
        title_sim = _dice_similarity(old_title_toks, new_title_toks)
        if old_slide.title.strip().lower() == new_slide.title.strip().lower() and old_slide.title.strip():
            title_sim = 1.0
        weighted_sum += 2.5 * title_sim
        weight_total += 2.5

    # Body + tables + charts + SmartArt signal
    if old_body_toks or new_body_toks:
        dice = _dice_similarity(old_body_toks, new_body_toks)
        seq = difflib.SequenceMatcher(None, old_body_toks[:400], new_body_toks[:400]).ratio()
        body_sim = 0.6 * dice + 0.4 * seq
        weighted_sum += 4.0 * body_sim
        weight_total += 4.0

    # Media hash overlap signal (crucial for image-heavy slides with little text)
    if old_media or new_media:
        union = len(old_media | new_media)
        media_sim = len(old_media & new_media) / union if union else 0.0
        media_weight = 3.5 if not old_body_toks and not new_body_toks else 1.5
        weighted_sum += media_weight * media_sim
        weight_total += media_weight

    # Notes signal (secondary weight)
    if old_notes_toks or new_notes_toks:
        notes_sim = _dice_similarity(old_notes_toks, new_notes_toks)
        weighted_sum += 1.0 * notes_sim
        weight_total += 1.0

    if weight_total == 0.0:
        # Both slides are completely blank
        base_score = 1.0
    else:
        base_score = weighted_sum / weight_total

    # Tiny positional tie-breaker (max +0.02) to keep duplicate/similar slides stable
    pos_bonus = 0.02 * (1.0 - abs(old_pos_norm - new_pos_norm))
    return min(1.0, base_score + pos_bonus)


def _hungarian_max_weight(weights: list[list[float]]) -> list[tuple[int, int]]:
    """Exact Kuhn-Munkres (Hungarian) algorithm for maximum-weight bipartite matching."""
    n_rows = len(weights)
    if n_rows == 0:
        return []
    n_cols = len(weights[0])
    if n_cols == 0:
        return []

    transposed = False
    if n_rows > n_cols:
        weights = [[weights[r][c] for r in range(n_rows)] for c in range(n_cols)]
        n_rows, n_cols = n_cols, n_rows
        transposed = True

    # Convert to minimization problem with non-negative costs
    max_w = max(max(row) for row in weights)
    cost = [[max_w - w for w in row] for row in weights]

    u = [0.0] * (n_rows + 1)
    v = [0.0] * (n_cols + 1)
    p = [0] * (n_cols + 1)
    way = [0] * (n_cols + 1)

    for i in range(1, n_rows + 1):
        p[0] = i
        j0 = 0
        minv = [float("inf")] * (n_cols + 1)
        used = [False] * (n_cols + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = float("inf")
            j1 = 0
            row_cost = cost[i0 - 1]
            for j in range(1, n_cols + 1):
                if not used[j]:
                    cur = row_cost[j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(n_cols + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: list[tuple[int, int]] = []
    for j in range(1, n_cols + 1):
        if p[j] > 0:
            r, c = p[j] - 1, j - 1
            if transposed:
                pairs.append((c, r))
            else:
                pairs.append((r, c))
    return pairs


def _lis_indices(seq: list[int]) -> set[int]:
    """Return the set of values participating in a Longest Increasing Subsequence."""
    if not seq:
        return set()
    n = len(seq)
    dp = [1] * n
    prev = [-1] * n
    best_len = 0
    best_end = 0
    for i in range(n):
        for j in range(i):
            if seq[j] < seq[i] and dp[j] + 1 > dp[i]:
                dp[i] = dp[j] + 1
                prev[i] = j
        if dp[i] > best_len:
            best_len = dp[i]
            best_end = i

    in_lis: set[int] = set()
    cur = best_end
    while cur != -1:
        in_lis.add(seq[cur])
        cur = prev[cur]
    return in_lis


def align_slides(
    old_slides: list[SlideData],
    new_slides: list[SlideData],
    *,
    similarity_threshold: float = 0.35,
    ignore_notes: bool = False,
    ignore_media: bool = False,
) -> list[SlideAlignment]:
    """Align old and new slide sequences, accurately identifying inserts, deletes, and moves."""
    n_old = len(old_slides)
    n_new = len(new_slides)
    if n_old == 0 and n_new == 0:
        return []
    if n_old == 0:
        return [SlideAlignment(old_index=None, new_index=j, similarity=0.0) for j in range(n_new)]
    if n_new == 0:
        return [SlideAlignment(old_index=i, new_index=None, similarity=0.0) for i in range(n_old)]

    matched_old: set[int] = set()
    matched_new: set[int] = set()
    pairs: list[tuple[int, int, float]] = []

    # Stage 1: Order-preserving exact match via SequenceMatcher on exact slide fingerprints
    old_fps = [slide_exact_fingerprint(s, ignore_notes=ignore_notes, ignore_media=ignore_media) for s in old_slides]
    new_fps = [slide_exact_fingerprint(s, ignore_notes=ignore_notes, ignore_media=ignore_media) for s in new_slides]

    sm = difflib.SequenceMatcher(None, old_fps, new_fps, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                oi = i1 + offset
                nj = j1 + offset
                matched_old.add(oi)
                matched_new.add(nj)
                pairs.append((oi, nj, 1.0))

    # Stage 1b: Moved exact matches (identical content at a different position)
    fp_to_new: dict[str, list[int]] = {}
    for nj in range(n_new):
        if nj not in matched_new:
            fp_to_new.setdefault(new_fps[nj], []).append(nj)
    for oi in range(n_old):
        if oi in matched_old:
            continue
        candidates = fp_to_new.get(old_fps[oi])
        if candidates:
            nj = candidates.pop(0)
            matched_old.add(oi)
            matched_new.add(nj)
            pairs.append((oi, nj, 1.0))

    # Stage 2: Optimal similarity pairing for remaining unmatched slides
    rem_old = [i for i in range(n_old) if i not in matched_old]
    rem_new = [j for j in range(n_new) if j not in matched_new]

    if rem_old and rem_new:
        denom_old = max(1, n_old - 1)
        denom_new = max(1, n_new - 1)
        weight_matrix: list[list[float]] = []
        for oi in rem_old:
            row: list[float] = []
            for nj in rem_new:
                sim = compute_slide_similarity(
                    old_slides[oi],
                    new_slides[nj],
                    oi / denom_old,
                    nj / denom_new,
                )
                row.append(sim)
            weight_matrix.append(row)

        if len(rem_old) <= 150 and len(rem_new) <= 150:
            raw_matches = _hungarian_max_weight(weight_matrix)
        else:
            # Fast greedy fallback for huge decks (>150 unmatched slides)
            scored = [
                (weight_matrix[r][c], r, c)
                for r in range(len(rem_old))
                for c in range(len(rem_new))
                if weight_matrix[r][c] >= similarity_threshold
            ]
            scored.sort(reverse=True)
            used_r: set[int] = set()
            used_c: set[int] = set()
            raw_matches = []
            for _, r, c in scored:
                if r not in used_r and c not in used_c:
                    used_r.add(r)
                    used_c.add(c)
                    raw_matches.append((r, c))

        for r, c in raw_matches:
            sim = weight_matrix[r][c]
            if sim >= similarity_threshold:
                oi = rem_old[r]
                nj = rem_new[c]
                matched_old.add(oi)
                matched_new.add(nj)
                pairs.append((oi, nj, round(sim, 4)))

    # Stage 3: Move detection via LIS on old_index ordered by new_index
    pairs.sort(key=lambda t: t[1])
    old_order = [oi for oi, _, _ in pairs]
    in_lis = _lis_indices(old_order)

    # Build final display sequence anchored to new presentation order,
    # interleaving removed old slides near their original predecessor.
    new_to_alignment: dict[int, SlideAlignment] = {}
    old_to_new: dict[int, int] = {}
    for oi, nj, sim in pairs:
        moved = oi not in in_lis
        new_to_alignment[nj] = SlideAlignment(
            old_index=oi,
            new_index=nj,
            similarity=sim,
            moved=moved,
        )
        old_to_new[oi] = nj

    # Map each removed old slide to the new_index slot it should appear before
    removed_before: dict[int, list[int]] = {}
    removed_tail: list[int] = []
    for oi in range(n_old):
        if oi in matched_old:
            continue
        # Place right after the last preceding matched old slide (or at top)
        anchor_new = None
        for prev_oi in range(oi - 1, -1, -1):
            if prev_oi in old_to_new and prev_oi in in_lis:
                anchor_new = old_to_new[prev_oi] + 1
                break
        if anchor_new is None:
            # Check next matched slide
            for next_oi in range(oi + 1, n_old):
                if next_oi in old_to_new and next_oi in in_lis:
                    anchor_new = old_to_new[next_oi]
                    break
        if anchor_new is None or anchor_new >= n_new:
            removed_tail.append(oi)
        else:
            removed_before.setdefault(anchor_new, []).append(oi)

    result: list[SlideAlignment] = []
    for nj in range(n_new):
        for rem_oi in removed_before.get(nj, []):
            result.append(SlideAlignment(old_index=rem_oi, new_index=None, similarity=0.0))
        if nj in new_to_alignment:
            result.append(new_to_alignment[nj])
        else:
            result.append(SlideAlignment(old_index=None, new_index=nj, similarity=0.0))
    for rem_oi in removed_tail:
        result.append(SlideAlignment(old_index=rem_oi, new_index=None, similarity=0.0))

    return result
