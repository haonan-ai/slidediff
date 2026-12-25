"""Pure-stdlib OOXML .pptx builder for `slidediff demo` and dependency-free testing."""

from __future__ import annotations

import struct
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape


def make_solid_png(width: int, height: int, rgb: tuple[int, int, int], accent: tuple[int, int, int] | None = None) -> bytes:
    """Create a valid PNG image in pure stdlib (no Pillow required)."""
    r, g, b = rgb
    ar, ag, ab = accent if accent else rgb

    def _chunk(ctype: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(ctype + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # Filter type 0
        in_band = (height // 3) <= y <= (2 * height // 3)
        for x in range(width):
            if accent and in_band and (width // 4) <= x <= (3 * width // 4):
                raw_rows.extend((ar, ag, ab))
            else:
                raw_rows.extend((r, g, b))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", idat)
        + _chunk(b"IEND", b"")
    )


@dataclass
class DemoChartSpec:
    title: str
    categories: list[str]
    series: list[tuple[str, list[float]]]


@dataclass
class DemoSlideSpec:
    title: str
    bullets: list[tuple[int, str]] = field(default_factory=list)
    table: list[list[str]] | None = None
    chart: DemoChartSpec | None = None
    notes: list[str] = field(default_factory=list)
    comments: list[tuple[str, str, str]] = field(default_factory=list)  # (author, iso_date, text)
    image: tuple[str, bytes] | None = None  # (filename, png_bytes)
    hidden: bool = False
    layout_name: str = "Title and Content"


def _slide_xml(
    spec: DemoSlideSpec,
    *,
    chart_rid: str | None = None,
    image_rid: str | None = None,
) -> str:
    show_attr = ' show="0"' if spec.hidden else ""
    shapes: list[str] = []

    # Title shape
    shapes.append(
        f"""<p:sp>
          <p:nvSpPr>
            <p:cNvPr id="2" name="Title 1"/>
            <p:cNvSpPr/>
            <p:nvPr><p:ph type="title"/></p:nvPr>
          </p:nvSpPr>
          <p:spPr>
            <a:xfrm><a:off x="457200" y="320000"/><a:ext cx="8229600" cy="820000"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          </p:spPr>
          <p:txBody>
            <a:bodyPr/>
            <a:lstStyle/>
            <a:p><a:r><a:rPr lang="en-US" sz="2800" b="1"/><a:t>{xml_escape(spec.title)}</a:t></a:r></a:p>
          </p:txBody>
        </p:sp>"""
    )

    # Body bullets
    if spec.bullets:
        p_xml: list[str] = []
        for lvl, text in spec.bullets:
            p_xml.append(
                f'<a:p><a:pPr lvl="{lvl}"/><a:r><a:rPr lang="en-US" sz="1800"/><a:t>{xml_escape(text)}</a:t></a:r></a:p>'
            )
        shapes.append(
            f"""<p:sp>
              <p:nvSpPr>
                <p:cNvPr id="3" name="Content Placeholder 2"/>
                <p:cNvSpPr/>
                <p:nvPr><p:ph idx="1"/></p:nvPr>
              </p:nvSpPr>
              <p:spPr>
                <a:xfrm><a:off x="457200" y="1300000"/><a:ext cx="8229600" cy="3600000"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </p:spPr>
              <p:txBody>
                <a:bodyPr/>
                <a:lstStyle/>
                {"".join(p_xml)}
              </p:txBody>
            </p:sp>"""
        )

    # Table
    if spec.table:
        ncols = max(len(r) for r in spec.table)
        col_w = 8000000 // max(1, ncols)
        grid_cols = "".join(f'<a:gridCol w="{col_w}"/>' for _ in range(ncols))
        tr_list: list[str] = []
        for row in spec.table:
            tcs: list[str] = []
            for cell in row:
                tcs.append(
                    f"""<a:tc>
                      <a:txBody><a:bodyPr/><a:lstStyle/>
                        <a:p><a:r><a:rPr lang="en-US" sz="1400"/><a:t>{xml_escape(cell)}</a:t></a:r></a:p>
                      </a:txBody><a:tcPr/>
                    </a:tc>"""
                )
            tr_list.append(f'<a:tr h="380000">{"".join(tcs)}</a:tr>')
        y_off = 2500000 if spec.bullets else 1400000
        shapes.append(
            f"""<p:graphicFrame>
              <p:nvGraphicFramePr>
                <p:cNvPr id="4" name="KPI Table"/>
                <p:cNvGraphicFramePr/>
                <p:nvPr/>
              </p:nvGraphicFramePr>
              <p:xfrm><a:off x="550000" y="{y_off}"/><a:ext cx="8000000" cy="2000000"/></p:xfrm>
              <a:graphic>
                <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/table">
                  <a:tbl><a:tblPr/><a:tblGrid>{grid_cols}</a:tblGrid>{"".join(tr_list)}</a:tbl>
                </a:graphicData>
              </a:graphic>
            </p:graphicFrame>"""
        )

    # Chart reference
    if chart_rid:
        shapes.append(
            f"""<p:graphicFrame>
              <p:nvGraphicFramePr>
                <p:cNvPr id="5" name="Revenue Chart"/>
                <p:cNvGraphicFramePr/>
                <p:nvPr/>
              </p:nvGraphicFramePr>
              <p:xfrm><a:off x="600000" y="1500000"/><a:ext cx="7800000" cy="3600000"/></p:xfrm>
              <a:graphic>
                <a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
                  <c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
                           xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                           r:id="{chart_rid}"/>
                </a:graphicData>
              </a:graphic>
            </p:graphicFrame>"""
        )

    # Image picture shape
    if image_rid:
        shapes.append(
            f"""<p:pic>
              <p:nvPicPr>
                <p:cNvPr id="6" name="Slide Visual"/>
                <p:cNvPicPr/>
                <p:nvPr/>
              </p:nvPicPr>
              <p:blipFill>
                <a:blip r:embed="{image_rid}"/>
                <a:stretch><a:fillRect/></a:stretch>
              </p:blipFill>
              <p:spPr>
                <a:xfrm><a:off x="5600000" y="1600000"/><a:ext cx="2900000" cy="2100000"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </p:spPr>
            </p:pic>"""
        )

    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
       xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
       xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"{show_attr}>
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/><a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>
      {"".join(shapes)}
    </p:spTree>
  </p:cSld>
</p:sld>"""


def _chart_xml(chart: DemoChartSpec) -> str:
    ser_xml: list[str] = []
    for idx, (ser_name, vals) in enumerate(chart.series):
        cat_pts = "".join(
            f'<c:pt idx="{i}"><c:v>{xml_escape(cat)}</c:v></c:pt>'
            for i, cat in enumerate(chart.categories)
        )
        val_pts = "".join(
            f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>'
            for i, v in enumerate(vals)
        )
        ser_xml.append(
            f"""<c:ser>
              <c:idx val="{idx}"/><c:order val="{idx}"/>
              <c:tx><c:v>{xml_escape(ser_name)}</c:v></c:tx>
              <c:cat><c:strLit><c:ptCount val="{len(chart.categories)}"/>{cat_pts}</c:strLit></c:cat>
              <c:val><c:numLit><c:ptCount val="{len(vals)}"/>{val_pts}</c:numLit></c:val>
            </c:ser>"""
        )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
              xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <c:chart>
    <c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/>
      <a:p><a:r><a:t>{xml_escape(chart.title)}</a:t></a:r></a:p>
    </c:rich></c:tx></c:title>
    <c:plotArea>
      <c:barChart>
        <c:barDir val="col"/><c:grouping val="clustered"/>
        {"".join(ser_xml)}
        <c:axId val="1"/><c:axId val="2"/>
      </c:barChart>
      <c:catAx><c:axId val="1"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:axPos val="b"/><c:crossAx val="2"/></c:catAx>
      <c:valAx><c:axId val="2"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:axPos val="l"/><c:crossAx val="1"/></c:valAx>
    </c:plotArea>
  </c:chart>
</c:chartSpace>"""


def _notes_xml(notes: list[str]) -> str:
    p_xml = "".join(
        f'<a:p><a:r><a:t>{xml_escape(line)}</a:t></a:r></a:p>'
        for line in notes
    )
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:notes xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
         xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Notes Placeholder"/><p:cNvSpPr/><p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>
        <p:spPr/>
        <p:txBody><a:bodyPr/><a:lstStyle/>{p_xml}</p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="Slide Number"/><p:cNvSpPr/><p:nvPr><p:ph type="sldNum" idx="10"/></p:nvPr></p:nvSpPr>
        <p:spPr/>
        <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>1</a:t></a:r></a:p></p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:notes>"""


def build_pptx(
    output_path: str | Path,
    slides: list[DemoSlideSpec],
    *,
    title: str = "Demo Presentation",
    author: str = "Alice",
    last_modified_by: str = "Alice",
) -> Path:
    """Write a clean, valid OOXML .pptx file using only Python stdlib."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)

    author_ids: dict[str, int] = {}
    for s in slides:
        for a, _, _ in s.comments:
            if a not in author_ids:
                author_ids[a] = len(author_ids)

    content_overrides: list[str] = [
        '<Override PartName="/ppt/presentation.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/ppt/slideMasters/slideMaster1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"/>',
        '<Override PartName="/ppt/slideLayouts/slideLayout1.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"/>',
        '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
        '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>',
    ]
    if author_ids:
        content_overrides.append(
            '<Override PartName="/ppt/commentAuthors.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.commentAuthors+xml"/>'
        )

    pres_rels: list[str] = [
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="slideMasters/slideMaster1.xml"/>'
    ]
    sld_ids: list[str] = []
    next_pres_rid = 2
    if author_ids:
        pres_rels.append(
            f'<Relationship Id="rId{next_pres_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/commentAuthors" Target="commentAuthors.xml"/>'
        )
        next_pres_rid += 1

    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "_rels/.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="ppt/presentation.xml"/>
  <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>
  <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>
</Relationships>""",
        )

        zf.writestr(
            "docProps/core.xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
                   xmlns:dc="http://purl.org/dc/elements/1.1/">
  <dc:title>{xml_escape(title)}</dc:title>
  <dc:creator>{xml_escape(author)}</dc:creator>
  <cp:lastModifiedBy>{xml_escape(last_modified_by)}</cp:lastModifiedBy>
</cp:coreProperties>""",
        )

        zf.writestr(
            "docProps/app.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">
  <Application>slidediff Demo Generator</Application>
</Properties>""",
        )

        # Minimal slideMaster and slideLayout so LibreOffice & PowerPoint open cleanly
        zf.writestr(
            "ppt/slideMasters/slideMaster1.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldMaster xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:cSld>
    <p:bg><p:bgPr><a:solidFill><a:srgbClr val="FFFFFF"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
    </p:spTree>
  </p:cSld>
  <p:clrMap bg1="lt1" tx1="dk1" bg2="lt2" tx2="dk2" accent1="accent1" accent2="accent2" accent3="accent3" accent4="accent4" accent5="accent5" accent6="accent6" hlink="hlink" folHlink="folHlink"/>
  <p:sldLayoutIdLst><p:sldLayoutId id="2147483649" r:id="rId1"/></p:sldLayoutIdLst>
</p:sldMaster>""",
        )
        zf.writestr(
            "ppt/slideMasters/_rels/slideMaster1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "ppt/slideLayouts/slideLayout1.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sldLayout xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
             xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
             type="obj">
  <p:cSld name="Title and Content">
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
    </p:spTree>
  </p:cSld>
</p:sldLayout>""",
        )
        zf.writestr(
            "ppt/slideLayouts/_rels/slideLayout1.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster" Target="../slideMasters/slideMaster1.xml"/>
</Relationships>""",
        )

        if author_ids:
            ca_nodes = "".join(
                f'<p:cmAuthor id="{aid}" name="{xml_escape(name)}" initials="{xml_escape(name[:2].upper())}" lastIdx="1" clrIdx="{aid}"/>'
                for name, aid in author_ids.items()
            )
            zf.writestr(
                "ppt/commentAuthors.xml",
                f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:cmAuthorLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">{ca_nodes}</p:cmAuthorLst>""",
            )

        chart_counter = 0
        notes_counter = 0
        comment_counter = 0

        for idx, spec in enumerate(slides, start=1):
            rid = f"rId{next_pres_rid}"
            next_pres_rid += 1
            pres_rels.append(
                f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide{idx}.xml"/>'
            )
            sld_ids.append(f'<p:sldId id="{255 + idx}" r:id="{rid}"/>')
            content_overrides.append(
                f'<Override PartName="/ppt/slides/slide{idx}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            )

            s_rels: list[str] = [
                '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout" Target="../slideLayouts/slideLayout1.xml"/>'
            ]
            next_s_rid = 2

            chart_rid: str | None = None
            if spec.chart is not None:
                chart_counter += 1
                chart_rid = f"rId{next_s_rid}"
                next_s_rid += 1
                zf.writestr(f"ppt/charts/chart{chart_counter}.xml", _chart_xml(spec.chart))
                s_rels.append(
                    f'<Relationship Id="{chart_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart" Target="../charts/chart{chart_counter}.xml"/>'
                )
                content_overrides.append(
                    f'<Override PartName="/ppt/charts/chart{chart_counter}.xml" ContentType="application/vnd.openxmlformats-officedocument.drawingml.chart+xml"/>'
                )

            image_rid: str | None = None
            if spec.image is not None:
                img_name, img_bytes = spec.image
                image_rid = f"rId{next_s_rid}"
                next_s_rid += 1
                zf.writestr(f"ppt/media/{img_name}", img_bytes)
                s_rels.append(
                    f'<Relationship Id="{image_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/image" Target="../media/{img_name}"/>'
                )

            if spec.notes:
                notes_counter += 1
                n_rid = f"rId{next_s_rid}"
                next_s_rid += 1
                zf.writestr(f"ppt/notesSlides/notesSlide{notes_counter}.xml", _notes_xml(spec.notes))
                s_rels.append(
                    f'<Relationship Id="{n_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide" Target="../notesSlides/notesSlide{notes_counter}.xml"/>'
                )
                content_overrides.append(
                    f'<Override PartName="/ppt/notesSlides/notesSlide{notes_counter}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>'
                )

            if spec.comments:
                comment_counter += 1
                c_rid = f"rId{next_s_rid}"
                next_s_rid += 1
                cm_nodes = "".join(
                    f'<p:cm authorId="{author_ids[a]}" dt="{xml_escape(dt)}" idx="{ci}"><p:pos x="100" y="100"/><p:text>{xml_escape(txt)}</p:text></p:cm>'
                    for ci, (a, dt, txt) in enumerate(spec.comments, start=1)
                )
                zf.writestr(
                    f"ppt/comments/comment{comment_counter}.xml",
                    f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:cmLst xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">{cm_nodes}</p:cmLst>""",
                )
                s_rels.append(
                    f'<Relationship Id="{c_rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments" Target="../comments/comment{comment_counter}.xml"/>'
                )
                content_overrides.append(
                    f'<Override PartName="/ppt/comments/comment{comment_counter}.xml" ContentType="application/vnd.openxmlformats-officedocument.presentationml.comments+xml"/>'
                )

            zf.writestr(f"ppt/slides/slide{idx}.xml", _slide_xml(spec, chart_rid=chart_rid, image_rid=image_rid))
            zf.writestr(
                f"ppt/slides/_rels/slide{idx}.xml.rels",
                f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(s_rels)}</Relationships>""",
            )

        zf.writestr(
            "ppt/presentation.xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:presentation xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">
  <p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>
  <p:sldIdLst>{"".join(sld_ids)}</p:sldIdLst>
  <p:sldSz cx="9144000" cy="5143500" type="screen16x9"/>
</p:presentation>""",
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{"".join(pres_rels)}</Relationships>""",
        )
        zf.writestr(
            "[Content_Types].xml",
            f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Default Extension="png" ContentType="image/png"/>
  {"".join(content_overrides)}
</Types>""",
        )
    return out


def generate_demo_decks(out_dir: str | Path) -> tuple[Path, Path]:
    """Generate two realistic sample .pptx decks covering all major slidediff capabilities."""
    root = Path(out_dir)
    root.mkdir(parents=True, exist_ok=True)
    img_v1 = make_solid_png(320, 200, (37, 99, 235), accent=(147, 197, 253))
    img_v2 = make_solid_png(320, 200, (16, 185, 129), accent=(253, 224, 71))

    v1_slides = [
        DemoSlideSpec(
            title="Q3 Product & Revenue Review (季度复盘)",
            bullets=[
                (0, "Prepared for Executive Leadership — Draft v1"),
                (0, "目标：回顾 Q3 增长指标并确认 Q4 重点投入"),
            ],
            notes=["Open with 2-minute highlight of enterprise retention."],
        ),
        DemoSlideSpec(
            title="Key Performance Indicators",
            table=[
                ["Metric", "Q2 Actual", "Q3 Target", "Q3 Actual"],
                ["ARR ($M)", "14.2", "16.0", "15.8"],
                ["Net Retention", "114%", "118%", "116%"],
                ["Enterprise Logos", "42", "50", "48"],
            ],
            notes=["Double check Q3 ARR figure with Finance before board meeting."],
        ),
        DemoSlideSpec(
            title="Quarterly Revenue Growth",
            chart=DemoChartSpec(
                title="Revenue by Segment ($M)",
                categories=["Q1", "Q2", "Q3"],
                series=[
                    ("Enterprise", [8.4, 9.8, 11.2]),
                    ("Self-Serve", [3.6, 4.4, 4.6]),
                ],
            ),
        ),
        DemoSlideSpec(
            title="2027 Platform Architecture Roadmap",
            bullets=[
                (0, "Phase 1: Zero-downtime multi-region replication"),
                (1, "Automated failover drills every 30 days"),
                (0, "Phase 2: Offline-first desktop sync engine"),
            ],
        ),
        DemoSlideSpec(
            title="Legacy On-Prem Migration (Deprecated)",
            bullets=[
                (0, "Manual tarball deployment script"),
                (0, "Scheduled for sunset in Q4"),
            ],
        ),
        DemoSlideSpec(
            title="Customer Feedback & Visual Snapshot",
            bullets=[
                (0, "Top request: offline presentation diffing without cloud upload"),
                (0, "NPS rose from 54 to 58 across enterprise accounts"),
            ],
            image=("diagram.png", img_v1),
            notes=["Mention NDA requirements from legal & consulting teams."],
        ),
    ]

    v2_slides = [
        DemoSlideSpec(
            title="Q3 Product & Revenue Review (季度复盘 - Final)",
            bullets=[
                (0, "Prepared for Executive Leadership — Board Final v2"),
                (0, "目标：回顾 Q3 超预期增长并锁定 Q4 重点预算"),
            ],
            notes=["Open with 2-minute highlight of enterprise retention and net-new logos."],
        ),
        DemoSlideSpec(
            title="Key Performance Indicators",
            table=[
                ["Metric", "Q2 Actual", "Q3 Target", "Q3 Actual"],
                ["ARR ($M)", "14.2", "16.0", "16.9"],
                ["Net Retention", "114%", "118%", "121%"],
                ["Enterprise Logos", "42", "50", "55"],
                ["Gross Margin", "78%", "80%", "81.5%"],
            ],
            notes=["Finance signed off on 16.9M ARR on Oct 3."],
            comments=[("Bob Chen", "2026-10-04T09:15:00Z", "Confirmed gross margin matches audited ledger.")],
        ),
        DemoSlideSpec(
            title="Quarterly Revenue Growth",
            chart=DemoChartSpec(
                title="Revenue by Segment ($M)",
                categories=["Q1", "Q2", "Q3", "Q4 Est"],
                series=[
                    ("Enterprise", [8.4, 9.8, 12.1, 14.5]),
                    ("Self-Serve", [3.6, 4.4, 4.8, 5.4]),
                ],
            ),
        ),
        DemoSlideSpec(
            title="Security & Compliance Milestones",
            bullets=[
                (0, "SOC 2 Type II audit completed with zero findings"),
                (0, "Air-gapped deployment validated for regulated customers"),
            ],
        ),
        DemoSlideSpec(
            title="Customer Feedback & Visual Snapshot",
            bullets=[
                (0, "Top request: offline presentation diffing without cloud upload"),
                (0, "NPS rose from 54 to 64 across enterprise accounts"),
            ],
            image=("diagram.png", img_v2),
            notes=["Mention NDA requirements from legal, consulting & finance teams."],
            comments=[("Alice Lin", "2026-10-05T14:20:00Z", "Replaced architecture diagram with green Q3 colorway.")],
            hidden=True,
        ),
        DemoSlideSpec(
            title="2027 Platform Architecture Roadmap",
            bullets=[
                (0, "Phase 1: Zero-downtime multi-region replication"),
                (1, "Automated failover drills every 14 days"),
                (0, "Phase 2: Offline-first desktop sync engine"),
            ],
        ),
    ]

    p1 = build_pptx(root / "v1_quarterly_review.pptx", v1_slides, title="Q3 Review", author="Alice Lin", last_modified_by="Alice Lin")
    p2 = build_pptx(root / "v2_quarterly_review.pptx", v2_slides, title="Q3 Review Final", author="Alice Lin", last_modified_by="Bob Chen")
    return p1, p2
