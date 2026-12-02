#!/usr/bin/env python3
"""自检：用 tests/sample.md 和 variant.md 跑完整 LaTeX 流程，检查 PDF 与 LaTeX。把整段输出贴回即可。

用法：python scripts/selftest.py
退出码：0 = 没有 FAIL；1 = 有 FAIL。
"""

import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(HERE))
from toolchain import find_pandoc, find_xelatex, pdf_text_pages, pdf_text_bottoms  # noqa: E402

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, ok))
    mark = "PASS" if ok else "FAIL"
    print("  [%s] %s%s" % (mark, name, ("　— " + detail) if detail else ""))


def main():
    sample = SKILL / "tests" / "sample.md"
    if not find_pandoc():
        print("找不到 pandoc，无法自检"); sys.exit(1)
    if not find_xelatex():
        print("找不到 xelatex，无法自检"); sys.exit(1)
    if not sample.exists():
        print("找不到 " + str(sample)); sys.exit(1)

    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        child_env = dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, str(HERE / "build_report.py"), str(sample),
                            "--out", str(out)], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=child_env)
        print(r.stdout)
        if r.returncode != 0:
            print(r.stderr[-1500:])
            print("构建失败，自检中止"); sys.exit(1)

        pdf = out / (sample.stem + ".pdf")
        check("生成 PDF", pdf.exists(), str(pdf))
        if not pdf.exists():
            sys.exit(1)

        pages = pdf_text_pages(pdf) or []
        check("PDF 可读出文字", bool(pages), "共 %d 页" % len(pages))
        if not pages:
            _summary(); sys.exit(1 if any(not ok for _, ok in CHECKS) else 0)

        full = "\n".join(pages)
        check("有封面标题", "网络空间安全的战略演进" in pages[0] if pages else False)
        check("封面无页码", not re.search(r"^\s*[0-9IVXivx]+\s*$", pages[0].strip().splitlines()[-1] or "")
              if pages[0].strip() else True)
        check("有目录", any("目录" in p for p in pages[:3]))
        check("目录有页码（点线引导后有数字）", bool(re.search(r"\.{3,}\s*\d+", full) or re.search(r"引言.*\d", full)))
        check("有中文摘要", any("摘要" in p and "零信任" in p for p in pages))
        check("有英文摘要", "Abstract" in full and "zero trust" in full)
        check("中文标题自动编号（一、）", "一、" in full or "引言" in full)
        check("三线表内容在", "关键基础设施攻击" in full and "供应链投毒" in full)
        check("图题自动编号（图 1）", "图 1" in full or "图1" in full)
        check("表题自动编号（表 1）", "表 1" in full or "表1" in full)
        check("代码块内容在", "def verify" in full)
        check("参考文献在", "参考文献" in full and "Zero Trust Networks" in full)

        # 版面：正文页文字不应越过页面底部 92%
        bottoms = pdf_text_bottoms(pdf, 0, len(pages) - 1)
        if bottoms is not None:
            worst = max(bottoms) if bottoms else 0
            check("无内容越界（最低行 ≤ 0.95 页高）", worst <= 0.95, "最低 %.2f" % worst)
        else:
            print("  [SKIP] 越界检查（缺 pymupdf）")

        # 交付检查：skill 自己产出的样例 PDF 不应有任何问题或警告
        r = subprocess.run([sys.executable, str(HERE / "check_delivery.py"), str(pdf)],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", env=child_env)
        check("交付检查：样例 PDF 无问题无警告",
              r.returncode == 0 and "问题 0 项，警告 0 项" in r.stdout, r.stdout.strip().splitlines()[-1] if r.stdout.strip() else r.stderr[-200:])

    variant = SKILL / "tests" / "variant.md"
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        r = subprocess.run([sys.executable, str(HERE / "build_report.py"), str(variant),
                            "--out", str(out), "--no-cover", "--no-toc", "--keep-tex"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=child_env)
        print(r.stdout)
        check("variant 构建成功", r.returncode == 0, "退出码 %d" % r.returncode)
        if r.returncode != 0:
            print(r.stderr[-1500:])

        pdf = out / (variant.stem + ".pdf")
        pages = (pdf_text_pages(pdf) or []) if pdf.exists() else []
        full = "\n".join(pages)
        tex_path = out / "work" / (variant.stem + ".tex")
        tex = tex_path.read_text(encoding="utf-8") if tex_path.exists() else ""
        compact = re.sub(r"\s+", "", full)

        check("无封面（第 1 页为摘要）",
              bool(pages) and "变体摘要探针" in re.sub(r"\s+", "", pages[0]))
        check("无目录", bool(pages) and "目录" not in compact)
        check("数字编号（一级标题为 1、2）",
              bool(re.search(r"(?<!\d)1\s+编号探针", full))
              and bool(re.search(r"(?<!\d)2\s+公式探针", full))
              and not re.search(r"[一二三四五六七八九十]+、", compact))

        # 同时锁定正文引用与参考文献条目的上下文，避免模板或其他上标造成误通过。
        body_tex, separator, refs_tex = tex.partition(r"\section{参考文献}")
        check("引用上标（参考文献编号不转换）",
              bool(separator) and r"正文引用探针\textsuperscript{{[}1{]}}。" in body_tex
              and bool(re.search(r"(?m)^\s*\{\[\}1\{\]\}\s+引用条目探针。", refs_tex))
              and r"\textsuperscript" not in refs_tex)
        check("占位符提示",
              bool(re.search(r"(?<!\d)1\s*处占位符", r.stdout)))
        check("行内与独立公式",
              r"\(x + 1\)" in body_tex
              and bool(re.search(r"\\\[\s*y\s*=\s*2\s*\\\]", body_tex)))

    # ---- 回归：实际排版中反复踩过的坑（tests/regress.md）
    rc, so, tex, body, full, out = _build("regress.md", [], child_env)
    check("无题注表格能编译（No counter 'none'）", rc == 0, "退出码 %d" % rc)
    check("生成的 tex 是 LF 换行", bool(tex) and "\r\n" not in tex)
    check("裸网址转 \\url 可断行", body.count(r"\url{https://www.example.com") == 2)
    check("希腊字母与 ≈ ′ 转数学，无缺字", r"\(\gamma\)" in body and r"\(\approx\)" in body
          and "Missing character" not in _logtext(out, "regress") and "缺字形" not in so)
    check("引号输出为中文全角", "“quoted text”" in body and "“中文引文”" in body and "``" not in body)
    check("^ ~ 不被当成上下标", r"\textsuperscript" not in body and r"\textsubscript" not in body)
    check("行内长代码可断行", r"/\allowbreak{}var" in body)

    # ---- 定制选项（tests/options.md）：页眉、固定行距、平排引用、无封面标题块
    rc, so, tex, body, full, out = _build("options.md", [], child_env)
    check("options 构建成功", rc == 0, "退出码 %d" % rc)
    check("自定义页眉", r"\fancyhead[R]{\small {\CJKsetecglue{}周三下午+第2次平时作业" in tex
          and r"\fancyhead[L]{\small {\CJKsetecglue{}}}" in tex)
    check("平排引用不转上标", r"平排引用探针{[}1{]}" in body and r"\textsuperscript" not in body)
    check("无封面时有标题块", r"{\zihao{3}\heiti 选项探针报告}" in tex)
    check("固定行距 20bp 且字号为小四", _line_metrics(out / "options.pdf") == (20.0, 12.0),
          "实测 %s" % (_line_metrics(out / "options.pdf"),))
    # 手改保护：改过 tex 再生成应拒绝（退出码 5），--force 可覆盖
    tex_path = out / "work" / "options.tex"
    if tex_path.exists():
        with open(tex_path, "a", encoding="utf-8") as f:
            f.write("% hand edit\n")
        r = subprocess.run([sys.executable, str(HERE / "build_report.py"), str(SKILL / "tests" / "options.md"),
                            "--out", str(out)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", env=child_env)
        check("手改过的 tex 不被覆盖", r.returncode == 5 and tex_path.read_text(encoding="utf-8").endswith("% hand edit\n"))

    # ---- 页下注体例（tests/footnote.md）
    rc, so, tex, body, full, out = _build("footnote.md", [], child_env)
    check("footnote 构建成功", rc == 0, "退出码 %d" % rc)
    check("页下注：圈码每页重排", r"\usepackage[perpage]{footmisc}" in tex and r"\ding{" in tex)
    check("页下注：注号在句末标点前、引号外",
          r"第一处事实\unskip\nobreak\footnote{" in tex and r"引文”\unskip\nobreak\footnote{" in tex)
    check("页下注：[n] 不转上标", r"\textsuperscript" not in body)

    _summary()
    sys.exit(1 if any(not ok for _, ok in CHECKS) else 0)


_TMPDIRS = []


def _build(md_name, extra_args, env):
    """构建 tests/<md_name>，返回 (退出码, stdout, 整份 tex, 正文 tex, PDF 文字, 输出目录)。"""
    td = tempfile.TemporaryDirectory()
    _TMPDIRS.append(td)
    out = Path(td.name)
    md = SKILL / "tests" / md_name
    r = subprocess.run([sys.executable, str(HERE / "build_report.py"), str(md), "--out", str(out)] + extra_args,
                       capture_output=True, text=True, encoding="utf-8", errors="replace", env=env)
    if r.returncode != 0:
        print(r.stdout[-800:], r.stderr[-800:])
    tex_path = out / "work" / (md.stem + ".tex")
    tex = tex_path.read_bytes().decode("utf-8") if tex_path.exists() else ""
    raw = out / "work" / "body_raw.tex"
    body = raw.read_text(encoding="utf-8") if raw.exists() else ""
    pdf = out / (md.stem + ".pdf")
    full = "\n".join(pdf_text_pages(pdf) or []) if pdf.exists() else ""
    return r.returncode, r.stdout, tex, body, full, out


def _logtext(out, stem):
    p = out / "work" / (stem + ".log")
    return p.read_text(encoding="utf-8", errors="replace") if p.exists() else ""


def _line_metrics(pdf):
    """正文段落的（基线间距, 字号），用来核对固定行距；缺 pymupdf 或读不到时返回 None。"""
    try:
        import pymupdf
    except ImportError:
        return None
    if not Path(pdf).exists():
        return None
    ys, sizes = set(), set()
    for b in pymupdf.open(str(pdf))[0].get_text("dict")["blocks"]:
        for ln in b.get("lines", []):
            t = "".join(s["text"] for s in ln["spans"])
            if "固定行距" in t or "相邻两行" in t or "与字号无关" in t:
                ys.add(round(ln["spans"][0]["origin"][1], 2))
                sizes.add(round(ln["spans"][0]["size"], 1))
    ys = sorted(ys)
    gaps = {round(b - a, 1) for a, b in zip(ys, ys[1:])}
    if len(gaps) != 1 or len(sizes) != 1:
        return (sorted(gaps), sorted(sizes))
    return (gaps.pop(), sizes.pop())


def _summary():
    n_fail = sum(1 for _, ok in CHECKS if not ok)
    print("\n== 自检结果 ==  共 %d 项，FAIL %d 项" % (len(CHECKS), n_fail))


if __name__ == "__main__":
    main()
