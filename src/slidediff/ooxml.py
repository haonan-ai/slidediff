"""Zero-dependency ISO/IEC 29500 OOXML (.pptx) parser."""

from __future__ import annotations

import hashlib
import posixpath
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

from slidediff.models import (
    ChartData,
    ChartSeries,
    CommentItem,
    DeckMetadata,
    MediaItem,
    Paragraph,
    PresentationData,
    SlideData,
    TableData,
    TextBlock,
)

OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_XML_PART_BYTES = 64 * 1024 * 1024

CHART_EX_LAYOUT_LABELS = {
    "waterfall": "Waterfall Chart",
    "funnel": "Funnel Chart",
    "treemap": "Treemap Chart",
    "sunburst": "Sunburst Chart",
    "boxWhisker": "Box & Whisker Chart",
    "histogram": "Histogram Chart",
    "paretoLine": "Pareto Chart",
    "regionMap": "Map Chart",
    "clusteredColumn": "Clustered Column Chart",
}

CHART_TYPE_TAGS = {
    "barChart": "Bar Chart",
    "bar3DChart": "3D Bar Chart",
    "lineChart": "Line Chart",
    "line3DChart": "3D Line Chart",
    "pieChart": "Pie Chart",
    "pie3DChart": "3D Pie Chart",
    "doughnutChart": "Doughnut Chart",
    "areaChart": "Area Chart",
    "area3DChart": "3D Area Chart",
    "scatterChart": "Scatter Chart",
    "bubbleChart": "Bubble Chart",
    "radarChart": "Radar Chart",
    "surfaceChart": "Surface Chart",
    "surface3DChart": "3D Surface Chart",
    "stockChart": "Stock Chart",
    "ofPieChart": "Pie-of-Pie Chart",
}


class PptxParseError(ValueError):
    """Raised when an input file cannot be parsed as a valid .pptx presentation."""


def _local(tag: str) -> str:
    """Strip XML namespace URI from an ElementTree tag."""
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _attr_local(elem: ET.Element, name: str, default: str = "") -> str:
    """Fetch an attribute matching its local name regardless of namespace prefix."""
    if name in elem.attrib:
        return elem.attrib[name]
    for k, v in elem.attrib.items():
        if _local(k) == name:
            return v
    return default


def _iter_children_resolved(elem: ET.Element) -> list[ET.Element]:
    """Return direct children while resolving <mc:AlternateContent> without duplication."""
    resolved: list[ET.Element] = []
    for child in elem:
        if _local(child.tag) == "AlternateContent":
            choice = None
            fallback = None
            for sub in child:
                lname = _local(sub.tag)
                if lname == "Choice" and choice is None:
                    choice = sub
                elif lname == "Fallback" and fallback is None:
                    fallback = sub
            chosen = choice if choice is not None else fallback
            if chosen is not None:
                resolved.extend(_iter_children_resolved(chosen))
        else:
            resolved.append(child)
    return resolved


def _find_first(elem: ET.Element, local_name: str) -> ET.Element | None:
    for child in _iter_children_resolved(elem):
        if _local(child.tag) == local_name:
            return child
    return None


def _iter_descendants_resolved(elem: ET.Element, target_local: str) -> list[ET.Element]:
    """Depth-first search for elements by local name, safely resolving AlternateContent."""
    matches: list[ET.Element] = []
    stack = list(reversed(_iter_children_resolved(elem)))
    while stack:
        node = stack.pop()
        if _local(node.tag) == target_local:
            matches.append(node)
        children = _iter_children_resolved(node)
        stack.extend(reversed(children))
    return matches


def _resolve_target(base_part: str, target: str) -> str:
    """Resolve an OOXML relationship target relative to a package part path."""
    if target.startswith("/"):
        return target.lstrip("/")
    base_dir = posixpath.dirname(base_part)
    joined = posixpath.normpath(posixpath.join(base_dir, target))
    return joined.lstrip("/")


def _rels_path_for(part_path: str) -> str:
    """Return the OPC .rels path corresponding to a package part."""
    base_dir = posixpath.dirname(part_path)
    filename = posixpath.basename(part_path)
    if base_dir:
        return f"{base_dir}/_rels/{filename}.rels"
    return f"_rels/{filename}.rels"


def _read_xml(zf: zipfile.ZipFile, part_path: str) -> ET.Element | None:
    try:
        info = zf.getinfo(part_path)
    except KeyError:
        return None
    if info.file_size > MAX_XML_PART_BYTES:
        raise PptxParseError(
            f"XML part '{part_path}' exceeds safety limit ({info.file_size} > {MAX_XML_PART_BYTES} bytes)."
        )
    raw = zf.read(part_path)
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise PptxParseError(f"Malformed XML in {part_path}: {exc}") from exc


