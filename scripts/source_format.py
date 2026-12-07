"""Preserve a small, safe subset of DOCX source formatting without changing text.

Offsets in public formatting objects are UTF-16 code units (JavaScript offsets).
Exact or whitespace-normalized unique matches are accepted; unique substrings
allow an existing passage paragraph to be a slice of a longer Word paragraph.
Tables and paragraphs combined by the caller are deliberately not reconstructed.
"""
from __future__ import annotations

from io import BytesIO
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

NS = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
W = "{" + NS["w"] + "}"
STYLE_KEYS = ("bold", "italic", "underline")


def _utf16(text):
    return len(text.encode("utf-16-le")) // 2


def _utf16_boundaries(text):
    result = [0]
    for character in text:
        result.append(result[-1] + (2 if ord(character) > 0xFFFF else 1))
    return result


def _xml(content):
    if b"<!DOCTYPE" in content or b"<!ENTITY" in content:
        raise ValueError("不支持包含自定义实体声明的 Word。")
    return ET.fromstring(content)


def _on(element):
    return element.get(W + "val", "true").lower() not in {"false", "off", "0"}


def _run_properties(state, rpr, *, style=False):
    result = dict(state)
    if rpr is None:
        return result
    for tag, key in (("b", "bold"), ("i", "italic")):
        item = rpr.find("w:" + tag, NS)
        if item is not None:
            enabled = _on(item)
            # OOXML bold/italic are toggle properties inside a style, but
            # absolute on/off switches in direct run formatting.
            if style:
                if enabled:
                    result[key] = not result.get(key, False)
            else:
                result[key] = enabled
    underline = rpr.find("w:u", NS)
    if underline is not None:
        result["underline"] = underline.get(W + "val", "single") not in {"none", "0", "false", "off"}
    return result


def _alignment(ppr):
    if ppr is None:
        return None
    item = ppr.find("w:jc", NS)
    if item is None:
        return None
    # w:textAlignment is vertical alignment, not paragraph centering.
    return {"left": "left", "start": "left", "right": "right", "end": "right",
            "center": "center", "both": "justify", "distribute": "justify"}.get(item.get(W + "val"))


def _style_chain(styles, style_id):
    chain, seen = [], set()
    while style_id and style_id in styles and style_id not in seen:
        seen.add(style_id)
        node = styles[style_id]
        chain.append(node)
        base = node.find("w:basedOn", NS)
        style_id = base.get(W + "val") if base is not None else None
    return reversed(chain)


