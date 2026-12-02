# course-report-skill

中文课程报告排版 skill（`course-report`）的维护项目：把结构化 Markdown 用 LaTeX（`ctexart` + xelatex）排成带封面、自动目录、论文式摘要、分节页码的规范 PDF。

> v4 起后端从 DOCX 换成 LaTeX，只输出 PDF；v3 及以前的 DOCX 版本见 git 历史。

首个提交是原版 v2（DOCX 后端），后续改进见 git 历史和 [docs/CHANGELOG.md](docs/CHANGELOG.md)。

## 依赖

- Python 3.10+，依赖见 `requirements.txt`（`pip install -r requirements.txt`）
- pandoc ≥ 3.0：系统安装的，或 `pypandoc_binary` 自带的，或用环境变量 `PANDOC` 指定
- xelatex：TeX Live / MiKTeX / TinyTeX 均可，或用环境变量 `XELATEX` 指定；缺宏包时 `probe_env.py` 会列出
- 字体：宋体 SimSun、黑体 SimHei（缺失时 ctexart 退回替代字体）

## 目录结构

```
course-report/          skill 本体（SKILL.md、scripts/、references/、templates/、tests/）
docs/issues.md          v2（DOCX 版）问题清单，留作历史
docs/CHANGELOG.md       版本更新记录
tools/package.py        打包成 dist/course-report-<版本>.zip
tools/test_package.py   打包测试（确认个人署名等文件不进 zip）
tools/test_check_delivery.py   交付检查脚本的测试
```

## 个人默认署名

`course-report/templates/defaults.yaml` 是示例值。复制为同目录下的 `defaults.local.yaml` 再改成自己的姓名、学号（该文件已在 `.gitignore` 中），脚本会优先读取它。

## 运行

```powershell
python course-report/scripts/probe_env.py      # 环境探测
python course-report/scripts/selftest.py       # 自检（LaTeX 全流程 + PDF 结构与版面）
python course-report/scripts/build_report.py report.md --out out/   # → out/report.pdf
python course-report/scripts/preview_pages.py out/report.pdf        # 逐页 PNG
python course-report/scripts/check_delivery.py out/report.pdf [代码包.zip]   # 交付检查：工具痕迹、PDF 元数据、图表编号、页底留白
```

课程格式和默认不同（无封面、页眉写学号姓名、固定行距、引用平排或页下注等）时，在 front matter 里用 `header_left` / `header_right`、`line_skip`、`cite_style` 等选项，写法见 `course-report/references/markdown-spec.md`。

## 打包

```powershell
python tools/package.py v4                  # → dist/course-report-v4.zip
python tools/package.py v4 --out 其他目录   # 输出到指定目录
python tools/test_package.py                # 打包测试
```

## 许可证

[MIT](LICENSE)
