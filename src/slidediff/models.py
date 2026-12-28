"""Typed data structures for OOXML presentations, alignments, and diffs."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Paragraph:
    """A single paragraph inside a text shape or note."""

    text: str
    level: int = 0
    links: list[str] = field(default_factory=list)


@dataclass
class TextBlock:
    """A text-bearing shape on a slide."""

    name: str
    role: str  # "title" | "subtitle" | "body" | "shape"
    paragraphs: list[Paragraph] = field(default_factory=list)
    bbox: tuple[int, int, int, int] | None = None  # (x, y, cx, cy) in EMU

    @property
    def plain_text(self) -> str:
        return "\n".join(p.text for p in self.paragraphs if p.text)


@dataclass
class TableData:
    """Extracted table matrix on a slide."""

    name: str
    rows: list[list[str]] = field(default_factory=list)

    @property
    def num_rows(self) -> int:
        return len(self.rows)

    @property
    def num_cols(self) -> int:
        return max((len(r) for r in self.rows), default=0)


@dataclass
class ChartSeries:
    """A single data series inside an embedded OOXML chart."""

    name: str
    categories: list[str] = field(default_factory=list)
    values: list[str] = field(default_factory=list)


@dataclass
class ChartData:
    """Extracted embedded chart structure and cached data values."""

    part_path: str
    title: str
    chart_type: str
    series: list[ChartSeries] = field(default_factory=list)


@dataclass
class CommentItem:
    """A classic or modern threaded slide comment."""

    author: str
    date: str
    text: str


@dataclass
class MediaItem:
    """An image, audio, or video asset referenced by a slide."""

    filename: str
    part_path: str
    kind: str  # "image" | "media" | "video" | "audio"
    sha256: str
    size_bytes: int
    width: int | None = None
    height: int | None = None


@dataclass
class SlideData:
    """Complete semantic snapshot of a single slide."""

    index: int  # 1-based presentation order
    part_path: str
    slide_id: str
    title: str
    hidden: bool = False
    layout_name: str = ""
    section_name: str = ""
    text_blocks: list[TextBlock] = field(default_factory=list)
    tables: list[TableData] = field(default_factory=list)
    charts: list[ChartData] = field(default_factory=list)
    smartart_items: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    comments: list[CommentItem] = field(default_factory=list)
    media: list[MediaItem] = field(default_factory=list)

    @property
    def all_paragraphs(self) -> list[str]:
        out: list[str] = []
        for blk in self.text_blocks:
            for p in blk.paragraphs:
                if p.text.strip():
                    prefix = "  " * p.level if p.level > 0 else ""
                    out.append(f"{prefix}{p.text}")
        return out

    @property
    def notes_text(self) -> str:
        return "\n".join(self.notes).strip()


@dataclass
class DeckMetadata:
    """Presentation-level document metadata and dimensions."""

    title: str = ""
    author: str = ""
    last_modified_by: str = ""
    created: str = ""
    modified: str = ""
    revision: str = ""
    application: str = ""
    slide_width_emu: int | None = None
    slide_height_emu: int | None = None


@dataclass
class PresentationData:
    """Complete extracted presentation."""

    path: str
    metadata: DeckMetadata
    slides: list[SlideData] = field(default_factory=list)


@dataclass
class InlineSpan:
    """Token-level inline diff span."""

    tag: str  # "equal" | "delete" | "insert"
    text: str


@dataclass
class TextLineDiff:
    """Line/paragraph-level diff entry with inline token spans."""

    kind: str  # "equal" | "replace" | "delete" | "insert"
    old_text: str = ""
    new_text: str = ""
    spans: list[InlineSpan] = field(default_factory=list)


@dataclass
class TableCellChange:
    """Single cell edit inside a matched table row."""

    row: int  # 1-based display row
    col: int  # 1-based display col
    old_value: str
    new_value: str
    spans: list[InlineSpan] = field(default_factory=list)


@dataclass
class TableRowDiff:
    """Row-level table diff entry."""

    kind: str  # "equal" | "modified" | "added" | "removed"
    old_row_index: int | None = None
    new_row_index: int | None = None
    old_cells: list[str] = field(default_factory=list)
    new_cells: list[str] = field(default_factory=list)
    cell_changes: list[TableCellChange] = field(default_factory=list)


@dataclass
class TableDiff:
    """Structured diff of a single table pair (or added/removed table)."""

    kind: str  # "modified" | "added" | "removed"
    name: str
    old_shape: tuple[int, int] | None = None
    new_shape: tuple[int, int] | None = None
    rows: list[TableRowDiff] = field(default_factory=list)


@dataclass
class ChartValueChange:
    """Numeric or string value change in an embedded chart series."""

    series_name: str
    category: str
    old_value: str
    new_value: str
    delta: float | None = None
    pct_change: float | None = None


@dataclass
class ChartDiff:
    """Structured diff of an embedded chart."""

    kind: str  # "modified" | "added" | "removed"
    title: str
    old_type: str = ""
    new_type: str = ""
    added_series: list[str] = field(default_factory=list)
    removed_series: list[str] = field(default_factory=list)
    value_changes: list[ChartValueChange] = field(default_factory=list)


@dataclass
class MediaChange:
    """Image/media change on a slide."""

    kind: str  # "added" | "removed" | "replaced"
    filename: str
    detail: str
    old_sha256: str = ""
    new_sha256: str = ""


@dataclass
class CommentChange:
    """Reviewer comment addition, removal, or edit."""

    kind: str  # "added" | "removed"
    author: str
    date: str
    text: str


@dataclass
class VisualDiffResult:
    """Optional pixel-level rendered visual diff for a slide pair."""

    available: bool = False
    diff_ratio: float = 0.0  # 0.0..1.0 fraction of pixels changed
    changed_pixels: int = 0
    total_pixels: int = 0
    old_image_b64: str = ""
    new_image_b64: str = ""
    diff_image_b64: str = ""
    mime_type: str = "image/png"


@dataclass
class SlideDiff:
    """Complete semantic + optional visual diff for one aligned slide pair."""

    status: str  # "unchanged" | "modified" | "added" | "removed" | "moved" | "moved_modified"
    old_index: int | None
    new_index: int | None
    old_title: str = ""
    new_title: str = ""
    similarity: float = 1.0
    title_diff: TextLineDiff | None = None
    text_diffs: list[TextLineDiff] = field(default_factory=list)
    smartart_diffs: list[TextLineDiff] = field(default_factory=list)
    table_diffs: list[TableDiff] = field(default_factory=list)
    chart_diffs: list[ChartDiff] = field(default_factory=list)
    notes_diffs: list[TextLineDiff] = field(default_factory=list)
    comment_changes: list[CommentChange] = field(default_factory=list)
    media_changes: list[MediaChange] = field(default_factory=list)
    metadata_changes: list[str] = field(default_factory=list)
    visual: VisualDiffResult | None = None

    @property
    def has_semantic_changes(self) -> bool:
        return bool(
            self.title_diff
            or any(d.kind != "equal" for d in self.text_diffs)
            or any(d.kind != "equal" for d in self.smartart_diffs)
            or self.table_diffs
            or self.chart_diffs
            or any(d.kind != "equal" for d in self.notes_diffs)
            or self.comment_changes
            or self.media_changes
            or self.metadata_changes
        )


@dataclass
class DiffSummary:
    """Aggregate statistics across the deck comparison."""

    old_slide_count: int = 0
    new_slide_count: int = 0
    unchanged: int = 0
    modified: int = 0
    added: int = 0
    removed: int = 0
    moved: int = 0
    moved_modified: int = 0
    notes_changed_slides: int = 0
    tables_changed_slides: int = 0
    charts_changed_slides: int = 0
    data_changed_slides: int = 0
    comments_changed_slides: int = 0
    media_changed_slides: int = 0
    visual_changed_slides: int = 0

    @property
    def total_changed(self) -> int:
        return self.modified + self.added + self.removed + self.moved + self.moved_modified


@dataclass
class DeckDiff:
    """Top-level diff report object."""

    old_path: str
    new_path: str
    old_metadata: DeckMetadata
    new_metadata: DeckMetadata
    deck_metadata_changes: list[str] = field(default_factory=list)
    slides: list[SlideDiff] = field(default_factory=list)
    summary: DiffSummary = field(default_factory=DiffSummary)
    visual_enabled: bool = False
    visual_warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