def read_docx_paragraphs(docx_path, source_name=None):
    """Return ordered body paragraphs, text, source location and safe formatting.

    Includes table-cell paragraphs for inspection but labels them ``in_table``.
    Direct formatting and paragraph/character style inheritance are resolved.
    Images, fonts, indentation, numbering and tracked-change decisions are not
    reconstructed. Deleted text (w:delText) is not included.
    """
    if isinstance(docx_path, (bytes, bytearray, BytesIO)):
        content = docx_path.getvalue() if isinstance(docx_path, BytesIO) else bytes(docx_path)
        archive_input = BytesIO(content)
        filename = Path(str(source_name or "source.docx").replace("\\", "/")).name
    else:
        path = Path(docx_path)
        archive_input = path
        filename = Path(str(source_name).replace("\\", "/")).name if source_name else path.name
    try:
        with ZipFile(archive_input) as archive:
            infos = archive.infolist()
            if len(infos) > 4000 or sum(i.file_size for i in infos) > 100 * 1024 * 1024:
                raise ValueError("Word 解压后超过 100 MB 或文件条目过多。")
            if any(i.file_size > 40 * 1024 * 1024 for i in infos):
                raise ValueError("Word 内单个资源超过 40 MB。")
            document = _xml(archive.read("word/document.xml"))
            styles_root = _xml(archive.read("word/styles.xml")) if "word/styles.xml" in archive.namelist() else ET.Element(W + "styles")
    except (BadZipFile, KeyError, ET.ParseError) as exc:
        raise ValueError("无法读取 Word 的正文与样式。") from exc
    body = document.find("w:body", NS)
    if body is None:
        raise ValueError("Word 中没有正文。")
    styles = {item.get(W + "styleId"): item for item in styles_root.findall("w:style", NS)}
    defaults = {}
    for item in styles.values():
        if item.get(W + "default", "0") in {"1", "true", "on"}:
            defaults[item.get(W + "type")] = item.get(W + "styleId")
    default_run = _run_properties({}, styles_root.find("w:docDefaults/w:rPrDefault/w:rPr", NS))
    default_align = _alignment(styles_root.find("w:docDefaults/w:pPrDefault/w:pPr", NS))
    table_paragraphs = {id(p) for table in body.iter(W + "tbl") for p in table.iter(W + "p")}
    paragraphs = []
    for index, paragraph in enumerate(body.iter(W + "p")):
        ppr = paragraph.find("w:pPr", NS)
        pstyle = ppr.find("w:pStyle", NS) if ppr is not None else None
        style_id = pstyle.get(W + "val") if pstyle is not None else defaults.get("paragraph")
        paragraph_run, align = dict(default_run), default_align
        for style_node in _style_chain(styles, style_id):
            paragraph_run = _run_properties(paragraph_run, style_node.find("w:rPr", NS), style=True)
            align = _alignment(style_node.find("w:pPr", NS)) or align
        align = _alignment(ppr) or align
        pieces, spans, offset = [], [], 0
        # Nearest-paragraph ownership excludes text-box paragraphs from their
        # containing drawing paragraph, while preserving hyperlink runs.
        def owned_runs(node):
            for child in node:
                if child.tag == W + "p":
                    continue
                if child.tag == W + "r":
                    yield child
                else:
                    yield from owned_runs(child)
        for run in owned_runs(paragraph):
            text = "".join((item.text or "") if item.tag == W + "t" else "\t" if item.tag == W + "tab" else "\n"
                           for item in run if item.tag in {W + "t", W + "tab", W + "br", W + "cr"})
            if not text:
                continue
            rpr = run.find("w:rPr", NS)
            rstyle = rpr.find("w:rStyle", NS) if rpr is not None else None
            style_id = rstyle.get(W + "val") if rstyle is not None else defaults.get("character")
            run_state = dict(paragraph_run)
            for style_node in _style_chain(styles, style_id):
                run_state = _run_properties(run_state, style_node.find("w:rPr", NS), style=True)
            run_state = _run_properties(run_state, rpr)
            active = {key: True for key in STYLE_KEYS if run_state.get(key)}
            end = offset + _utf16(text)
            if active:
                if spans and spans[-1]["end"] == offset and {key: spans[-1].get(key) for key in STYLE_KEYS} == {key: active.get(key) for key in STYLE_KEYS}:
                    spans[-1]["end"] = end
                else:
                    spans.append({"start": offset, "end": end, **active})
            pieces.append(text)
            offset = end
        text = "".join(pieces)
        location = {"file": filename, "paragraph_index": index, "in_table": id(paragraph) in table_paragraphs}
        formatting = {"source_text": text, "runs": spans, "source": location}
        if align:
            formatting["align"] = align
        paragraphs.append({"text": text, "formatting": formatting, "source": location})
    return paragraphs


def _normalized(text):
    """Normalized string and source character intervals for every output char."""
    chars, intervals = [], []
    for token in re.finditer(r"\s+|\S", text):
        value = token.group()
        if value.isspace():
            if chars:
                chars.append(" ")
                intervals.append((token.start(), token.end()))
        else:
            chars.append(value)
            intervals.append((token.start(), token.end()))
    if chars and chars[-1] == " ":
        chars.pop()
        intervals.pop()
    return "".join(chars), intervals


