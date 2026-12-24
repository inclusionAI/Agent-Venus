"""A single semantic DOM tree with element-backed refs and bounded expansion."""

from __future__ import annotations

import json
from typing import Any


SNAPSHOT_REF_ATTRIBUTE = "data-browser-venus-ref"

# Names and refs are collected from the same element, never joined by text.
# This is a DOM-derived semantic view, not the browser's full accessibility tree.
SNAPSHOT_SCRIPT = r"""
({ start, attribute, scopeRef, preserveRefs = false }) => {
    const allElements = [];
    const collect = root => {
        for (const el of root.querySelectorAll('*')) {
            allElements.push(el);
            if (el.shadowRoot) collect(el.shadowRoot);
        }
    };
    collect(document);
    const root = scopeRef ? allElements.find(el => el.getAttribute(attribute) === scopeRef) : document.body;
    if (!root) throw new Error('Snapshot root is no longer present. Refresh the snapshot.');
    if (!scopeRef && !preserveRefs) allElements.forEach(el => el.removeAttribute(attribute));
    let next = start;
    const clean = value => String(value || '').replace(/\s+/g, ' ').trim();
    const quoteText = el => clean(el.innerText || el.textContent);
    const labelText = el => {
        const copy = el.cloneNode(true);
        // Wrapped selects/textareas contribute values, not the label's name.
        copy.querySelectorAll('input, select, textarea, button, script, style').forEach(child => child.remove());
        return clean(copy.textContent);
    };
    const childrenOf = el => {
        if (el.tagName === 'SLOT') {
            const assigned = el.assignedNodes({flatten: true});
            if (assigned.length) return assigned;
        }
        return Array.from((el.shadowRoot || el).childNodes);
    };
    const explicitName = el => {
        const ids = el.getAttribute('aria-labelledby');
        if (ids) {
            const owner = el.getRootNode();
            const name = clean(ids.split(/\s+/).map(id => {
                const label = owner.getElementById ? owner.getElementById(id) : null;
                return label ? quoteText(label) : '';
            }).join(' '));
            if (name) return name;
        }
        return clean(el.getAttribute('aria-label'));
    };
    const roles = {
        BUTTON: 'button', SUMMARY: 'button', TEXTAREA: 'textbox',
        NAV: 'navigation', MAIN: 'main', ASIDE: 'complementary', FORM: 'form',
        HEADER: 'banner', FOOTER: 'contentinfo', ARTICLE: 'article',
        DIALOG: 'dialog', TABLE: 'table', THEAD: 'rowgroup', TBODY: 'rowgroup',
        TFOOT: 'rowgroup', TR: 'row', TD: 'cell', TH: 'columnheader',
        UL: 'list', OL: 'list', LI: 'listitem', DL: 'list', DT: 'term', DD: 'definition',
        IMG: 'img', IFRAME: 'iframe', OPTION: 'option', OPTGROUP: 'group',
        FIELDSET: 'group', PROGRESS: 'progressbar', METER: 'meter', OUTPUT: 'status',
        H1: 'heading', H2: 'heading', H3: 'heading', H4: 'heading', H5: 'heading', H6: 'heading',
    };
    const roleOf = el => {
        // Frame boundaries remain structural even with role=none/presentation.
        if (el.tagName === 'IFRAME' || el.tagName === 'FRAME') return 'iframe';
        const explicit = clean(el.getAttribute('role')).split(' ')[0];
        if (explicit && !['none', 'presentation', 'generic'].includes(explicit)) return explicit;
        if (explicit === 'none' || explicit === 'presentation') return '';
        if (el.tagName === 'A') return el.hasAttribute('href') ? 'link' : '';
        if (el.tagName === 'SELECT') return el.multiple || el.size > 1 ? 'listbox' : 'combobox';
        if (el.tagName === 'TH' && el.getAttribute('scope') === 'row') return 'rowheader';
        if (el.tagName === 'INPUT') {
            const type = el.type;
            if (type === 'hidden') return '';
            if (['button', 'submit', 'reset', 'image'].includes(type)) return 'button';
            return ({checkbox:'checkbox', radio:'radio', range:'slider', number:'spinbutton',
                     search:'searchbox'})[type] || 'textbox';
        }
        if (el.isContentEditable) return 'textbox';
        if (el.tagName === 'SECTION' && explicitName(el)) return 'region';
        return roles[el.tagName] || (actionableClickSource(el) ? 'clickable' :
            el.tabIndex >= 0 ? 'group' : '');
    };
    const contentNamed = new Set(['clickable', 'button', 'link', 'tab', 'menuitem', 'menuitemcheckbox',
        'menuitemradio', 'checkbox', 'radio', 'switch', 'option', 'heading', 'cell',
        'columnheader', 'rowheader', 'tooltip', 'term']);
    const controls = new Set(['clickable', 'button', 'link', 'tab', 'menuitem', 'menuitemcheckbox',
        'menuitemradio', 'checkbox', 'radio', 'textbox', 'searchbox', 'combobox',
        'listbox', 'slider', 'spinbutton', 'switch', 'option']);
    // A CSS pointer is only a visual hint, not evidence of a click handler.
    // Read React's DOM props only; never execute handlers or inspect component state.
    const clickHandlerCache = new WeakMap();
    const clickHandlerSource = el => {
        if (clickHandlerCache.has(el)) return clickHandlerCache.get(el);
        const key = Object.keys(el).find(key => key.startsWith('__reactProps$') ||
            key.startsWith('__reactEventHandlers$'));
        const props = key ? Object.getOwnPropertyDescriptor(el, key)?.value : null;
        let source = '';
        if (!props?.disabled) {
            if (typeof props?.onClick === 'function') source = 'react-onClick';
            else if (typeof props?.onClickCapture === 'function') source = 'react-onClickCapture';
            // React can install a native noop onclick for event delegation.
            // Do not mistake it for an independently interactive element.
            else if (!key && typeof el.onclick === 'function') source = 'onclick';
        }
        clickHandlerCache.set(el, source);
        return source;
    };
    const clickSourceCache = new WeakMap();
    const actionableClickSource = el => {
        if (clickSourceCache.has(el)) return clickSourceCache.get(el);
        const check = () => {
            if (['HTML', 'BODY', 'LABEL'].includes(el.tagName)) return '';
            const source = clickHandlerSource(el);
            if (!source || getComputedStyle(el).pointerEvents === 'none') return '';
            for (let node = el; node; node = parentOf(node)) {
                const css = getComputedStyle(node);
                if (node.hidden || node.inert || node.hasAttribute('disabled') ||
                    node.getAttribute('aria-disabled') === 'true' || node.matches(':disabled') ||
                    node.getAttribute('aria-hidden') === 'true' || css.display === 'none' ||
                    css.visibility === 'hidden' || css.visibility === 'collapse' ||
                    Number(css.opacity) === 0) return '';
            }
            // A page/card wrapper can receive clicks on its blank center while
            // owning many independent controls. Keep those controls, not another
            // actionable entry named by the container's entire subtree.
            for (const child of el.querySelectorAll('*')) {
                const role = clean(child.getAttribute('role')).split(' ')[0];
                if (!clickHandlerSource(child) && !controls.has(role) && !child.isContentEditable &&
                    !child.matches('button, input, select, textarea, summary, a[href]')) continue;
                const css = getComputedStyle(child);
                if (css.pointerEvents === 'none' || css.visibility !== 'visible' ||
                    Number(css.opacity) === 0 || child.hidden || child.inert ||
                    child.matches(':disabled') || child.getAttribute('aria-disabled') === 'true') continue;
                if (Array.from(child.getClientRects()).some(r => r.width > 0 && r.height > 0)) return '';
            }
            // Unlike exposed(), this never accepts offscreen elements. Probe real
            // hit targets at box centers, without scrolling/hovering/clicking.
            for (const rect of el.getClientRects()) {
                if (rect.width <= 0 || rect.height <= 0) continue;
                const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
                if (x < 0 || x >= innerWidth || y < 0 || y >= innerHeight) continue;
                let hit = document.elementFromPoint(x, y);
                while (hit?.shadowRoot) {
                    const inner = hit.shadowRoot.elementFromPoint(x, y);
                    if (!inner || inner === hit) break;
                    hit = inner;
                }
                for (let node = hit; node; node = parentOf(node)) {
                    if (node.matches(':disabled') || node.getAttribute('aria-disabled') === 'true') break;
                    if (node === el) return source;
                    // A wrapper around an independent control isn't another click
                    // target. Text and icons without handlers can bubble to el.
                    const role = clean(node.getAttribute('role')).split(' ')[0];
                    if (clickHandlerSource(node) || controls.has(role) || node.isContentEditable ||
                        node.matches('button, input, select, textarea, summary, a[href]')) break;
                }
            }
            return '';
        };
        const source = check();
        clickSourceCache.set(el, source);
        return source;
    };
    const nameOf = (el, role) => {
        const explicit = explicitName(el);
        if (explicit) return explicit;
        if (el.labels && el.labels.length) {
            const label = clean(Array.from(el.labels, labelText).join(' '));
            if (label) return label;
        }
        if (role === 'table' && el.caption) return quoteText(el.caption);
        if (el.tagName === 'FIELDSET') {
            const legend = el.querySelector(':scope > legend');
            if (legend) return quoteText(legend);
        }
        const hint = clean(el.getAttribute('alt') || el.getAttribute('title') ||
                           el.getAttribute('placeholder'));
        if (hint) return hint;
        if (el.tagName === 'INPUT' && role === 'button') return clean(el.value);
        // Do not invent table/form/navigation names by concatenating descendants.
        if (!contentNamed.has(role)) return '';
        return (quoteText(el) || clean(Array.from(el.querySelectorAll('img[alt], svg[aria-label]'),
            child => child.getAttribute('alt') || child.getAttribute('aria-label')).join(' '))).slice(0, 180);
    };
    const statesOf = (el, role) => {
        const states = [];
        if (el.matches(':disabled') || el.getAttribute('aria-disabled') === 'true') states.push('disabled');
        if (['checkbox', 'radio', 'switch', 'menuitemcheckbox', 'menuitemradio'].includes(role)) {
            const checked = el.indeterminate ? 'mixed' : el.getAttribute('aria-checked') ??
                (el.checked === undefined ? null : String(el.checked));
            if (checked === 'true') states.push('checked');
            else if (checked === 'mixed') states.push('checked=mixed');
        }
        if (el.selected || el.getAttribute('aria-selected') === 'true') states.push('selected');
        for (const key of ['expanded', 'pressed', 'invalid', 'busy']) {
            const value = el.getAttribute('aria-' + key);
            if (value === 'true') states.push(key);
            else if (value && value !== 'false') states.push(key + '=' + value);
            else if (key === 'expanded' && value === 'false') states.push('expanded=false');
        }
        if (el.required || el.getAttribute('aria-required') === 'true') states.push('required');
        if (el.readOnly || el.getAttribute('aria-readonly') === 'true') states.push('readonly');
        if (role === 'heading') {
            const level = el.getAttribute('aria-level') || el.tagName.slice(1);
            if (/^\d+$/.test(level)) states.push('level=' + level);
        }
        return states;
    };
    const associatedSelect = el => {
        // Bootstrap-select supplies an explicit data-id binding. Never infer a
        // relationship from nearby text or an unrelated select in the form.
        if (!el.matches('button[role="combobox"][data-id]')) return null;
        const wrapper = el.closest('.bootstrap-select');
        if (!wrapper) return null;
        const candidates = Array.from(wrapper.children).filter(node =>
            node.tagName === 'SELECT' && node.id === el.getAttribute('data-id'));
        if (candidates.length !== 1) return null;
        const select = candidates[0];
        if (select.hidden || select.inert || select.getAttribute('aria-hidden') === 'true') return null;
        return select;
    };
    const locatorInfo = (el, role) => {
        const info = {tag: el.localName};
        if (role === 'clickable') info['click-source'] = actionableClickSource(el);
        // Keep selector attributes exact; whitespace normalization changes CSS matches.
        for (const key of ['id', 'name', 'type', 'placeholder', 'title', 'alt',
                           'role', 'aria-label', 'aria-labelledby', 'aria-controls', 'aria-owns', 'data-id', 'data-testid',
                           'data-test-id', 'data-test', 'data-cy', 'for']) {
            const value = el.getAttribute(key);
            if (value !== null && value !== '') info[key === 'role' ? 'html-role' : key] = value;
        }
        const labels = el.labels ? Array.from(el.labels, labelText).filter(Boolean) : [];
        if (labels.length) info.label = labels.length === 1 ? labels[0] : labels;
        if (explicitName(el)) {
            info['name-source'] = 'aria-label';
            const ids = el.getAttribute('aria-labelledby');
            const owner = el.getRootNode();
            if (ids && clean(ids.split(/\s+/).map(id => {
                const label = owner.getElementById ? owner.getElementById(id) : null;
                return label ? quoteText(label) : '';
            }).join(' '))) info['name-source'] = 'aria-labelledby';
        } else if (labels.length) info['name-source'] = 'label';
        else if (role === 'table' && el.caption) info['name-source'] = 'caption';
        else if (el.tagName === 'FIELDSET' && el.querySelector(':scope > legend')) info['name-source'] = 'legend';
        else {
            const hint = ['alt', 'title', 'placeholder'].find(key => clean(el.getAttribute(key)));
            if (hint) info['name-source'] = hint;
            else if (el.tagName === 'INPUT' && role === 'button') info['name-source'] = 'value';
            else if (contentNamed.has(role) && nameOf(el, role)) info['name-source'] = 'content';
        }
        // Do not copy a container's entire subtree, hidden text, or editable values.
        if (contentNamed.has(role) && !el.isContentEditable && el.tagName !== 'INPUT') {
            const text = clean(el.innerText).replace(/[\uE000-\uF8FF]/g, '').trim();
            if (text) {
                info.text = text.slice(0, 180);
                if (text.length > 180) info['text-truncated'] = true;
            }
        }
        return info;
    };
    const addSelectInfo = (node, select) => {
        const info = node.locator;
        info['control-tag'] = 'select';
        info['control-id'] = select.id;
        if (select.name) info['control-name'] = select.name;
        const labels = Array.from(select.labels || [], labelText).filter(Boolean);
        if (labels.length) info['control-label'] = labels.length === 1 ? labels[0] : labels;
        const explicit = explicitName(select);
        if (explicit) info['control-aria-name'] = explicit;
        if (select.required && !node.states.includes('required')) node.states.push('required');
        if (select.disabled && !node.states.includes('disabled')) node.states.push('disabled');
        if (select.multiple) node.states.push('multiple');
        info['selected-options'] = Array.from(select.selectedOptions, option =>
            ({value: option.value, text: quoteText(option)}));
        const options = Array.from(select.options).filter(option => !option.hidden);
        info['control-options'] = options.slice(0, 30).map(option => {
            const entry = {value: option.value, text: quoteText(option)};
            if (option.matches(':disabled')) entry.disabled = true;
            return entry;
        });
        if (options.length > 30) info['control-options-truncated'] = true;
    };
    const parentOf = el => el.parentElement || el.getRootNode().host;
    // CSS visibility alone does not detect a sticky toolbar/modal covering a control.
    // Probe the viewport intersection without scrolling or modifying the page.
    const exposedCache = new WeakMap();
    const exposed = el => {
        if (exposedCache.has(el)) return exposedCache.get(el);
        const rects = Array.from(el.getClientRects());
        let inViewport = false;
        for (const rect of rects) {
            const left = Math.max(0, rect.left), top = Math.max(0, rect.top);
            const right = Math.min(innerWidth, rect.right), bottom = Math.min(innerHeight, rect.bottom);
            if (right <= left || bottom <= top) continue;
            inViewport = true;
            for (const fx of [0.5, 0.05, 0.95]) for (const fy of [0.5, 0.05, 0.95]) {
                const x = left + (right - left) * fx, y = top + (bottom - top) * fy;
                let hit = document.elementFromPoint(x, y);
                while (hit && hit.shadowRoot) {
                    const inner = hit.shadowRoot.elementFromPoint(x, y);
                    if (!inner || inner === hit) break;
                    hit = inner;
                }
                for (let node = hit; node; node = parentOf(node)) {
                    if (node === el) { exposedCache.set(el, true); return true; }
                }
                // pointer-events:none text/icons are still visible through their parent.
                if (getComputedStyle(el).pointerEvents === 'none' && hit && hit.contains(el)) {
                    exposedCache.set(el, true); return true;
                }
            }
        }
        // Preserve full-document search for content reachable by scrolling. Offscreen
        // coverage cannot be determined with viewport hit testing.
        const result = !inViewport;
        exposedCache.set(el, result);
        return result;
    };
    const visibleLabel = label => {
        const rect = label.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return false;
        for (let node = label; node; node = parentOf(node)) {
            const style = getComputedStyle(node);
            if (node.hidden || node.inert || node.getAttribute('aria-hidden') === 'true' ||
                style.display === 'none' || style.visibility === 'hidden' ||
                style.visibility === 'collapse' || Number(style.opacity) === 0) return false;
        }
        return exposed(label);
    };
    const labelPresentedToggle = el => el.tagName === 'INPUT' &&
        ['checkbox', 'radio'].includes(el.type) && Array.from(el.labels || []).some(visibleLabel);
    const controlIncluded = el => {
        if (!roleOf(el)) return false;
        const viaLabel = labelPresentedToggle(el);
        for (let node = el; node; node = parentOf(node)) {
            const style = getComputedStyle(node);
            if (node.hidden || node.inert || node.getAttribute('aria-hidden') === 'true' ||
                style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse' ||
                (Number(style.opacity) === 0 && !(node === el && viaLabel))) return false;
        }
        const rect = el.getBoundingClientRect();
        return viaLabel || rect.width > 0 && rect.height > 0 && exposed(el);
    };
    const seen = new Set();
    const visit = (el, suppressText = false) => {
        if (el.nodeType === Node.TEXT_NODE) {
            const name = clean(el.textContent);
            return !suppressText && name ? [{role:'text', name, children:[]}] : [];
        }
        if (el.nodeType !== Node.ELEMENT_NODE || seen.has(el)) return [];
        seen.add(el);
        if (['SCRIPT','STYLE','NOSCRIPT','TEMPLATE','HEAD'].includes(el.tagName) ||
            el.hidden || el.inert || el.getAttribute('aria-hidden') === 'true') return [];
        const style = getComputedStyle(el);
        const viaLabel = labelPresentedToggle(el);
        if (style.display === 'none' || style.visibility === 'hidden' ||
            style.visibility === 'collapse' || (Number(style.opacity) === 0 && !viaLabel)) return [];
        const role = roleOf(el);
        const rect = el.getBoundingClientRect();
        // Native option boxes are supplied by the select popup, not document hit testing.
        if (!viaLabel && rect.width > 0 && rect.height > 0 &&
            !['OPTION', 'OPTGROUP'].includes(el.tagName) && !exposed(el)) return [];
        const rendered = viaLabel || rect.width > 0 && rect.height > 0 || ['OPTION','OPTGROUP'].includes(el.tagName);
        const name = rendered && role ? nameOf(el, role) : '';
        const isControl = controls.has(role);
        // A control's text is its name; keep nested controls but do not repeat labels/icons.
        const nodeVisible = rendered && role && (!suppressText || isControl);
        let ref;
        if (nodeVisible) {
            const existing = (scopeRef || preserveRefs) && el.getAttribute(attribute);
            ref = existing && /^e\d+$/.test(existing) ? existing : `e${next++}`;
            el.setAttribute(attribute, ref);
        }
        const namesChildren = contentNamed.has(role) && !!name;
        const labelForControl = el.tagName === 'LABEL' && el.control && controlIncluded(el.control);
        const skipChildren = el.tagName === 'TEXTAREA' || el.tagName === 'IFRAME' || el.tagName === 'FRAME';
        let children = skipChildren ? [] : childrenOf(el).flatMap(child => visit(child,
            suppressText || namesChildren || !!labelForControl));
        // Adjacent text fragments are one textual node, not one line per span.
        children = children.reduce((items, child) => {
            const previous = items[items.length - 1];
            if (previous && previous.role === 'text' && child.role === 'text') previous.name += ' ' + child.name;
            else items.push(child);
            return items;
        }, []);
        if (!nodeVisible) return children;
        const node = {role, name, ref, states:statesOf(el, role), children,
                      locator: locatorInfo(el, role)};
        // Font weight can be the only visual feedback for a toggled table row.
        // Reuse the computed style (including inherited CSS); do not infer selection.
        // Keep normal weights too, so deselection is observable in later snapshots.
        if (['row', 'cell', 'gridcell', 'columnheader', 'rowheader', 'option'].includes(role)) {
            const weight = Number(style.fontWeight);
            // Binary display: semibold and heavier count as visually bold.
            node.font_weight = (Number.isFinite(weight) ? weight >= 600 : style.fontWeight === 'bold')
                ? 'bold' : 'normal';
        }
        const select = associatedSelect(el);
        if (select) addSelectInfo(node, select);
        // Native select_option(value=...) uses the DOM value, which may differ
        // from the displayed text. Keep empty values and implicit text values.
        if (el.tagName === 'OPTION') node.value = el.value;
        if (['textbox','searchbox','combobox','listbox','spinbutton','slider'].includes(role) && el.type !== 'password') {
            const value = el.isContentEditable ? el.innerText : el.value ?? el.getAttribute('aria-valuenow');
            if (value !== null && value !== undefined && value !== '') node.value = String(value);
            if (el.isContentEditable) node.children = [];
        }
        if (role === 'link' && el.hasAttribute('href')) node.url = el.getAttribute('href');
        return [node];
    };
    // Scoped roots can have hidden ancestors even if their own style looks visible.
    for (let ancestor = root; ancestor; ancestor = ancestor.parentElement || ancestor.getRootNode().host) {
        const style = getComputedStyle(ancestor);
        if (ancestor.hidden || ancestor.inert || ancestor.getAttribute('aria-hidden') === 'true' ||
            style.display === 'none' || style.visibility === 'hidden' || style.visibility === 'collapse' ||
            (Number(style.opacity) === 0 && !(ancestor === root && labelPresentedToggle(root))))
            throw new Error('Snapshot root is hidden. Refresh the snapshot.');
    }
    const nodes = visit(root);
    return {next, nodes};
}
"""


