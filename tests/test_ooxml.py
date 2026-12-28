"""Unit tests for the zero-dependency OOXML (.pptx) parser."""

from __future__ import annotations

import tempfile
import unittest
import zipfile
from pathlib import Path

from slidediff.demo import DemoChartSpec, DemoSlideSpec, build_pptx, make_solid_png
from slidediff.ooxml import OLE2_MAGIC, PptxParseError, _probe_image_dimensions, parse_pptx


class TestOoxmlParser(unittest.TestCase):
    def test_error_handling_for_invalid_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)

            # Missing file
            with self.assertRaises(PptxParseError):
                parse_pptx(root / "does_not_exist.pptx")

            # Legacy OLE2 .ppt / encrypted file
            legacy = root / "legacy.ppt"
            legacy.write_bytes(OLE2_MAGIC + b"\x00" * 64)
            with self.assertRaises(PptxParseError) as ctx:
                parse_pptx(legacy)
            self.assertIn("legacy binary .ppt", str(ctx.exception))

            # Plain text file
            plain = root / "not_a_zip.pptx"
            plain.write_text("hello world", encoding="utf-8")
            with self.assertRaises(PptxParseError):
                parse_pptx(plain)

            # Valid ZIP without ppt/presentation.xml
            empty_zip = root / "other.zip"
            with zipfile.ZipFile(empty_zip, "w") as zf:
                zf.writestr("readme.txt", "not a pptx")
            with self.assertRaises(PptxParseError) as ctx2:
                parse_pptx(empty_zip)
            self.assertIn("ppt/presentation.xml", str(ctx2.exception))

    def test_authoritative_slide_order_from_sldIdLst(self) -> None:
        """Slides must follow ppt/presentation.xml <p:sldIdLst>, NOT slide1/slide2 filename order."""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "reordered.pptx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "ppt/presentation.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                                    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                      <p:sldIdLst>
                        <p:sldId id="256" r:id="rId3"/>
                        <p:sldId id="257" r:id="rId1"/>
                        <p:sldId id="258" r:id="rId2"/>
                      </p:sldIdLst>
                    </p:presentation>""",
                )
                zf.writestr(
                    "ppt/_rels/presentation.xml.rels",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
                      <Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide2.xml"/>
                      <Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide3.xml"/>
                    </Relationships>""",
                )
                for num, label in [(1, "Second Logical"), (2, "Third Logical"), (3, "First Logical")]:
                    zf.writestr(
                        f"ppt/slides/slide{num}.xml",
                        f"""<?xml version="1.0" encoding="UTF-8"?>
                        <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                               xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
                          <p:cSld><p:spTree>
                            <p:sp>
                              <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
                              <p:txBody><a:p><a:r><a:t>{label}</a:t></a:r></a:p></p:txBody>
                            </p:sp>
                          </p:spTree></p:cSld>
                        </p:sld>""",
                    )

            pres = parse_pptx(p)
            self.assertEqual([s.title for s in pres.slides], ["First Logical", "Second Logical", "Third Logical"])
            self.assertEqual([s.index for s in pres.slides], [1, 2, 3])

    def test_alternate_content_group_shapes_smartart_and_modern_comments(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "complex.pptx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "ppt/presentation.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                                    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                      <p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
                    </p:presentation>""",
                )
                zf.writestr(
                    "ppt/_rels/presentation.xml.rels",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
                    </Relationships>""",
                )
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                           xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
                           xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
                           xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                           show="false">
                      <p:cSld><p:spTree>
                        <mc:AlternateContent>
                          <mc:Choice Requires="p14">
                            <p:sp>
                              <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
                              <p:txBody><a:p><a:r><a:t>Choice Title Only</a:t></a:r></a:p></p:txBody>
                            </p:sp>
                          </mc:Choice>
                          <mc:Fallback>
                            <p:sp>
                              <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
                              <p:txBody><a:p><a:r><a:t>Fallback Duplicate Should Not Appear</a:t></a:r></a:p></p:txBody>
                            </p:sp>
                          </mc:Fallback>
                        </mc:AlternateContent>
                        <p:grpSp>
                          <p:sp>
                            <p:nvSpPr><p:cNvPr id="3" name="Nested Box"/><p:nvPr/></p:nvSpPr>
                            <p:txBody>
                              <a:p>
                                <a:r>
                                  <a:rPr><a:hlinkClick r:id="rIdLink"/></a:rPr>
                                  <a:t>Grouped Hyperlink Text</a:t>
                                </a:r>
                              </a:p>
                            </p:txBody>
                          </p:sp>
                        </p:grpSp>
                      </p:spTree></p:cSld>
                    </p:sld>""",
                )
                zf.writestr(
                    "ppt/slides/_rels/slide1.xml.rels",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                      <Relationship Id="rIdLink" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/hyperlink" Target="https://example.org/docs" TargetMode="External"/>
                      <Relationship Id="rIdDiag" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramData" Target="../diagrams/data1.xml"/>
                      <Relationship Id="rIdCom" Type="http://schemas.microsoft.com/office/2018/10/relationships/comments" Target="../comments/modernComment1.xml"/>
                    </Relationships>""",
                )
                zf.writestr(
                    "ppt/diagrams/data1.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <dgm:dataModel xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"
                                   xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
                      <dgm:ptLst>
                        <dgm:pt modelId="1" type="node"><dgm:t><a:p><a:r><a:t>Step 1: Collect</a:t></a:r></a:p></dgm:t></dgm:pt>
                        <dgm:pt modelId="2" type="node"><dgm:t><a:p><a:r><a:t>Step 2: Verify</a:t></a:r></a:p></dgm:t></dgm:pt>
                      </dgm:ptLst>
                    </dgm:dataModel>""",
                )
                zf.writestr(
                    "ppt/authors.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p188:authorLst xmlns:p188="http://schemas.microsoft.com/office/powerpoint/2018/8/main">
                      <p188:author id="{A1}" name="Grace Hopper" initials="GH"/>
                    </p188:authorLst>""",
                )
                zf.writestr(
                    "ppt/comments/modernComment1.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p188:cmLst xmlns:p188="http://schemas.microsoft.com/office/powerpoint/2018/8/main"
                                xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
                      <p188:cm id="{C1}" authorId="{A1}" created="2026-11-01T10:00:00Z">
                        <p188:txBody><a:p><a:r><a:t>Please confirm latency numbers.</a:t></a:r></a:p></p188:txBody>
                      </p188:cm>
                    </p188:cmLst>""",
                )

            pres = parse_pptx(p)
            self.assertEqual(len(pres.slides), 1)
            s = pres.slides[0]
            self.assertTrue(s.hidden)
            self.assertEqual(s.title, "Choice Title Only")
            all_text = "\n".join(s.all_paragraphs)
            self.assertNotIn("Fallback Duplicate", all_text)
            self.assertIn("Grouped Hyperlink Text", all_text)
            self.assertEqual(s.text_blocks[1].paragraphs[0].links, ["https://example.org/docs"])
            self.assertEqual(s.smartart_items, ["Step 1: Collect", "Step 2: Verify"])
            self.assertEqual(len(s.comments), 1)
            self.assertEqual(s.comments[0].author, "Grace Hopper")
            self.assertIn("latency numbers", s.comments[0].text)

    def test_full_deck_extraction_notes_tables_charts_media(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = build_pptx(
                Path(td) / "full.pptx",
                [
                    DemoSlideSpec(
                        title="Financials",
                        bullets=[(0, "Revenue up 20%")],
                        table=[["Quarter", "Rev"], ["Q1", "10"], ["Q2", "12"]],
                        chart=DemoChartSpec("Growth", ["Q1", "Q2"], [("Core", [10.0, 12.0])]),
                        notes=["Speaker note line 1"],
                        comments=[("Alice", "2026-12-01T00:00:00Z", "Looks great")],
                        image=("chart.png", make_solid_png(160, 90, (10, 20, 30))),
                    )
                ],
                title="FY26 Deck",
                author="Tester",
            )
            pres = parse_pptx(p)
            self.assertEqual(pres.metadata.title, "FY26 Deck")
            self.assertEqual(len(pres.slides), 1)
            s = pres.slides[0]
            self.assertEqual(s.tables[0].rows, [["Quarter", "Rev"], ["Q1", "10"], ["Q2", "12"]])
            self.assertEqual(s.charts[0].title, "Growth")
            self.assertEqual(s.charts[0].series[0].values, ["10.0", "12.0"])
            # Slide-number placeholder in notesSlide must be excluded!
            self.assertEqual(s.notes, ["Speaker note line 1"])
            self.assertEqual(s.media[0].width, 160)
            self.assertEqual(s.media[0].height, 90)

    def test_probe_image_dimensions(self) -> None:
        png = make_solid_png(64, 48, (255, 0, 0))
        self.assertEqual(_probe_image_dimensions(png), (64, 48))
        # Minimal GIF header
        gif = b"GIF89a" + (320).to_bytes(2, "little") + (240).to_bytes(2, "little") + b"\x00" * 20
        self.assertEqual(_probe_image_dimensions(gif), (320, 240))

    def test_omml_math_equations_and_chart_ex_waterfall(self) -> None:
        """Native PowerPoint OMML equations (<a14:m>/<m:oMath>) and Office 2016+ chartEx must parse cleanly."""
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "math_chartex.pptx"
            with zipfile.ZipFile(p, "w") as zf:
                zf.writestr(
                    "ppt/presentation.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                                    xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                      <p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
                    </p:presentation>""",
                )
                zf.writestr(
                    "ppt/_rels/presentation.xml.rels",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                      <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
                    </Relationships>""",
                )
                zf.writestr(
                    "ppt/slides/slide1.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                           xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
                           xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
                           xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                      <p:cSld><p:spTree>
                        <p:sp>
                          <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:nvPr><p:ph type="title"/></p:nvPr></p:nvSpPr>
                          <p:txBody><a:p><a:r><a:t>Physics &amp; Waterfall</a:t></a:r></a:p></p:txBody>
                        </p:sp>
                        <p:sp>
                          <p:nvSpPr><p:cNvPr id="3" name="Formula"/><p:nvPr/></p:nvSpPr>
                          <p:txBody>
                            <a:p>
                              <mc:AlternateContent>
                                <mc:Choice Requires="a14" xmlns:a14="http://schemas.microsoft.com/office/drawing/2010/main">
                                  <a14:m>
                                    <m:oMathPara xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math">
                                      <m:oMath>
                                        <m:r><m:t>E=m</m:t></m:r>
                                        <m:sSup><m:e><m:r><m:t>c</m:t></m:r></m:e><m:sup><m:r><m:t>2</m:t></m:r></m:sup></m:sSup>
                                      </m:oMath>
                                    </m:oMathPara>
                                  </a14:m>
                                </mc:Choice>
                                <mc:Fallback><a:r><a:t>[FallbackImage]</a:t></a:r></mc:Fallback>
                              </mc:AlternateContent>
                            </a:p>
                          </p:txBody>
                        </p:sp>
                      </p:spTree></p:cSld>
                    </p:sld>""",
                )
                zf.writestr(
                    "ppt/slides/_rels/slide1.xml.rels",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                      <Relationship Id="rIdCx" Type="http://schemas.microsoft.com/office/2014/relationships/chartEx" Target="../charts/chartEx1.xml"/>
                    </Relationships>""",
                )
                zf.writestr(
                    "ppt/charts/chartEx1.xml",
                    """<?xml version="1.0" encoding="UTF-8"?>
                    <cx:chartSpace xmlns:cx="http://schemas.microsoft.com/office/drawing/2014/chartex">
                      <cx:chartData>
                        <cx:data id="0">
                          <cx:strDim type="cat">
                            <cx:lvl ptCount="3">
                              <cx:pt idx="0">Start ARR</cx:pt>
                              <cx:pt idx="1">Expansion</cx:pt>
                              <cx:pt idx="2">End ARR</cx:pt>
                            </cx:lvl>
                          </cx:strDim>
                          <cx:numDim type="val">
                            <cx:lvl ptCount="3">
                              <cx:pt idx="0">100</cx:pt>
                              <cx:pt idx="1">25</cx:pt>
                              <cx:pt idx="2">125</cx:pt>
                            </cx:lvl>
                          </cx:numDim>
                        </cx:data>
                      </cx:chartData>
                      <cx:chart>
                        <cx:title><cx:tx><cx:txData><cx:v>ARR Bridge</cx:v></cx:txData></cx:tx></cx:title>
                        <cx:plotArea>
                          <cx:plotAreaRegion>
                            <cx:series layoutId="waterfall">
                              <cx:tx><cx:txData><cx:v>FY26 Bridge</cx:v></cx:txData></cx:tx>
                              <cx:dataId val="0"/>
                            </cx:series>
                          </cx:plotAreaRegion>
                        </cx:plotArea>
                      </cx:chart>
                    </cx:chartSpace>""",
                )

            pres = parse_pptx(p)
            s = pres.slides[0]
            self.assertIn("E=mc^2", "\n".join(s.all_paragraphs))
            self.assertEqual(len(s.charts), 1)
            self.assertEqual(s.charts[0].title, "ARR Bridge")
            self.assertEqual(s.charts[0].chart_type, "Waterfall Chart")
            self.assertEqual(s.charts[0].series[0].categories, ["Start ARR", "Expansion", "End ARR"])
            self.assertEqual(s.charts[0].series[0].values, ["100", "25", "125"])

    def test_v030_superscript_subscript_ruby_and_strikethrough_preservation(self) -> None:
        from slidediff.diff import diff_presentations

        with tempfile.TemporaryDirectory() as tmp:
            p_old = Path(tmp) / "old.pptx"
            p_new = Path(tmp) / "new.pptx"

            def _make_deck(path: Path, body_xml: str) -> None:
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr(
                        "ppt/presentation.xml",
                        """<?xml version="1.0" encoding="UTF-8"?>
                        <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                                        xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                          <p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
                        </p:presentation>""",
                    )
                    zf.writestr(
                        "ppt/_rels/presentation.xml.rels",
                        """<?xml version="1.0" encoding="UTF-8"?>
                        <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                          <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
                        </Relationships>""",
                    )
                    zf.writestr(
                        "ppt/slides/slide1.xml",
                        f"""<?xml version="1.0" encoding="UTF-8"?>
                        <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                               xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
                          <p:cSld><p:spTree><p:sp>
                            <p:nvSpPr><p:cNvPr id="2" name="Body"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
                            <p:spPr/>
                            <p:txBody><a:bodyPr/><a:lstStyle/>{body_xml}</p:txBody>
                          </p:sp></p:spTree></p:cSld>
                        </p:sld>""",
                    )

            old_xml = """
              <a:p>
                <a:r><a:t>Scale: 10</a:t></a:r>
                <a:r><a:rPr baseline="30000"/><a:t>8</a:t></a:r>
                <a:r><a:t> H</a:t></a:r>
                <a:r><a:rPr baseline="-25000"/><a:t>2</a:t></a:r>
                <a:r><a:t>O </a:t></a:r>
                <a:r><a:rPr baseline="30000"/><a:t>max</a:t></a:r>
              </a:p>
              <a:p>
                <a:ruby>
                  <a:rubyBase><a:r><a:t>東京</a:t></a:r></a:rubyBase>
                  <a:rt><a:r><a:t>とうきょう</a:t></a:r></a:rt>
                </a:ruby>
              </a:p>
              <a:p><a:r><a:t>$1.2M</a:t></a:r></a:p>
            """
            new_xml = """
              <a:p><a:r><a:t>Scale: 108 H2O max</a:t></a:r></a:p>
              <a:p>
                <a:ruby>
                  <a:rubyBase><a:r><a:t>東京</a:t></a:r></a:rubyBase>
                  <a:rt><a:r><a:t>とうきょう</a:t></a:r></a:rt>
                </a:ruby>
              </a:p>
              <a:p><a:r><a:rPr strike="sngStrike"/><a:t>$1.2M</a:t></a:r></a:p>
            """
            _make_deck(p_old, old_xml)
            _make_deck(p_new, new_xml)

            pres_old = parse_pptx(p_old)
            pres_new = parse_pptx(p_new)
            old_text = "\n".join(pres_old.slides[0].all_paragraphs)
            new_text = "\n".join(pres_new.slides[0].all_paragraphs)
            self.assertIn("10⁸", old_text)
            self.assertIn("H₂O", old_text)
            self.assertIn("^{max}", old_text)
            self.assertIn("東京(とうきょう)", old_text)
            self.assertIn("~~$1.2M~~", new_text)

            # 10^8 vs 108 and $1.2M vs ~~$1.2M~~ MUST produce a real diff!
            res = diff_presentations(pres_old, pres_new)
            self.assertEqual(res.summary.modified, 1)

    def test_v040_slide_section_extraction_and_diff(self) -> None:
        from slidediff.diff import diff_presentations

        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "sec1.pptx"
            p2 = Path(tmp) / "sec2.pptx"

            def _make_sec_deck(path: Path, sec_name: str) -> None:
                with zipfile.ZipFile(path, "w") as zf:
                    zf.writestr(
                        "ppt/presentation.xml",
                        f"""<?xml version="1.0" encoding="UTF-8"?>
                        <p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                                        xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                                        xmlns:p14="http://schemas.microsoft.com/office/powerpoint/2010/main">
                          <p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>
                          <p:extLst><p:ext uri="{{521415D9-36F7-43E2-AB2F-B90AF26B5E84}}">
                            <p14:sectionLst>
                              <p14:section name="{sec_name}" id="{{1}}">
                                <p14:sldIdLst><p14:sldId id="256"/></p14:sldIdLst>
                              </p14:section>
                            </p14:sectionLst>
                          </p:ext></p:extLst>
                        </p:presentation>""",
                    )
                    zf.writestr(
                        "ppt/_rels/presentation.xml.rels",
                        """<?xml version="1.0" encoding="UTF-8"?>
                        <Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
                          <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" Target="slides/slide1.xml"/>
                        </Relationships>""",
                    )
                    zf.writestr(
                        "ppt/slides/slide1.xml",
                        """<?xml version="1.0" encoding="UTF-8"?>
                        <p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main"
                               xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
                          <p:cSld><p:spTree><p:sp>
                            <p:nvSpPr><p:cNvPr id="2" name="Title"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
                            <p:spPr/>
                            <p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Roadmap</a:t></a:r></a:p></p:txBody>
                          </p:sp></p:spTree></p:cSld>
                        </p:sld>""",
                    )

            _make_sec_deck(p1, "Q3 Review")
            _make_sec_deck(p2, "Q4 Strategy")
            pres1 = parse_pptx(p1)
            pres2 = parse_pptx(p2)
            self.assertEqual(pres1.slides[0].section_name, "Q3 Review")
            self.assertEqual(pres2.slides[0].section_name, "Q4 Strategy")
            res = diff_presentations(pres1, pres2)
            self.assertEqual(res.summary.modified, 1)
            self.assertIn("Section: 'Q3 Review' -> 'Q4 Strategy'", res.slides[0].metadata_changes)


if __name__ == "__main__":
    unittest.main()
