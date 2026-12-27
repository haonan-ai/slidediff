# `slidediff`

**100% 本地离线、核心零依赖的 PowerPoint（`.pptx`）语义 + 视觉差异比对、单文件交互式 HTML 审阅报告与原生 Git Diff 工具。**

[English](README.md) | [简体中文](README_ZH.md) | [零安装纯本地网页版](https://haonan-ai.github.io/slidediff/) · [下载单文件 .pyz](https://github.com/haonan-ai/slidediff/releases) · [社区讨论区](https://github.com/haonan-ai/slidediff/discussions)

[![PyPI](https://img.shields.io/pypi/v/slidediff.svg)](https://pypi.org/project/slidediff/)
[![CI](https://github.com/haonan-ai/slidediff/actions/workflows/ci.yml/badge.svg)](https://github.com/haonan-ai/slidediff/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/haonan-ai/slidediff)](https://github.com/haonan-ai/slidediff/releases)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776AB.svg)](pyproject.toml)
[![核心零依赖](https://img.shields.io/badge/Core%20Dependencies-0%20(仅标准库)-10B981.svg)](pyproject.toml)

---

## 为什么做 `slidediff`？

微软自 **Microsoft 365 PowerPoint v2502** 起永久移除了 Windows 版内置的“比较与合并（Compare and Merge）”功能，而 PowerPoint for Mac、Web 版、Google Slides 与 LibreOffice Impress 从未原生支持幻灯片对比。

在咨询、企业汇报、法务合规、科研与产品评审场景中，涉密 `.pptx` 无法上传第三方云端比对网站，也不可能要求外部协作者一律切到 OneDrive。靠肉眼双窗口核对或导出 PDF 对比，极易漏掉**演讲者备注、嵌入式图表底层数值改动、批注、隐藏页以及页面重排**。

`slidediff` 在 **Linux / macOS / Windows** 上 **100% 离线运行**：

- **核心零第三方依赖**：纯 Python 3.10+ 标准库直接解析 ISO/IEC 29500 OOXML（`.pptx`），无需安装 PowerPoint 或 LibreOffice 即可完成全要素语义 Diff。
- **重排感知对齐（匈牙利最优匹配 + LIS 移动检测）**：开头插入封面页不会导致后续 20 页全部错位标红，精准区分 `ADDED`、`REMOVED`、`MODIFIED`、`MOVED` 与 `MOVED + MODIFIED`。
- **全要素深度提取与中英日韩（CJK）词/字级 Diff**：覆盖**标题、正文与超链接、PowerPoint 原生数学公式（`<a14:m>`/`<m:oMath>`）、嵌套组合图形、SmartArt、表格逐格变化（含行列增删）、常规图表与 Office 365 扩展图表（瀑布图/漏斗图/树状图，自动算 Δ 与涨幅百分比）、演讲者备注、传统/现代批注、图片/媒体 SHA-256 替换检测、隐藏页状态及文档元数据**，并基于视觉阅读坐标消除纯图层上下移动误报。
- **可离线分享的单文件交互式 HTML 审阅报告（`--html`）**：零外部 CDN 链接、严格防 XSS 转义，支持暗黑模式、侧边栏多维筛选、全文搜索、本地审阅勾选（`localStorage`）以及一键复制 Markdown 变更摘要。
- **渐进增强视觉像素 Diff（`--visual`）**：若本机安装 LibreOffice + `pdftoppm` + Pillow，自动渲染每页并在 HTML 报告中提供**并排视图、绯红像素差异高亮、交互式前后拖拽对比滑块**（内置隐藏页 1:1 页码防错位机制）。
- **原生 Git 集成**：执行一次 `slidediff git-install`，即可直接用 `git diff` 和 `git log -p` 清晰查看 `.pptx` 历史改动。

![slidediff 离线交互式 HTML 审阅报告预览](assets/html-report-preview.png)

---

## 快速开始（≤ 3 步）

> **免安装网页版（无需装 Python / 无需开终端）**：直接访问 **[haonan-ai.github.io/slidediff](https://haonan-ai.github.io/slidediff/)** 拖入两份 `.pptx` 即可在浏览器本地（WebAssembly + `CSP connect-src 'none'` 断网级锁死，0 字节上传）完成对比与报告下载。

### 1. 安装 CLI（或零安装体验）

```bash
# 方式 A：通过 PyPI / uvx 一行命令运行或安装（核心零第三方依赖）
uvx slidediff demo --html demo_report.html
pip install slidediff          # 或：pipx install slidediff

# 方式 B：安装含 Pillow 的视觉 Diff 可选扩展
pip install "slidediff[visual]"

# 方式 C：下载单文件可执行包（仅 50 KB，零依赖，仅需 Python 3.10+）
curl -fsSLO https://github.com/haonan-ai/slidediff/releases/latest/download/slidediff.pyz
python3 slidediff.pyz demo --html demo_report.html
```

### 2. 对比两份 `.pptx` 演示文稿

```bash
# 终端彩色语义对比
slidediff before.pptx after.pptx

# 生成可发给同事的离线单文件 HTML 审阅报告（可加 --visual 开启视觉像素对比）
slidediff before.pptx after.pptx --html review.html --visual

# 导出 GitHub/飞书/Notion 兼容的 Markdown 变更摘要（传 `-` 直接输出到标准输出）
slidediff before.pptx after.pptx --markdown diff.md

# CI / 自动化门禁（有差异返回退出码 1，无差异返回 0）并导出结构化 JSON
slidediff before.pptx after.pptx --json diff.json --exit-code
```

### 3. 开启 `git diff` 原生支持 `.pptx`

```bash
slidediff git-install          # 仓库内生效（加 --global 全局生效）
git diff presentation.pptx
```

---

## 可选视觉像素 Diff 环境准备

核心语义 Diff、离线 HTML 报告、JSON 与 Git 集成**仅需 Python 3.10+**。如需启用 `--visual`：

- **Ubuntu / Debian**：`sudo apt install libreoffice-impress poppler-utils && pip install "slidediff[visual]"`
- **macOS**：`brew install --cask libreoffice && brew install poppler && pip install "slidediff[visual]"`
- 运行 `slidediff check-env` 检查环境就绪状态。

---

## 本地开发与验证

```bash
python3 -m compileall -q src tests scripts
PYTHONPATH=src python3 -W error -m unittest discover -s tests -v
python3 scripts/build_zipapp.py
```

详见 [CONTRIBUTING.md](CONTRIBUTING.md) 与 [CHANGELOG.md](CHANGELOG.md)。

## 许可证

MIT © [haonan-ai](https://github.com/haonan-ai)