def render_snapshot_nodes(
    nodes: list[dict[str, Any]], depth: int | None, *,
    frame_documents: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Render DOM order, inserting child documents at their exact owner element."""
    documents = frame_documents or {}
    lines: list[str] = []
    frame_ancestors: set[int] = set()

    def mark_frame_paths(node: dict[str, Any]) -> bool:
        has_frame = node.get("ref") in documents
        for child in node.get("children", []):
            has_frame = mark_frame_paths(child) or has_frame
        if has_frame:
            frame_ancestors.add(id(node))
        return has_frame

    for tree in [nodes, *(document["nodes"] for document in documents.values())]:
        for node in tree:
            mark_frame_paths(node)
    region_roles = {
        "dialog", "alertdialog", "form", "table", "grid", "treegrid", "region",
        "main", "navigation", "complementary", "banner", "contentinfo",
        "article", "group", "tabpanel", "list", "rowgroup", "iframe",
    }

    def visit(node: dict[str, Any], level: int, local_depth: int) -> None:
        def quote(value: Any) -> str:
            return json.dumps(value, ensure_ascii=False)

        role = node["role"]
        children = node.get("children", [])
        # Never hide a captured child document behind a collapsed ancestor.
        # Each frame starts its own semantic depth budget, while indentation
        # retains the real cross-frame containment path.
        collapsed = (bool(children) and depth is not None and local_depth + 1 >= depth
                     and id(node) not in frame_ancestors)
        document = documents.get(node.get("ref"))
        line = "  " * level + "- " + role
        ref = node.get("ref")
        if ref and (role in region_roles or role == "clickable" or collapsed):
            line += f" [ref={ref}]"
        if role == "text" and node.get("name"):
            line += " " + quote(node["name"])
        for state in node.get("states", []):
            line += " [" + str(state).replace("\n", " ") + "]"
        if "font_weight" in node:
            line += " [font-weight=" + quote(node["font_weight"]) + "]"
        if "value" in node:
            line += " [value=" + quote(node["value"]) + "]"
        if "url" in node:
            line += " [url=" + quote(node["url"]) + "]"
        for key, value in node.get("locator", {}).items():
            line += " [" + key + "=" + quote(value) + "]"
        if role != "text" and node.get("name"):
            # Preserve inferred names (e.g. an image-only link or aria-labelledby)
            # only when the explicit naming attributes do not already contain them.
            locator = node.get("locator", {})
            naming_values = [
                locator[key] for key in ("label", "aria-label", "placeholder", "title", "alt", "text")
                if key in locator
            ]
            naming_values.append(node.get("value", ""))
            normalized = [
                " ".join((" ".join(value) if isinstance(value, list) else str(value)).split())
                for value in naming_values
            ]
            if " ".join(node["name"].split()) not in normalized:
                line += " [derived-name=" + quote(node["name"]) + "]"
        if document is not None:
            line += f' [frame_id={document["index"]}]'
        if collapsed:
            if ref:
                line += f' [collapsed; use snapshot(ref="{ref}") to expand or find_pattern to search descendants]'
            else:
                line += " [collapsed; use find_pattern to search descendants]"
        elif children or document is not None:
            line += ":"
        lines.append(line)
        if not collapsed:
            for child in children:
                visit(child, level + 1, local_depth + 1)
        if document is not None:
            indent = "  " * (level + 1)
            lines.append(indent + document["heading"])
            for child in document["nodes"]:
                visit(child, level + 1, 0)

    for node in nodes:
        visit(node, 0, 0)
    return "\n".join(lines)
