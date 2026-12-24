"""Internal download replay metadata and validation; never exposed to the model."""
from collections import deque
from concurrent.futures import Future
from pathlib import Path
import asyncio
import base64
import json
import os
import shutil
import tempfile
import time
from urllib.parse import unquote_to_bytes, urldefrag, urlsplit
from weakref import WeakKeyDictionary


_SAVED = WeakKeyDictionary()

# Export libraries often revoke the URL immediately after clicking their link.
# Keep a short-lived reference to the Blob without delaying URL revocation.
BLOB_DOWNLOAD_INIT = """(() => {
    const key = Symbol.for('venus.downloadBlob');
    if (window[key] || !URL.createObjectURL) return;
    const blobs = new Map();
    const create = URL.createObjectURL;
    URL.createObjectURL = function (...args) {
        const url = create.apply(this, args);
        if (args[0] instanceof Blob) {
            if (blobs.size >= 16) blobs.delete(blobs.keys().next().value);
            blobs.set(url, args[0]);
            setTimeout(() => blobs.delete(url), 30000);
        }
        return url;
    };
    window[key] = url => blobs.get(url);
})()"""


def _read_blob(page, url):
    # A subframe may be the only frame with access to the object URL.
    for frame in page.frames:
        try:
            blob = frame.evaluate_handle("""async url => {
                const saved = window[Symbol.for('venus.downloadBlob')]?.(url);
                if (saved) return saved;
                return (await fetch(url)).blob();
            }""", url)
        except Exception:
            continue
        try:
            body = bytearray()
            size = blob.evaluate("b => b.size")
            for offset in range(0, size, 1024 * 1024):
                chunk = blob.evaluate("""(b, offset) => new Promise((resolve, reject) => {
                    const reader = new FileReader();
                    reader.onload = () => resolve(reader.result.split(',')[1]);
                    reader.onerror = () => reject(reader.error);
                    reader.readAsDataURL(b.slice(offset, offset + 1048576));
                })""", offset)
                body.extend(base64.b64decode(chunk, validate=True))
            if len(body) != size:
                raise ValueError("Incomplete Blob download")
            return body
        finally:
            blob.dispose()
    raise ValueError("Download Blob is no longer available")


async def _read_browser_get(session, url):
    # Use Chrome's network stack, cookies and cache on the CDP host. The
    # agent's HTTP client may have a different network route to the site.
    tree = await session.send("Page.getFrameTree")
    result = await session.send("Network.loadNetworkResource", {
        "frameId": tree["frameTree"]["frame"]["id"],
        "url": url,
        "options": {"disableCache": False, "includeCredentials": True},
    })
    resource = result["resource"]
    stream = resource.get("stream")
    try:
        if not stream or not resource["success"] or resource.get("httpStatusCode") != 200:
            raise ValueError("Browser GET did not return a complete file")
        body = bytearray()
        while True:
            chunk = await session.send("IO.read", {"handle": stream, "size": 1024 * 1024})
            data = chunk["data"]
            body.extend(base64.b64decode(data) if chunk.get("base64Encoded") else data.encode())
            if chunk["eof"]:
                break
        return body, {k.lower(): v for k, v in resource.get("headers", {}).items()}
    finally:
        if stream:
            await session.send("IO.close", {"handle": stream})


def read_browser_download(page, url, original_request):
    scheme = urlsplit(url).scheme.lower()
    if scheme == "blob":
        return _read_blob(page, url), {}
    if scheme == "data":
        header, data = urldefrag(url)[0].split(",", 1)
        body = unquote_to_bytes(data)
        if header.lower().endswith(";base64"):
            body = base64.b64decode(body, validate=True)
        return body, {"content-type": header[5:].split(";", 1)[0]}
    if scheme not in ("http", "https") or (
        original_request and (original_request["error"] or original_request["method"] != "GET")
    ):
        return None

    from playwright.async_api import CDPSession
    session = page.context.new_cdp_session(page)
    try:
        read = _read_browser_get(CDPSession(session._impl_obj), url)
        return page._sync(asyncio.wait_for(read, timeout=30))
    finally:
        session.detach()


