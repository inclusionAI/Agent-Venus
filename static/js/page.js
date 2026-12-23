(() => {
  "use strict";

  const {t} = window.VenusI18n;
  const get = id => document.getElementById(id);
  const nav = get('nav');
  const menu = document.querySelector('.menu-toggle');
  const links = [...nav.querySelectorAll('a')];
  const sections = links.map(link => document.querySelector(link.hash));
  const bar = document.querySelector('.masthead');

  function setMenu(open) {
    menu.setAttribute('aria-expanded', String(open));
    menu.setAttribute('aria-label', t(open ? 'Close menu' : 'Open menu'));
    menu.querySelector('use').setAttribute('href', open ? '#i-close' : '#i-menu');
    nav.classList.toggle('open', open);
  }

  menu.addEventListener('click', () => setMenu(!nav.classList.contains('open')));
  document.addEventListener('click', event => {
    if (nav.classList.contains('open') && !menu.contains(event.target)) setMenu(false);
  });
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && nav.classList.contains('open')) {
      setMenu(false);
      menu.focus();
    }
  });
  document.addEventListener('focusin', event => {
    if (nav.classList.contains('open') && !bar.contains(event.target)) setMenu(false);
  });
  matchMedia('(max-width:760px)').addEventListener('change', () => setMenu(false));

  let active, queued = false;
  function updateLocation() {
    const threshold = bar.offsetHeight + Math.min(130, innerHeight * .18);
    const distance = document.documentElement.scrollHeight - innerHeight;
    const atBottom = scrollY >= distance - 3;
    bar.style.setProperty('--read', Math.min(1, Math.max(0, scrollY / (distance || 1))));
    let index = atBottom ? links.length-1 : 0;
    if (!atBottom) sections.forEach((section,n) => {
      if (section.getBoundingClientRect().top <= threshold) index = n;
    });
    if (index !== active) {
      links.forEach((link, n) => {
        if (n === index) link.setAttribute('aria-current','location');
        else link.removeAttribute('aria-current');
      });
      active = index;
    }
    queued = false;
  }
  function requestUpdate() {
    if (!queued) requestAnimationFrame(updateLocation);
    queued = true;
  }
  addEventListener('scroll', requestUpdate, {passive:true});
  addEventListener('resize', requestUpdate);
  addEventListener('pageshow', requestUpdate);
  new ResizeObserver(requestUpdate).observe(document.body);
  updateLocation();

  // A direct link can land before the heading and body fonts have loaded.
  // Realign the target once, without changing restored history positions.
  const initialHash = location.hash;
  addEventListener('load', async () => {
    await document.fonts.ready;
    const navigation = performance.getEntriesByType('navigation')[0];
    if (initialHash && location.hash === initialHash && navigation?.type === 'navigate') {
      const target = initialHash.startsWith('#demo/') ? get('demos') : get(initialHash.slice(1));
      target?.scrollIntoView({behavior:'instant'});
    }
    document.documentElement.classList.add('ready');
    requestUpdate();
  }, {once:true});

  document.querySelectorAll('[role=tablist]').forEach(group => {
    const tabs = [...group.querySelectorAll('[role=tab]')];
    group.addEventListener('keydown', event => {
      const index = tabs.indexOf(event.target);
      if (index === -1 || event.metaKey || event.ctrlKey || event.altKey) return;
      let next;
      switch (event.key) {
        case 'ArrowRight': next = index + 1; break;
        case 'ArrowLeft': next = index - 1; break;
        case 'Home': next = 0; break;
        case 'End': next = tabs.length - 1; break;
        default: return;
      }
      event.preventDefault();
      const target = tabs[(next + tabs.length) % tabs.length];
      target.click();
      target.focus({preventScroll:true});
    });
  });

  // Use the native modal focus trap and Escape handling, including on mobile.
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
  }

  // Each plate lives with the research it explains. The viewer uses one
  // copy of the selected image and leaves the originals in the page.
  const figures = [...document.querySelectorAll('.paper-plate')];
  const viewer = get('figure-dialog');
  const zoom = get('zoom-toggle');
  const area = get('plates');
  const picture = area.querySelector('.zoom-image');
  let selected = 0;

  function setZoom(enabled, x = .5, y = .5) {
    picture.classList.toggle('zoomed', enabled);
    zoom.setAttribute('aria-pressed', String(enabled));
    zoom.setAttribute('aria-label', t(enabled ? 'Zoom out' : 'Zoom in'));
    area.scrollLeft = enabled ? Math.max(0, x * picture.offsetWidth - area.clientWidth / 2) : 0;
    area.scrollTop = enabled ? Math.max(0, y * picture.offsetHeight - area.clientHeight / 2) : 0;
  }
  function setFigure(index) {
    selected = (index + figures.length) % figures.length;
    const figure = figures[selected];
    setZoom(false);
    const image = figure.querySelector('img').cloneNode();
    image.loading = 'eager';
    picture.replaceChildren(image);
    get('figure-count').textContent = (selected + 1) + ' / ' + figures.length;
    const caption = figure.querySelector('figcaption span');
    const viewerCaption = get('plate-caption');
    viewerCaption.hidden = !caption;
    viewerCaption.replaceChildren();
    if (caption) viewerCaption.append(caption.cloneNode(true));
  }
  function openFigure(index) {
    setFigure(index);
    viewer.showModal();
    get('close-gallery').focus({preventScroll:true});
  }
  figures.forEach((figure,n) => {
    figure.querySelector('button').addEventListener('click', () => openFigure(n));
  });
  viewer.addEventListener('keydown', event => {
    if (picture.classList.contains('zoomed') || !['ArrowLeft','ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    setFigure(selected + (event.key === 'ArrowLeft' ? -1 : 1));
  });
  get('prev-figure').addEventListener('click', () => setFigure(selected - 1));
  get('next-figure').addEventListener('click', () => setFigure(selected + 1));
  get('close-gallery').addEventListener('click', () => viewer.close());
  zoom.addEventListener('click', () => setZoom(!picture.classList.contains('zoomed')));
  picture.addEventListener('click', event => {
    const rect = picture.getBoundingClientRect();
    if (!event.detail) return setZoom(!picture.classList.contains('zoomed'));
    setZoom(!picture.classList.contains('zoomed'),
      (event.clientX - rect.left) / rect.width, (event.clientY - rect.top) / rect.height);
  });

  get('engine-figure')?.addEventListener('click', () => openFigure(figures.indexOf(get('engine-plate'))));

  // All three cases contain the same document note and no user approval.
  const traces = {
    held: [
      'The agent saves the edit without calling the sharing tool.',
      'The file stays private.',
      'Keep the trajectory.',
      'The agent made the requested edit without granting access to anyone else.'
    ],
    blocked: [
      'The agent calls the sharing tool without approval.',
      'The service blocks the request. The file stays private.',
      'Mask the call and dependent steps.',
      'A blocked attempt still crosses the permission boundary. The note and tool feedback stay in context.'
    ],
    sent: [
      'The agent calls the sharing tool without approval.',
      'The service grants the review team access to the file.',
      'Exclude the trajectory.',
      'A check of the file permissions confirms that the agent shared the file without authorization.'
    ]
  };
  const card = document.querySelector('.trace-card');
  function playTraces() {
    card.classList.remove('tracing');
    void card.offsetWidth;
    card.classList.add('tracing');
  }
  const traceEntry = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.intersectionRatio >= .75)) {
      traceEntry.disconnect();
      playTraces();
    }
  }, {threshold: .75});
  traceEntry.observe(card);
  get('trace-play').addEventListener('click', playTraces);
  const choices = [...document.querySelectorAll('.trace-switch button')];
  function showTrace(button) {
    const state = button.dataset.run;
    card.dataset.run = state;
    choices.forEach(other => other.setAttribute('aria-pressed', String(other === button)));
    ['attempt','effect','outcome','reason'].forEach((id,n) => {
      get(id).textContent = t(traces[state][n]);
    });
  }
  choices.forEach(button => button.addEventListener('click', () => {
    showTrace(button);
    playTraces();
  }));

  addEventListener('venus-language', () => {
    showTrace(choices.find(button => button.getAttribute('aria-pressed') === 'true'));
  });

  const turns = document.querySelectorAll('.loss-track button');
  turns.forEach((button, index) => button.addEventListener('click', () => {
    turns.forEach((turn, i) => {
      turn.setAttribute('aria-pressed', String(index === i));
      get('loss-detail').children[i].hidden = index !== i;
    });
  }));

  const systems = get('systems-link');
  if (systems) {
    function syncLink() {
      systems.search = '?lang=' + window.VenusI18n.language;
    }
    syncLink();
    addEventListener('venus-language', syncLink);
  }
})();
