#!/usr/bin/env python3
"""交付检查脚本：对课程报告 PDF 及待提交附件做四项机器检查（只读，不修改任何文件）。

用法：
  python course-report/scripts/check_delivery.py <PDF> [其他要提交的文件或 .zip ...] [--allow 词 ...] [--blank-threshold 0.30]
"""

import argparse
from collections import namedtuple
from pathlib import Path
import re
import sys
import zipfile

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import pymupdf

Finding = namedtuple("Finding", ["level", "category", "detail"])

TRACE_TERMS = (
    "claude",
    "anthropic",
    "codex",
    "opencode",
    "gemini",
    "chatgpt",
    "copilot",
    "co-authored",
    "助手",
    "playwright",
    "无头浏览器",
    "headless",
    "scratchpad",
    "appdata",
    "c:\\users\\",
    "c:/users/",
    "/home/",
    "/users/",
)

FORBIDDEN_FILENAMES = frozenset({
    "progress.md",
    "claude.md",
    "agents.md",
    "handoff.md",
})

FORBIDDEN_DIRS = frozenset({
    ".collab",
    ".claude",
    "__pycache__",
})

TEX_ENGINES = ("xdvipdfmx", "xetex", "latex", "pdftex", "luatex")

# 正文区上下页边距：2.5 cm = 70.87 pt
MARGIN_PT = 70.87

# 题注由 Lua 过滤器写成“图1　题目”（编号后是全角空格）；正文行首的“表3 给出……”只跟普通空格，不算题注
CAPTION_RE = re.compile(r"^(图|表)\s*(\d+) ?\u3000")
# 引用：排除“发表2020年”“代表3个”“列表1”这类词，以及三位数以上（年份等）
REF_RE = re.compile(r"(?<![发代列])(图|表)\s*(\d{1,2})(?!\d)")
ARABIC_PAGE_RE = re.compile(r"^\d+$")


class DeliveryInputError(Exception):
    """输入文件不存在或无法读取。"""


def _build_trace_pattern(allow):
    allow_set = {w.lower() for w in allow}
    active = [t for t in TRACE_TERMS if t.lower() not in allow_set]
    if not active:
        return None
    active.sort(key=len, reverse=True)
    return re.compile("|".join(re.escape(t) for t in active), re.IGNORECASE)


def _collapse_ws(text):
    return re.sub(r"[\r\n\t]+", " ", text)


def _scan_text_traces(text, location, pattern):
    if not pattern or not text:
        return []
    findings = []
    for match in pattern.finditer(text):
        start, end = match.span()
        ctx_start = max(0, start - 15)
        ctx_end = min(len(text), end + 15)
        snippet = _collapse_ws(text[ctx_start:ctx_end]).strip()
        prefix = "…" if ctx_start > 0 else ""
        suffix = "…" if ctx_end < len(text) else ""
        detail = f"{location} 命中「{match.group(0)}」：{prefix}{snippet}{suffix}"
        findings.append(Finding("问题", "痕迹", detail))
    return findings


def _check_path_traces(path_str, display_location):
    normalized = path_str.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p]
    for seg in parts:
        low = seg.lower()
        if low in FORBIDDEN_FILENAMES or low in FORBIDDEN_DIRS:
            detail = f"{display_location} 包含不应提交的过程文件或目录（{seg}）"
            return [Finding("问题", "痕迹", detail)]
    return []


def check_pdf_traces(doc, trace_pattern):
    findings = []
    for idx, page in enumerate(doc, start=1):
        text = page.get_text(sort=True)
        findings.extend(_scan_text_traces(text, f"PDF 第{idx}页", trace_pattern))
    return findings


def check_pdf_metadata(doc, trace_pattern):
    findings = []
    meta = doc.metadata or {}

    producer = meta.get("producer") or ""
    creator = meta.get("creator") or ""
    combined = f"{producer} {creator}".lower()
    if not any(engine in combined for engine in TEX_ENGINES):
        findings.append(
            Finding(
                "问题",
                "元数据",
                f"Producer={producer!r}，Creator={creator!r}，未包含 TeX/LaTeX 生成器标识",
            )
        )

    author = meta.get("author") or ""
    if author.strip():
        findings.append(
            Finding(
                "警告",
                "元数据",
                f"Author={author!r}，请人工确认未泄露系统账户名",
            )
        )

    for key, val in meta.items():
        if isinstance(val, str) and val:
            findings.extend(_scan_text_traces(val, f"PDF 元数据 {key}", trace_pattern))

    return findings


