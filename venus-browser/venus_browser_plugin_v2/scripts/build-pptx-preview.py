"""Rebuild with esbuild 0.25.12 on PATH and npm pack pptx-browser@4.1.5."""
import hashlib
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile

target = Path(__file__).resolve().parents[1] / 'src/office-preview'
archive = Path(sys.argv[1])
if hashlib.sha256(archive.read_bytes()).hexdigest() != '8aa872512ce81f0406a404a5385fbdb39ceebe2381c07e1cbc0f621188d9f0e4':
    raise ValueError('Expected the published pptx-browser 4.1.5 tarball')

with tempfile.TemporaryDirectory() as folder, tarfile.open(archive) as package:
    package.extractall(folder, filter='data')
    root = Path(folder) / 'package'
    (target / 'pptx-browser.LICENSE.txt').write_bytes((root / 'LICENSE').read_bytes())
    src = root / 'src'
    code = (src / 'index.js').read_text()
    # Keep only static slide rendering. Reuse the extension's bounded ZIP reader
    # and local fonts. No network, font registration, playback or editing APIs.
    def section(start, end):
        pos = code.index(start)
        return code[pos:code.index(end, pos)]

    entry = (section('import { parseXml', 'import { PptxWriter')
             + section('export default class', '    // Normalise input')
             + '    this._files = Object.assign(Object.create(null), Object.fromEntries(source));\n'
             + section('    const presXml', '    // Detect embedded fonts')
             + section('    const sldIdLst', '    // Load Google Font')
             + section('    // Canvas setup', '  /**\n   * Render all slides')
             + section('  _readText(path)', '  // ── Metadata')
             + section('  destroy() {', 'export { PptxRenderer };'))
    (src / 'preview.js').write_text(entry)
    subprocess.run(['esbuild', 'preview.js', '--bundle', '--minify', '--format=iife',
                    '--global-name=pptxBrowser', '--outfile=' + str(target / 'pptx-browser.min.js')],
                   cwd=src, check=True)
