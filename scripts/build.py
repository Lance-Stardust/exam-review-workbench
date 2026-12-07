"""Build a portable reader folder from a reviewed JSON document."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

from core import ROOT, embedded_media, load_json, safe_relative_file, script_json, unique_media, write_json
from validate import validate_exam


TEMPLATE_FILES = ("index.html", "reader.css", "reader.js")


def inline_script(code):
    # HTML closes a script at the first literal end tag, even in a JS string.
    code = re.sub(r"</script", lambda match: match.group().replace("/", r"\/"), code, flags=re.I)
    return "<script>" + code + "</script>"


def standalone_html(template, exam):
    template = Path(template)
    html = (template / "index.html").read_text(encoding="utf-8")
    css = (template / "reader.css").read_text(encoding="utf-8")
    reader = (template / "reader.js").read_text(encoding="utf-8")
    tags = [
        (r"""<link\b[^>]*\bhref=["'](?:\./)?reader\.css["'][^>]*>""", "<style>" + css + "</style>"),
        (r"""<script\b[^>]*\bsrc=["'](?:\./)?sample-data\.js["'][^>]*>\s*</script>""",
         inline_script("window.SAMPLE_EXAM=" + script_json(exam) + ";")),
        (r"""<script\b[^>]*\bsrc=["'](?:\./)?reader\.js["'][^>]*>\s*</script>""", inline_script(reader)),
    ]
    for pattern, replacement in tags:
        html, count = re.subn(pattern, lambda _: replacement, html, flags=re.I)
        if count != 1:
            raise ValueError("模板需要各引用一次 reader.css、sample-data.js 和 reader.js。")
    return html


def build(exam_path, out, template=ROOT / "dist", allow_warnings=True):
    exam_path = Path(exam_path).resolve()
    out = Path(out).resolve()
    template = Path(template).resolve()
    if exam_path.is_relative_to(out) or template.is_relative_to(out):
        raise ValueError("请选择独立的输出目录，避免覆盖源数据或模板。")
    if out.exists() and any(out.iterdir()) and not (out / "build-manifest.json").is_file():
        raise ValueError("目标目录不是此前生成的课件目录，请选择新的输出位置。")
    exam = load_json(exam_path)
    report = validate_exam(exam, exam_path.parent)
    if report["errors"]:
        raise ValueError("数据校验失败：" + "；".join(item["message"] for item in report["errors"][:8]))
    if report["warnings"] and not allow_warnings:
        raise ValueError("校验报告包含待核项。")

    for name in TEMPLATE_FILES:
        if not (template / name).is_file():
            raise ValueError(f"缺少模板文件 {name}。")
    copies = []
    for ref in unique_media(exam):
        if not embedded_media(ref):
            copies.append((safe_relative_file(exam_path.parent, ref), safe_relative_file(out, ref)))

    out.mkdir(parents=True, exist_ok=True)
    for name in TEMPLATE_FILES:
        shutil.copy2(template / name, out / name)
    for source, destination in copies:
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
    write_json(out / "exam.json", exam)
    (out / "sample-data.js").write_text("window.SAMPLE_EXAM=" + script_json(exam) + ";\n", encoding="utf-8")
    write_json(out / "validation-report.json", report)
    manifest = {
        "title": exam["title"],
        "offline_entry": "index.html",
        "question_count": report["question_count"],
        "warnings": len(report["warnings"]),
        "source_exam_sha256": hashlib.sha256(exam_path.read_bytes()).hexdigest(),
    }
    write_json(out / "build-manifest.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exam", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--template", default=ROOT / "dist", type=Path)
    parser.add_argument("--strict-warnings", action="store_true")
    args = parser.parse_args()
    try:
        manifest = build(args.exam, args.out, args.template, not args.strict_warnings)
        print(json.dumps(manifest, ensure_ascii=False))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        sys.exit(1)