def check_extra_file(path, trace_pattern):
    file_path = Path(path)
    if not file_path.exists():
        raise DeliveryInputError(f"找不到附加文件：{file_path}")
    if file_path.is_dir():
        raise DeliveryInputError(f"附加路径是目录而非文件：{file_path}")

    findings = []
    display_path = str(path)
    findings.extend(_check_path_traces(display_path, display_path))

    if file_path.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(file_path, "r") as zf:
                for info in zf.infolist():
                    if info.is_dir():
                        continue
                    member = info.filename.replace("\\", "/")
                    loc = f"{file_path.name}!{member}"
                    findings.extend(_check_path_traces(member, loc))
                    raw = zf.read(info)
                    if b"\x00" in raw:
                        continue
                    text = raw.decode("utf-8", errors="ignore")
                    findings.extend(_scan_text_traces(text, loc, trace_pattern))
        except zipfile.BadZipFile as exc:
            raise DeliveryInputError(f"无法读取 zip 文件 {file_path}：{exc}") from exc
    else:
        try:
            raw = file_path.read_bytes()
        except OSError as exc:
            raise DeliveryInputError(f"无法读取文件 {file_path}：{exc}") from exc
        if b"\x00" not in raw:
            text = raw.decode("utf-8", errors="ignore")
            findings.extend(_scan_text_traces(text, display_path, trace_pattern))

    return findings


def check_figure_table_numbers(doc):
    captions = {"图": [], "表": []}
    refs = {"图": [], "表": []}

    for page in doc:
        # 按 PyMuPDF 的“行”取文字：双栏时每行只属于一栏；get_text(sort=True) 会把左右两栏拼成一行，题注就不在行首了
        page_lines = ["".join(s.get("text", "") for s in ln.get("spans", []))
                      for b in page.get_text("dict").get("blocks", []) if b.get("type") == 0
                      for ln in b.get("lines", [])]
        for line in page_lines:
            stripped = line.strip()
            if not stripped:
                continue
            cap_match = CAPTION_RE.match(stripped)
            if cap_match:
                kind = cap_match.group(1)
                num = int(cap_match.group(2))
                captions[kind].append(num)
                rest = stripped[cap_match.end():]
            else:
                rest = stripped
            for ref_match in REF_RE.finditer(rest):
                ref_kind = ref_match.group(1)
                ref_num = int(ref_match.group(2))
                refs[ref_kind].append(ref_num)

    findings = []
    for kind in ("图", "表"):
        nums = captions[kind]
        if nums:
            expected = list(range(1, len(nums) + 1))
            if nums != expected:
                seq_str = "、".join(f"{kind}{n}" for n in nums)
                findings.append(
                    Finding(
                        "问题",
                        "图表编号",
                        f"{kind}题编号不连续或有重复（实际序列：{seq_str}）",
                    )
                )

        cap_set = set(nums)
        seen_missing = set()
        for ref_num in refs[kind]:
            if ref_num not in cap_set and ref_num not in seen_missing:
                seen_missing.add(ref_num)
                findings.append(
                    Finding(
                        "问题",
                        "图表编号",
                        f"正文引用了 {kind}{ref_num}，但没有这个{kind}题",
                    )
                )

    return findings


