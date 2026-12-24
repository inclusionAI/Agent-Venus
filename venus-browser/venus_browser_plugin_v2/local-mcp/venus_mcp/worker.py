"""One disposable process per snippet; the parent enforces the hard deadline."""
import asyncio
import contextlib
import json
import sys

from playwright.async_api import async_playwright
from .playwright_code import execute_python


async def execute(request):
    async with async_playwright() as playwright:
        browser = await playwright.chromium.connect_over_cdp(request['endpoint'], timeout=20000)
        try:
            page = None
            for context in browser.contexts:
                for candidate in context.pages:
                    session = await context.new_cdp_session(candidate)
                    info = await session.send('Target.getTargetInfo')
                    await session.detach()
                    if info['targetInfo']['targetId'] == request['target_id']:
                        page = candidate
                        break
            if page is None:
                raise ValueError('Selected task tab is no longer attached; inspect tabs before retrying')
            opened = asyncio.get_running_loop().create_future()
            def on_dialog(dialog):
                if not opened.done():
                    opened.set_result(dialog)
            page.on('dialog', on_dialog)
            execution = asyncio.create_task(execute_python(request['code'], page, timeout_seconds=60))
            try:
                done, _ = await asyncio.wait([execution, opened], return_when=asyncio.FIRST_COMPLETED)
                if opened in done:
                    raise ValueError('Native browser dialog opened; remaining Python statements cancelled. Inspect snapshot and use handle_dialog. Do not repeat the triggering action.')
                return execution.result()
            finally:
                execution.cancel()
                await asyncio.gather(execution, return_exceptions=True)
                opened.cancel()
                page.remove_listener('dialog', on_dialog)
        finally:
            # For connect_over_cdp this disconnects the client, leaving Chrome running.
            with contextlib.suppress(Exception):
                await browser.close()


def main():
    request = json.loads(sys.stdin.readline())
    try:
        with contextlib.redirect_stdout(sys.stderr):
            value = asyncio.run(execute(request))
        result = {'value': value}
    except Exception as error:
        result = {'error': str(error)}
    sys.stdout.write(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == '__main__':
    main()
