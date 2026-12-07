"""Extract DOCX/TXT/JSON locally and preserve the source; no invented analysis."""
from __future__ import annotations

import argparse
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

from core import MAX_INPUT_BYTES, write_json
from source_format import read_docx_paragraphs, format_source_paragraph

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
W = "{" + NS["w"] + "}"


def paragraph_text(element):
    pieces = []
    for item in element.iter():
        if item.tag == W + "t":
            pieces.append(item.text or "")
        elif item.tag == W + "tab":
            pieces.append("\t")
        elif item.tag in {W + "br", W + "cr"}:
            pieces.append("\n")
    return "".join(pieces).strip()


def open_docx(content):
    try:
        archive = ZipFile(BytesIO(content))
        infos = archive.infolist()
        if len(infos) > 4000 or sum(i.file_size for i in infos) > 100 * 1024 * 1024:
            raise ValueError("Word 解压后超过 100 MB 或文件条目过多。")
        if any(i.file_size > 40 * 1024 * 1024 for i in infos):
            raise ValueError("Word 内单个资源超过 40 MB。")
        if "word/document.xml" not in archive.namelist():
            raise ValueError("文件不是有效的 DOCX 文档。")
        return archive
    except BadZipFile as exc:
        raise ValueError("无法读取 Word 文件，请使用 .docx 格式。") from exc


def extract_bytes(name, content, role="paper"):
    if len(content) > MAX_INPUT_BYTES:
        raise ValueError("单个源文件不能超过 25 MB。")
    if role not in {"paper", "answers"}:
        raise ValueError("role 必须为 paper 或 answers。")
    name = Path(str(name).replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    paragraphs, warnings, media = [], [], []
    if suffix == ".docx":
        with open_docx(content) as archive:
            xml = archive.read("word/document.xml")
            if b"<!DOCTYPE" in xml or b"<!ENTITY" in xml:
                raise ValueError("不支持包含自定义实体声明的 Word。")
            body = ET.fromstring(xml).find("w:body", NS)
            if body is None:
                raise ValueError("Word 中没有正文。")
            formatted_paragraphs = read_docx_paragraphs(content, source_name=name)
            source_indices = {id(p): index for index, p in enumerate(body.iter(W + "p"))}
            format_unmatched = 0
            for block_number, block in enumerate(body, 1):
                if block.tag == W + "p":
                    text = paragraph_text(block)
                    if text:
                        paragraph = {"id": f"source-p{len(paragraphs)+1}", "text": text,
                                     "source_location": f"正文块 {block_number}", "type": "paragraph"}
                        formatting = format_source_paragraph(formatted_paragraphs[source_indices[id(block)]], text)
                        if formatting is not None:
                            paragraph["formatting"] = formatting
                        else:
                            format_unmatched += 1
                        paragraphs.append(paragraph)
                elif block.tag == W + "tbl":
                    for row_number, row in enumerate(block.findall("w:tr", NS), 1):
                        cells = [" / ".join(paragraph_text(p) for p in cell.findall(".//w:p", NS))
                                 for cell in row.findall("w:tc", NS)]
                        paragraphs.append({"id": f"source-p{len(paragraphs)+1}", "text": " | ".join(cells),
                                           "source_location": f"正文块 {block_number} 表格第 {row_number} 行", "type": "table_row", "cells": cells})
            if format_unmatched:
                warnings.append(f"有 {format_unmatched} 段含复杂嵌套文字，保留提取文字但未自动套用源格式，请回看原文。")
            media = [i.filename for i in archive.infolist() if i.filename.startswith("word/media/") and not i.is_dir()]
            if media:
                warnings.append(f"文档含 {len(media)} 个图像/媒体资源。文本提取不识别图中文字或图表数值，需回看原文。")
            if b"<w:instrText" in xml or b"<m:oMath" in xml:
                warnings.append("文档含域或公式，需在原文件中检查对应内容。")
        text = "\n\n".join(p["text"] for p in paragraphs)
    elif suffix in {".txt", ".json"}:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            try:
                text = content.decode("gb18030")
                warnings.append("已按 GB18030 解码，请核对特殊符号。")
            except UnicodeDecodeError as exc:
                raise ValueError("文本编码无法识别，请另存为 UTF-8。") from exc
        if suffix == ".json":
            value = json.loads(text)
            text = json.dumps(value, ensure_ascii=False, indent=2)
        paragraphs = [{"id": f"source-p{i+1}", "text": p, "source_location": f"文本段 {i+1}", "type": "paragraph"}
                      for i, p in enumerate(re.split(r"\n\s*\n", text)) if p.strip()]
    else:
        raise ValueError("可提取 DOCX、TXT、JSON。扫描件需先转录。")
    if not text.strip():
        warnings.append("没有提取到正文。文件可能是扫描图片，需识别原图。")
    return {"name": name, "role": role, "text": text, "paragraphs": paragraphs, "media": media,
            "warnings": warnings, "sha256": hashlib.sha256(content).hexdigest(),
            "status": "source_extracted", "note": "原文已提取，题目划分、引文定位与答案核对待整理。"}


def draft_from_source(source, title=None):
    return {"title": title or Path(source["name"]).stem, "subtitle": "待整理试卷 · 原文已提取",
            "provenance": {"source_files": [{"name": source["name"], "sha256": source["sha256"], "role": source["role"]}],
                           "review_status": "draft", "note": "尚未划分题型或核对答案；不可作为已完成讲评。"},
            "sections": [{"id": "SOURCE", "kind": "reading", "title": "原文待整理",
                          "paragraphs": [{"id": p["id"], "text": p["text"], "source_location": p["source_location"],
                                          **({"formatting": p["formatting"]} if "formatting" in p else {})}
                                         for p in source["paragraphs"]], "questions": []}]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path, help="新的项目资料目录")
    parser.add_argument("--role", choices=["paper", "answers"], default="paper")
    parser.add_argument("--title")
    args = parser.parse_args()
    try:
        if args.input.stat().st_size > MAX_INPUT_BYTES:
            raise ValueError("单个源文件不能超过 25 MB。")
        if args.out.exists() and any(args.out.iterdir()):
            raise ValueError("输出目录不是空目录，请为本次提取选择新目录，以保留已有资料。")
        content = args.input.read_bytes()
        source = extract_bytes(args.input.name, content, args.role)
        args.out.mkdir(parents=True, exist_ok=True)
        original = args.out / "originals" / source["name"]
        original.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(args.input, original)
        write_json(args.out / "source.json", source)
        (args.out / "source.txt").write_text(source["text"], encoding="utf-8")
        write_json(args.out / "exam.draft.json", draft_from_source(source, args.title))
        if args.input.suffix.lower() == ".docx":
            with open_docx(content) as archive:
                for i, member in enumerate(source["media"], 1):
                    # Do not trust ZIP paths; generate fresh local names.
                    suffix = Path(member).suffix.lower()
                    target = args.out / "source_assets" / f"image-{i}{suffix}"
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(member))
        print(json.dumps({"out": str(args.out.resolve()), "paragraph_count": len(source["paragraphs"]),
                          "media_count": len(source["media"]), "warnings": source["warnings"], "status": source["status"]}, ensure_ascii=False))
        return 0
    except (OSError, ValueError, ET.ParseError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
