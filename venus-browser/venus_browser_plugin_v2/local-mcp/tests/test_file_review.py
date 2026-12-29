import base64
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from venus_mcp.document_review import review_options
from venus_mcp.document_tools import find_tool, POPPLER
from venus_mcp.file_review import READ_BYTES, review_file


class ReviewTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "workspace"
        self.ws.mkdir()

    def read(self, name, **args):
        return review_file(self.ws, dict(file_name=name, **args), timeout=15)

    def test_ranges(self):
        for bad in (dict(offset=0),dict(limit=True),dict(allow_large="true"),dict(pages="2-1"),
                    dict(pages="1-21"),dict(pages=[1,1]),dict(pages="0")):
            with self.assertRaises(ValueError):
                review_options(bad)
        self.assertEqual(review_options(dict(pages="2-21"))[1],list(range(2,22)))

    def test_source_lines_and_empty(self):
        f = self.ws / "source.py"
        f.write_bytes(b"\xef\xbb\xbf" + "中文\r\n\r\nlast".encode())
        parts, meta = self.read(str(f), offset=2, limit=2)
        self.assertTrue(parts[0]["text"].endswith("2\t\n3\tlast"))
        self.assertEqual(meta["total_lines"], 3)
        self.assertIn("past the end", self.read(f.name,offset=4)[0][0]["text"])
        f.write_text("")
        self.assertIn("Empty file", self.read(f.name)[0][0]["text"])

    def test_continuation_never_splits_long_records(self):
        lines = [json.dumps({"txt":"a"*3000,"tail":i}) for i in range(15)]
        (self.ws / "raw.jsonl").write_text("\n".join(lines))
        seen = []
        args = {}
        with patch("venus_mcp.file_review.READ_TOKENS",1350):
            while True:
                parts, meta = self.read("raw.jsonl", **args)
                body = parts[0]["text"]
                seen.extend(line.split("\t",1)[1] for line in body.split("\n\n",1)[1].splitlines())
                if "next_offset" not in meta:
                    break
                self.assertIn("PARTIAL", body)
                self.assertIn(f'offset={meta["next_offset"]}',body)
                self.assertGreater(meta["next_offset"],args.get("offset",1))
                args = dict(offset=meta["next_offset"])
            self.assertEqual(seen,lines)
            with self.assertRaisesRegex(ValueError,"Retry offset=1, limit="):
                self.read("raw.jsonl",limit=15)
            _, large = review_file(self.ws,dict(file_name="raw.jsonl", allow_large=True),
                                   timeout=15,large_budget=20000)
            self.assertEqual(large["end_line"],15)

    def test_large_file_and_huge_first_line(self):
        f = self.ws / "bulk.txt"
        f.write_text("a"*(READ_BYTES+40)+"\nlast\n")
        with self.assertRaisesRegex(ValueError,"offset=1"):
            self.read(f.name)
        with self.assertRaisesRegex(ValueError,"Line 1 alone"):
            self.read(f.name,offset=1)
        parts,meta = self.read(f.name,offset=2)
        self.assertTrue(parts[0]["text"].endswith("2\tlast"))
        self.assertEqual(meta["total_lines"],2)

    def test_binary_workspace_and_modes(self):
        (self.root / "private").write_text("not in workspace")
        (self.ws / "x").write_bytes(b"a\x00b")
        (self.ws / "link").symlink_to(self.ws / "x")
        (self.ws / "data.xlsx").touch()
        for name,args,why in [("../private",{},"workspace"),("link",{},"symbolic"),
                              ("x",{},"Binary"),("data.xlsx",{},"openpyxl"),
                              ("x",{"pages":[1]},"only"),("x",{"mode":"image"},"incompatible")]:
            with self.subTest(name=name), self.assertRaisesRegex(ValueError,why):
                self.read(name,**args)

    def test_notebook_output_and_image_cache(self):
        data=io.BytesIO()
        Image.new("RGB",(2000,1000),"red").save(data,format="PNG")
        (self.ws / "big.png").write_bytes(data.getvalue())
        parts,meta=self.read("big.png")
        with Image.open(self.ws / parts[1]["path"]) as preview:
            self.assertEqual(preview.size,(1568,784))
        nb={"cells":[{"cell_type":"markdown","source":["skip me"]},
                     {"cell_type":"code","source":"raise Exception()","outputs":[
                         {"text":["result"]},{"data":{"image/png":base64.b64encode(data.getvalue()).decode()}}]}]}
        (self.ws / "test.ipynb").write_text(json.dumps(nb))
        content,meta=self.read("test.ipynb",offset=2,limit=1)
        self.assertEqual(meta["total_cells"],2)
        self.assertNotIn("skip me",str(content))
        self.assertIn("result",str(content))
        self.assertTrue((self.ws / content[-1]["path"]).is_file())

    def test_browser_preview_and_native_text_without_office(self):
        from docx import Document
        from pptx import Presentation
        doc = Document()
        doc.add_paragraph("第一段")
        doc.add_table(1, 1).cell(0, 0).text = "表格"
        doc.add_paragraph("最后一段")
        doc.save(self.ws / "report.docx")
        slides = Presentation()
        for n in range(1, 7):
            slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = f"项目 {n}"
        slides.save(self.ws / "slides.pptx")
        with patch("venus_mcp.document_review.find_tool", return_value=None):
            parts, meta = self.read("report.docx", mode="text")
            self.assertIn("第一段\n表格\n最后一段", parts[0]["text"])
            self.assertNotIn("pages", meta)
            parts, meta = self.read("slides.pptx", mode="text", pages=[6, 2])
            self.assertEqual(meta["selected_pages"], [6, 2])
            self.assertLess(parts[0]["text"].index("项目 6"), parts[0]["text"].index("项目 2"))
            self.assertNotIn("项目 1", parts[0]["text"])
            with self.assertRaisesRegex(ValueError, "out of range"):
                self.read("slides.pptx", mode="text", pages=[7])
            for name in ("report.docx", "slides.pptx"):
                args = dict(file_name=name, pages="1-2")
                parts, _ = review_file(self.ws, args, timeout=15, browser_limit=1024**2)
                self.assertEqual(parts[0]["type"], "office-preview")
                self.assertEqual(parts[0]["pages"], [1, 2])
                self.assertEqual(base64.b64decode(parts[0]["data"]), (self.ws/name).read_bytes())
                with self.assertRaisesRegex(RuntimeError, "LibreOffice"):
                    review_file(self.ws, args, timeout=15, browser_limit=1)
            (self.ws / "link.docx").symlink_to(self.ws / "report.docx")
            with self.assertRaisesRegex(ValueError, "symbolic"):
                review_file(self.ws, dict(file_name="link.docx"), timeout=15, browser_limit=1024**2)

    @unittest.skipUnless((find_tool("libreoffice") or find_tool("soffice")) and
                         all(find_tool(name) for name in POPPLER), "Office conversion unavailable")
    def test_word_and_slides_text_and_preview(self):
        from docx import Document
        from pptx import Presentation
        document = Document()
        document.add_paragraph("Venus document verification")
        document.save(self.ws / "test.docx")
        slides = Presentation()
        slides.slides.add_slide(slides.slide_layouts[0]).shapes.title.text = "Venus slides verification"
        slides.save(self.ws / "test.pptx")
        for name, expected in [("test.docx", "Venus document"), ("test.pptx", "Venus slides")]:
            with self.subTest(name=name):
                original = (self.ws / name).read_bytes()
                parts, meta = self.read(name, mode="text", pages=[1])
                self.assertIn(expected, parts[0]["text"])
                self.assertEqual(meta["selected_pages"], [1])
                parts, meta = self.read(name, mode="image")
                image = next(p for p in parts if p["type"] == "image")
                with Image.open(self.ws / image["path"]) as png:
                    self.assertEqual(png.format, "PNG")
                    png.verify()
                self.assertEqual(original, (self.ws / name).read_bytes())

    @unittest.skipUnless(all(find_tool(name) for name in POPPLER), "Poppler unavailable")
    def test_scanned_pdf_without_tesseract_can_still_be_previewed(self):
        Image.new("RGB", (100, 100), "blue").save(self.ws / "scan.pdf", format="PDF")
        with patch("venus_mcp.document_review.find_tool",
                   side_effect=lambda name: None if name == "tesseract" else find_tool(name)):
            parts, _ = self.read("scan.pdf")
            self.assertIn('OCR unavailable', parts[0]["text"])
            self.assertIn('mode="image"', parts[0]["text"])
            preview, _ = self.read("scan.pdf", mode="image")
            image = next(p for p in preview if p["type"] == "image")
            self.assertTrue((self.ws / image["path"]).is_file())

    def test_pdf_browser_transport_preserves_validation_without_system_tools(self):
        path = self.ws / 'scan.PDF'
        Image.new("RGB", (100, 100), "blue").save(path, format="PDF")
        args = dict(file_name=path.name, pages="1-2")
        with patch("venus_mcp.file_review.review_document", side_effect=AssertionError('native converter invoked')):
            for mode in ('image', 'text', 'auto'):
                (part,), meta = review_file(self.ws, dict(args, mode=mode), timeout=5, browser_limit=1024**2)
                self.assertEqual((part['type'], part['mode'], part['pages']), ('pdf-preview',mode,[1,2]))
                self.assertEqual(base64.b64decode(part['data']), path.read_bytes())
                self.assertEqual(meta['file_name'],str(path))
            for invalid in (dict(offset=1),dict(pages='1-21'),dict(pages=[1,1]),dict(allow_large=True)):
                with self.assertRaises(ValueError):
                    review_file(self.ws,{**args,**invalid},timeout=5,browser_limit=1024**2)
            with patch("venus_mcp.file_review.find_tool", return_value=None), self.assertRaisesRegex(ValueError, "transfer limit"):
                review_file(self.ws,args,timeout=5,browser_limit=1)
            path.write_bytes(b'')
            with self.assertRaisesRegex(ValueError, "empty PDF"):
                review_file(self.ws,args,timeout=5,browser_limit=1024**2)

    @unittest.skipUnless(shutil.which("pdftotext") and shutil.which("pdftoppm"),"Poppler unavailable")
    def test_pdf_modes_and_ranges(self):
        try:
            from reportlab.pdfgen.canvas import Canvas
        except ImportError:
            self.skipTest("reportlab unavailable")
        for count in (7,12):
            name = f"report{count}.pdf"
            pdf=Canvas(str(self.ws / name))
            for number in range(1,count+1):
                pdf.drawString(50,700,f"Item {number}")
                pdf.showPage()
            pdf.save()
            parts,meta=self.read(name)
            self.assertEqual(len(meta["selected_pages"]),7 if count==7 else 5)
        self.assertIn("PARTIAL",parts[0]["text"])
        parts,meta=self.read(name,pages="7-12")
        self.assertEqual(meta["selected_pages"],list(range(7,13)))
        self.assertIn("Item 12",parts[0]["text"])
        content,meta=self.read(name,pages=[3,1],mode="image")
        self.assertEqual(meta["selected_pages"],[3,1])
        self.assertEqual(len([p for p in content if p["type"]=="image"]),2)
        with self.assertRaisesRegex(ValueError,"out of range"):
            self.read(name,pages="13")
