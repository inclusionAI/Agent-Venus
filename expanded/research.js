(() => {
  "use strict";

  const {t} = window.VenusI18n;
  const get = id => document.getElementById(id);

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
    describeReads(matrix.classList.contains('grouped'));
  });
})();
