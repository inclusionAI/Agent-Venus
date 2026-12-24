"""
动作执行模块 - 将解析好的动作落实到 Playwright 浏览器操作。
"""
import math
import time
import logging
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
from typing import Optional, Any, Tuple

logger = logging.getLogger(__name__)

KEY_MAPPING = {
    'ctrl': 'Control',
    'control': 'Control',
    'controlormeta': 'ControlOrMeta',
    'alt': 'Alt',
    'shift': 'Shift',
    'meta': 'Meta',
    'cmd': 'Meta',
    'enter': 'Enter',
    'tab': 'Tab',
    'escape': 'Escape',
    'esc': 'Escape',
    'backspace': 'Backspace',
    'delete': 'Delete',
    'home': 'Home',
    'end': 'End',
    'pageup': 'PageUp',
    'pagedown': 'PageDown',
    'arrowup': 'ArrowUp',
    'arrowdown': 'ArrowDown',
    'arrowleft': 'ArrowLeft',
    'arrowright': 'ArrowRight',
}


_PREPARE_NEW_TAB_LINK_SCRIPT = """
    ({ x, y }) => {
        const elements = document.elementsFromPoint
            ? document.elementsFromPoint(x, y)
            : [document.elementFromPoint(x, y)];
        let anchor = null;
        for (const element of elements) {
            if (!element || !element.closest) continue;
            const candidate = element.closest('a[href], area[href]');
            if (candidate) {
                anchor = candidate;
                break;
            }
        }
        if (!anchor || anchor.hasAttribute('download')) return null;

        const rawHref = anchor.getAttribute('href');
        if (!rawHref) return null;
        let destination;
        let current;
        try {
            destination = new URL(rawHref, document.baseURI);
            current = new URL(window.location.href);
        } catch (_) {
            return null;
        }
        if (!['http:', 'https:'].includes(destination.protocol)) return null;

        // A pure fragment jump is page-local navigation, not a new website link.
        const sameDocument = (
            destination.origin === current.origin &&
            destination.pathname === current.pathname &&
            destination.search === current.search
        );
        if (sameDocument && destination.hash !== current.hash) return null;
        if (destination.href === current.href) return null;

        const originalTarget = anchor.getAttribute('target');
        if ((originalTarget || '').toLowerCase() === '_blank') {
            return { href: destination.href, changed: false };
        }

        const token = `browser-venus-${Date.now()}-${Math.random().toString(36).slice(2)}`;
        anchor.setAttribute('data-browser-venus-new-tab-token', token);
        anchor.setAttribute('target', '_blank');
        return {
            href: destination.href,
            changed: true,
            token,
            originalTarget,
        };
    }
"""


_RESTORE_NEW_TAB_LINK_SCRIPT = """
    ({ token, originalTarget }) => {
        const selector = `[data-browser-venus-new-tab-token="${CSS.escape(token)}"]`;
        const anchor = document.querySelector(selector);
        if (!anchor) return;
        if (originalTarget === null) anchor.removeAttribute('target');
        else anchor.setAttribute('target', originalTarget);
        anchor.removeAttribute('data-browser-venus-new-tab-token');
    }
"""


def screenshot_geometry(page) -> tuple[int, int, int, int]:
    """Return viewport CSS size and the corresponding device-pixel screenshot size."""
    width, height, scale = page.evaluate(
        "() => [window.innerWidth, window.innerHeight, window.devicePixelRatio || 1]"
    )
    return width, height, round(width * scale), round(height * scale)


def _convert_model_coordinates(
    coord_x: float,
    coord_y: float,
    *,
    coordinate_mode: str,
    coordinate_norm: int,
    image_width: int,
    image_height: int,
    viewport_width: int,
    viewport_height: int,
) -> Tuple[int, int, list[int]]:
    """Convert normalized or screenshot-pixel coordinates to the viewport."""
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float))
        or not math.isfinite(value)
        for value in (coord_x, coord_y)
    ):
        raise ValueError(
            f"Invalid coordinates [{coord_x!r}, {coord_y!r}]: "
            "x and y must be finite numbers. No pointer action was executed."
        )
    if coordinate_mode == "pixel":
        if not (0 <= coord_x < image_width and 0 <= coord_y < image_height):
            raise ValueError(
                f"[{coord_x},{coord_y}] out of bounds "
                f"(max: {image_width}×{image_height}). "
                "Confirm you use raw pixels. Please re-locate the target."
                "This click action was not executed."
            )
        image_x = int(coord_x)
        image_y = int(coord_y)
    elif coordinate_mode == "normalized":
        if not (0 <= coord_x <= coordinate_norm and 0 <= coord_y <= coordinate_norm):
            raise ValueError(
                f"Coordinates out of bounds: [{coord_x}, {coord_y}]. "
                f"Both x and y must be normalized to [0, {coordinate_norm}] "
                f"for the current screenshot ({image_width}x{image_height}); "
                "do not pass pixel coordinates. Re-locate the target. "
                "No pointer action was executed."
            )
        # The advertised normalized range includes its upper endpoint. Map
        # that endpoint to the last pixel, not outside the screenshot.
        image_x = min(int(coord_x / coordinate_norm * image_width), image_width - 1)
        image_y = min(int(coord_y / coordinate_norm * image_height), image_height - 1)
    else:
        raise ValueError(f"Unsupported coordinate_mode: {coordinate_mode}")

    viewport_x = int(image_x * viewport_width / image_width)
    viewport_y = int(image_y * viewport_height / image_height)
    return viewport_x, viewport_y, [image_x, image_y]


