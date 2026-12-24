"""Browser session operations shared by the Venus agent and MCP server."""
from __future__ import annotations

import logging
import tempfile
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from .dialogs import DialogInterrupted
from .unified_tools import ActionOutcome
from .url_cleaner import clean_url
from .workspace_downloads import (
    DownloadRequests, WorkspaceDownload, read_browser_download, validate_download,
)

logger = logging.getLogger(__name__)

class BrowserSession:
    """Common tab tracking and task-workspace download handling."""
    workspace_dir: str
    _page_ids: dict[int, str]

    def _install_workspace_download_handlers(self, context):
        """Save downloads from every task page directly into its workspace."""
        workspace = Path(self.workspace_dir).resolve()
        workspace.mkdir(parents=True, exist_ok=True)
        if not callable(getattr(context, "on", None)):
            return lambda: None
        attached_pages: list[Any] = []
        request_handlers = []
        requests = DownloadRequests()

        def remember_request(request):
            try:
                try:
                    page = request.frame.page
                except Exception:
                    page = None  # A target=_blank attachment has no frame yet.
                requests.remember(page, request)
            except Exception:
                logger.warning("Could not retain download request metadata")

        context.on("request", remember_request)

        def save_download(download, page) -> None:
            suggested = str(getattr(download, "suggested_filename", "") or "")
            filename = Path(suggested.replace("\\", "/")).name
            if filename in {"", ".", ".."}:
                filename = f"download-{time.time_ns()}"
            target = workspace / filename
            url = str(getattr(download, "url", ""))
            original_request = requests.take(page, url)
            transfer = WorkspaceDownload(download, target)
            try:
                with tempfile.NamedTemporaryFile(dir=workspace, prefix='.download-',
                                                 suffix='.part', delete=False) as temp:
                    temporary = Path(temp.name)
                try:
                    download.save_as(str(temporary))
                    validate_download(temporary.read_bytes(), target)
                    temporary.replace(target)
                finally:
                    temporary.unlink(missing_ok=True)
                transfer.published()
                logger.info("Saved browser download to task workspace: %s", target)
            except Exception as error:
                # Never log the URL, cookies or raw exceptions from a signed request.
                reason = "canceled" if "canceled" in str(error).lower() else type(error).__name__
                logger.info("Native download failed for %s (%s): %s", target, urlsplit(url).scheme, reason)
                try:
                    recovered = read_browser_download(page, url, original_request)
                    if recovered is not None:
                        body, headers = recovered
                        self._publish_download(body, target, headers)
                        transfer.published()
                        logger.info("Saved browser download via browser session to %s", target)
                        return
                except Exception as browser_error:
                    logger.warning("Browser download recovery failed for %s: %s",
                                    target, type(browser_error).__name__)
                if urlsplit(url).scheme.lower() not in {"http", "https"}:
                    return
                try:
                    self._save_download_url(context, url, target, original_request)
                    transfer.published()
                    logger.info(
                        "Saved browser download via HTTP to task workspace: %s",
                        target,
                    )
                except Exception as fallback_error:
                    logger.warning(
                        "Failed to save browser download via HTTP to %s: %s",
                        target,
                        fallback_error,
                    )
            finally:
                transfer.ready.set_result(None)

        def attach_page(page) -> None:
            if any(existing is page for existing in attached_pages):
                return
            if not callable(getattr(page, "on", None)):
                return
            def save_for_page(download):
                save_download(download, page)
            page.on("download", save_for_page)
            request_handlers.append((page, save_for_page))
            attached_pages.append(page)

        for page in list(context.pages):
            attach_page(page)
        context.on("page", attach_page)

        def remove_handlers() -> None:
            try:
                context.remove_listener("page", attach_page)
            except Exception:
                pass
            try:
                context.remove_listener("request", remember_request)
            except Exception:
                pass
            for page, download_handler in request_handlers:
                try:
                    page.remove_listener("download", download_handler)
                except Exception:
                    pass
            requests.clear()

        return remove_handlers

    @staticmethod
    def _save_download_url(context, url: str, target: Path, original_request=None) -> None:
        """Fetch a replayable download locally using the browser's cookie jar."""
        if urlsplit(url).scheme.lower() not in {"http", "https"}:
            raise ValueError("HTTP download fallback requires an HTTP(S) URL")
        if original_request and original_request['error']:
            raise ValueError(original_request['error'])
        # Keep the original URL intact: its query may contain a signed link.
        # Do not log request exceptions, which can expose that query or headers.
        try:
            if original_request:
                response = context.request.fetch(
                    url, method=original_request['method'],
                    data=original_request['body'], headers=original_request['headers'],
                    timeout=60000, max_redirects=0,
                )
            else:
                response = context.request.get(url, timeout=60000, max_redirects=0)
        except Exception as error:
            raise RuntimeError(
                f"HTTP download request failed ({type(error).__name__})"
            ) from None
        try:
            if not response.ok or response.status == 206:
                raise ValueError(f"HTTP download returned status {response.status}")
            headers = response.headers if isinstance(response.headers, dict) else {}
            BrowserSession._publish_download(response.body(), target, headers)
        finally:
            response.dispose()

    @staticmethod
    def _publish_download(body, target, headers):
        validate_download(body, target, headers)
        # Keep any existing file intact if the transfer or validation fails.
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=target.parent, prefix=".download-", suffix=".part", delete=False,
            ) as output:
                temporary_path = Path(output.name)
                output.write(body)
            temporary_path.replace(target)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def _select_active_page(self, context, current_page, known_pages):
        pages = list(context.pages)
        if not pages:
            return context.new_page()
        new_pages = [page for page in pages if page not in known_pages]
        if new_pages:
            return new_pages[-1]
        if current_page in pages:
            return current_page
        return pages[-1]

    @staticmethod
    def _select_new_page_after_action(context, current_page, pages_before_action):
        # Late popups are also picked up by _select_active_page next turn.
        for page in reversed(context.pages):
            if page not in pages_before_action:
                page.bring_to_front()
                return page
        return current_page

    def _page_id(self, page: Any) -> str:
        identity = id(page)
        if identity not in self._page_ids:
            self._page_ids[identity] = f"page_{len(self._page_ids) + 1}"
        return self._page_ids[identity]

    def _tab_states(self, context, active_page, *, router=None) -> list[dict[str, Any]]:
        tabs: list[dict[str, Any]] = []
        for index, page in enumerate(context.pages):
            try:
                title = "" if router and router.dialogs.pending_text() else (
                    router.dialogs.wrap(page).title() if router else page.title())
            except (Exception, DialogInterrupted):
                title = ""
            tabs.append(
                {
                    "page_id": self._page_id(page),
                    "index": index,
                    "url": clean_url(page.url),
                    "title": title,
                    "active": page is active_page,
                }
            )
        return tabs

    @staticmethod
    def _page_after_action(context, current_page, outcome: ActionOutcome):
        index = outcome.metadata.get("active_page_index")
        pages = list(context.pages)
        if isinstance(index, int) and 0 <= index < len(pages):
            return pages[index]
        info = outcome.metadata.get("executor_info")
        if isinstance(info, dict):
            index = info.get("_active_page_index")
            if isinstance(index, int) and 0 <= index < len(pages):
                return pages[index]
        return current_page
