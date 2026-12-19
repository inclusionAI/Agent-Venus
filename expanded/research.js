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
  get('abstract-button').addEventListener('click', () => get('abstract').showModal());
  for (const dialog of document.querySelectorAll('dialog')) {
    dialog.addEventListener('click', event => {
      if (event.target !== dialog) return;
      const rect = dialog.getBoundingClientRect();
      if (event.clientX < rect.left || event.clientX > rect.right ||
          event.clientY < rect.top || event.clientY > rect.bottom) dialog.close();
    });
  }

  // Each plate lives with the research it explains. The viewer uses one
  // copy of the selected image and leaves all five originals in the page.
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
    get('plate-caption').replaceChildren(figure.querySelector('figcaption span').cloneNode(true));
  }
  figures.forEach((figure,n) => {
    figure.querySelector('button').addEventListener('click', () => {
      setFigure(n);
      viewer.showModal();
      get('close-gallery').focus({preventScroll:true});
    });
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

  get('engine-figure').addEventListener('click', () => {
    get('engine-original').querySelector('.figure-repro').click();
  });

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
      'Mask the attempted call.',
      'The final permissions alone would hide the attempt. We keep the document note in context.'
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

  // Keep the query masks fixed. Each column routes its requests to either
  // individual KV loads or one shared load for the union of selected blocks.
  const selections = [[0,1,3], [1,2,3], [1,2,4], [0,4,5]];
  const matrix = document.querySelector('.block-matrix');
  const modes = [...document.querySelectorAll('[data-grouped]')];
  const requests = Array.from({length: 6}, (_, block) =>
    selections.flatMap((blocks, q) => blocks.includes(block) ? [q] : [])
  );
  const separateTotal = selections.flat().length;
  const groupedTotal = requests.filter(queries => queries.length).length;

  function readColumn(queries, block, grouped) {
    // Each grid row spans 30 SVG units. Requests travel in distinct tracks
    // through the matrix, then meet below it, outside the selection mask.
    const tracks = queries.map((query, i) => ({
      x: 16 * (i - (queries.length - 1) / 2),
      y: 15 + 30 * query
    }));
    const loads = grouped && tracks.length ? [0] : tracks.map(track => track.x);
    const cells = selections.map((_, q) => queries.includes(q) ? '<i class="used"></i>' : '<i></i>');
    const branches = tracks.map(({x, y}) =>
      `<path class="request-path" d="M${x} ${y} V123 L${grouped ? 0 : x} 149"/>`);
    const origins = tracks.map(({x, y}) => `<circle class="request-dot" cx="${x}" cy="${y}" r="5.5"/>`);
    const terminals = loads.map(x => `<path class="load-path" d="M${x} 149 V170"/>
      <rect class="load-box" x="${x-6.5}" y="163.5" width="13" height="13" rx="3"/>`);
    const pulses = tracks.map(({x, y}) => `<circle class="request-pulse" r="5.5"
      style="--x:${x}px;--y:${y}px;--end:${grouped ? 0 : x}px"/>`);
    return `<div class="read-column">
      <span>B${block + 1}</span>${cells.join('')}
      <svg viewBox="-24 0 48 180">
        ${branches.join('')}${terminals.join('')}${origins.join('')}${pulses.join('')}
      </svg>
      <strong>${loads.length}</strong>
    </div>`;
  }

  function describeReads(grouped) {
    matrix.querySelector('.read-axis b:last-child').textContent = t('Reads');
    get('read-caption').textContent = t(grouped
      ? 'Q1, Q2 and Q3 all need B2. Grouping the queries lets us read it once.'
      : 'Q1, Q2 and Q3 each request B2. Processing the queries separately means reading B2 three times.');
  }

  function showReads(grouped, animate = false) {
    modes.forEach(btn => {
      const shared = btn.dataset.grouped === 'true';
      btn.setAttribute('aria-pressed', String(shared === grouped));
      btn.querySelector('span').textContent = shared ? groupedTotal : separateTotal;
    });
    const labels = selections.map((_, i) => '<b>Q' + (i + 1) + '</b>').join('');
    matrix.classList.toggle('grouped', grouped);
    matrix.classList.toggle('running', animate);
    matrix.innerHTML = '<div class="read-axis"><span></span>' + labels + '<b></b></div>' +
      requests.map((queries, block) => readColumn(queries, block, grouped)).join('');
    get('read-before').textContent = grouped ? separateTotal + ' →' : '';
    get('read-total').textContent = grouped ? groupedTotal : separateTotal;
    describeReads(grouped);
  }

  const entryAnimation = new IntersectionObserver(entries => {
    if (entries.some(entry => entry.intersectionRatio >= 0.95)) {
      entryAnimation.disconnect();
      matrix.classList.add('running');
    }
  }, {threshold: 0.95});

  function playReads(grouped) {
    entryAnimation.disconnect();
    showReads(grouped, true);
  }
  modes.forEach(btn => btn.addEventListener('click', () => playReads(btn.dataset.grouped === 'true')));
  get('replay-reads').addEventListener('click', () => playReads(matrix.classList.contains('grouped')));
  showReads(true);
  entryAnimation.observe(matrix);
  addEventListener('venus-language', () => {
    showTrace(choices.find(button => button.getAttribute('aria-pressed') === 'true'));
    describeReads(matrix.classList.contains('grouped'));
  });
})();