def _parse_rels(zf: zipfile.ZipFile, part_path: str) -> dict[str, tuple[str, str, str]]:
    """Parse an OPC .rels file into {rId: (rel_type_suffix, resolved_target, target_mode)}."""
    rels_xml = _read_xml(zf, _rels_path_for(part_path))
    if rels_xml is None:
        return {}
    result: dict[str, tuple[str, str, str]] = {}
    for rel in rels_xml:
        if _local(rel.tag) != "Relationship":
            continue
        rid = rel.attrib.get("Id", "")
        rtype = rel.attrib.get("Type", "")
        target = rel.attrib.get("Target", "")
        mode = rel.attrib.get("TargetMode", "")
        if not rid or not target:
            continue
        type_suffix = rtype.rsplit("/", 1)[-1] if "/" in rtype else rtype
        resolved = target if mode.lower() == "external" else _resolve_target(part_path, target)
        result[rid] = (type_suffix, resolved, mode)
    return result


def _probe_image_dimensions(data: bytes) -> tuple[int, int] | None:
    """Pure-stdlib image dimension probe for PNG, JPEG, GIF, and WebP."""
    if len(data) < 24:
        return None
    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        w, h = struct.unpack(">II", data[16:24])
        return (w, h)
    # GIF
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return (w, h)
    # WebP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return (w, h)
        if chunk == b"VP8 " and len(data) >= 30:
            w = struct.unpack("<H", data[26:28])[0] & 0x3FFF
            h = struct.unpack("<H", data[28:30])[0] & 0x3FFF
            return (w, h)
        if chunk == b"VP8L" and len(data) >= 25:
            bits = struct.unpack("<I", data[21:25])[0]
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return (w, h)
    # JPEG
    if data[:2] == b"\xff\xd8":
        i = 2
        n = len(data)
        while i + 4 < n:
            if data[i] != 0xFF:
                i += 1
                continue
            while i < n and data[i] == 0xFF:
                i += 1
            if i >= n:
                break
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9, 0x01) or (0xD0 <= marker <= 0xD7):
                continue
            if i + 2 > n:
                break
            seg_len = struct.unpack(">H", data[i : i + 2])[0]
            if marker in (
                0xC0,
                0xC1,
                0xC2,
                0xC3,
                0xC5,
                0xC6,
                0xC7,
                0xC9,
                0xCA,
                0xCB,
                0xCD,
                0xCE,
                0xCF,
            ):
                if i + 7 <= n:
                    h, w = struct.unpack(">HH", data[i + 3 : i + 7])
                    return (w, h)
                break
            if seg_len < 2:
                break
            i += seg_len
    return None


def _extract_omml_text(elem: ET.Element) -> str:
    """Recursively render Office Math Markup Language (<m:oMath>) into readable linear math text."""
    lname = _local(elem.tag)
    if lname == "t":
        return elem.text or ""
    if lname == "sSup":
        e_node = _find_first(elem, "e")
        sup_node = _find_first(elem, "sup")
        base = _extract_omml_text(e_node) if e_node is not None else ""
        sup = _extract_omml_text(sup_node) if sup_node is not None else ""
        return f"{base}^{sup}" if len(sup) <= 1 else f"{base}^{{{sup}}}"
    if lname == "sSub":
        e_node = _find_first(elem, "e")
        sub_node = _find_first(elem, "sub")
        base = _extract_omml_text(e_node) if e_node is not None else ""
        sub = _extract_omml_text(sub_node) if sub_node is not None else ""
        return f"{base}_{sub}" if len(sub) <= 1 else f"{base}_{{{sub}}}"
    if lname == "sSubSup":
        e_node = _find_first(elem, "e")
        sub_node = _find_first(elem, "sub")
        sup_node = _find_first(elem, "sup")
        base = _extract_omml_text(e_node) if e_node is not None else ""
        sub = _extract_omml_text(sub_node) if sub_node is not None else ""
        sup = _extract_omml_text(sup_node) if sup_node is not None else ""
        return f"{base}_{{{sub}}}^{{{sup}}}"
    if lname == "f":
        num_node = _find_first(elem, "num")
        den_node = _find_first(elem, "den")
        num = _extract_omml_text(num_node) if num_node is not None else ""
        den = _extract_omml_text(den_node) if den_node is not None else ""
        return f"({num})/({den})"
    if lname == "rad":
        deg_node = _find_first(elem, "deg")
        e_node = _find_first(elem, "e")
        deg = _extract_omml_text(deg_node).strip() if deg_node is not None else ""
        radicand = _extract_omml_text(e_node) if e_node is not None else ""
        return f"root({deg}, {radicand})" if deg else f"sqrt({radicand})"
    return "".join(_extract_omml_text(c) for c in _iter_children_resolved(elem))


