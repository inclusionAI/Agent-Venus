"""Page-selective document review with Poppler, Tesseract and LibreOffice."""
from __future__ import annotations
import hashlib
import re
import shutil
import subprocess
from pathlib import Path

PREVIEW_LONG_EDGE = 1080
MAX_PAGES = 5


def review_options(args):
    mode = args.get('mode', 'auto')
    if mode not in ('auto', 'text', 'image'):
        raise ValueError('review_file mode must be auto, text, or image.')
    pages = args.get('pages')
    if 'pages' in args and (
            not isinstance(pages, list) or not 1 <= len(pages) <= MAX_PAGES
            or any(type(n) is not int or n < 1 for n in pages)
            or len(set(pages)) != len(pages)):
        raise ValueError('pages must contain 1–5 distinct positive integers (1-based).')
    return mode, pages


def _run(command, timeout):
    result = subprocess.run(command, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=timeout)
    if result.returncode:
        raise RuntimeError(f'{Path(command[0]).name} failed: '
                           f'{(result.stderr or result.stdout).strip()[:600]}')
    return result.stdout


def _tool(name):
    executable = shutil.which(name)
    if not executable:
        raise RuntimeError(f'review_file requires {name}.')
    return executable


def _render(pdf, folder, number, long_edge, timeout):
    prefix = folder / f'page-{number}-{long_edge}'
    image = prefix.with_suffix('.png')
    if image.is_symlink():
        raise ValueError('review_file refuses symbolic links in its preview cache.')
    if not image.is_file():
        _run([_tool('pdftoppm'), '-f', str(number), '-l', str(number),
              '-singlefile', '-png', '-scale-to', str(long_edge), str(pdf), str(prefix)], timeout)
    if not image.is_file():
        raise RuntimeError(f'Document rendering produced no image for page {number}.')
    return image


def _ocr(pdf, folder, number, timeout):
    executable = shutil.which('tesseract')
    if not executable:
        return '', 'OCR unavailable: tesseract not installed. Use mode="image".'
    try:
        languages = _run([executable, '--list-langs'], timeout).splitlines()
        selected = [lang for lang in ('eng', 'chi_sim') if lang in languages]
        if not selected:
            return '', 'OCR unavailable: no English/Chinese language data.'
        # Higher-resolution internal raster for OCR, never attached to messages.
        image = _render(pdf, folder, number, 2160, timeout)
        text = _run([executable, str(image), 'stdout', '-l', '+'.join(selected),
                     '--psm', '3', '-c', 'preserve_interword_spaces=1'], timeout)
        return text.strip(), 'OCR result; verify amounts/signs/columns with mode="image".'
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        return '', f'OCR failed: {str(error)[:80]}. Use mode="image".'


