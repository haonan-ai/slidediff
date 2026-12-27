"""Integration tests for CLI, HTML XSS safety, JSON schema, Git textconv, and visual diff."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from slidediff.cli import main
from slidediff.demo import DemoSlideSpec, build_pptx, generate_demo_decks
from slidediff.diff import diff_pptx_files
from slidediff.git_integration import install_git_driver, render_textconv
from slidediff.render_html import render_html
from slidediff.visual import VisualToolchain, attach_visual_diffs, detect_visual_toolchain


class TestRenderersAndCli(unittest.TestCase):
    def test_html_report_is_offline_and_xss_safe(self) -> None:
        import re

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            payload_title = 'Safe </script><script>alert("xss-title")</script>'
            payload_body = 'Normal text "><img src=x onerror=alert("xss-body")>'
            payload_note = "<svg/onload=alert('xss-note')>"
            from slidediff.demo import DemoChartSpec

            p1 = build_pptx(
                root / "a.pptx",
                [
                    DemoSlideSpec(
                        title="Safe",
                        bullets=[(0, "Normal text")],
                        table=[["KPI", "Val"], ["Gross Margin", "78%"]],
                        chart=DemoChartSpec("Rev", ["Q1"], [("Core", [10.0])]),
                        notes=["Note 1"],
                    )
                ],
            )
            p2 = build_pptx(
                root / "b.pptx",
                [
                    DemoSlideSpec(
                        title=payload_title,
                        bullets=[(0, payload_body)],
                        table=[["KPI", "Val"], ["Gross Margin", "82%"]],
                        chart=DemoChartSpec("Rev", ["Q1"], [("Core", [14.0])]),
                        notes=[payload_note],
                        comments=[("<b>Eve</b>", "2026-12-25T00:00:00Z", "<script>evil()</script>")],
                    ),
                    DemoSlideSpec(
                        title="Added Slide With Notes",
                        table=[["ColA", "ColB"], ["UniqueCellToken", "42"]],
                        notes=["Added slide speaker note"],
                    ),
                ],
            )

            dd = diff_pptx_files(str(p1), str(p2))
            html_out = render_html(dd)

            # Must not contain external script/stylesheet links
            self.assertNotIn("https://", html_out)
            self.assertNotIn("http://", html_out)
            # Must strictly escape injected HTML/JS payloads, including inline </script> breakout!
            self.assertNotIn('</script><script>', html_out)
            self.assertNotIn('<script>alert("xss-title")</script>', html_out)
            self.assertNotIn("<script>evil()</script>", html_out)
            self.assertNotIn('<img src=x onerror=alert("xss-body")>', html_out)
            self.assertNotIn("<svg/onload=alert('xss-note')>", html_out)
            self.assertIn("&lt;/script&gt;&lt;script&gt;", html_out)

            # Inline <script> block must remain completely intact (not prematurely closed!)
            scripts = re.findall(r"<script>(.*?)</script>", html_out, flags=re.DOTALL)
            self.assertEqual(len(scripts), 1)
            self.assertIn("applyFilters();", scripts[0])

            # Table cells & added slide notes must be searchable and accurately counted in filter badges
            self.assertIn("gross margin", html_out)
            self.assertIn("uniquecelltoken", html_out)
            self.assertIn('data-filter="data">Tables/Charts (2)</button>', html_out)
            self.assertIn('data-filter="notes">Notes (2)</button>', html_out)

    def test_cli_compare_exit_codes_json_and_html(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1, p2 = generate_demo_decks(root / "decks")
            html_file = root / "out" / "review.html"
            json_file = root / "out" / "diff.json"

            # Different decks -> exit code 1 with --exit-code
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main([str(p1), str(p2), "--html", str(html_file), "--json", str(json_file), "--exit-code", "--no-color"])
            self.assertEqual(rc, 1)
            self.assertTrue(html_file.exists())
            self.assertTrue(json_file.exists())

            data = json.loads(json_file.read_text(encoding="utf-8"))
            self.assertEqual(data["schema_version"], "1.0")
            self.assertEqual(data["tool"], "slidediff")
            self.assertEqual(data["summary"]["added"], 1)
            self.assertEqual(data["summary"]["removed"], 1)

            # Identical decks -> exit code 0 with --exit-code
            buf2 = io.StringIO()
            with redirect_stdout(buf2):
                rc_same = main([str(p1), str(p1), "--exit-code", "--no-color"])
            self.assertEqual(rc_same, 0)
            self.assertIn("No differences detected", buf2.getvalue())

    def test_git_integration_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = Path(td) / "repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True, capture_output=True)

            # Install twice to verify idempotency (use POSIX-quoted sys.executable for cross-platform Git sh)
            python_exe = Path(sys.executable).as_posix()
            python_cmd = f'"{python_exe}" -m slidediff textconv'
            install_git_driver(repo_dir=repo, command=python_cmd)
            install_git_driver(repo_dir=repo, command=python_cmd)

            attrs_lines = (repo / ".gitattributes").read_text(encoding="utf-8").splitlines()
            self.assertEqual(attrs_lines.count("*.pptx diff=pptx"), 1)

            # Commit v1, overwrite with v2, verify real `git diff` renders semantic slide text
            p1, p2 = generate_demo_decks(Path(td) / "samples")
            deck = repo / "quarterly.pptx"
            deck.write_bytes(p1.read_bytes())
            subprocess.run(["git", "add", ".gitattributes", "quarterly.pptx"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "commit", "-m", "v1"], cwd=repo, check=True, capture_output=True)

            deck.write_bytes(p2.read_bytes())
            src_dir = str(Path(__file__).resolve().parents[1] / "src")
            env = {**os.environ, "PYTHONPATH": src_dir, "PYTHONIOENCODING": "utf-8"}
            diff_proc = subprocess.run(
                ["git", "diff", "quarterly.pptx"],
                cwd=repo,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            self.assertIn("Key Performance Indicators", diff_proc.stdout)
            self.assertIn("16.9", diff_proc.stdout)
            self.assertIn("Security & Compliance Milestones", diff_proc.stdout)

            # Direct textconv call
            tc = render_textconv(p1)
            self.assertIn("=== Slide 1:", tc)
            self.assertIn("[Chart:", tc)

    def test_visual_diff_graceful_fallback_when_missing_toolchain(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = generate_demo_decks(Path(td))
            dd = diff_pptx_files(str(p1), str(p2))
            missing_tc = VisualToolchain(soffice=None, pdftoppm=None, has_pillow=False)
            with mock.patch("slidediff.visual.detect_visual_toolchain", return_value=missing_tc):
                attach_visual_diffs(dd, require=False)
                self.assertFalse(dd.visual_enabled)
                self.assertTrue(dd.visual_warnings)
                with self.assertRaises(RuntimeError):
                    attach_visual_diffs(dd, require=True)

    def test_visual_diff_real_hidden_slide_alignment(self) -> None:
        """End-to-end visual diff test verifying hidden slides do not shift PDF page indices."""
        tc = detect_visual_toolchain()
        if not tc.ready:
            self.skipTest("Optional visual toolchain (LibreOffice + pdftoppm + Pillow) not installed")

        with tempfile.TemporaryDirectory() as td:
            p1, p2 = generate_demo_decks(Path(td))
            dd = diff_pptx_files(str(p1), str(p2))
            attach_visual_diffs(dd, dpi=96, require=True)

            self.assertTrue(dd.visual_enabled)
            self.assertEqual(dd.visual_warnings, [])

            # Slide 6 in v2 (moved from Slide 4 in v1) comes AFTER hidden Slide 5 in v2.
            # Its visual diff ratio must be small (< 5%), proving 1:1 hidden-slide alignment!
            roadmap = next(s for s in dd.slides if "Roadmap" in s.new_title)
            self.assertIsNotNone(roadmap.visual)
            self.assertTrue(roadmap.visual.available)
            self.assertLess(roadmap.visual.diff_ratio, 0.05)
            self.assertGreater(roadmap.visual.diff_ratio, 0.0)

    def test_cli_json_stdout_and_error_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = generate_demo_decks(Path(td))
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = main([str(p1), str(p2), "--json", "-"])
            self.assertEqual(rc, 0)
            parsed = json.loads(buf.getvalue())
            self.assertEqual(parsed["summary"]["old_slide_count"], 6)

            # Invalid threshold returns exit code 2
            rc_err = main([str(p1), str(p2), "--threshold", "1.5"])
            self.assertEqual(rc_err, 2)

            # Missing file returns exit code 2
            rc_missing = main([str(Path(td) / "nope.pptx"), str(p2)])
            self.assertEqual(rc_missing, 2)

    def test_web_bundle_builder(self) -> None:
        import importlib.util

        script_path = Path(__file__).resolve().parents[1] / "scripts" / "build_web.py"
        spec = importlib.util.spec_from_file_location("build_web", script_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        with tempfile.TemporaryDirectory() as td:
            out_web = mod.build_web(Path(td) / "web")
            self.assertTrue((out_web / "index.html").is_file())
            self.assertTrue((out_web / "slidediff.pyz").is_file())
            self.assertTrue((out_web / ".nojekyll").is_file())
            index_txt = (out_web / "index.html").read_text(encoding="utf-8")
            self.assertIn("connect-src 'none'", index_txt)
            self.assertIn("./slidediff.pyz", index_txt)

    def test_markdown_renderer_file_and_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1, p2 = generate_demo_decks(Path(td))
            md_file = Path(td) / "pr_diff.md"
            rc = main([str(p1), str(p2), "--markdown", str(md_file), "--no-color"])
            self.assertEqual(rc, 0)
            md_txt = md_file.read_text(encoding="utf-8")
            self.assertIn("# PowerPoint Diff Report (`slidediff`)", md_txt)
            self.assertIn("## Slide Overview", md_txt)
            self.assertIn("**Chart Changes**", md_txt)
            self.assertIn("**Table Changes**", md_txt)
            self.assertIn("**Speaker Notes**", md_txt)

            # `--md -` streams Markdown cleanly to stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc_stdout = main([str(p1), str(p2), "--md", "-"])
            self.assertEqual(rc_stdout, 0)
            self.assertEqual(buf.getvalue(), md_txt)

            # Identical decks emit clean "No differences detected."
            buf_eq = io.StringIO()
            with redirect_stdout(buf_eq):
                rc_eq = main([str(p1), str(p1), "--md", "-", "--exit-code"])
            self.assertEqual(rc_eq, 0)
            self.assertIn("No differences detected.", buf_eq.getvalue())


if __name__ == "__main__":
    unittest.main()
