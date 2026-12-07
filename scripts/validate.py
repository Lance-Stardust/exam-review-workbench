"""Structural checks only: passing is not a claim of teaching correctness."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import re
import sys

from core import embedded_media, load_json, media_references, safe_relative_file, write_json


def validate_exam(exam, asset_root: Path | None = None):
    errors, warnings = [], []

    def error(code, path, message):
        errors.append({"code": code, "path": path, "message": message})

    def warn(code, path, message):
        warnings.append({"code": code, "path": path, "message": message})

    if not isinstance(exam, dict):
        error("exam_type", "$", "试卷数据必须是对象。")
        return {"status": "failed", "errors": errors, "warnings": warnings, "question_count": 0, "section_count": 0}
    if not isinstance(exam.get("title"), str) or not exam["title"].strip():
        error("missing_title", "title", "缺少试卷名称。")
    sections = exam.get("sections")
    if not isinstance(sections, list) or not sections:
        error("missing_sections", "sections", "至少需要一个章节。")
        sections = []
    section_ids, question_ids, paragraph_ids = set(), set(), set()
    question_count = 0
    kinds = {"listening", "reading", "seven", "cloze", "grammar", "writing"}
    for si, section in enumerate(sections):
        sp = f"sections[{si}]"
        if not isinstance(section, dict):
            error("section_type", sp, "章节必须是对象。")
            continue
        sid = str(section.get("id", ""))
        if not sid or sid in section_ids:
            error("section_id", sp + ".id", "章节编号缺失或重复。")
        section_ids.add(sid)
        if not isinstance(section.get("title"), str):
            error("section_title", sp + ".title", "章节缺少标题。")
        if section.get("kind") not in kinds:
            warn("section_kind", sp + ".kind", "未知题型，建议使用 schema 中的题型名称。")
        paragraphs = section.get("paragraphs", [])
        if not isinstance(paragraphs, list):
            error("paragraph_type", sp + ".paragraphs", "原文段落必须为数组。")
            paragraphs = []
        pmap = {}
        for pi, para in enumerate(paragraphs):
            pp = f"{sp}.paragraphs[{pi}]"
            if not isinstance(para, dict):
                error("paragraph_type", pp, "原文段落必须是对象。")
                continue
            pid = str(para.get("id", ""))
            if not pid or pid in paragraph_ids:
                error("paragraph_id", pp, "段落编号缺失或在整卷重复。")
            paragraph_ids.add(pid)
            pmap[pid] = para
            if "text" in para and not isinstance(para["text"], str):
                error("paragraph_text", pp, "原文段落 text 必须为文本。")
            if "formatting" in para:
                formatting = para["formatting"]
                if not isinstance(formatting, dict) or not isinstance(formatting.get("source_text"), str) or not isinstance(formatting.get("runs", []), list):
                    error("formatting_type", pp, "formatting 须含 source_text 文本和 runs 数组。")
                else:
                    if formatting["source_text"] != para.get("text"):
                        warn("formatting_stale", pp, "原文已修改，旧格式不再应用，请按当前原文重新核对。")
                    if formatting.get("align") not in (None, "left", "center", "right", "justify"):
                        error("formatting_align", pp, "段落对齐方式不受支持。")
                    length = len(formatting["source_text"].encode("utf-16-le")) // 2
                    for run in formatting.get("runs", []):
                        if not isinstance(run, dict) or type(run.get("start")) is not int or type(run.get("end")) is not int or not (0 <= run["start"] < run["end"] <= length):
                            error("formatting_range", pp, "格式区间须为有效的 UTF-16 起止位置。")
        questions = section.get("questions", [])
        if not isinstance(questions, list):
            error("question_type", sp + ".questions", "题目必须为数组。")
            questions = []
        if not questions:
            warn("no_questions", sp, "章节没有题目，可能尚未完成识别。")
        local_qids = set()
        for qi, question in enumerate(questions):
            qp = f"{sp}.questions[{qi}]"
            if not isinstance(question, dict):
                error("question_type", qp, "题目必须为对象。")
                continue
            question_count += 1
            qid = str(question.get("id", ""))
            if not qid or qid in question_ids:
                error("question_id", qp + ".id", "题号缺失或在整卷重复。")
            question_ids.add(qid)
            local_qids.add(qid)
            if not str(question.get("stem", "")).strip():
                warn("missing_stem", qp, "缺少题干。")
            options = question.get("options")
            if options is None or options == {}:
                options = section.get("shared_options", {})
            if not isinstance(options, dict):
                error("options_type", qp + ".options", "选项必须为键值对象，例如 {\"A\":\"...\"}。")
                options = {}
            answer = question.get("answer")
            answers = answer if isinstance(answer, list) else [answer]
            if not answers or all(a is None or not str(a).strip() for a in answers):
                warn("missing_answer", qp, "答案尚未填写，保持待核。")
            elif options:
                for a in answers:
                    if str(a) not in options:
                        error("answer_option", qp + ".answer", f"答案 {a!r} 不在选项中。")
            if not question.get("analysis"):
                warn("missing_analysis", qp, "尚无题目解析。")
            if question.get("answer_status") in ("unverified", "pending", "proposed"):
                warn("unverified_answer", qp, "答案状态仍待核对；即使已有候选答案和来源说明，也不能视为确认答案。")
            if not question.get("answer_source") and answer:
                warn("missing_answer_source", qp, "答案缺少来源说明。")
            evidence = question.get("evidence", [])
            if not isinstance(evidence, list):
                error("evidence_type", qp + ".evidence", "证据必须为数组。")
                evidence = []
            for ei, ev in enumerate(evidence):
                ep = f"{qp}.evidence[{ei}]"
                if not isinstance(ev, dict):
                    error("evidence_type", ep, "证据必须为对象。")
                    continue
                pid = str(ev.get("paragraph_id", ""))
                if pid not in pmap:
                    error("evidence_paragraph", ep, f"证据引用了不存在的本章段落 {pid}。")
                elif ev.get("quote") is not None and not isinstance(ev["quote"], str):
                    error("evidence_quote_type", ep, "证据引文必须为文本。")
                elif ev.get("quote") and ev["quote"] not in str(pmap[pid].get("text", "")):
                    warn("evidence_quote", ep, "证据引文不是该段原文的连续子串；请核对图表/省略/空位情况。")
        for pid, para in pmap.items():
            for blank in re.findall(r"\{\{([^{}]+)\}\}", str(para.get("text", ""))):
                if blank not in local_qids:
                    warn("unlinked_blank", sp + ".paragraphs", f"段落 {pid} 的空位 {blank} 没有对应题目。")
    expected = exam.get("expected_question_ids")
    if expected is not None:
        if not isinstance(expected, list):
            error("expected_ids_type", "expected_question_ids", "预期题号必须为数组。")
        else:
            missing = sorted(set(map(str, expected)) - question_ids)
            extra = sorted(question_ids - set(map(str, expected)))
            if missing or extra:
                error("question_coverage", "expected_question_ids", f"题号覆盖不一致：缺少 {missing}，多出 {extra}。")
    seen_media = set()
    for field, reference in media_references(exam):
        if reference in seen_media:
            continue
        seen_media.add(reference)
        try:
            if embedded_media(reference):
                continue
            path = safe_relative_file(asset_root or Path.cwd(), reference)
            if asset_root is not None and not path.is_file():
                error("missing_media", field, f"找不到媒体文件：{reference}")
        except ValueError as exc:
            error("unsafe_media", field, str(exc))
    lz = exam.get("lz", {})
    cards = lz.get("cards", []) if isinstance(lz, dict) else None
    if not isinstance(cards, list):
        error("audio_cards_type", "lz.cards", "听力 cards 必须为数组。")
        cards = []
    for ci, card in enumerate(cards):
        if not isinstance(card, dict) or not isinstance(card.get("lines", []), list):
            error("audio_card_type", f"lz.cards[{ci}]", "听力卡必须为对象，lines 必须为数组。")
            continue
        for li, line in enumerate(card.get("lines", [])):
            if not isinstance(line, dict):
                error("audio_line_type", f"lz.cards[{ci}].lines[{li}]", "听力行必须为对象。")
                continue
            start, end = line.get("s"), line.get("e")
            if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or not math.isfinite(start) or not math.isfinite(end) or start < 0 or end <= start:
                error("audio_range", f"lz.cards[{ci}].lines[{li}]", "音频起止时间无效。")
    return {"status": "failed" if errors else "structural_checks_passed", "errors": errors, "warnings": warnings,
            "section_count": len(sections), "question_count": question_count, "media_count": len(seen_media),
            "scope": "只检查数据结构、引用及文件；不代表答案、翻译、教学解析或时间轴已人工核验。"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exam", type=Path)
    parser.add_argument("--assets", type=Path, help="媒体目录；默认 JSON 所在目录")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    try:
        result = validate_exam(load_json(args.exam), args.assets or args.exam.parent)
    except (OSError, ValueError) as exc:
        result = {"status": "failed", "errors": [{"code": "read_error", "message": str(exc)}], "warnings": []}
    if args.out:
        write_json(args.out, result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
