"""Unit tests for reorder-aware slide alignment and fine-grained semantic diffing."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from slidediff.demo import DemoChartSpec, DemoSlideSpec, build_pptx, make_solid_png
from slidediff.diff import DiffOptions, diff_pptx_files


class TestAlignAndDiff(unittest.TestCase):
    def test_insert_at_beginning_does_not_flag_following_slides_as_moved(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base = [
                DemoSlideSpec(title="Intro", bullets=[(0, "Welcome everyone")]),
                DemoSlideSpec(title="Architecture", bullets=[(0, "Modular OOXML engine")]),
                DemoSlideSpec(title="Summary", bullets=[(0, "Next steps for Q4")]),
            ]
            inserted = [
                DemoSlideSpec(title="New Cover", bullets=[(0, "Confidential Board Deck")]),
                *base,
            ]
            p1 = build_pptx(root / "v1.pptx", base)
            p2 = build_pptx(root / "v2.pptx", inserted)

            dd = diff_pptx_files(str(p1), str(p2))
            self.assertEqual(dd.summary.added, 1)
            self.assertEqual(dd.summary.moved, 0)
            self.assertEqual(dd.summary.moved_modified, 0)
            self.assertEqual(dd.summary.unchanged, 3)

    def test_explicit_slide_reorder_detected_by_lis(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            s1 = DemoSlideSpec(title="Alpha", bullets=[(0, "First section content")])
            s2 = DemoSlideSpec(title="Beta", bullets=[(0, "Second section content")])
            s3 = DemoSlideSpec(title="Gamma", bullets=[(0, "Third section content")])
            s4 = DemoSlideSpec(title="Delta", bullets=[(0, "Fourth section content")])
            p1 = build_pptx(root / "v1.pptx", [s1, s2, s3, s4])
            # Move Delta from #4 to #1
            p2 = build_pptx(root / "v2.pptx", [s4, s1, s2, s3])

            dd = diff_pptx_files(str(p1), str(p2))
            self.assertEqual(dd.summary.moved, 1)
            self.assertEqual(dd.summary.unchanged, 3)
            moved = [s for s in dd.slides if s.status == "moved"]
            self.assertEqual(len(moved), 1)
            self.assertEqual(moved[0].old_index, 4)
            self.assertEqual(moved[0].new_index, 1)
            self.assertEqual(moved[0].new_title, "Delta")

    def test_cjk_inline_diff_and_chart_numeric_deltas(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = build_pptx(
                root / "v1.pptx",
                [
                    DemoSlideSpec(
                        title="2026 年度增长目标",
                        bullets=[(0, "重点推进华东与华南市场扩张")],
                        chart=DemoChartSpec(
                            title="季度营收",
                            categories=["Q1", "Q2"],
                            series=[("企业版", [100.0, 120.0])],
                        ),
                    )
                ],
            )
            p2 = build_pptx(
                root / "v2.pptx",
                [
                    DemoSlideSpec(
                        title="2026 年度核心增长目标",
                        bullets=[(0, "重点推进华东与海外市场扩张")],
                        chart=DemoChartSpec(
                            title="季度营收",
                            categories=["Q1", "Q2"],
                            series=[("企业版", [100.0, 150.0])],
                        ),
                    )
                ],
            )

            dd = diff_pptx_files(str(p1), str(p2))
            self.assertEqual(dd.summary.modified, 1)
            sd = dd.slides[0]
            self.assertIsNotNone(sd.title_diff)
            ins_tokens = [sp.text for sp in sd.title_diff.spans if sp.tag == "insert"]
            self.assertEqual("".join(ins_tokens), "核心")

            # Body CJK inline replacement: 华南 -> 海外
            body_mod = next(d for d in sd.text_diffs if d.kind == "replace")
            del_text = "".join(sp.text for sp in body_mod.spans if sp.tag == "delete")
            ins_text = "".join(sp.text for sp in body_mod.spans if sp.tag == "insert")
            self.assertEqual(del_text, "华南")
            self.assertEqual(ins_text, "海外")

            # Chart numeric delta: 120 -> 150 (+30, +25%)
            self.assertEqual(len(sd.chart_diffs), 1)
            vc = sd.chart_diffs[0].value_changes[0]
            self.assertEqual(vc.category, "Q2")
            self.assertEqual(vc.delta, 30.0)
            self.assertEqual(vc.pct_change, 25.0)

    def test_table_diff_and_media_replacement(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img1 = make_solid_png(120, 80, (255, 0, 0))
            img2 = make_solid_png(120, 80, (0, 0, 255))
            p1 = build_pptx(
                root / "v1.pptx",
                [
                    DemoSlideSpec(
                        title="KPI",
                        table=[["Name", "Val"], ["Latency", "120ms"], ["Uptime", "99.9%"]],
                        image=("fig.png", img1),
                    )
                ],
            )
            p2 = build_pptx(
                root / "v2.pptx",
                [
                    DemoSlideSpec(
                        title="KPI",
                        table=[["Name", "Val"], ["Latency", "45ms"], ["Uptime", "99.99%"], ["Errors", "0"]],
                        image=("fig.png", img2),
                    )
                ],
            )

            dd = diff_pptx_files(str(p1), str(p2))
            sd = dd.slides[0]
            self.assertEqual(len(sd.table_diffs), 1)
            tdiff = sd.table_diffs[0]
            self.assertEqual(tdiff.old_shape, (3, 2))
            self.assertEqual(tdiff.new_shape, (4, 2))
            self.assertTrue(any(r.kind == "added" and r.new_cells == ["Errors", "0"] for r in tdiff.rows))
            self.assertEqual(len(sd.media_changes), 1)
            self.assertEqual(sd.media_changes[0].kind, "replaced")

    def test_ignore_options_suppress_matching_differences(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = build_pptx(
                root / "v1.pptx",
                [
                    DemoSlideSpec(
                        title="Overview",
                        bullets=[(0, "Hello   World")],
                        notes=["Old note"],
                        comments=[("Alice", "2026-01-01T00:00:00Z", "Note A")],
                        image=("a.png", make_solid_png(32, 32, (1, 2, 3))),
                    )
                ],
                author="Alice",
                last_modified_by="Alice",
            )
            p2 = build_pptx(
                root / "v2.pptx",
                [
                    DemoSlideSpec(
                        title="overview",
                        bullets=[(0, "hello world")],
                        notes=["New note"],
                        comments=[("Bob", "2026-01-02T00:00:00Z", "Note B")],
                        image=("a.png", make_solid_png(32, 32, (9, 8, 7))),
                    )
                ],
                author="Alice",
                last_modified_by="Bob",
            )
            opts = DiffOptions(
                ignore_notes=True,
                ignore_comments=True,
                ignore_metadata=True,
                ignore_media=True,
                ignore_case=True,
                ignore_whitespace=True,
            )
            dd = diff_pptx_files(str(p1), str(p2), options=opts)
            self.assertEqual(dd.summary.total_changed, 0)
            self.assertEqual(dd.deck_metadata_changes, [])

    def test_python_pptx_real_world_compatibility(self) -> None:
        """If python-pptx is installed in dev environment, verify real python-pptx output parses cleanly."""
        try:
            from pptx import Presentation
            from pptx.chart.data import CategoryChartData
            from pptx.enum.chart import XL_CHART_TYPE
            from pptx.util import Inches
        except ImportError:
            self.skipTest("python-pptx not installed")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = []
            for ver, val in [(1, 10.5), (2, 18.0)]:
                prs = Presentation()
                s1 = prs.slides.add_slide(prs.slide_layouts[1])
                s1.shapes.title.text = f"Real Deck v{ver}"
                s1.placeholders[1].text = "Bullet one\nBullet two"
                s1.notes_slide.notes_text_frame.text = f"Speaker note v{ver}"

                s2 = prs.slides.add_slide(prs.slide_layouts[5])
                s2.shapes.title.text = "Sales Chart"
                chart_data = CategoryChartData()
                chart_data.categories = ["East", "West"]
                chart_data.add_series("FY26", (val, 22.0))
                s2.shapes.add_chart(
                    XL_CHART_TYPE.COLUMN_CLUSTERED,
                    Inches(1),
                    Inches(1.5),
                    Inches(6),
                    Inches(4),
                    chart_data,
                )
                out = root / f"real_v{ver}.pptx"
                prs.save(str(out))
                paths.append(out)

            dd = diff_pptx_files(str(paths[0]), str(paths[1]))
            self.assertEqual(dd.summary.old_slide_count, 2)
            self.assertEqual(dd.summary.new_slide_count, 2)
            self.assertEqual(dd.summary.modified, 2)
            self.assertEqual(dd.summary.charts_changed_slides, 1)
            self.assertEqual(dd.slides[1].chart_diffs[0].value_changes[0].delta, 7.5)

    def test_image_only_slide_alignment_and_empty_decks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            img_a = make_solid_png(100, 100, (12, 34, 56))
            img_b = make_solid_png(100, 100, (99, 88, 77))
            p1 = build_pptx(
                root / "img1.pptx",
                [
                    DemoSlideSpec(title="", image=("a.png", img_a)),
                    DemoSlideSpec(title="", image=("b.png", img_b)),
                ],
            )
            p2 = build_pptx(
                root / "img2.pptx",
                [
                    DemoSlideSpec(title="", image=("b.png", img_b)),
                    DemoSlideSpec(title="", image=("a.png", img_a)),
                ],
            )
            dd = diff_pptx_files(str(p1), str(p2))
            self.assertEqual(dd.summary.moved, 1)
            self.assertEqual(dd.summary.unchanged, 1)

            # Empty decks compare cleanly without crashing
            e1 = build_pptx(root / "empty1.pptx", [])
            e2 = build_pptx(root / "empty2.pptx", [])
            dd_empty = diff_pptx_files(str(e1), str(e2))
            self.assertEqual(dd_empty.summary.total_changed, 0)

    def test_duplicate_chart_categories_and_z_order_stability(self) -> None:
        import zipfile

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 1. Duplicate category labels (e.g., multi-year Q1/Q2) must NOT overwrite earlier points
            c1 = build_pptx(
                root / "c1.pptx",
                [
                    DemoSlideSpec(
                        title="Multi-Year",
                        chart=DemoChartSpec("ARR", ["Q1", "Q2", "Q1", "Q2"], [("Core", [10.0, 12.0, 20.0, 24.0])]),
                    )
                ],
            )
            c2 = build_pptx(
                root / "c2.pptx",
                [
                    DemoSlideSpec(
                        title="Multi-Year",
                        chart=DemoChartSpec("ARR", ["Q1", "Q2", "Q1", "Q2"], [("Core", [99.0, 12.0, 20.0, 24.0])]),
                    )
                ],
            )
            dd_c = diff_pptx_files(str(c1), str(c2))
            self.assertEqual(dd_c.summary.modified, 1)
            changes = dd_c.slides[0].chart_diffs[0].value_changes
            self.assertEqual(len(changes), 1)
            self.assertEqual(changes[0].category, "Q1 (#1)")
            self.assertEqual(changes[0].delta, 89.0)

            # 2. Bring-to-Front / Send-to-Back (pure Z-order swap with identical coordinates & text)
            base = build_pptx(root / "z0.pptx", [DemoSlideSpec(title="Two Columns")])
            box_left = (
                '<p:sp><p:nvSpPr><p:cNvPr id="10" name="Left"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="500000" y="1500000"/><a:ext cx="3000000" cy="800000"/></a:xfrm></p:spPr>'
                '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Left Summary</a:t></a:r></a:p></p:txBody></p:sp>'
            )
            box_right = (
                '<p:sp><p:nvSpPr><p:cNvPr id="11" name="Right"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>'
                '<p:spPr><a:xfrm><a:off x="4500000" y="1500000"/><a:ext cx="3000000" cy="800000"/></a:xfrm></p:spPr>'
                '<p:txBody><a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Right Details</a:t></a:r></a:p></p:txBody></p:sp>'
            )
            for fname, payload in [("z1.pptx", box_left + box_right), ("z2.pptx", box_right + box_left)]:
                with zipfile.ZipFile(base, "r") as zin, zipfile.ZipFile(root / fname, "w") as zout:
                    for item in zin.infolist():
                        raw = zin.read(item.filename)
                        if item.filename == "ppt/slides/slide1.xml":
                            raw = raw.decode("utf-8").replace("</p:spTree>", payload + "</p:spTree>", 1).encode("utf-8")
                        zout.writestr(item, raw)
            dd_z = diff_pptx_files(str(root / "z1.pptx"), str(root / "z2.pptx"))
            self.assertEqual(dd_z.summary.total_changed, 0)
            self.assertEqual(dd_z.slides[0].status, "unchanged")


if __name__ == "__main__":
    unittest.main()
