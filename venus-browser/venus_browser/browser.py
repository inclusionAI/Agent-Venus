"""Launch a private browser or attach to a user-managed CDP session."""
from contextlib import contextmanager

from playwright.sync_api import Error, TimeoutError as PlaywrightTimeoutError, sync_playwright

from .workspace_downloads import BLOB_DOWNLOAD_INIT

VIEWPORT = {"width": 1280, "height": 720}


@contextmanager
def chromium(headless=True, *, cdp_url: str | None = None):
    with sync_playwright() as driver:
        if cdp_url is not None:
            try:
                browser = driver.chromium.connect_over_cdp(cdp_url, timeout=15000)
            except Error:
                # Playwright errors may include a signed WebSocket URL.
                raise RuntimeError(
                    "Could not connect to Chrome. Check the CDP endpoint and "
                    "the remote debugging port at /json/version."
                ) from None
            if not browser.contexts:
                raise RuntimeError("The CDP browser has no default context.")
            context = browser.contexts[0]
            context.add_init_script(BLOB_DOWNLOAD_INIT)
            # Exiting sync_playwright disconnects. The caller owns Chrome and its tabs.
            yield context
            return

        browser = driver.chromium.launch(headless=headless)
        try:
            context = browser.new_context(viewport=VIEWPORT, accept_downloads=True)
            context.add_init_script(BLOB_DOWNLOAD_INIT)
            try:
                yield context
            finally:
                context.close()
        finally:
            browser.close()


def capture_page_screenshot(page, *, path: str) -> None:
    """Retry a transient timeout without reloading or repeating an action."""
    options = dict(path=path, full_page=False, type="png", caret="initial")
    try:
        page.screenshot(**options, animations="disabled", timeout=30000)
    except PlaywrightTimeoutError:
        if page.is_closed():
            raise
        page.screenshot(**options, animations="allow", timeout=10000)
