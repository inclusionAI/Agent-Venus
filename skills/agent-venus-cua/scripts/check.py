"""Standard-library probe. No screen capture or input events."""
import argparse
import base64
import json
import math
import os
from pathlib import Path
import struct
import urllib.error
import urllib.parse
import urllib.request
import zlib

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / 'assets'
WIDTH, HEIGHT = 1600, 900
BOX = (1130, 580, 1430, 700)
NAMES = set('Click DoubleClick TripleClick RightClick MiddleClick Hover Drag Swipe Type '
            'Hotkey KeyDown KeyUp MouseDown MouseUp Wait CallUser Finished Copy Screenshot'.split())


def synthetic_png(color=(24, 98, 225)):
    def chunk(tag, data):
        return struct.pack('>I', len(data)) + tag + data + struct.pack('>I', zlib.crc32(tag + data))
    x0, y0, x1, y1 = BOX
    white = bytes([248, 249, 252])
    row = b'\0' + white * WIDTH
    button = b'\0' + white*x0 + bytes(color)*(x1-x0) + white*(WIDTH-x1)
    raw = row*y0 + button*(y1-y0) + row*(HEIGHT-y1)
    header = struct.pack('>IIBBBBB', WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def request_body(model, task, png):
    tools = json.loads((ASSETS / 'tools.json').read_text(encoding='utf-8'))
    if len(tools) != 19 or {t['function']['name'] for t in tools} != NAMES:
        raise ValueError('Expected the 19 Venus desktop functions')
    system = (ASSETS / 'system.txt').read_text(encoding='utf-8')
    system = system.format(sudo_password='unavailable', user_task=task)
    url = 'data:image/png;base64,' + base64.b64encode(png).decode('ascii')
    return dict(model=model, tools=tools, messages=[
        dict(role='system', content=system),
        dict(role='user', content=[dict(type='text', text='Current Screenshot:\n'),
                                  dict(type='image_url', image_url=dict(url=url))])],
        stream=False, temperature=0, max_tokens=512,
        chat_template_kwargs=dict(enable_thinking=False))


def check_click(reply):
    choice = reply['choices'][0]
    if choice.get('finish_reason') in ('length', 'content_filter'):
        raise ValueError('Incomplete response')
    calls = choice['message'].get('tool_calls')
    if not calls:
        raise ValueError('No structured tool_calls. Check the chat template and parser.')
    fn = calls[0]['function']
    if fn['name'] != 'Click':
        raise ValueError('Expected Click first. Check the prompt, tool list and model output.')
    args = fn['arguments']
    if isinstance(args, str):
        args = json.loads(args)
    if not isinstance(args, dict) or set(args) != {'point'}:
        raise ValueError('This fixture requires Click with a point')
    point = args['point']
    if not (isinstance(point, list) and len(point) == 2 and
            all(type(v) in (int, float) and 0 <= v <= 999 and math.isfinite(v) for v in point)):
        raise ValueError('Expected two normalized values in [0, 999]')
    x, y = point[0]*(WIDTH-1)/999, point[1]*(HEIGHT-1)/999
    x0, y0, x1, y1 = BOX
    if not (x0 <= x < x1 and y0 <= y < y1):
        raise ValueError('Valid Click missed the blue target. Check grounding and coordinate units.')
    return point


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def probe(base, body):
    parsed = urllib.parse.urlsplit(base)
    local = parsed.hostname in ('localhost', '127.0.0.1', '::1')
    if not parsed.hostname or parsed.username is not None or parsed.query or parsed.fragment or not (
            parsed.scheme == 'https' or (local and parsed.scheme == 'http')):
        raise ValueError('Use a clean HTTPS base URL or HTTP on loopback')
    headers = {'Content-Type': 'application/json'}
    if os.getenv('VENUS_API_KEY'):
        headers['Authorization'] = 'Bearer ' + os.environ['VENUS_API_KEY']
    req = urllib.request.Request(base.rstrip('/') + '/chat/completions', json.dumps(body).encode(), headers)
    client = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with client.open(req, timeout=60) as response:
        return json.load(response)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', help='Authorized OpenAI-compatible base URL including /v1')
    parser.add_argument('--model', default='inclusionAI/Agent-Venus-35BA3B')
    args = parser.parse_args()
    body = request_body(args.model, 'Click the center of the blue button once. Use Click with a point.',
                        synthetic_png())
    if not args.base_url:
        fn = dict(name='Click', arguments='{"point":[800,711]}')
        check_click(dict(choices=[dict(message=dict(tool_calls=[dict(function=fn)]))]))
        print('OFFLINE PASS | 19 tool names + fixture mapping | no inference or desktop actions')
        return
    point = check_click(probe(args.base_url, body))
    print('SERVER PASS | first Click', point, 'hit synthetic target | no desktop actions')


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, TypeError, IndexError, ValueError, AttributeError) as e:
        raise SystemExit('FAIL | ' + str(e))
