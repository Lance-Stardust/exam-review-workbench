"""Embed the lesson and all local media into a single HTML file."""
import argparse
import base64
import json
import mimetypes
from pathlib import Path

from build import standalone_html
from core import ROOT, load_json, safe_relative_file, embedded_media
from validate import validate_exam


def export(exam_path, destination, template=ROOT / "dist"):
    exam_path, destination, template = Path(exam_path).resolve(), Path(destination).resolve(), Path(template).resolve()
    if destination in {exam_path, template / "index.html"} or destination.suffix.lower() != ".html":
        raise ValueError("请选择 HTML 输出文件，并保留源数据和模板。")
    exam = load_json(exam_path)
    report = validate_exam(exam, exam_path.parent)
    if report["errors"]:
        raise ValueError("资料检查有错误，不能导出。")
    cache = {}
    def media(reference):
        if not reference or embedded_media(reference):
            return reference
        if reference not in cache:
            path = safe_relative_file(exam_path.parent, reference)
            mime = {".mp3":"audio/mpeg", ".wav":"audio/wav", ".ogg":"audio/ogg", ".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".webp":"image/webp", ".gif":"image/gif"}.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            cache[reference] = "data:" + mime + ";base64," + base64.b64encode(path.read_bytes()).decode("ascii")
        return cache[reference]
    for section in exam["sections"]:
        if section.get("audio"):
            section["audio"] = media(section["audio"])
        for paragraph in section.get("paragraphs", []):
            if paragraph.get("image"):
                paragraph["image"] = media(paragraph["image"])
    if exam.get("full_audio"):
        exam["full_audio"] = media(exam["full_audio"])
    html = standalone_html(template, exam)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(html, encoding="utf-8")
    return {"output": str(destination), "embedded_media": len(cache), "bytes": destination.stat().st_size,
            "warnings": len(report["warnings"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exam", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.exam, args.out), ensure_ascii=False))
