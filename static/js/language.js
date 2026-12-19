// The English document works on its own. Keep references to its text nodes so
// switching languages leaves event listeners and native control state intact.
(() => {
  'use strict';
  const messages = window.VenusChinese;
  const paragraphs = window.VenusParagraphs;
  const picker = document.querySelector('.language-switch');
  const buttons = [...picker.querySelectorAll('button')];
  const storageKey = 'agent-venus.language';

  function preference() {
    const requested = new URL(location.href).searchParams.get('lang');
    if (requested === 'zh' || requested === 'en') return requested;
    try {
      return localStorage.getItem(storageKey) === 'zh' ? 'zh' : 'en';
    } catch {
      return 'en';
    }
  }

  let language = preference();
  const t = key => language === 'zh' && Object.hasOwn(messages, key) ? messages[key] : key;

  // Demo windows are recreated from their original templates on every frame.
  // Only persistent content needs a callback for restoring the English copy.
  function visitText(root, visit) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let node; (node = walker.nextNode());) {
      const en = node.data;
      const key = en.trim().replace(/\s+/g, ' ');
      if (!key || !Object.hasOwn(messages, key)) continue;
      if (node.parentElement.closest('script, style, noscript, svg, [data-copy]')) continue;
      visit(node, en, en.replace(en.trim(), () => messages[key]));
    }
  }

  function localize(root) {
    if (language === 'zh') visitText(root, (node, en, zh) => { node.data = zh; });
  }

  function bind(root) {
    const updates = [];
    visitText(root, (node, en, zh) => {
      updates.push(chinese => { node.data = chinese ? zh : en; });
    });
    for (const node of root.querySelectorAll('[data-copy]')) {
      const en = node.innerHTML;
      const zh = paragraphs[node.dataset.copy];
      if (zh) updates.push(chinese => { node.innerHTML = chinese ? zh : en; });
    }
    for (const attr of ['title', 'aria-label', 'alt', 'content']) {
      for (const node of root.querySelectorAll('[' + attr + ']')) {
        const en = node.getAttribute(attr);
        if (Object.hasOwn(messages, en)) updates.push(() => node.setAttribute(attr, t(en)));
      }
    }
    const update = () => updates.forEach(apply => apply(language === 'zh'));
    if (language === 'zh') update();
    addEventListener('venus-language', update);
  }

  function reflect() {
    document.documentElement.lang = language === 'zh' ? 'zh-CN' : 'en';
    buttons.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.language === language)));
  }

  function switchLanguage(next) {
    if (next === language) return;
    // Paragraph heights change between scripts. Anchor the nearest visible
    // heading or row, including rows that the results renderer replaces.
    const anchors = [...document.querySelectorAll(
      'main section[id], main h3:not(#player *,dialog *), .trace-card, .paper-plate, .collection-studies, [data-metric], .suite-index tr'
    )].filter(el => el.offsetHeight);
    const anchor = anchors.filter(el => el.getBoundingClientRect().top <= 150).at(-1);
    const before = anchor?.getBoundingClientRect().top;
    language = next;
    reflect();
    dispatchEvent(new Event('venus-language'));
    if (anchor) {
      const replacement = anchor.dataset.metric
        ? document.querySelector('[data-metric="' + anchor.dataset.metric + '"]') : anchor;
      if (replacement) scrollBy({top: replacement.getBoundingClientRect().top - before, behavior: 'instant'});
    }
  }

  for (const button of buttons) {
    button.addEventListener('click', () => {
      switchLanguage(button.dataset.language);
      try { localStorage.setItem(storageKey, language); } catch { /* Storage may be disabled. */ }
      const url = new URL(location.href);
      url.searchParams.set('lang', language);
      try { history.replaceState(history.state, '', url); } catch { /* Local review files can restrict URL changes. */ }
    });
  }
  picker.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const next = buttons.find(button => button !== event.target);
    next.focus({preventScroll: true});
    next.click();
  });
  addEventListener('popstate', () => switchLanguage(preference()));

  window.VenusI18n = { t, localize, bind, get language() { return language; } };
  reflect();
  bind(document);
  picker.hidden = false;
})();