def _remap_formatting(source, target, source_map, target_map, match_start, match_kind):
    source_text = source["text"]
    source_u16 = _utf16_boundaries(source_text)
    target_u16 = _utf16_boundaries(target)
    source_runs = source["formatting"].get("runs", [])
    runs = []
    for i, (ta, tb) in enumerate(target_map):
        sa, sb = source_map[match_start + i]
        styles = {key: True for key in STYLE_KEYS if any(r.get(key) and r["start"] <= source_u16[sa] and r["end"] >= source_u16[sb] for r in source_runs)}
        if not styles:
            continue
        start, end = target_u16[ta], target_u16[tb]
        if runs and runs[-1]["end"] == start and {k: runs[-1].get(k) for k in STYLE_KEYS} == {k: styles.get(k) for k in STYLE_KEYS}:
            runs[-1]["end"] = end
        else:
            runs.append({"start": start, "end": end, **styles})
    result = {"source_text": target, "runs": runs, "source": {**source["source"], "match": match_kind}}
    if source["formatting"].get("align"):
        result["align"] = source["formatting"]["align"]
    return result


def format_source_paragraph(source, text):
    """Map a known source paragraph to its whitespace-trimmed intake text.

    Positional ownership is supplied by the caller; unlike passage matching,
    duplicate paragraph text is harmless here. Returns None if text differs.
    """
    normalized, target_map = _normalized(text)
    source_normalized, source_map = _normalized(source["text"])
    if not normalized or normalized != source_normalized:
        return None
    return _remap_formatting(source, text, source_map, target_map, 0, "exact" if text == source["text"] else "whitespace")


def apply_source_format(exam, docx_path):
    """Mutate only matched paragraphs' formatting; return an auditable report.

    Never edits paragraph text. Ambiguous, table-cell-only, mismatched and
    combined paragraphs are reported and left unchanged. An unmatched format
    must never be treated as verification of the source.
    """
    source_paragraphs = read_docx_paragraphs(docx_path)
    sources = [(p, *_normalized(p["text"])) for p in source_paragraphs if p["text"].strip() and not p["source"]["in_table"]]
    report = {"source_file": str(Path(docx_path)), "matched": [], "unmatched": [], "ambiguous": [],
              "notes": ["仅映射加粗、斜体、下划线与段落对齐；未重构表格、缩进、字体、图片或合并段落。", "所有偏移均为 UTF-16；原段文字完全不改写。"]}
    for section in exam.get("sections", []):
        for paragraph in section.get("paragraphs", []):
            target = paragraph.get("text", "")
            if not isinstance(target, str) or not target.strip():
                continue
            normalized, target_map = _normalized(target)
            identity = {"section_id": section.get("id"), "paragraph_id": paragraph.get("id")}
            matches = [(p, source_map, 0, "exact" if target == p["text"] else "whitespace")
                       for p, source_normalized, source_map in sources if source_normalized == normalized]
            if not matches and len(normalized) >= 12:
                for p, source_normalized, source_map in sources:
                    start = source_normalized.find(normalized)
                    while start >= 0:
                        # Avoid accidental matches inside larger words.
                        end = start + len(normalized)
                        if (start == 0 or not (source_normalized[start - 1].isalnum() and normalized[0].isalnum())) and (end == len(source_normalized) or not (source_normalized[end].isalnum() and normalized[-1].isalnum())):
                            matches.append((p, source_map, start, "substring"))
                        start = source_normalized.find(normalized, start + 1)
            if len(matches) != 1:
                report["ambiguous" if matches else "unmatched"].append({**identity, "candidate_count": len(matches)})
                continue
            source, source_map, start, kind = matches[0]
            formatting = _remap_formatting(source, target, source_map, target_map, start, kind)
            paragraph["formatting"] = formatting
            report["matched"].append({**identity, "source_paragraph_index": source["source"]["paragraph_index"],
                                      "match": kind, "runs": len(formatting["runs"]), "align": formatting.get("align")})
    report["counts"] = {key: len(report[key]) for key in ("matched", "unmatched", "ambiguous")}
    return report