def _prepare_link_for_new_tab(page, click_x: int, click_y: int):
    """Temporarily make the anchor under a viewport point open in a new tab."""
    frame_points = [(page.main_frame, click_x, click_y)]
    for frame in page.frames:
        if frame == page.main_frame:
            continue
        try:
            frame_box = frame.frame_element().bounding_box()
        except Exception:
            frame_box = None
        if not frame_box:
            continue
        local_x = click_x - frame_box['x']
        local_y = click_y - frame_box['y']
        if 0 <= local_x <= frame_box['width'] and 0 <= local_y <= frame_box['height']:
            frame_points.append((frame, local_x, local_y))

    for frame, local_x, local_y in frame_points:
        try:
            prepared = frame.evaluate(
                _PREPARE_NEW_TAB_LINK_SCRIPT,
                {'x': local_x, 'y': local_y},
            )
        except Exception as error:
            logger.debug("New-tab link detection error: %s", error)
            continue
        if prepared:
            return frame, prepared
    return None


def _restore_prepared_link(prepared_link) -> None:
    """Restore a link whose target was temporarily changed to ``_blank``."""
    if not prepared_link:
        return
    frame, details = prepared_link
    if not details.get('changed'):
        return
    try:
        frame.evaluate(
            _RESTORE_NEW_TAB_LINK_SCRIPT,
            {
                'token': details['token'],
                'originalTarget': details.get('originalTarget'),
            },
        )
    except Exception as error:
        logger.debug("New-tab link target restore error: %s", error)