def review_document(path, workspace, *, digest, header, mode='auto', pages=None, timeout=120):
    review_options({'mode': mode, **({'pages': pages} if pages is not None else {})})
    folder = (workspace / '.tmp' / 'review_file' / digest / 'v2').resolve()
    folder.relative_to(workspace.resolve())
    folder.mkdir(parents=True, exist_ok=True)
    pdf = path
    if path.suffix.lower() != '.pdf':
        office = shutil.which('libreoffice') or shutil.which('soffice')
        if not office:
            raise RuntimeError('review_file requires LibreOffice to convert Office documents.')
        pdf = folder / f'{path.stem}.pdf'
        if pdf.is_symlink():
            raise ValueError('review_file refuses symbolic links in its conversion cache.')
        if not pdf.is_file():
            profile = folder / 'libreoffice-profile'
            profile.resolve().relative_to(workspace.resolve())
            _run([office, f'-env:UserInstallation={profile.as_uri()}', '--headless',
                  '--convert-to', 'pdf', '--outdir', str(folder), str(path)], timeout)
        if not pdf.is_file():
            raise RuntimeError('LibreOffice produced no PDF.')
    info = _run([_tool('pdfinfo'), str(pdf)], timeout)
    match = re.search(r'^Pages:\s+(\d+)\s*$', info, flags=re.MULTILINE)
    if not match:
        raise RuntimeError('Could not determine PDF page count.')
    total = int(match.group(1))
    selected = list(pages) if pages is not None else list(range(1, min(total, MAX_PAGES) + 1))
    if not selected or any(number > total for number in selected):
        raise ValueError(f'Page out of range: document has {total} pages (1-based).')
    actual_mode = ('text' if path.suffix.lower() == '.pdf' else 'image') if mode == 'auto' else mode
    summary = f'{header}\ntotal_pages={total}; selected_pages={selected}; mode={actual_mode}\n'
    if len(selected) < total:
        summary += 'Only selected pages included. Request other 1-based pages explicitly (max 5 per call).\n'
    metadata = {'review_type': 'document', 'file_name': str(path), 'pages': total,
                'selected_pages': selected, 'review_mode': actual_mode,
                'truncated': False, 'truncated_pages': [], 'ocr_pages': []}
    if actual_mode == 'image':
        summary += f'PNG previews: longest edge {PREVIEW_LONG_EDGE}px; aspect ratio preserved.'
        content = [{'type': 'text', 'text': summary}]
        for number in selected:
            image = _render(pdf, folder, number, PREVIEW_LONG_EDGE, timeout)
            content.extend([{'type': 'text', 'text': f'Page {number} of {total}'},
                            {'type': 'image', 'path': str(image.relative_to(workspace))}])
        metadata['preview_long_edge'] = PREVIEW_LONG_EDGE
        return content, metadata

    extractor = _tool('pdftotext')
    summary += ('Layout-preserving text; verify columns visually when needed. '
                'Use mode="image" for a 1080px preview.\n')
    blocks = [summary]
    for number in selected:
        text = _run([extractor, '-f', str(number), '-l', str(number), '-layout',
                     '-enc', 'UTF-8', '-nopgbrk', str(pdf), '-'], timeout).strip()
        note = 'extracted text'
        if not text:
            text, note = _ocr(pdf, folder, number, timeout)
            metadata['ocr_pages'].append(number)
        block = f'\n--- Page {number} of {total}: {note[:120]} ---\n'
        if not text:
            block += '[No readable text; page may be blank or scanned. Use mode="image".]'
        else:
            block += text
        blocks.append(block)
    metadata['truncated'] = bool(metadata['truncated_pages'])
    combined = '\n'.join(blocks)
    return [{'type': 'text', 'text': combined}], metadata


def review_workspace_file(workspace, file_name, options):
    mode, pages = review_options(options)
    requested = workspace / file_name
    relative = requested.relative_to(workspace)
    if '..' in relative.parts:
        raise ValueError('review_file refuses path traversal.')
    cursor = workspace
    for part in relative.parts:
        cursor /= part
        if cursor.is_symlink():
            raise ValueError('review_file refuses symbolic links.')
    path = requested.resolve(strict=True)
    path.relative_to(workspace)
    if not path.is_file():
        raise ValueError(f'Not a regular file: {file_name}')

    documents = {'.pdf', '.doc', '.docx', '.ppt', '.pptx'}
    images = {'.png', '.jpg', '.jpeg', '.webp'}
    texts = {'.csv', '.ini', '.json', '.jsonl', '.log', '.md', '.text', '.toml',
             '.tsv', '.txt', '.xml', '.yaml', '.yml'}
    suffix = path.suffix.lower()
    if pages is not None and suffix not in documents:
        raise ValueError('pages applies only to PDF/Office documents.')
    if (suffix in images and mode == 'text') or (suffix in texts and mode == 'image'):
        raise ValueError('Requested mode is incompatible with this file type.')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    header = f'Reviewed file: {path}\nsize_bytes={path.stat().st_size}\nsha256={digest}'
    if suffix in documents:
        content, _ = review_document(path, workspace, digest=digest[:20], header=header, mode=mode, pages=pages)
    elif suffix in texts:
        content = [{'type': 'text', 'text': header + '\n\n' + path.read_text(encoding='utf-8-sig')}]
    elif suffix in images:
        content = [{'type': 'text', 'text': header}, {'type': 'image', 'path': relative.as_posix()}]
    else:
        raise ValueError(f'Unsupported review_file type {suffix}. Supported extensions: {", ".join(sorted(documents | images | texts))}')
    for item in content:
        if item['type'] == 'image':
            item['path'] = Path(item['path']).as_posix()
    return {'products': content}