class DownloadRequests:
    """Bounded, short-lived navigation requests, scoped to the originating page."""
    def __init__(self):
        self.entries = deque(maxlen=16)

    def remember(self, page, request):
        if not request.is_navigation_request():
            return
        url = urldefrag(request.url)[0]
        if page is not None:
            self.entries = deque((item for item in self.entries
                                  if not (item['page'] is page and item['url'] == url)), maxlen=16)
        method = request.method.upper()
        body = request.post_data_buffer
        error = None
        if method not in ('GET', 'POST'):
            error = 'Unsupported download request method; refusing GET fallback'
        elif method == 'POST' and body is None:
            error = 'Download POST body unavailable; refusing GET fallback'
        elif body is not None and len(body) > 1024 * 1024:
            error = 'Download POST body exceeds replay limit; refusing GET fallback'
            body = None
        excluded = {'cookie', 'host', 'content-length', 'accept-encoding', 'connection',
                    'transfer-encoding'}
        headers = {k: v for k, v in request.headers.items()
                   if k.lower() not in excluded and not k.lower().startswith('sec-')}
        self.entries.append(dict(page=page, url=url, method=method, body=body,
                                 headers=headers, error=error, at=time.monotonic()))

    def take(self, page, url):
        now = time.monotonic()
        self.entries = deque((item for item in self.entries if now - item['at'] < 120), maxlen=16)
        direct = [item for item in self.entries
                  if item['page'] is page and item['url'] == urldefrag(url)[0]]
        latest_direct = direct[-1] if direct else None
        # target=_blank attachment navigations have no Frame/Page in Playwright.
        # Match only a unique orphan request with the originating page's Referer.
        referrer = urldefrag(str(getattr(page, 'url', '')))[0]
        candidates = [item for item in self.entries if item['page'] is None
                      and item['url'] == urldefrag(url)[0]
                      and urldefrag(item['headers'].get('referer', ''))[0] == referrer
                      and (latest_direct is None or item['at'] > latest_direct['at'])
                      and referrer]
        if candidates:
            for item in candidates:
                self.entries.remove(item)
            result = candidates[-1]
            if len(candidates) != 1:
                result['error'] = 'Ambiguous popup download request; refusing replay'
            return result
        if latest_direct:
            self.entries.remove(latest_direct)
            return latest_direct
        return None

    def clear(self):
        self.entries.clear()


def validate_download(body, filename, headers=None):
    """A successful HTTP status alone is not evidence of a successful export."""
    suffix = Path(filename).suffix.lower()
    headers = headers or {}
    content_type = str(headers.get('content-type', '')).lower()
    prefix = body[:4096].lstrip(b'\xef\xbb\xbf\x00 \t\r\n').lower()
    if not body:
        raise ValueError('Download response is empty')
    length = headers.get("content-length")
    if length is not None and not headers.get("content-encoding") and int(length) != len(body):
        raise ValueError("Incomplete download response")
    if suffix not in ('.html', '.htm') and (
        'text/html' in content_type or 'application/xhtml' in content_type
        or prefix.startswith((b'<!doctype html', b'<html', b'<head', b'<body'))
    ):
        raise ValueError('Download returned an HTML page, not the requested file')
    if suffix == '.pdf' and not body.startswith(b'%PDF-'):
        raise ValueError('Download did not return a PDF')
    if suffix in ('.docx', '.pptx', '.xlsx', '.zip') and not body.startswith(b'PK'):
        raise ValueError('Download did not return the requested ZIP-based file')
    if suffix == '.csv':
        if 'json' in content_type:
            raise ValueError('CSV download returned JSON instead of CSV')
        try:
            value = json.loads(body)
        except (ValueError, UnicodeError):
            value = None
        if isinstance(value, (dict, list)):
            raise ValueError('CSV download returned JSON instead of CSV')


class WorkspaceDownload:
    """Share one workspace transfer between the sync listener and async save_as."""

    def __init__(self, download, path):
        self.path = path
        self.workspace = path.parent
        self.can_rename = not os.path.lexists(path)
        self.ready = Future()
        self.signature = None
        impl = getattr(download, '_impl_obj', None)
        if impl is not None:
            _SAVED[impl] = self

    def published(self):
        self.signature = self._signature()

    def _signature(self):
        stat = self.path.lstat()
        return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_ctime_ns)

    def save_as(self, target):
        # Another download or workspace command may have replaced the same name.
        if self.signature is None or not self.path.exists() or self._signature() != self.signature:
            return False
        if self.path != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            if self.can_rename and target.parent.stat().st_dev == self.signature[0]:
                self.path.replace(target)
            else:
                with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temporary:
                    staged = Path(temporary.name)
                try:
                    shutil.copyfile(self.path, staged)
                    staged.replace(target)
                finally:
                    staged.unlink(missing_ok=True)
                if self.can_rename:
                    self.path.unlink()
        # Subsequent explicit saves should keep the first requested name.
        self.can_rename = False
        self.path = target
        self.published()
        return True


async def download_failure(download):
    transfer = _SAVED.get(download._impl_obj)
    if transfer is None:
        return await download.failure()
    await asyncio.shield(asyncio.wrap_future(transfer.ready))
    if transfer.signature is not None:
        return None
    return await download.failure() or "Download could not be saved to the workspace"


async def save_download_as(download, path, workspace):
    transfer = _SAVED.get(download._impl_obj)
    target = Path(path)
    base = transfer.workspace if transfer is not None else workspace
    if base is not None:
        target = (base / target).resolve()
        target.relative_to(base)
    if transfer is not None:
        await asyncio.shield(asyncio.wrap_future(transfer.ready))
        if transfer.signature is None:
            # Retrying the native save here would bypass file validation.
            raise ValueError("Download could not be saved to the workspace")
        if transfer.save_as(target):
            return
    await download.save_as(target)