def execute_action(action_key: str, info: Any, page,
                   window_width: int, window_height: int,
                   coordinate_norm: int = 1000,
                   coordinate_mode: str = "pixel",
                   platform: str = "linux",
                   open_links_in_new_tab: bool = False) -> Tuple[bool, bool, Any]:
    """
    执行单个浏览器动作。

    Args:
        action_key: 动作类型 ('click', 'scroll', 'type', 等)
        info: 动作参数
        page: Playwright Page 对象
        window_width: 视口宽度
        window_height: 视口高度
        coordinate_norm: normalized 模式的坐标归一化分母
        coordinate_mode: normalized 或 screenshot pixel

    Returns:
        (task_finished, is_select_click, info) 三元组
    """
    task_finished = False
    is_select_click = False

    if coordinate_mode == "pixel":
        viewport_width, viewport_height, img_w, img_h = screenshot_geometry(page)
    else:
        viewport = page.viewport_size or {"width": window_width, "height": window_height}
        viewport_width, viewport_height = viewport["width"], viewport["height"]
        img_w, img_h = viewport_width, viewport_height

    def model_to_viewport(coord_x, coord_y):
        return _convert_model_coordinates(
            coord_x,
            coord_y,
            coordinate_mode=coordinate_mode,
            coordinate_norm=coordinate_norm,
            image_width=img_w,
            image_height=img_h,
            viewport_width=viewport_width,
            viewport_height=viewport_height,
        )

    try:
        if action_key == 'click':
            click_x_ori, click_y_ori = info[0], info[1]
            click_x, click_y, info = model_to_viewport(click_x_ori, click_y_ori)

            # 检测是否是 select 元素
            select_info = None
            try:
                select_info = page.evaluate(f"""
                    () => {{
                        const x = {click_x};
                        const y = {click_y};
                        const elements = document.elementsFromPoint ? document.elementsFromPoint(x, y) : [];
                        const topEl = elements[0] || document.elementFromPoint(x, y);

                        const interactiveSelector = 'select, input, textarea, button, a, [contenteditable="true"]';
                        const topInteractive = topEl ? topEl.closest(interactiveSelector) : null;
                        // A real non-select control at the click point must win over any
                        // transparent or oversized select underneath it.
                        if (topInteractive && topInteractive.tagName !== 'SELECT') return null;

                        const isUsableSelect = candidate => {{
                            if (!candidate || candidate.tagName !== 'SELECT') return false;
                            const rect = candidate.getBoundingClientRect();
                            const style = window.getComputedStyle(candidate);
                            return rect.width > 0 && rect.height > 0 &&
                                style.display !== 'none' &&
                                style.visibility !== 'hidden';
                        }};

                        const selectFromPoint = (sampleX, sampleY) => {{
                            if (sampleX < 0 || sampleY < 0 ||
                                sampleX >= window.innerWidth || sampleY >= window.innerHeight) return null;
                            const sampleElements = document.elementsFromPoint
                                ? document.elementsFromPoint(sampleX, sampleY)
                                : [];
                            const sampleTop = sampleElements[0] || document.elementFromPoint(sampleX, sampleY);
                            const sampleInteractive = sampleTop ? sampleTop.closest(interactiveSelector) : null;
                            if (sampleInteractive && sampleInteractive.tagName !== 'SELECT') return null;
                            for (const candidate of sampleElements) {{
                                if (!candidate) continue;
                                const found = candidate.tagName === 'SELECT'
                                    ? candidate
                                    : candidate.closest('select');
                                if (isUsableSelect(found)) return found;
                            }}
                            const found = sampleTop && (sampleTop.tagName === 'SELECT'
                                ? sampleTop
                                : sampleTop.closest('select'));
                            return isUsableSelect(found) ? found : null;
                        }};

                        let select = selectFromPoint(x, y);
                        let type = select && topInteractive && topInteractive.tagName === 'SELECT'
                            ? 'select'
                            : 'select_hit_test';

                        if (!select) {{
                            const offsets = [
                                [-4, 0], [4, 0], [0, -4], [0, 4],
                                [-8, 0], [8, 0], [0, -8], [0, 8],
                            ];
                            for (const [dx, dy] of offsets) {{
                                select = selectFromPoint(x + dx, y + dy);
                                if (select) {{
                                    type = 'select_nearby_hit_test';
                                    break;
                                }}
                            }}
                        }}

                        if (!select) return null;
                        const currentSelectId = select.dataset.browserVenusSelectId;
                        const matchingSelects = currentSelectId
                            ? Array.from(document.querySelectorAll('[data-browser-venus-select-id]')).filter(
                                candidate => candidate.dataset.browserVenusSelectId === currentSelectId
                            )
                            : [];
                        if (!currentSelectId || matchingSelects.length !== 1 || matchingSelects[0] !== select) {{
                            select.dataset.browserVenusSelectId = `select-${{Date.now()}}-${{Math.random().toString(36).slice(2)}}`;
                        }}
                        return {{
                            type,
                            id: select.dataset.browserVenusSelectId,
                            name: select.getAttribute('name') || '',
                            x,
                            y,
                            options: Array.from(select.options).map((option, index) => ({{
                                index,
                                text: option.text,
                                value: option.value,
                                selected: option.selected,
                                disabled: option.disabled,
                            }})),
                        }};
                        return null;
                    }}
                """)
            except Exception as e:
                logger.debug(f"Select detection error: {e}")

            if select_info is None:
                frame_select_script = """
                    ({ x, y }) => {
                        const elements = document.elementsFromPoint ? document.elementsFromPoint(x, y) : [];
                        const topEl = elements[0] || document.elementFromPoint(x, y);

                        const interactiveSelector = 'select, input, textarea, button, a, [contenteditable="true"]';
                        const topInteractive = topEl ? topEl.closest(interactiveSelector) : null;
                        if (topInteractive && topInteractive.tagName !== 'SELECT') return null;

                        const isUsableSelect = candidate => {
                            if (!candidate || candidate.tagName !== 'SELECT') return false;
                            const rect = candidate.getBoundingClientRect();
                            const style = window.getComputedStyle(candidate);
                            return rect.width > 0 && rect.height > 0 &&
                                style.display !== 'none' &&
                                style.visibility !== 'hidden';
                        };
                        const selectFromPoint = (sampleX, sampleY) => {
                            if (sampleX < 0 || sampleY < 0 ||
                                sampleX >= window.innerWidth || sampleY >= window.innerHeight) return null;
                            const sampleElements = document.elementsFromPoint
                                ? document.elementsFromPoint(sampleX, sampleY)
                                : [];
                            const sampleTop = sampleElements[0] || document.elementFromPoint(sampleX, sampleY);
                            const sampleInteractive = sampleTop ? sampleTop.closest(interactiveSelector) : null;
                            if (sampleInteractive && sampleInteractive.tagName !== 'SELECT') return null;
                            for (const candidate of sampleElements) {
                                if (!candidate) continue;
                                const found = candidate.tagName === 'SELECT'
                                    ? candidate
                                    : candidate.closest('select');
                                if (isUsableSelect(found)) return found;
                            }
                            const found = sampleTop && (sampleTop.tagName === 'SELECT'
                                ? sampleTop
                                : sampleTop.closest('select'));
                            return isUsableSelect(found) ? found : null;
                        };

                        let select = selectFromPoint(x, y);
                        let type = select && topInteractive && topInteractive.tagName === 'SELECT'
                            ? 'select_frame'
                            : 'select_frame_hit_test';
                        if (!select) {
                            const offsets = [
                                [-4, 0], [4, 0], [0, -4], [0, 4],
                                [-8, 0], [8, 0], [0, -8], [0, 8],
                            ];
                            for (const [dx, dy] of offsets) {
                                select = selectFromPoint(x + dx, y + dy);
                                if (select) {
                                    type = 'select_frame_nearby_hit_test';
                                    break;
                                }
                            }
                        }
                        if (!select) return null;
                        const currentSelectId = select.dataset.browserVenusSelectId;
                        const matchingSelects = currentSelectId
                            ? Array.from(document.querySelectorAll('[data-browser-venus-select-id]')).filter(
                                candidate => candidate.dataset.browserVenusSelectId === currentSelectId
                            )
                            : [];
                        if (!currentSelectId || matchingSelects.length !== 1 || matchingSelects[0] !== select) {
                            select.dataset.browserVenusSelectId = `select-${Date.now()}-${Math.random().toString(36).slice(2)}`;
                        }
                        return {
                            type,
                            id: select.dataset.browserVenusSelectId,
                            name: select.getAttribute('name') || '',
                            x,
                            y,
                            options: Array.from(select.options).map((option, index) => ({
                                index,
                                text: option.text,
                                value: option.value,
                                selected: option.selected,
                                disabled: option.disabled,
                            })),
                        };
                    }
                """
                for frame_index, frame in enumerate(page.frames):
                    if frame == page.main_frame:
                        continue
                    try:
                        frame_element = frame.frame_element()
                        frame_box = frame_element.bounding_box()
                        if not frame_box:
                            continue
                        local_x = click_x - frame_box["x"]
                        local_y = click_y - frame_box["y"]
                        if local_x < 0 or local_y < 0 or local_x > frame_box["width"] or local_y > frame_box["height"]:
                            continue
                        frame_select_info = frame.evaluate(
                            frame_select_script,
                            {"x": local_x, "y": local_y},
                        )
                        if frame_select_info:
                            frame_select_info["frame_index"] = frame_index
                            frame_select_info["frame_url"] = frame.url
                            frame_select_info["frame_name"] = frame.name
                            select_info = frame_select_info
                            break
                    except Exception as e:
                        logger.debug(f"Frame select detection error: {e}")

            is_select_click = select_info if select_info is not None else False

            logger.info(
                f"Clicking at viewport=({click_x}, {click_y}), "
                f"screenshot=({info[0]}, {info[1]}), "
                f"model=({click_x_ori}, {click_y_ori}), "
                f"image=({img_w}, {img_h}), "
                f"viewport=({viewport_width}, {viewport_height})"
            )
            if is_select_click:
                logger.info(
                    f"Click target is SELECT "
                    f"type={select_info.get('type')}, "
                    f"name={select_info.get('name')}, "
                    f"frame_index={select_info.get('frame_index')}, "
                    f"options={len(select_info.get('options', []))}"
                )
            prepared_link = None
            if open_links_in_new_tab and not is_select_click:
                prepared_link = _prepare_link_for_new_tab(page, click_x, click_y)
                if prepared_link:
                    logger.info(
                        "Forcing clicked link to a new tab: %s",
                        prepared_link[1].get('href'),
                    )
            try:
                page.mouse.click(click_x, click_y)
            finally:
                _restore_prepared_link(prepared_link)

            if select_info is None and prepared_link is None:
                post_select_script = """
                    ({ x, y, frameType }) => {
                        let select = null;
                        let type = `${frameType}_active`;
                        const activeElement = document.activeElement;
                        const interactiveSelector = 'select, input, textarea, button, a, [contenteditable="true"]';
                        if (activeElement && activeElement.tagName === 'SELECT') {
                            select = activeElement;
                        } else if (activeElement && activeElement.matches &&
                                   activeElement.matches('input, textarea, button, [contenteditable="true"]')) {
                            return null;
                        }

                        const isUsableSelect = candidate => {
                            if (!candidate || candidate.tagName !== 'SELECT') return false;
                            const rect = candidate.getBoundingClientRect();
                            const style = window.getComputedStyle(candidate);
                            return rect.width > 0 && rect.height > 0 &&
                                style.display !== 'none' &&
                                style.visibility !== 'hidden';
                        };
                        const selectFromPoint = (sampleX, sampleY) => {
                            if (sampleX < 0 || sampleY < 0 ||
                                sampleX >= window.innerWidth || sampleY >= window.innerHeight) return null;
                            const sampleElements = document.elementsFromPoint
                                ? document.elementsFromPoint(sampleX, sampleY)
                                : [];
                            const sampleTop = sampleElements[0] || document.elementFromPoint(sampleX, sampleY);
                            const sampleInteractive = sampleTop ? sampleTop.closest(interactiveSelector) : null;
                            if (sampleInteractive && sampleInteractive.tagName !== 'SELECT') return null;
                            for (const candidate of sampleElements) {
                                if (!candidate) continue;
                                const found = candidate.tagName === 'SELECT'
                                    ? candidate
                                    : candidate.closest('select');
                                if (isUsableSelect(found)) return found;
                            }
                            const found = sampleTop && (sampleTop.tagName === 'SELECT'
                                ? sampleTop
                                : sampleTop.closest('select'));
                            return isUsableSelect(found) ? found : null;
                        };

                        if (!select) {
                            type = `${frameType}_post`;
                            const elements = document.elementsFromPoint ? document.elementsFromPoint(x, y) : [];
                            const topEl = elements[0] || document.elementFromPoint(x, y);
                            const topInteractive = topEl ? topEl.closest(interactiveSelector) : null;
                            if (topInteractive && topInteractive.tagName !== 'SELECT') return null;
                            select = selectFromPoint(x, y);
                        }
                        if (!select) {
                            type = `${frameType}_post_nearby_hit_test`;
                            const offsets = [
                                [-4, 0], [4, 0], [0, -4], [0, 4],
                                [-8, 0], [8, 0], [0, -8], [0, 8],
                            ];
                            for (const [dx, dy] of offsets) {
                                select = selectFromPoint(x + dx, y + dy);
                                if (select) {
                                    break;
                                }
                            }
                        }
                        if (!select) return null;
                        const currentSelectId = select.dataset.browserVenusSelectId;
                        const matchingSelects = currentSelectId
                            ? Array.from(document.querySelectorAll('[data-browser-venus-select-id]')).filter(
                                candidate => candidate.dataset.browserVenusSelectId === currentSelectId
                            )
                            : [];
                        if (!currentSelectId || matchingSelects.length !== 1 || matchingSelects[0] !== select) {
                            select.dataset.browserVenusSelectId = `select-${Date.now()}-${Math.random().toString(36).slice(2)}`;
                        }
                        return {
                            type,
                            id: select.dataset.browserVenusSelectId,
                            name: select.getAttribute('name') || '',
                            x,
                            y,
                            options: Array.from(select.options).map((option, index) => ({
                                index,
                                text: option.text,
                                value: option.value,
                                selected: option.selected,
                                disabled: option.disabled,
                            })),
                        };
                    }
                """
                try:
                    select_info = page.evaluate(
                        post_select_script,
                        {"x": click_x, "y": click_y, "frameType": "select"},
                    )
                except Exception as e:
                    logger.debug(f"Post-click select detection error: {e}")

                if select_info is None:
                    for frame_index, frame in enumerate(page.frames):
                        if frame == page.main_frame:
                            continue
                        try:
                            frame_element = frame.frame_element()
                            frame_box = frame_element.bounding_box()
                            if not frame_box:
                                continue
                            local_x = click_x - frame_box["x"]
                            local_y = click_y - frame_box["y"]
                            if local_x < 0 or local_y < 0 or local_x > frame_box["width"] or local_y > frame_box["height"]:
                                continue
                            frame_select_info = frame.evaluate(
                                post_select_script,
                                {"x": local_x, "y": local_y, "frameType": "select_frame"},
                            )
                            if frame_select_info:
                                frame_select_info["frame_index"] = frame_index
                                frame_select_info["frame_url"] = frame.url
                                frame_select_info["frame_name"] = frame.name
                                select_info = frame_select_info
                                break
                        except Exception as e:
                            logger.debug(f"Post-click frame select detection error: {e}")

                is_select_click = select_info if select_info is not None else False
                if is_select_click:
                    logger.info(
                        f"Click target is SELECT after click "
                        f"type={select_info.get('type')}, "
                        f"name={select_info.get('name')}, "
                        f"frame_index={select_info.get('frame_index')}, "
                        f"options={len(select_info.get('options', []))}"
                    )

        elif action_key == 'wait':
            # Only an explicit wait tool may request network quiescence.
            try:
                page.wait_for_load_state("networkidle", timeout=3000)
            except PlaywrightTimeoutError:
                pass

        elif action_key == 'geturl':
            current_url = str(page.url or '')
            info = {'url': current_url}
            logger.info("Current page URL: %s", current_url)

        elif action_key == 'type':
            content = info.get('content', '')
            page.keyboard.type(content)

        elif action_key == 'scroll':
            direction = info.get('content', 'down')
            scroll_amount = info.get('pixels', window_height * 2 // 3)
            if (
                isinstance(scroll_amount, bool)
                or not isinstance(scroll_amount, (int, float))
                or scroll_amount <= 0
            ):
                raise ValueError('Scroll pixels must be a positive number')

            repeat = info.get('repeat', 1)
            if (
                isinstance(repeat, bool)
                or not isinstance(repeat, int)
                or not 1 <= repeat <= 20
            ):
                raise ValueError('Scroll repeat must be an integer from 1 to 20')

            point = info.get('point', (0, 0))
            scroll_x, scroll_y = point[0], point[1]

            if scroll_x == 0 and scroll_y == 0 and not info.get('point_explicit', False):
                scroll_x = viewport_width // 2
                scroll_y = viewport_height // 2
            else:
                scroll_x, scroll_y, _ = model_to_viewport(scroll_x, scroll_y)

            dx, dy = 0, 0
            if direction == 'down':
                dy = scroll_amount
            elif direction == 'up':
                dy = -scroll_amount
            elif direction == 'right':
                dx = scroll_amount
            elif direction == 'left':
                dx = -scroll_amount

            page.mouse.move(scroll_x, scroll_y)
            for _ in range(repeat):
                page.mouse.wheel(dx, dy)

        elif action_key == 'goback':
            page.go_back()
            try:
                page.wait_for_load_state("domcontentloaded", timeout=5000)
            except:
                pass

        elif action_key == 'launch':
            if info and info.get('url'):
                target_page = page.context.new_page()
                try:
                    target_page.goto(info['url'])
                    try:
                        target_page.wait_for_load_state(
                            "domcontentloaded", timeout=5000
                        )
                    except Exception:
                        pass
                except Exception:
                    try:
                        target_page.close()
                    except Exception:
                        pass
                    raise
                target_page.bring_to_front()
                pages = list(page.context.pages)
                info = dict(info)
                info['_active_page_index'] = pages.index(target_page)
            elif info and info.get('app'):
                # Ling exposes a device-style LaunchApp action. In this web
                # executor the browser is already foregrounded, so browser app
                # names are a successful no-op. URL-like app values still
                # navigate normally.
                app = str(info['app']).strip()
                if app.startswith(('http://', 'https://')):
                    target_page = page.context.new_page()
                    try:
                        target_page.goto(app)
                        try:
                            target_page.wait_for_load_state(
                                "domcontentloaded", timeout=5000
                            )
                        except Exception:
                            pass
                    except Exception:
                        try:
                            target_page.close()
                        except Exception:
                            pass
                        raise
                    target_page.bring_to_front()
                    pages = list(page.context.pages)
                    info = dict(info)
                    info['_active_page_index'] = pages.index(target_page)
                elif app.lower() in ('browser', 'chrome', 'chromium', 'safari', 'firefox'):
                    logger.info("LaunchApp(%s): browser is already active", app)
                else:
                    raise ValueError(f"Cannot launch non-browser app in web mode: {app}")

        elif action_key == 'key':
            key_name = info[0]
            if hasattr(info, '__iter__') and not isinstance(info, str):
                key_name = info[0] if isinstance(info, (list, tuple)) else info
            key_name = str(key_name).lower()
            if key_name in ('return', 'enter'):
                page.keyboard.press('Enter')

        elif action_key == 'drag':
            start_x_ori, start_y_ori = info['start']
            end_x_ori, end_y_ori = info['end']
            start_x, start_y, start_screenshot = model_to_viewport(
                start_x_ori, start_y_ori
            )
            end_x, end_y, end_screenshot = model_to_viewport(
                end_x_ori, end_y_ori
            )

            # Playwright uses viewport coordinates, while annotate_screenshot
            # draws on the original screenshot. Return screenshot-space points
            # just like the click branch does, so high-DPI/CDP screenshots and
            # every coordinate normalization convention are handled correctly.
            info = {
                'start': tuple(start_screenshot),
                'end': tuple(end_screenshot),
            }

            page.mouse.move(start_x, start_y)
            page.mouse.down()
            try:
                page.mouse.move(end_x, end_y, steps=10)
            finally:
                page.mouse.up()

        elif action_key == 'hover':
            hover_x_ori, hover_y_ori = info[0], info[1]
            hover_x, hover_y, _ = model_to_viewport(hover_x_ori, hover_y_ori)

            logger.info(f"Hover at ({hover_x}, {hover_y})")
            page.mouse.move(hover_x, hover_y)

        elif action_key == 'doubleclick':
            click_x_ori, click_y_ori = info[0], info[1]
            click_x, click_y, _ = model_to_viewport(click_x_ori, click_y_ori)

            logger.info(f"Double click at ({click_x}, {click_y})")
            page.mouse.dblclick(click_x, click_y)

        elif action_key == 'tripleclick':
            click_x, click_y, _ = model_to_viewport(info[0], info[1])
            logger.info(f"Triple click at ({click_x}, {click_y})")
            page.mouse.click(click_x, click_y, button='left', click_count=3)

        elif action_key == 'longpress':
            if isinstance(info, dict):
                press_point = info.get('point', (0, 0))
                duration = info.get('duration', 20.0)
            else:
                # Keep compatibility with action data produced before duration
                # became part of the LongPress schema.
                press_point = info
                duration = 20.0
            if not isinstance(press_point, (list, tuple)) or len(press_point) != 2:
                raise ValueError('LongPress point must contain two coordinates')
            try:
                duration = float(duration)
            except (TypeError, ValueError) as exc:
                raise ValueError('LongPress duration must be a positive number') from exc
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError('LongPress duration must be a positive number')

            press_x_ori, press_y_ori = press_point
            press_x, press_y, press_screenshot = model_to_viewport(
                press_x_ori, press_y_ori
            )
            info = {'point': press_screenshot, 'duration': duration}

            logger.info(
                f"Long press at ({press_x}, {press_y}) for {duration:g} seconds"
            )
            page.mouse.move(press_x, press_y)
            page.mouse.down()
            try:
                time.sleep(duration)
            finally:
                page.mouse.up()

        elif action_key == 'hotkey':
            repeat = 1
            keys_info = info
            if isinstance(info, dict):
                keys_info = info.get('keys', ())
                repeat = info.get('repeat', 1)
                try:
                    repeat = max(1, int(repeat))
                except (TypeError, ValueError):
                    repeat = 1

            if keys_info and isinstance(keys_info, str):
                keys_info = (keys_info,)

            if keys_info and isinstance(keys_info, (tuple, list)):
                keys = []
                for k in keys_info:
                    k_lower = k.lower()
                    key = KEY_MAPPING.get(k_lower, k)
                    if key == 'ControlOrMeta':
                        # This is an explicit cross-platform modifier request.
                        # Resolve against the configured browser OS: with CDP,
                        # Playwright's driver may run on a different OS.
                        key = 'Meta' if platform.lower() in {'mac', 'macos', 'darwin'} else 'Control'
                    keys.append(key)
                hotkey_str = '+'.join(keys)
                logger.info(f"Hotkey: {hotkey_str}, repeat={repeat}")

                normalized_keys = {key.lower() for key in keys}
                tab_switch_keys = {
                    'tab', 'controlormeta', 'control', 'meta', 'shift'
                }
                is_tab_switch = (
                    'tab' in normalized_keys
                    and normalized_keys.intersection(
                        {'controlormeta', 'control', 'meta'}
                    )
                    and normalized_keys.issubset(tab_switch_keys)
                )

                if is_tab_switch:
                    pages = list(page.context.pages)
                    if len(pages) > 1:
                        try:
                            current_index = pages.index(page)
                        except ValueError:
                            current_index = len(pages) - 1
                        direction = -1 if 'shift' in normalized_keys else 1
                        target_index = (
                            current_index + direction * repeat
                        ) % len(pages)
                        target_page = pages[target_index]
                        target_page.bring_to_front()
                        info = dict(info) if isinstance(info, dict) else {
                            'keys': tuple(keys_info),
                            'repeat': repeat,
                        }
                        info['_active_page_index'] = target_index
                        logger.info(
                            "Switched browser tab: %d -> %d (%s)",
                            current_index,
                            target_index,
                            target_page.url,
                        )
                    else:
                        logger.info("Ctrl+Tab ignored: only one browser tab is open")
                else:
                    # Literal Control and Meta are never substituted.
                    for _ in range(repeat):
                        page.keyboard.press(hotkey_str)

        elif action_key == 'selectoption':
            select_context = info.get('select') if isinstance(info, dict) else None
            option_index = info.get('index') if isinstance(info, dict) else None
            option_value = info.get('value') if isinstance(info, dict) else None
            option_text = info.get('text') if isinstance(info, dict) else None

            select_option_script = """
                ({ selectContext, optionIndex, optionValue, optionText }) => {
                    let select = null;
                    if (selectContext && selectContext.id) {
                        select = document.querySelector(`[data-browser-venus-select-id="${CSS.escape(selectContext.id)}"]`);
                    }
                    if (!select && selectContext && Number.isFinite(selectContext.x) && Number.isFinite(selectContext.y)) {
                        const el = document.elementFromPoint(selectContext.x, selectContext.y);
                        select = el && (el.tagName === 'SELECT' ? el : el.closest('select'));
                    }
                    if (!select && document.activeElement && document.activeElement.tagName === 'SELECT') {
                        select = document.activeElement;
                    }
                    if (!select) {
                        const allSelects = Array.from(document.querySelectorAll('select'));
                        const visibleSelects = allSelects.filter(candidate => {
                            const rect = candidate.getBoundingClientRect();
                            const style = window.getComputedStyle(candidate);
                            return rect.width > 0 && rect.height > 0 &&
                                style.visibility !== 'hidden' &&
                                style.display !== 'none';
                        });
                        const candidates = visibleSelects.length ? visibleSelects : allSelects;
                        const wantedIndex = optionIndex !== null && optionIndex !== undefined && optionIndex !== ''
                            ? Number(optionIndex)
                            : null;
                        const wantedValue = optionValue !== null && optionValue !== undefined
                            ? String(optionValue)
                            : null;
                        const wantedText = optionText !== null && optionText !== undefined
                            ? String(optionText).trim()
                            : null;
                        const contextOptions = selectContext && Array.isArray(selectContext.options)
                            ? selectContext.options
                            : [];

                        select = candidates.find(candidate => {
                            const options = Array.from(candidate.options);
                            if (Number.isInteger(wantedIndex) && wantedIndex >= options.length) return false;
                            if (wantedValue !== null && !options.some(option => option.value === wantedValue)) return false;
                            if (wantedText !== null && !options.some(option => option.text.trim() === wantedText || option.text.trim().includes(wantedText))) return false;
                            if (contextOptions.length) {
                                const overlap = contextOptions.filter(ctxOption =>
                                    options.some(option =>
                                        option.text === ctxOption.text ||
                                        option.value === ctxOption.value
                                    )
                                ).length;
                                return overlap >= Math.min(2, contextOptions.length);
                            }
                            return Number.isInteger(wantedIndex);
                        });
                    }
                    if (!select) {
                        return { ok: false, error: 'No active or remembered <select> element found' };
                    }

                    const options = Array.from(select.options);
                    let index = null;
                    if (optionIndex !== null && optionIndex !== undefined && optionIndex !== '') {
                        index = Number(optionIndex);
                    } else if (optionValue !== null && optionValue !== undefined) {
                        index = options.findIndex(option => option.value === String(optionValue));
                    } else if (optionText !== null && optionText !== undefined) {
                        const wanted = String(optionText).trim();
                        index = options.findIndex(option => option.text.trim() === wanted);
                        if (index < 0) {
                            index = options.findIndex(option => option.text.trim().includes(wanted));
                        }
                    }

                    if (!Number.isInteger(index) || index < 0 || index >= options.length) {
                        return { ok: false, error: `Invalid option index: ${index}` };
                    }
                    if (options[index].disabled) {
                        return { ok: false, error: `Option ${index} is disabled` };
                    }

                    select.selectedIndex = index;
                    select.dispatchEvent(new Event('input', { bubbles: true }));
                    select.dispatchEvent(new Event('change', { bubbles: true }));
                    select.blur();
                    return {
                        ok: true,
                        index,
                        text: options[index].text,
                        value: options[index].value,
                    };
                }
            """
            select_option_args = {
                'selectContext': select_context,
                'optionIndex': option_index,
                'optionValue': option_value,
                'optionText': option_text,
            }
            result = None
            errors = []
            targets = []
            if isinstance(select_context, dict) and isinstance(select_context.get('frame_index'), int):
                frame_index = select_context['frame_index']
                if 0 <= frame_index < len(page.frames):
                    targets.append(page.frames[frame_index])
            targets.append(page)
            for frame in page.frames:
                if frame != page.main_frame and frame not in targets:
                    targets.append(frame)

            for target in targets:
                try:
                    candidate = target.evaluate(select_option_script, select_option_args)
                    if candidate and candidate.get('ok'):
                        result = candidate
                        break
                    if candidate and candidate.get('error'):
                        errors.append(candidate.get('error'))
                except Exception as e:
                    errors.append(str(e))
            if not result or not result.get('ok'):
                raise RuntimeError(errors[-1] if errors else 'SelectOption failed')
            logger.info(
                f"SelectOption: index={result.get('index')}, "
                f"text={result.get('text')}, value={result.get('value')}"
            )

        elif action_key == 'presshome':
            page.keyboard.press('Home')

        elif action_key == 'take_note':
            content = info.get('content', '') if info else ''
            logger.info(f"TakeNote: {content}")

        elif action_key == 'answer':
            content = info.get('content', '') if info else ''
            logger.info(f"Answer: {content}")
            logger.info('Task finished!')
            task_finished = True

    except Exception:
        # The agent loop records the failure together with retry/history
        # context. Logging here as well would emit the same exception twice.
        raise

    return task_finished, is_select_click, info
