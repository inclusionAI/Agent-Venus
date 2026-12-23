(() => {
  'use strict';
  const button = document.getElementById('copy-citation');
  const code = document.getElementById('bibtex');
  let reset;

  async function copy() {
    try {
      await navigator.clipboard.writeText(code.textContent);
      return true;
    } catch {
      // HTTP previews may lack the Clipboard API. Keep the text selected if copying fails.
      const selection = window.getSelection();
      selection.selectAllChildren(code);
      try {
        if (!document.execCommand('copy')) return false;
        selection.removeAllRanges();
        return true;
      } catch {
        return false;
      }
    }
  }

  function show(state) {
    for (const label of button.querySelectorAll('[data-state]')) {
      label.hidden = label.dataset.state !== state;
    }
  }

  button.addEventListener('click', async () => {
    const copied = await copy();
    clearTimeout(reset);
    show(copied ? 'copied' : 'manual');
    reset = setTimeout(() => show('ready'), 2800);
  });
  button.hidden = false;
})();