def check_bottom_blank(doc, threshold=0.30):
    findings = []
    total_pages = len(doc)

    for idx, page in enumerate(doc):
        if idx == total_pages - 1:
            continue

        page_h = page.rect.height
        body_h = page_h - 2 * MARGIN_PT
        if body_h <= 0:
            continue

        header_limit = 0.10 * page_h
        footer_limit = 0.90 * page_h
        body_bottom_limit = page_h - MARGIN_PT

        text_dict = page.get_text("dict")
        lines = []
        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                text = "".join(span.get("text", "") for span in line.get("spans", "")).strip()
                if not text:
                    continue
                bbox = line.get("bbox")
                if bbox:
                    lines.append((bbox, text))

        footer_candidates = [
            (i, bbox, text)
            for i, (bbox, text) in enumerate(lines)
            if (bbox[1] + bbox[3]) / 2 >= footer_limit and ARABIC_PAGE_RE.fullmatch(text)
        ]
        if not footer_candidates:
            continue

        footer_idx, _, page_num = max(footer_candidates, key=lambda item: item[1][3])

        max_y = None
        for i, (bbox, _text) in enumerate(lines):
            if i == footer_idx:
                continue
            if bbox[3] <= header_limit or bbox[1] >= body_bottom_limit:
                continue
            if max_y is None or bbox[3] > max_y:
                max_y = bbox[3]

        for img in page.get_image_info():
            bbox = img.get("bbox")
            if not bbox:
                continue
            if bbox[3] <= header_limit or bbox[1] >= body_bottom_limit:
                continue
            if max_y is None or bbox[3] > max_y:
                max_y = bbox[3]

        for drawing in page.get_drawings():
            rect = drawing.get("rect")
            if rect is None:
                continue
            if rect.y1 <= header_limit or rect.y0 >= body_bottom_limit:
                continue
            if max_y is None or rect.y1 > max_y:
                max_y = rect.y1

        content_bottom = max_y if max_y is not None else MARGIN_PT
        blank_ratio = (body_bottom_limit - content_bottom) / body_h
        if blank_ratio > threshold:
            pct = round(blank_ratio * 100)
            findings.append(
                Finding(
                    "警告",
                    "页底留白",
                    f"第{idx + 1}页（页码 {page_num}）底部留白 {pct}%",
                )
            )

    return findings


def run_checks(pdf_path, extra_files=(), allow=(), blank_threshold=0.30):
    pdf = Path(pdf_path)
    if not pdf.is_file():
        raise DeliveryInputError(f"找不到 PDF 文件：{pdf}")

    try:
        doc = pymupdf.open(str(pdf))
    except Exception as exc:
        raise DeliveryInputError(f"无法打开 PDF 文件 {pdf}：{exc}") from exc

    if not doc.is_pdf:
        doc.close()
        raise DeliveryInputError(f"文件不是有效的 PDF：{pdf}")

    trace_pattern = _build_trace_pattern(allow)
    findings = []
    with doc:
        findings.extend(check_pdf_traces(doc, trace_pattern))
        findings.extend(check_pdf_metadata(doc, trace_pattern))
        findings.extend(check_figure_table_numbers(doc))
        findings.extend(check_bottom_blank(doc, threshold=blank_threshold))

    for extra in extra_files:
        findings.extend(check_extra_file(extra, trace_pattern))

    return findings


def build_parser():
    parser = argparse.ArgumentParser(
        description="交付课程报告前的四项机器检查（痕迹、元数据、图表编号、页底留白），只输出报告不改动文件。"
    )
    parser.add_argument("pdf", metavar="PDF", help="待检查的课程报告 PDF 路径")
    parser.add_argument(
        "extra_files",
        metavar="其他文件",
        nargs="*",
        help="其他待提交的文件或 .zip 压缩包（可选）",
    )
    parser.add_argument(
        "--allow",
        action="append",
        default=[],
        metavar="词",
        help="豁免的痕迹词（大小写不敏感，可重复指定）",
    )
    parser.add_argument(
        "--blank-threshold",
        type=float,
        default=0.30,
        metavar="比例",
        help="页底留白告警阈值，默认 0.30",
    )
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        findings = run_checks(
            args.pdf,
            extra_files=args.extra_files,
            allow=args.allow,
            blank_threshold=args.blank_threshold,
        )
    except DeliveryInputError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2

    problems = 0
    warnings = 0
    for item in findings:
        print(f"[{item.level}] {item.category}：{item.detail}")
        if item.level == "问题":
            problems += 1
        elif item.level == "警告":
            warnings += 1

    print(f"== 交付检查 ==  问题 {problems} 项，警告 {warnings} 项")
    return 1 if problems > 0 else 0


if __name__ == "__main__":
    sys.exit(main())
