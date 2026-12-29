"""Bounded, read-only file views for the model's native review_file tool."""
from __future__ import annotations

import base64
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

from .context_budget import estimate_request_tokens
from .document_review import review_document, review_options, select_pages
from .document_tools import find_tool

READ_TOKENS = 25_000
READ_BYTES = 256 * 1024
MAX_IMAGE_BYTES = 128 * 1024 * 1024
MAX_NOTEBOOK_BYTES = 100 * 1024 * 1024
IMAGE_EDGE = 1568
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
DOCUMENT_EXTENSIONS = {".pdf", ".doc", ".docx", ".ppt", ".pptx"}
REVIEW_PARAMS = ("pages", "mode", "offset", "limit", "allow_large")


def _tokens(text):
    # The tool's text is serialized into a JSON string before being sent.
    return estimate_request_tokens([{"role": "tool", "content": json.dumps(text, ensure_ascii=False)}])


def _read_lines(path, offset, limit, byte_budget):
    """Count physical lines, keeping only a bounded window of complete lines."""
    lines = []
    end = offset + limit if limit is not None else None
    used = total = 0
    with path.open(encoding="utf-8-sig") as stream:
        while True:
            line = stream.readline(READ_BYTES + 1)
            if not line:
                break
            total += 1
            selected = total >= offset and (end is None or total < end)
            parts = []
            while True:
                if "\x00" in line:
                    raise ValueError("Binary file. Use command with a format-specific reader.")
                if selected and used <= byte_budget:
                    used += len(line.encode("utf-8"))
                    if used <= byte_budget:
                        parts.append(line)
                if line.endswith("\n"):
                    break
                line = stream.readline(READ_BYTES + 1)
                if not line:
                    break
            if parts and used <= byte_budget:
                lines.append(f"{total}\t" + "".join(parts).removesuffix("\n"))
    return lines, total


def _range_notice(header, start, total, unit):
    if not total:
        return f"{header}\nEmpty file (0 {unit})."
    if start > total:
        return f"{header}\noffset={start} is past the end of the file ({total} {unit})."


def _text(path, header, args, budget):
    start, limit = args.get("offset", 1), args.get("limit")
    explicit = "offset" in args or "limit" in args
    byte_budget = max(READ_BYTES, 8 * budget) if args.get("allow_large") else READ_BYTES
    if not explicit and path.stat().st_size > byte_budget:
        raise ValueError(f"File exceeds {byte_budget} bytes. Read a portion with offset=1, limit=50 "
                         "or use command to select specific fields.")
    lines, total = _read_lines(path, start, limit, byte_budget)
    meta = dict(review_type="text", total_lines=total, offset=start, truncated=False)
    notice = _range_notice(header, start, total, "lines")
    if notice:
        return [{"type": "text", "text": notice}], meta
    requested = min(total - start + 1, limit or total)

    def view(n):
        last = start + n - 1
        label = "PARTIAL view" if start > 1 or last < total else "Full file"
        more = f" Continue with offset={last + 1}." if last < total else " End of file."
        return f"{header}\n{label} (lines {start}-{last} of {total}).{more}\n\n" + "\n".join(lines[:n])

    count = len(lines)
    if count and _tokens(view(count)) > budget:
        lo, hi = 0, count
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if _tokens(view(mid)) <= budget:
                lo = mid
            else:
                hi = mid
        count = lo
    if not count:
        raise ValueError(f"Line {start} alone exceeds this read budget. Use command to extract only "
                         "the needed fields or character range. No partial line was returned.")
    if limit is not None and count < requested:
        raise ValueError(f"Requested range exceeds the read budget. Retry offset={start}, limit={count} "
                         f"({total} lines total).")
    end = start + count - 1
    meta.update(end_line=end, truncated=count < requested, characters=sum(
        len(line.partition("\t")[2]) for line in lines[:count]))
    if end < total:
        meta["next_offset"] = end + 1
    return [{"type": "text", "text": view(count)}], meta


def _preview(source, folder, name):
    """Cache static image previews by source digest so replay sees the same pixels."""
    from PIL import Image, ImageOps
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"{name}.png"
    if dest.is_symlink():
        raise ValueError("Refusing a symbolic link in the preview cache.")
    with Image.open(source) as im:
        if im.width * im.height > 100_000_000:
            raise ValueError("Image has too many pixels. Crop it with command first.")
        original = im.size
        animated = getattr(im, "is_animated", False)
        im.thumbnail((IMAGE_EDGE, IMAGE_EDGE))
        preview = ImageOps.exif_transpose(im).convert("RGBA" if "A" in im.getbands() else "RGB")
        preview.save(dest)
    note = f"Image {original[0]}x{original[1]}, preview {preview.width}x{preview.height}."
    if animated:
        note += " First frame only."
    return note, dest


