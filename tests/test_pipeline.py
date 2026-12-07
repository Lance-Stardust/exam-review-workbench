"""Exercise the same command-line steps used to build the public example."""

import json
import subprocess
import sys
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "examples" / "demo" / "exam.json"


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


class PageAssets(HTMLParser):
    """Inspect the page's actual HTML tags, including the serialized dataset."""

    def __init__(self):
        super().__init__()
        self.external = []
        self.exam = None
        self.in_script = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            self.in_script = True
            if attrs.get("src"):
                self.external.append(attrs["src"])
        elif tag == "link" and attrs.get("rel") == "stylesheet":
            self.external.append(attrs["href"])

    def handle_endtag(self, tag):
        if tag == "script":
            self.in_script = False

    def handle_data(self, data):
        prefix = "window.SAMPLE_EXAM="
        if self.in_script and data.startswith(prefix):
            self.exam, _ = json.JSONDecoder().raw_decode(data[len(prefix):])


class PublicPipelineTests(unittest.TestCase):
    def run_cli(self, name, *args, expected_exit=0):
        result = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts" / name), *map(str, args)],
            cwd=ROOT, capture_output=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, expected_exit, result.stderr + result.stdout)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def test_demo_preserves_review_status(self):
        report = self.run_cli("validate.py", DEMO)
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["question_count"], 2)
        self.assertIn("unverified_answer", {w["code"] for w in report["warnings"]})
        self.assertNotIn("evidence_quote", {w["code"] for w in report["warnings"]})
        noon, afternoon = read_json(DEMO)["sections"][0]["questions"]
        self.assertEqual(noon["options"][noon["answer"]], "Eight.")
        self.assertEqual(noon["answer_status"], "verified")
        self.assertEqual(afternoon["answer"], "")
        self.assertEqual(afternoon["answer_status"], "unverified")

    def test_missing_evidence_paragraph_stops_publication(self):
        exam = read_json(DEMO)
        question = next(q for s in exam["sections"] for q in s["questions"] if q.get("evidence"))
        question["evidence"][0]["paragraph_id"] = "no-such-paragraph"
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "broken.json"
            source.write_text(json.dumps(exam), encoding="utf-8")
            report = self.run_cli("validate.py", source, expected_exit=1)
            self.assertIn("evidence_paragraph", {e["code"] for e in report["errors"]})
            output = Path(tmp) / "result"
            self.run_cli("build.py", "--exam", source, "--out", output, expected_exit=1)
            self.assertFalse(output.exists())

    def test_editing_source_identifies_stale_format_and_quote(self):
        exam = read_json(DEMO)
        noon = next(p for p in exam["sections"][0]["paragraphs"] if p["id"] == "R-noon")
        noon["text"] = noon["text"].replace("twelve", "eleven")
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "changed.json"
            source.write_text(json.dumps(exam), encoding="utf-8")
            report = self.run_cli("validate.py", source)
            codes = {w["code"] for w in report["warnings"]}
            self.assertIn("evidence_quote", codes)
            self.assertIn("formatting_stale", codes)

    def test_folder_and_single_file_contain_same_demo(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "folder"
            html = Path(tmp) / "single.html"
            manifest = self.run_cli("build.py", "--exam", DEMO, "--out", folder)
            self.run_cli("export_standalone.py", "--exam", DEMO, "--out", html)
            self.assertTrue((folder / manifest["offline_entry"]).is_file())
            page = PageAssets()
            page.feed(html.read_text(encoding="utf-8"))
            page.close()
            self.assertEqual(page.external, [])
            self.assertEqual(page.exam, read_json(DEMO))
            self.assertEqual(page.exam, read_json(folder / "exam.json"))

    def test_docx_selective_emphasis_survives_intake(self):
        xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
          <w:body><w:p><w:pPr><w:jc w:val="center"/></w:pPr>
          <w:r><w:t xml:space="preserve">Keep </w:t></w:r>
          <w:r><w:rPr><w:i/></w:rPr><w:t>this phrase</w:t></w:r></w:p></w:body>
          </w:document>"""
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "example.docx"
            with ZipFile(source, "w") as archive:
                archive.writestr("word/document.xml", xml)
            output = Path(tmp) / "intake"
            self.run_cli("intake.py", source, "--out", output)
            draft = read_json(output / "exam.draft.json")
            paragraph = draft["sections"][0]["paragraphs"][0]
            formatting = paragraph["formatting"]
            self.assertEqual(formatting["align"], "center")
            self.assertEqual(formatting["source_text"], "Keep this phrase")
            italic_text = "".join(
                paragraph["text"][run["start"]:run["end"]]
                for run in formatting["runs"] if run.get("italic")
            )
            self.assertEqual(italic_text, "this phrase")
            self.assertEqual((output / "originals" / source.name).read_bytes(), source.read_bytes())


if __name__ == "__main__":
    unittest.main()
