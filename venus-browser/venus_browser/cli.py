"""Command-line entry point for a single browser task."""
import argparse
import sys

from . import Agent, __version__


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="venus-browser", description=__doc__)
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("task", help="Describe what to do in the browser")
    parser.add_argument("--url", help="Initial HTTP or HTTPS page")
    parser.add_argument("--model", help="Override BROWSER_VENUS_MODEL")
    parser.add_argument("--base-url", help="Override OPENAI_BASE_URL")
    browser = parser.add_mutually_exclusive_group()
    browser.add_argument("--headed", dest="headless", action="store_false", help="Show local Chromium")
    browser.add_argument("--cdp-url", help="Connect to Chrome, e.g. http://127.0.0.1:9222")
    parser.add_argument("-v", "--verbose", action="store_true",
                        help="Show each model response, tool calls and result previews on stderr")
    parser.add_argument("--max-steps", type=int, default=15)
    parser.add_argument("--output-dir", help="Keep the trace and downloads under a new subdirectory")
    parser.add_argument("--allow-code", action=argparse.BooleanOptionalAction, default=True,
                        help="Enable model-generated Python and shell commands (default: enabled)")
    parser.add_argument("--plan-cpkt-step", type=int, default=500,
                        help="Plan refresh interval in turns (also refreshed on compaction)")
    args = parser.parse_args(argv)
    try:
        result = Agent(**vars(args)).run_sync()
    except (ValueError, OSError, RuntimeError) as error:
        parser.error(str(error))
    if result.output_dir:
        print(f"Files saved in {result.output_dir}", file=sys.stderr)
    if not result.success:
        print(result.error or result.answer or result.status, file=sys.stderr)
        return 1
    print(result.answer)
    return 0