_SUPERSCRIPT_MAP = str.maketrans("0123456789+-=()", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾")
_SUBSCRIPT_MAP = str.maketrans("0123456789+-=()", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎")
_SUPERSCRIPT_CHARS = frozenset("0123456789+-=()")
_SUBSCRIPT_CHARS = frozenset("0123456789+-=()")


def _format_run_text(text: str, rpr: ET.Element | None) -> str:
    """Preserve semantically significant DrawingML run formatting (`baseline` sup/sub and `strike`)."""
    if not text or not text.strip() or rpr is None:
        return text

    out = text
    baseline_raw = _attr_local(rpr, "baseline", "")
    if baseline_raw:
        try:
            # Handle numeric thousandths of a percent (`30000`, `-25000`) and percentage form (`30%`)
            cleaned = baseline_raw.strip()
            baseline = float(cleaned[:-1]) * 1000.0 if cleaned.endswith("%") else float(cleaned)
        except ValueError:
            baseline = 0.0
        if baseline >= 10000.0:
            if all(ch in _SUPERSCRIPT_CHARS for ch in out):
                out = out.translate(_SUPERSCRIPT_MAP)
            else:
                out = f"^{{{out}}}"
        elif baseline <= -10000.0:
            if all(ch in _SUBSCRIPT_CHARS for ch in out):
                out = out.translate(_SUBSCRIPT_MAP)
            else:
                out = f"_{{{out}}}"

    strike = _attr_local(rpr, "strike", "").lower()
    if strike in ("sngstrike", "dblstrike"):
        out = f"~~{out}~~"
    return out


def _extract_ruby_text(ruby_elem: ET.Element) -> str:
    """Extract East Asian phonetic annotations (`<a:ruby>` -> `base(reading)`)."""
    base_parts: list[str] = []
    rt_parts: list[str] = []
    base_el = _find_first(ruby_elem, "rubyBase")
    if base_el is not None:
        for t in _iter_descendants_resolved(base_el, "t"):
            if t.text:
                base_parts.append(t.text)
    rt_el = _find_first(ruby_elem, "rt")
    if rt_el is not None:
        for t in _iter_descendants_resolved(rt_el, "t"):
            if t.text:
                rt_parts.append(t.text)
    base_txt = "".join(base_parts)
    rt_txt = "".join(rt_parts)
    if base_txt and rt_txt:
        return f"{base_txt}({rt_txt})"
    return base_txt or rt_txt


def _extract_paragraphs(
    tx_body: ET.Element,
    rels: dict[str, tuple[str, str, str]],
) -> list[Paragraph]:
    paragraphs: list[Paragraph] = []
    for child in _iter_children_resolved(tx_body):
        if _local(child.tag) != "p":
            continue
        level = 0
        parts: list[str] = []
        links: list[str] = []
        for pchild in _iter_children_resolved(child):
            lname = _local(pchild.tag)
            if lname == "pPr":
                lvl_raw = _attr_local(pchild, "lvl", "0")
                try:
                    level = max(0, int(lvl_raw))
                except ValueError:
                    level = 0
            elif lname in ("r", "fld"):
                # Inspect run properties for hyperlinks, superscript/subscript, and strikethrough
                rpr = _find_first(pchild, "rPr")
                if rpr is not None:
                    hlink = _find_first(rpr, "hlinkClick")
                    if hlink is not None:
                        rid = _attr_local(hlink, "id")
                        if rid and rid in rels:
                            _, target, _ = rels[rid]
                            if target and target not in links:
                                links.append(target)
                ruby_el = _find_first(pchild, "ruby")
                if ruby_el is not None:
                    ruby_txt = _extract_ruby_text(ruby_el)
                    if ruby_txt:
                        parts.append(_format_run_text(ruby_txt, rpr))
                else:
                    t_elem = _find_first(pchild, "t")
                    if t_elem is not None and t_elem.text:
                        parts.append(_format_run_text(t_elem.text, rpr))
            elif lname == "ruby":
                ruby_txt = _extract_ruby_text(pchild)
                if ruby_txt:
                    parts.append(ruby_txt)
            elif lname in ("m", "oMathPara", "oMath"):
                math_txt = _extract_omml_text(pchild).strip()
                if math_txt:
                    parts.append(math_txt)
            elif lname == "br":
                parts.append("\n")
        text = "".join(parts).replace("\r\n", "\n").replace("\r", "\n").strip()
        if text or links:
            paragraphs.append(Paragraph(text=text, level=level, links=links))
    return paragraphs


def _extract_bbox(shape_elem: ET.Element) -> tuple[int, int, int, int] | None:
    sp_pr = _find_first(shape_elem, "spPr")
    if sp_pr is None:
        return None
    xfrm = _find_first(sp_pr, "xfrm")
    if xfrm is None:
        return None
    off = _find_first(xfrm, "off")
    ext = _find_first(xfrm, "ext")
    if off is None or ext is None:
        return None
    try:
        return (
            int(_attr_local(off, "x", "0")),
            int(_attr_local(off, "y", "0")),
            int(_attr_local(ext, "cx", "0")),
            int(_attr_local(ext, "cy", "0")),
        )
    except ValueError:
        return None


def _extract_table(tbl_elem: ET.Element, name: str, rels: dict[str, tuple[str, str, str]]) -> TableData:
    rows: list[list[str]] = []
    for child in _iter_children_resolved(tbl_elem):
        if _local(child.tag) != "tr":
            continue
        row_cells: list[str] = []
        for tc in _iter_children_resolved(child):
            if _local(tc.tag) != "tc":
                continue
            tx = _find_first(tc, "txBody")
            if tx is not None:
                paras = _extract_paragraphs(tx, rels)
                cell_lines: list[str] = []
                for p in paras:
                    if p.text or p.links:
                        link_suffix = f" ({', '.join(p.links)})" if p.links else ""
                        cell_lines.append(f"{p.text}{link_suffix}".strip())
                cell_text = "\n".join(line for line in cell_lines if line).strip()
            else:
                cell_text = ""
            row_cells.append(cell_text)
        if row_cells:
            rows.append(row_cells)
    return TableData(name=name, rows=rows)


def _extract_text_from_pt_list(elem: ET.Element) -> list[str]:
    """Extract ordered text strings from OOXML chart <c:strCache>/<c:strLit>/<c:numCache>/<c:numLit>."""
    indexed: list[tuple[int, str]] = []
    for pt in _iter_descendants_resolved(elem, "pt"):
        idx_raw = _attr_local(pt, "idx", "0")
        try:
            idx = int(idx_raw)
        except ValueError:
            idx = len(indexed)
        v = _find_first(pt, "v")
        val = (v.text or "").strip() if v is not None else ""
        indexed.append((idx, val))
    if not indexed:
        return []
    indexed.sort(key=lambda item: item[0])
    max_idx = indexed[-1][0]
    if max_idx < 10000:
        out = [""] * (max_idx + 1)
        for idx, val in indexed:
            if 0 <= idx < len(out):
                out[idx] = val
        return out
    return [val for _, val in indexed]


def _extract_chart_ex_pts(dim_elem: ET.Element) -> list[str]:
    """Extract ordered points from Office 2016+ chartEx <cx:strDim> or <cx:numDim>."""
    indexed: list[tuple[int, str]] = []
    for pt in _iter_descendants_resolved(dim_elem, "pt"):
        idx_raw = _attr_local(pt, "idx", "0")
        try:
            idx = int(idx_raw)
        except ValueError:
            idx = len(indexed)
        v = _find_first(pt, "v")
        val = (v.text if v is not None and v.text else (pt.text or "")).strip()
        indexed.append((idx, val))
    if not indexed:
        return []
    indexed.sort(key=lambda item: item[0])
    max_idx = indexed[-1][0]
    if max_idx < 10000:
        out = [""] * (max_idx + 1)
        for idx, val in indexed:
            if 0 <= idx < len(out):
                out[idx] = val
        return out
    return [val for _, val in indexed]


def _extract_chart_ex(root: ET.Element, chart_path: str) -> ChartData | None:
    """Parse Office 2016/365 extended charts (<cx:chartSpace>: Waterfall, Funnel, Treemap, etc.)."""
    chart_elem = _find_first(root, "chart")
    if chart_elem is None:
        return None

    # Parse <cx:chartData><cx:data id="...">
    data_by_id: dict[str, tuple[list[str], list[str]]] = {}
    chart_data_elem = _find_first(root, "chartData")
    if chart_data_elem is not None:
        for data_node in _iter_children_resolved(chart_data_elem):
            if _local(data_node.tag) != "data":
                continue
            did = _attr_local(data_node, "id", "")
            cats: list[str] = []
            vals: list[str] = []
            for dim in _iter_children_resolved(data_node):
                dl = _local(dim.tag)
                if dl == "strDim" and not cats:
                    cats = _extract_chart_ex_pts(dim)
                elif dl == "numDim" and not vals:
                    vals = _extract_chart_ex_pts(dim)
            data_by_id[did] = (cats, vals)

    title_parts: list[str] = []
    title_elem = _find_first(chart_elem, "title")
    if title_elem is not None:
        for tag_name in ("t", "v"):
            for node in _iter_descendants_resolved(title_elem, tag_name):
                if node.text:
                    title_parts.append(node.text)
            if title_parts:
                break
    chart_title = "".join(title_parts).strip()

    chart_types: list[str] = []
    series_list: list[ChartSeries] = []
    for ser in _iter_descendants_resolved(chart_elem, "series"):
        layout_id = _attr_local(ser, "layoutId", "")
        label = CHART_EX_LAYOUT_LABELS.get(layout_id, layout_id or "Extended Chart")
        if label not in chart_types:
            chart_types.append(label)

        ser_name = ""
        tx = _find_first(ser, "tx")
        if tx is not None:
            for tag_name in ("v", "t"):
                nodes = _iter_descendants_resolved(tx, tag_name)
                if nodes:
                    ser_name = " ".join((n.text or "").strip() for n in nodes if n.text).strip()
                    if ser_name:
                        break
        if not ser_name:
            ser_name = f"Series {len(series_list) + 1}"

        data_id_node = _find_first(ser, "dataId")
        did = _attr_local(data_id_node, "val", "0") if data_id_node is not None else "0"
        cats, vals = data_by_id.get(did, ([], []))
        if not cats and vals:
            cats = [f"#{i + 1}" for i in range(len(vals))]
        series_list.append(ChartSeries(name=ser_name, categories=list(cats), values=list(vals)))

    chart_type_str = " + ".join(chart_types) if chart_types else "Extended Chart"
    return ChartData(
        part_path=chart_path,
        title=chart_title or posixpath.basename(chart_path),
        chart_type=chart_type_str,
        series=series_list,
    )


def _extract_chart(zf: zipfile.ZipFile, chart_path: str) -> ChartData | None:
    root = _read_xml(zf, chart_path)
    if root is None:
        return None
    if _local(root.tag) == "chartSpace" and "chartex" in root.tag.lower():
        return _extract_chart_ex(root, chart_path)
    if _find_first(root, "chartData") is not None:
        return _extract_chart_ex(root, chart_path)
    chart_elem = _find_first(root, "chart")
    if chart_elem is None:
        return None

    # Chart title
    title_parts: list[str] = []
    title_elem = _find_first(chart_elem, "title")
    if title_elem is not None:
        for t in _iter_descendants_resolved(title_elem, "t"):
            if t.text:
                title_parts.append(t.text)
        if not title_parts:
            for v in _iter_descendants_resolved(title_elem, "v"):
                if v.text:
                    title_parts.append(v.text)
    chart_title = "".join(title_parts).strip()

    plot_area = _find_first(chart_elem, "plotArea")
    if plot_area is None:
        return ChartData(part_path=chart_path, title=chart_title, chart_type="Chart", series=[])

    chart_types: list[str] = []
    series_list: list[ChartSeries] = []
    for node in _iter_children_resolved(plot_area):
        lname = _local(node.tag)
        if lname not in CHART_TYPE_TAGS:
            continue
        label = CHART_TYPE_TAGS[lname]
        if label not in chart_types:
            chart_types.append(label)
        for idx, ser in enumerate(_iter_children_resolved(node), start=1):
            if _local(ser.tag) != "ser":
                continue
            # Series name
            ser_name = ""
            tx = _find_first(ser, "tx")
            if tx is not None:
                v_nodes = _iter_descendants_resolved(tx, "v")
                if v_nodes:
                    ser_name = " ".join((vn.text or "").strip() for vn in v_nodes if vn.text).strip()
            if not ser_name:
                ser_name = f"Series {len(series_list) + 1}"

            # Categories (cat or xVal)
            cat_elem = _find_first(ser, "cat")
            if cat_elem is None:
                cat_elem = _find_first(ser, "xVal")
            categories = _extract_text_from_pt_list(cat_elem) if cat_elem is not None else []

            # Values (val or yVal)
            val_elem = _find_first(ser, "val")
            if val_elem is None:
                val_elem = _find_first(ser, "yVal")
            values = _extract_text_from_pt_list(val_elem) if val_elem is not None else []

            if not categories and values:
                categories = [f"#{i + 1}" for i in range(len(values))]
            series_list.append(ChartSeries(name=ser_name, categories=categories, values=values))

    chart_type_str = " + ".join(chart_types) if chart_types else "Chart"
    return ChartData(
        part_path=chart_path,
        title=chart_title or posixpath.basename(chart_path),
        chart_type=chart_type_str,
        series=series_list,
    )


def _extract_smartart(zf: zipfile.ZipFile, diagram_path: str) -> list[str]:
    root = _read_xml(zf, diagram_path)
    if root is None:
        return []
    items: list[str] = []
    seen: set[str] = set()
    for pt in _iter_descendants_resolved(root, "pt"):
        pt_type = _attr_local(pt, "type", "")
        if pt_type in ("doc", "pres", "parTrans", "sibTrans"):
            continue
        tx_nodes = _iter_descendants_resolved(pt, "t")
        text = "".join(t.text or "" for t in tx_nodes).strip()
        if text and text not in seen:
            seen.add(text)
            items.append(text)
    return items


def _extract_notes(zf: zipfile.ZipFile, notes_path: str) -> list[str]:
    root = _read_xml(zf, notes_path)
    if root is None:
        return []
    rels = _parse_rels(zf, notes_path)
    lines: list[str] = []
    for sp in _iter_descendants_resolved(root, "sp"):
        # Skip slide-number and slide-image placeholders in notes
        nv = _find_first(sp, "nvSpPr")
        ph_type = ""
        if nv is not None:
            nv_pr = _find_first(nv, "nvPr")
            if nv_pr is not None:
                ph = _find_first(nv_pr, "ph")
                if ph is not None:
                    ph_type = _attr_local(ph, "type", "")
        if ph_type in ("sldNum", "sldImg", "hdr", "ftr", "dt"):
            continue
        tx = _find_first(sp, "txBody")
        if tx is None:
            continue
        for p in _extract_paragraphs(tx, rels):
            if p.text.strip():
                lines.append(p.text.strip())
    return lines


def _extract_comment_authors(zf: zipfile.ZipFile) -> dict[str, str]:
    authors: dict[str, str] = {}
    root = _read_xml(zf, "ppt/commentAuthors.xml")
    if root is not None:
        for author in _iter_descendants_resolved(root, "cmAuthor"):
            aid = _attr_local(author, "id")
            name = _attr_local(author, "name") or _attr_local(author, "initials") or f"Author {aid}"
            if aid:
                authors[aid] = name
    # Also check modern authors part (PowerPoint 365 threaded comments)
    modern_root = _read_xml(zf, "ppt/authors.xml")
    if modern_root is not None:
        for author in _iter_descendants_resolved(modern_root, "author"):
            aid = _attr_local(author, "id")
            name = _attr_local(author, "name") or _attr_local(author, "initials") or f"Author {aid}"
            if aid:
                authors[aid] = name
    return authors


def _extract_comments(
    zf: zipfile.ZipFile,
    comment_path: str,
    authors: dict[str, str],
) -> list[CommentItem]:
    root = _read_xml(zf, comment_path)
    if root is None:
        return []
    comments: list[CommentItem] = []
    for cm in _iter_descendants_resolved(root, "cm"):
        aid = _attr_local(cm, "authorId")
        author = authors.get(aid, aid or "Unknown")
        dt = _attr_local(cm, "dt") or _attr_local(cm, "created")
        # Classic comments use <p:text>; modern comments use <p188:txBody>...<a:t>
        txt_elem = _find_first(cm, "text")
        if txt_elem is not None and txt_elem.text:
            body = txt_elem.text.strip()
        else:
            t_nodes = _iter_descendants_resolved(cm, "t")
            body = "".join(t.text or "" for t in t_nodes).strip()
        if body:
            comments.append(CommentItem(author=author, date=dt, text=body))
    return comments


def _extract_metadata(zf: zipfile.ZipFile, pres_root: ET.Element) -> DeckMetadata:
    meta = DeckMetadata()
    core = _read_xml(zf, "docProps/core.xml")
    if core is not None:
        for child in core:
            lname = _local(child.tag)
            val = (child.text or "").strip()
            if lname == "title":
                meta.title = val
            elif lname == "creator":
                meta.author = val
            elif lname == "lastModifiedBy":
                meta.last_modified_by = val
            elif lname == "created":
                meta.created = val
            elif lname == "modified":
                meta.modified = val
            elif lname == "revision":
                meta.revision = val

    app = _read_xml(zf, "docProps/app.xml")
    if app is not None:
        for child in app:
            if _local(child.tag) == "Application":
                meta.application = (child.text or "").strip()

    sld_sz = _find_first(pres_root, "sldSz")
    if sld_sz is not None:
        try:
            meta.slide_width_emu = int(_attr_local(sld_sz, "cx", "0")) or None
            meta.slide_height_emu = int(_attr_local(sld_sz, "cy", "0")) or None
        except ValueError:
            pass
    return meta


def _walk_shape_tree(
    container: ET.Element,
    rels: dict[str, tuple[str, str, str]],
    text_blocks: list[TextBlock],
    tables: list[TableData],
    chart_rids: list[str],
    smartart_rids: list[str],
) -> None:
    """Recursively walk <p:spTree> and nested <p:grpSp> in visual document order."""
    for child in _iter_children_resolved(container):
        lname = _local(child.tag)
        if lname == "grpSp":
            _walk_shape_tree(child, rels, text_blocks, tables, chart_rids, smartart_rids)
        elif lname == "sp":
            nv = _find_first(child, "nvSpPr")
            shape_name = ""
            shape_link = ""
            role = "shape"
            if nv is not None:
                c_nv = _find_first(nv, "cNvPr")
                if c_nv is not None:
                    shape_name = _attr_local(c_nv, "name", "")
                    hlink = _find_first(c_nv, "hlinkClick")
                    if hlink is not None:
                        rid = _attr_local(hlink, "id")
                        if rid and rid in rels:
                            _, target, _ = rels[rid]
                            shape_link = target
                nv_pr = _find_first(nv, "nvPr")
                if nv_pr is not None:
                    ph = _find_first(nv_pr, "ph")
                    if ph is not None:
                        ph_type = _attr_local(ph, "type", "")
                        if ph_type in ("title", "ctrTitle"):
                            role = "title"
                        elif ph_type == "subTitle":
                            role = "subtitle"
                        elif ph_type in ("sldNum", "ftr", "dt", "hdr"):
                            # Skip boilerplate slide number placeholders in body extraction
                            if ph_type == "sldNum":
                                continue
                            role = ph_type
                        else:
                            role = "body"
            tx = _find_first(child, "txBody")
            if tx is not None:
                paras = _extract_paragraphs(tx, rels)
                if shape_link and paras and shape_link not in paras[0].links:
                    paras[0].links.append(shape_link)
                if paras:
                    text_blocks.append(
                        TextBlock(
                            name=shape_name or f"Shape {len(text_blocks) + 1}",
                            role=role,
                            paragraphs=paras,
                            bbox=_extract_bbox(child),
                        )
                    )
        elif lname == "graphicFrame":
            nv = _find_first(child, "nvGraphicFramePr")
            frame_name = ""
            if nv is not None:
                c_nv = _find_first(nv, "cNvPr")
                if c_nv is not None:
                    frame_name = _attr_local(c_nv, "name", "")
            for tbl in _iter_descendants_resolved(child, "tbl"):
                tables.append(_extract_table(tbl, frame_name or f"Table {len(tables) + 1}", rels))
            for ch in _iter_descendants_resolved(child, "chart"):
                rid = _attr_local(ch, "id")
                if rid and rid not in chart_rids:
                    chart_rids.append(rid)
            for rel_ids in _iter_descendants_resolved(child, "relIds"):
                dm_rid = _attr_local(rel_ids, "dm")
                if dm_rid and dm_rid not in smartart_rids:
                    smartart_rids.append(dm_rid)


def _extract_layout_name(zf: zipfile.ZipFile, slide_rels: dict[str, tuple[str, str, str]]) -> str:
    for rtype, target, mode in slide_rels.values():
        if mode.lower() == "external":
            continue
        if rtype == "slideLayout":
            layout_xml = _read_xml(zf, target)
            if layout_xml is not None:
                csld = _find_first(layout_xml, "cSld")
                if csld is not None:
                    name = _attr_local(csld, "name", "").strip()
                    if name:
                        return name
            return posixpath.basename(target)
    return ""


def _extract_slide_sections(pres_root: ET.Element) -> dict[str, str]:
    """Map slide numeric ID (`p:sldId/@id`) to its PowerPoint Section name (`<p14:sectionLst>`)."""
    mapping: dict[str, str] = {}
    for sec in _iter_descendants_resolved(pres_root, "section"):
        sec_name = _attr_local(sec, "name", "").strip()
        if not sec_name:
            continue
        for sld_id in _iter_descendants_resolved(sec, "sldId"):
            sid = _attr_local(sld_id, "id", "").strip()
            if sid:
                mapping[sid] = sec_name
    return mapping


def parse_pptx(path: str | Path) -> PresentationData:
    """Parse a .pptx file into a structured PresentationData model."""
    p = Path(path)
    if not p.exists():
        raise PptxParseError(f"File not found: {p}")
    if not p.is_file():
        raise PptxParseError(f"Not a file: {p}")

    # Detect legacy binary .ppt or encrypted Office containers early for a helpful error
    with p.open("rb") as fh:
        header = fh.read(8)
    if header == OLE2_MAGIC:
        raise PptxParseError(
            f"'{p.name}' is either a legacy binary .ppt (Office 97-2003) or a password-encrypted "
            "PowerPoint file. Convert it to an unencrypted .pptx first (e.g. via LibreOffice or PowerPoint)."
        )

    if not zipfile.is_zipfile(p):
        raise PptxParseError(f"'{p.name}' is not a valid .pptx (ZIP/OOXML) archive.")

    try:
        zf = zipfile.ZipFile(p, "r")
    except zipfile.BadZipFile as exc:
        raise PptxParseError(f"Corrupted ZIP archive '{p.name}': {exc}") from exc

    with zf:
        pres_root = _read_xml(zf, "ppt/presentation.xml")
        if pres_root is None:
            raise PptxParseError(
                f"'{p.name}' is missing 'ppt/presentation.xml' — not a valid PowerPoint .pptx deck."
            )

        pres_rels = _parse_rels(zf, "ppt/presentation.xml")
        metadata = _extract_metadata(zf, pres_root)
        authors = _extract_comment_authors(zf)
        section_by_slide_id = _extract_slide_sections(pres_root)

        # Authoritative slide order from <p:sldIdLst>
        ordered_slides: list[tuple[str, str]] = []
        sld_id_lst = _find_first(pres_root, "sldIdLst")
        if sld_id_lst is not None:
            for sld_id in _iter_children_resolved(sld_id_lst):
                if _local(sld_id.tag) != "sldId":
                    continue
                sid = _attr_local(sld_id, "id", "")
                rid = _attr_local(sld_id, "id")
                # Careful: <p:sldId id="256" r:id="rId2"/> has both 'id' and 'r:id'!
                rel_id = ""
                numeric_id = ""
                for k, v in sld_id.attrib.items():
                    if k == "id":
                        numeric_id = v
                    elif _local(k) == "id" and "}" in k:
                        rel_id = v
                if not rel_id:
                    rel_id = rid
                if rel_id in pres_rels:
                    _, target, _ = pres_rels[rel_id]
                    ordered_slides.append((numeric_id or sid, target))

        # Fallback only if sldIdLst is absent
        if not ordered_slides:
            slide_parts = sorted(
                name
                for name in zf.namelist()
                if name.startswith("ppt/slides/slide") and name.endswith(".xml")
            )
            ordered_slides = [(str(i + 1), part) for i, part in enumerate(slide_parts)]

        slides: list[SlideData] = []
        for idx, (slide_id, slide_path) in enumerate(ordered_slides, start=1):
            slide_root = _read_xml(zf, slide_path)
            if slide_root is None:
                continue
            show_attr = _attr_local(slide_root, "show", "1").lower()
            hidden = show_attr in ("0", "false")
            slide_rels = _parse_rels(zf, slide_path)
            layout_name = _extract_layout_name(zf, slide_rels)

            text_blocks: list[TextBlock] = []
            tables: list[TableData] = []
            chart_rids: list[str] = []
            smartart_rids: list[str] = []

            csld = _find_first(slide_root, "cSld")
            if csld is not None:
                sp_tree = _find_first(csld, "spTree")
                if sp_tree is not None:
                    _walk_shape_tree(sp_tree, slide_rels, text_blocks, tables, chart_rids, smartart_rids)

            # Stabilize shape order by semantic role + visual reading coordinates (bbox)
            # so pure Z-order changes ("Bring to Front" / "Send to Back") do not trigger false diffs.
            role_order = {"title": 0, "subtitle": 1, "body": 2, "shape": 2}
            indexed_blocks = list(enumerate(text_blocks))
            indexed_blocks.sort(
                key=lambda item: (
                    role_order.get(item[1].role, 3),
                    (item[1].bbox[1] // 180000) if item[1].bbox is not None else 999999,
                    item[1].bbox[0] if item[1].bbox is not None else 999999999,
                    item[0],
                )
            )
            text_blocks = [blk for _, blk in indexed_blocks]

            # Resolve title (prefer title/ctrTitle placeholder, fallback to first text line)
            title = ""
            for blk in text_blocks:
                if blk.role == "title" and blk.plain_text.strip():
                    title = " ".join(blk.plain_text.splitlines()).strip()
                    break
            if not title:
                for blk in text_blocks:
                    if blk.plain_text.strip():
                        first_line = blk.plain_text.splitlines()[0].strip()
                        if first_line:
                            title = first_line[:120]
                            break

            # Charts (referenced from graphicFrame + any slide chart rels)
            chart_paths: list[str] = []
            for rid in chart_rids:
                if rid in slide_rels:
                    _, target, mode = slide_rels[rid]
                    if mode.lower() != "external" and target not in chart_paths:
                        chart_paths.append(target)
            for rtype, target, mode in slide_rels.values():
                if mode.lower() != "external" and rtype in ("chart", "chartEx") and target not in chart_paths:
                    chart_paths.append(target)
            charts: list[ChartData] = []
            for cp in chart_paths:
                c = _extract_chart(zf, cp)
                if c is not None:
                    charts.append(c)

            # SmartArt diagrams
            smartart_paths: list[str] = []
            for rid in smartart_rids:
                if rid in slide_rels:
                    _, target, mode = slide_rels[rid]
                    if mode.lower() != "external" and target not in smartart_paths:
                        smartart_paths.append(target)
            for rtype, target, mode in slide_rels.values():
                if mode.lower() != "external" and rtype == "diagramData" and target not in smartart_paths:
                    smartart_paths.append(target)
            smartart_items: list[str] = []
            for sp in smartart_paths:
                smartart_items.extend(_extract_smartart(zf, sp))

            # Notes, comments, and media
            notes: list[str] = []
            comments: list[CommentItem] = []
            media: list[MediaItem] = []
            seen_media: set[str] = set()

            for rtype, target, mode in slide_rels.values():
                if mode.lower() == "external":
                    continue
                if rtype == "notesSlide":
                    notes.extend(_extract_notes(zf, target))
                elif rtype in ("comments", "authors") or "comment" in rtype.lower():
                    if rtype != "authors":
                        comments.extend(_extract_comments(zf, target, authors))
                elif rtype in ("image", "media", "video", "audio"):
                    if target in seen_media:
                        continue
                    seen_media.add(target)
                    try:
                        info = zf.getinfo(target)
                        with zf.open(info, "r") as mfh:
                            h = hashlib.sha256()
                            head = mfh.read(65536)
                            h.update(head)
                            while True:
                                chunk = mfh.read(65536)
                                if not chunk:
                                    break
                                h.update(chunk)
                    except KeyError:
                        continue
                    digest = h.hexdigest()
                    dims = _probe_image_dimensions(head) if rtype == "image" else None
                    media.append(
                        MediaItem(
                            filename=posixpath.basename(target),
                            part_path=target,
                            kind=rtype,
                            sha256=digest,
                            size_bytes=info.file_size,
                            width=dims[0] if dims else None,
                            height=dims[1] if dims else None,
                        )
                    )

            media.sort(key=lambda m: (m.filename, m.sha256))
            slides.append(
                SlideData(
                    index=idx,
                    part_path=slide_path,
                    slide_id=slide_id,
                    title=title,
                    hidden=hidden,
                    layout_name=layout_name,
                    section_name=section_by_slide_id.get(slide_id, ""),
                    text_blocks=text_blocks,
                    tables=tables,
                    charts=charts,
                    smartart_items=smartart_items,
                    notes=notes,
                    comments=comments,
                    media=media,
                )
            )

    return PresentationData(path=str(p), metadata=metadata, slides=slides)
