"""Shared, dependency-free helpers for the local review workshop."""
from __future__ import annotations

import base64
import binascii
import json
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
MAX_INPUT_BYTES = 25 * 1024 * 1024
MEDIA_KEYS = {"audio", "full_audio", "image", "src"}
MEDIA_EXTENSIONS = {".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg"}


def embedded_media(reference: str) -> bool:
    """Recognize supported portable data URLs, never HTML or executable SVG data."""
    if not reference.lower().startswith("data:"):
        return False
    match = re.fullmatch(r"data:(?:audio/(?:mpeg|mp3|wav|ogg|mp4|aac|flac)|image/(?:png|jpeg|webp|gif));base64,([A-Za-z0-9+/]*={0,2})", reference, re.I)
    if not match:
        raise ValueError("内嵌媒体必须是受支持的音频或图片 base64 data URL。")
    try:
        base64.b64decode(match.group(1), validate=True)
    except binascii.Error as exc:
        raise ValueError("内嵌媒体的 base64 数据无效。") from exc
    return True


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def script_json(value):
    # JSON embedded inside an HTML script element must not terminate the element.
    return (json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            .replace("<", "\\u003c").replace(">", "\\u003e")
            .replace("&", "\\u0026").replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def media_references(value, at=""):
    """Yield media-bearing fields only; dictionary definitions are plain text."""
    if isinstance(value, list):
        for i, item in enumerate(value):
            yield from media_references(item, f"{at}[{i}]")
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {"dictionary", "legacy_dictionary"}:
                continue
            where = f"{at}.{key}".lstrip(".")
            if key in MEDIA_KEYS and isinstance(item, str) and item.strip():
                # LZ quizzes use `src` as a dialogue label ("Text 1").
                if key == "src" and not item.lower().startswith("data:") and not any(item.lower().endswith(ext) for ext in MEDIA_EXTENSIONS):
                    continue
                yield where, item
            elif isinstance(item, (dict, list)):
                yield from media_references(item, where)


def safe_relative_file(base: Path, reference: str) -> Path:
    """Reject network URLs, drive paths, and traversal including encoded traversal."""
    raw = unquote(reference).replace("\\", "/")
    split = urlsplit(raw)
    if split.scheme or split.netloc or split.query or split.fragment:
        raise ValueError(f"媒体必须使用相对文件路径：{reference}")
    rel = Path(raw)
    if not raw or raw.startswith("/") or rel.is_absolute() or ":" in raw or ".." in rel.parts:
        raise ValueError(f"媒体路径不能离开试卷目录：{reference}")
    if rel.suffix.lower() not in MEDIA_EXTENSIONS:
        raise ValueError(f"文件扩展名不是受支持的音频或图片：{reference}")
    root = base.resolve()
    result = (root / rel).resolve()
    if not result.is_relative_to(root):
        raise ValueError(f"媒体路径不能离开试卷目录：{reference}")
    return result


def unique_media(exam):
    return sorted({ref for _, ref in media_references(exam)})
