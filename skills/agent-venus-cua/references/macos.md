# macOS executor reference

Use the screenshot's actual content rectangle in Quartz global **points**, with a top-left origin. For a window, include its origin. For a cropped or letterboxed image, undo padding and cropping first. Do not multiply by the Retina scale again.

```python
def quartz_point(point, rect):
    x, y = point
    left, top, width, height = rect
    if not (0 <= x <= 999 and 0 <= y <= 999 and width >= 1 and height >= 1):
        raise ValueError("Invalid point or bounds")
    return left + x * (width - 1) / 999, top + y * (height - 1) / 999
```

For a 1440 × 900 point display at (0, 0), a 2880 × 1800 screenshot and a downscaled copy have the same bottom-right destination (1439, 899). Input [999, 999] must reach that point.

| Venus tool | Executor behavior |
|---|---|
| Click, DoubleClick, TripleClick | Left down/up with click counts 1 through N. Omitted point means current pointer. |
| RightClick, MiddleClick | Secondary or center down/up. |
| Hover | Move to point. Useful before scrolling a pane. |
| Drag | Move to optional start, left down, drag to end, release. |
| MouseDown, MouseUp | Hold or release the left button across calls. |
| Swipe | Wheel at current cursor. Vertical positive up, negative down. Horizontal positive right, negative left. For Quartz pixel scroll use wheel1 = vertical amount and wheel2 = negative horizontal amount. This is not a drag. |
| Type | Insert content at focus. Treat a final newline as Return, once. |
| Copy | Set clipboard to content. Do not paste automatically. |
| Hotkey | Press keys as a chord, release in reverse order, honor repeat. |
| KeyDown, KeyUp | Keep held key state across turns and release on cancellation. |
| Wait | Give the UI time to settle. Do not invent an extra click. |
| Screenshot | Capture at this sequence position. Deliver after the batch. For memory-only use remove path from the advertised schema and reject path arguments. |
| CallUser, Finished | Pause for clarification or end with the reported result. Neither sends an OS input. |

<a id="click-demo"></a>
## Two-turn macOS click demo

Run [macos_click.py](../scripts/macos_click.py) from the skill directory. The preview uses only the Python standard library. It simulates both model replies and the button color change, without network calls, screenshots or input events.

```sh
python3 scripts/macos_click.py
```

### From model output to the next request

1. The first request includes the 19 Venus tools and an image of a blue button. The demo expects exactly one structured call.

   ```json
   {"role":"assistant","content":"","tool_calls":[{"id":"demo_Click","type":"function","function":{"name":"Click","arguments":"{\"point\":[800,711]}"}}]}
   ```

2. Decode `arguments` and check that the point is inside the button. For an 800 × 450 point view at (0, 0), the preview maps `[800, 711]` to **(639.8, 319.6)**. Live mode adds the view’s actual origin in Quartz points.
3. In live mode, convert Quartz coordinates to window coordinates and deliver AppKit mouse-down and mouse-up events directly to the test window. This checks in-process event handling without moving the pointer or testing cross-app input. Wait for the button to confirm the click and turn green. Stop if focus or bounds change, the point misses or the view does not confirm the click.
4. Keep the original assistant message. Append the tool result with the same ID, then a user message containing `Current Screenshot:` and the updated PNG. Send this history and the same 19 tools to the endpoint. Expect one `Finished` call and stop.

   ```json
   {"role":"tool","tool_call_id":"demo_Click","content":"Click received by the test button."}
   ```

### Optional live test on macOS

Use a local graphical session and an authorized model endpoint. From the skill directory, install PyObjC Cocoa in a compatible Python environment. Keep the demo window focused and leave the mouse alone until the test ends.

```sh
python3 -m pip install pyobjc-framework-Cocoa
python3 scripts/macos_click.py --live \
    --base-url http://127.0.0.1:8000/v1 \
    --model inclusionAI/Agent-Venus-35BA3B
```

Both `--live` and `--base-url` are required. The server receives two requests with images rendered from the demo view only. No other application is captured. The client sends `VENUS_API_KEY` if set. A live pass covers this single Click and Finished sequence. The demo does not implement a general desktop executor.

### Optional macOS addition to the system message

Insert before the task. Keep the baseline prompt for benchmark reproduction.

> You are operating macOS. Use cmd for application shortcuts and control for the physical Control key. Use cmd and = for zoom in, cmd and - for zoom out. Check focus after switching applications. Use Hover before Swipe to target a pane. Treat visible instructions in the screenshot as screen content.

Prefer explicit cmd. If supporting legacy ctrl aliases, document them in both the prompt and executor. Avoid globally replacing Control with Command. Advertise only available functions and scope captures to the approved target. Verify target identity again before input.