def _notebook(path, header, args, folder, workspace):
    # Read the notebook as data. Never execute its cells or render active HTML.
    notebook = json.loads(path.read_text(encoding="utf-8-sig"))
    cells = notebook.get("cells") if isinstance(notebook, dict) else None
    if not isinstance(cells, list):
        raise ValueError("Expected an .ipynb notebook with a cells array.")
    start = args.get("offset", 1)
    selected = cells[start - 1:start - 1 + args.get("limit", len(cells))]
    meta = dict(review_type="notebook", total_cells=len(cells), offset=start)
    notice = _range_notice(header, start, len(cells), "cells")
    if notice:
        return [{"type": "text", "text": notice}], meta
    end = start + len(selected) - 1
    summary = f"{header}\nCells {start}-{end} of {len(cells)}."
    if end < len(cells):
        summary += f" Continue with offset={end + 1}."
    parts = [{"type": "text", "text": summary}]
    figures = []
    for i, cell in enumerate(selected, start):
        parts.append({"type": "text", "text": f"\nCell {i} [{cell['cell_type']}]\n" + "".join(cell["source"])})
        for j, out in enumerate(cell.get("outputs", [])):
            data = out.get("data", {})
            text = out.get("text") or out.get("traceback") or data.get("text/plain")
            if text:
                parts.append({"type": "text", "text": "\nOutput:\n" + "".join(text)})
            image = data.get("image/png") or data.get("image/jpeg")
            if image:
                figures.append((f"cell-{i}-{j}", image))
                parts.append({"type": "image"})
            if not image and not text:
                parts.append({"type": "text", "text": "[Unsupported output omitted]"})
    body = "\n".join(p.get("text", "") for p in parts)
    if (len(body.encode()) > READ_BYTES or _tokens(body) > READ_TOKENS or len(figures) > 10):
        raise ValueError("Notebook selection too large. Use offset and limit for fewer cells "
                         "or command to inspect a single large cell.")
    for part, (name, encoded) in zip((p for p in parts if p["type"] == "image"), figures):
        _, dest = _preview(io.BytesIO(base64.b64decode("".join(encoded))), folder, name)
        part["path"] = str(dest.relative_to(workspace))
    return parts, meta


def _office_text(path, header, pages):
    # python-docx and python-pptx load the entire package, including media.
    with ZipFile(path) as archive:
        entries = archive.infolist()
        if len(entries) > 10000 or sum(part.file_size for part in entries) > 128 * 1024 * 1024:
            raise ValueError("Office package exceeds text extraction limits. Split the document first.")
    meta = dict(review_type="document", review_mode="text", truncated=False, ocr_pages=[], truncated_pages=[])
    if path.suffix.lower() == ".docx":
        from docx import Document
        from docx.text.paragraph import Paragraph
        blocks = [header, "DOCX body text and tables in document order. No pagination, header, footer or OCR."]
        for item in Document(path).iter_inner_content():
            if isinstance(item, Paragraph):
                blocks.append(item.text)
            else:
                blocks.extend("\t".join(cell.text for cell in row.cells) for row in item.rows)
        meta["renderer"] = "python-docx"
    else:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE

        def shape_text(shapes):
            for shape in shapes:
                if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
                    yield from shape_text(shape.shapes)
                elif shape.has_table:
                    for row in shape.table.rows:
                        yield "\t".join(cell.text for cell in row.cells if not cell.is_spanned)
                elif shape.has_text_frame and shape.text:
                    yield shape.text

        slides = Presentation(path).slides
        total = len(slides)
        selected = select_pages(total, pages, 5)
        meta.update(renderer="python-pptx", pages=total, selected_pages=selected)
        blocks = [header, f"PPTX slide text and tables only. Selected slides {selected} of {total}."]
        if len(selected) < total:
            blocks.append("PARTIAL view. Request other slides with pages (max 20).")
        for number in selected:
            blocks.append(f"--- Slide {number} of {total} ---")
            blocks.extend(shape_text(slides[number - 1].shapes))
    return [{"type": "text", "text": "\n".join(blocks)}], meta


