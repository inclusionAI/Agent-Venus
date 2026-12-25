"""Two-turn Agent-Venus demo. Only --live opens a macOS window or contacts a server."""
import argparse
import json
import sys
import time

from check import BOX, HEIGHT, WIDTH, check_click, probe, request_body, synthetic_png

TASK = ("Click the center of the blue button once using Click with a point. "
        "When the button turns green, call Finished. Return one tool call per turn.")


def quartz_point(point, rect):
    x, y = point
    left, top, width, height = rect
    if not (0 <= x <= 999 and 0 <= y <= 999 and width >= 1 and height >= 1):
        raise ValueError("Invalid point or bounds")
    return left + x * (width - 1) / 999, top + y * (height - 1) / 999


def single_call(reply, expected):
    choice = reply['choices'][0]
    if choice.get('finish_reason') in ('length', 'content_filter'):
        raise ValueError('Incomplete response')
    message = choice['message']
    calls = message.get('tool_calls') or []
    if len(calls) != 1 or calls[0]['function']['name'] != expected:
        raise ValueError(f'Expected exactly one {expected} call')
    call = calls[0]
    if call.get('type') != 'function' or not call.get('id'):
        raise ValueError('Expected a function call with an ID')
    return message, call


def run(model, ask, rect, before, click_and_capture):
    body = request_body(model, TASK, before)
    reply = ask(body)
    message, call = single_call(reply, 'Click')
    point = check_click(reply)
    target = quartz_point(point, rect)
    print(f'Click {point} -> Quartz ({target[0]:.1f}, {target[1]:.1f}) points')
    after = click_and_capture(target)
    followup = request_body(model, TASK, after)
    followup['messages'] = body['messages'] + [
        message,
        dict(role='tool', tool_call_id=call['id'], content='Click received by the test button.'),
        followup['messages'][-1],
    ]
    single_call(ask(followup), 'Finished')


def fixture(name, args):
    fn = dict(name=name, arguments=json.dumps(args))
    call = dict(id='demo_' + name, type='function', function=fn)
    return dict(choices=[dict(message=dict(role='assistant', content='', tool_calls=[call]))])


def preview(model):
    replies = iter([fixture('Click', {'point': [800, 711]}), fixture('Finished', {})])
    run(model, lambda body: next(replies), (0, 0, 800, 450), synthetic_png(),
        lambda target: synthetic_png((22, 163, 74)))
    print('PREVIEW | simulated Click and Finished | no network or desktop access')


def live(model, base_url):
    if sys.platform != 'darwin':
        raise SystemExit('--live requires macOS')
    from concurrent.futures import ThreadPoolExecutor
    import AppKit as A

    app = A.NSApplication.sharedApplication()
    app.setActivationPolicy_(A.NSApplicationActivationPolicyRegular)
    app.finishLaunching()
    screen = A.NSScreen.screens()[0].frame()
    width, height = 800, 450
    if screen.size.width < 840 or screen.size.height < 530:
        raise ValueError('Use a larger primary display')
    x0, y0, x1, y1 = BOX
    button = A.NSMakeRect(x0 * width / WIDTH, y0 * height / HEIGHT,
                          (x1 - x0) * width / WIDTH, (y1 - y0) * height / HEIGHT)

    class VenusTestView(A.NSView):
        clicked = False
        armed = False
        pressed = False

        def isFlipped(self):
            return True

        def drawRect_(self, rect):
            A.NSColor.whiteColor().setFill()
            A.NSRectFill(self.bounds())
            color = A.NSColor.systemGreenColor() if self.clicked else A.NSColor.systemBlueColor()
            color.setFill()
            A.NSRectFill(button)

        def mouseDown_(self, event):
            local = self.convertPoint_fromView_(event.locationInWindow(), None)
            self.pressed = self.armed and A.NSPointInRect(local, button)

        def mouseUp_(self, event):
            local = self.convertPoint_fromView_(event.locationInWindow(), None)
            if self.pressed and A.NSPointInRect(local, button):
                self.clicked = True
                self.setNeedsDisplay_(True)

    frame = A.NSMakeRect((screen.size.width - width) / 2,
                         (screen.size.height - height) / 2, width, height)
    window = A.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
        frame, A.NSWindowStyleMaskTitled, A.NSBackingStoreBuffered, False)
    view = VenusTestView.alloc().initWithFrame_(A.NSMakeRect(0, 0, width, height))
    window.setContentView_(view)
    window.setTitle_('Agent-Venus • One-click test')
    window.setMovable_(False)
    window.makeKeyAndOrderFront_(None)
    app.activateIgnoringOtherApps_(True)

    def pump(seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            event = app.nextEventMatchingMask_untilDate_inMode_dequeue_(
                A.NSEventMaskAny, A.NSDate.dateWithTimeIntervalSinceNow_(0.02),
                A.NSDefaultRunLoopMode, True)
            if event:
                app.sendEvent_(event)
            app.updateWindows()

    def bounds():
        r = window.convertRectToScreen_(view.convertRect_toView_(view.bounds(), None))
        return (r.origin.x, screen.size.height - r.origin.y - r.size.height,
                r.size.width, r.size.height)

    def capture():
        # Render only our own view. No pixels from the desktop or other windows.
        view.displayIfNeeded()
        bitmap = view.bitmapImageRepForCachingDisplayInRect_(view.bounds())
        view.cacheDisplayInRect_toBitmapImageRep_(view.bounds(), bitmap)
        return bytes(bitmap.representationUsingType_properties_(A.NSBitmapImageFileTypePNG, {}))

    def click_and_capture(target):
        pump(0.1)
        if not window.isKeyWindow() or bounds() != rect or view.clicked:
            raise ValueError('Test window changed or lost focus. No click sent.')
        # Point on the primary display (Quartz, Y down) -> window (AppKit, Y up).
        location = window.convertPointFromScreen_(
            A.NSMakePoint(target[0], screen.size.height - target[1]))
        if not A.NSPointInRect(view.convertPoint_fromView_(location, None), button):
            raise ValueError('Mapped point missed the button. No click sent.')
        # Route both events to the actual test window without posting global input.
        view.armed = True
        try:
            for number, kind in enumerate((A.NSEventTypeLeftMouseDown, A.NSEventTypeLeftMouseUp), 1):
                event = A.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_(
                    kind, location, 0, time.monotonic(), window.windowNumber(),
                    None, number, 1, 1.0 if number == 1 else 0.0)
                window.sendEvent_(event)
        finally:
            view.armed = False
        pump(0.1)
        if not view.clicked:
            raise ValueError('The test window did not confirm the click. Stopping.')
        print('WINDOW | button received Click')
        return capture()

    try:
        pump(0.5)
        rect = bounds()
        with ThreadPoolExecutor(max_workers=1) as worker:
            def ask(body):
                pending = worker.submit(probe, base_url, body)
                while not pending.done():
                    pump(0.05)
                return pending.result()

            run(model, ask, rect, capture(), click_and_capture)
        print('LIVE PASS | Click confirmed, new test image sent, Finished received')
    finally:
        window.orderOut_(None)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model', default='inclusionAI/Agent-Venus-35BA3B')
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--base-url', help='Authorized OpenAI-compatible endpoint including /v1')
    args = parser.parse_args()
    if args.live != bool(args.base_url):
        parser.error('Specify --live and --base-url together, or neither for offline preview')
    if args.live:
        live(args.model, args.base_url)
    else:
        preview(args.model)
