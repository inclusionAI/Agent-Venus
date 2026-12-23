"""Export either static page and its local assets as a single offline HTML file."""

import argparse
import base64
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIME = {".woff2": "font/woff2", ".svg": "image/svg+xml", ".png": "image/png"}


def inline(path):
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{MIME[path.suffix]};base64,{data}"


def stylesheet(path):
    css = re.sub(
        r'url\("([^"]+)"\)',
        lambda url: f'url("{inline(path.parent / url[1])}")',
        path.read_text(encoding="utf-8"),
    )
    return f"<style>\n{css}\n</style>"


def export(folder=ROOT):
    page = (folder / "index.html").read_text(encoding="utf-8")
    # Strip cache versions before resolving local stylesheets and scripts.
    page = re.sub(r'(\.(?:css|js))\?v=[\w.-]+(?=")', r'\1', page)
    # Keep the single-file review copy lightweight and route to the scripted player.
    page = re.sub(r'    <section class="wrap" id="videos".*?</section>\n\n', '', page, flags=re.S)
    page = page.replace('href="#videos"', 'href="#demos"')
    page = page.replace('  <script defer src="static/js/videos.js"></script>\n', '')
    # The standalone main page has no sibling systems chapter.
    page = re.sub(r'          <a [^>]*id="systems-link".*?</a>\n', '', page)
    # Social crawlers need an HTTP image URL. The review copy is local.
    page = re.sub(r'  <meta property="og:image.*?\n', "", page)
    page = re.sub(
        r'<link rel="stylesheet" href="([^"]+)">',
        lambda match: stylesheet(folder / match[1]),
        page,
    )
    page = re.sub(
        r'((?:src|href)=")((?:\.\./)?assets/[^"]+\.(?:png|svg))"',
        lambda image: image[1] + inline(folder / image[2]) + '"',
        page,
    )
    scripts = r'<script defer src="([^"]+)"></script>'
    sources = re.findall(scripts, page)
    page = re.sub(scripts, "", page)
    # Keep deferred execution order, including the shared release configuration.
    attachments = ""
    for name in sources:
        script = (folder / name).read_text(encoding="utf-8")
        attachments += f"<script>\n{script}\n</script>\n"
    for path in sorted((ROOT / "assets/fonts").glob("*-LICENSE.txt")):
        license_text = path.read_text(encoding="utf-8")
        attachments += f'<script type="text/plain" data-license="{path.stem}">\n{license_text}\n</script>\n'
    return page.replace("</body>", attachments + "</body>")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Destination .html file")
    parser.add_argument("--expanded", action="store_true", help="Use the expanded research page")
    args = parser.parse_args()
    if args.output.suffix.lower() != ".html" or args.output.resolve() in (ROOT / "index.html", ROOT / "expanded/index.html"):
        parser.error("Choose a separate HTML file for the preview.")
    args.output.write_text(export(ROOT / "expanded" if args.expanded else ROOT), encoding="utf-8")