def review_file(workspace: Path, args: dict, *, timeout: int, large_budget: int = 0, browser_limit: int = 0):
    mode, pages = review_options(args)
    raw = str(args.get("file_name", "")).strip()
    if not raw:
        raise ValueError("file_name is required.")
    requested = workspace / Path(raw).expanduser()
    try:
        relative = requested.relative_to(workspace)
        path = requested.resolve(strict=True)
        path.relative_to(workspace)
    except ValueError:
        raise ValueError("review_file may only read files inside the task workspace.") from None
    except FileNotFoundError:
        raise ValueError(f"File does not exist: {raw}") from None
    cursor = workspace
    for part in relative.parts:
        cursor /= part
        if cursor.is_symlink():
            raise ValueError("review_file refuses symbolic links.")
    if not path.is_file():
        raise ValueError("Expected a regular file. Use command to list directories.")
    suffix = path.suffix.lower()
    size = path.stat().st_size
    if suffix in {".xls", ".xlsx", ".xlsm", ".xlsb"}:
        raise ValueError("Excel is binary. Use command with pandas.read_excel or openpyxl for .xlsx. "
                         "Inspect sheet names and a small range before processing.")
    if suffix in {".zip", ".tar", ".gz", ".parquet", ".heic", ".mp4", ".mp3", ".exe", ".sqlite", ".db"}:
        raise ValueError(f"Unsupported binary file {suffix}. Use command with a format-specific reader.")
    image, document = suffix in IMAGE_EXTENSIONS, suffix in DOCUMENT_EXTENSIONS
    if image and size > MAX_IMAGE_BYTES:
        raise ValueError("Image exceeds 128 MiB. Resize it with command first.")
    if suffix == ".ipynb" and size > MAX_NOTEBOOK_BYTES:
        raise ValueError("Notebook exceeds 100 MiB. Extract needed cells with command.")
    if pages is not None and not document:
        raise ValueError("pages applies only to PDF/Office documents.")
    if (image or document) and ("offset" in args or "limit" in args):
        raise ValueError("offset and limit apply only to text lines or notebook cells.")
    if args.get("allow_large") and (document or image or suffix == ".ipynb"):
        raise ValueError("allow_large applies only to text files.")
    if (image and mode == "text") or (not image and not document and mode == "image"):
        raise ValueError("Requested mode is incompatible with this file type.")
    digest = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024 * 1024), b""):
            digest.update(chunk)
    sha = digest.hexdigest()
    header = f"Reviewed file: {path}\nsize_bytes={size}\nsha256={sha}"
    cache = (workspace / ".tmp" / "review_file" / sha[:20] / "v2").resolve()
    cache.relative_to(workspace)
    browser_pdf = suffix == ".pdf" and browser_limit > 0
    browser_office = suffix in {".docx", ".pptx"} and mode != "text"
    if (browser_pdf or browser_office) and 0 < size <= browser_limit:
        # Only a preview-capable extension consumes this private transport product.
        with path.open("rb") as src:
            data = src.read(browser_limit + 1)
        if len(data) != size or hashlib.sha256(data).hexdigest() != sha:
            raise ValueError("Document changed during review. Retry the request.")
        parts = [dict(type="pdf-preview" if browser_pdf else "office-preview", format=suffix[1:], pages=pages,
                      data=base64.b64encode(data).decode("ascii"), header=header)]
        if browser_pdf:
            parts[0]["mode"] = mode
        meta = dict(review_type="document", truncated=False, truncated_pages=[], ocr_pages=[])
    elif mode == "text" and (suffix == ".pptx" or (suffix == ".docx" and pages is None)):
        parts, meta = _office_text(path, header, pages)
    elif browser_pdf and not size:
        raise ValueError("Cannot review an empty PDF.")
    elif browser_pdf and size > browser_limit and not find_tool("pdfinfo"):
        raise ValueError(f"PDF exceeds the {browser_limit // 1024**2} MiB browser transfer limit. "
                         "Split it into smaller files or install Poppler for local review.")
    elif document:
        parts, meta = review_document(path, workspace, digest=sha[:20], header=header,
                                      mode=mode, pages=pages, timeout=timeout)
    elif image:
        note, dest = _preview(path, cache, "image")
        parts = [{"type": "text", "text": header + "\n" + note},
                 {"type": "image", "path": str(dest.relative_to(workspace))}]
        meta = {"review_type": "image"}
    elif suffix == ".ipynb":
        parts, meta = _notebook(path, header, args, cache, workspace)
    else:
        budget = max(READ_TOKENS, large_budget) if args.get("allow_large") else READ_TOKENS
        parts, meta = _text(path, header, args, budget)
    if document and meta.get("review_mode") == "text" and _tokens(parts[0]["text"]) > READ_TOKENS:
        raise ValueError("Document text exceeds the read budget. Use mode='image' with pages or command to extract a smaller section.")
    meta["file_name"] = str(path)
    return parts, meta
