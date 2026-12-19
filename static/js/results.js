(() => {
  'use strict';

  const {t, bind} = window.VenusI18n;
  const {links, models: agentModels, aaModels, domains, scores} = window.VenusRelease;
  let models = agentModels;
  const get = id => document.getElementById(id);
  const icon = id => '<svg class="icon" aria-hidden="true"><use href="#i-' + id + '"/></svg>';

  // Keep future resources as text until the corresponding public URL is supplied.
  for (const item of document.querySelectorAll('[data-resource]')) {
    const href = links[item.dataset.resource];
    if (!href) continue;
    const link = document.createElement('a');
    link.href = href;
    link.target = '_blank';
    link.rel = 'noopener';
    link.append(...item.childNodes);
    get('release-links').append(link);
    item.remove();
  }
  get('pending-links').hidden = !get('pending-links').querySelector('[data-resource]');

  const table = get('result-table');
  const panel = get('result-panel');
  const tabs = get('result-tabs');
  const modes = [...document.querySelectorAll('[data-results-mode]')];
  const overview = get('metric-overview');
  const modelCells = (tag, render) => models.map(model => {
    const attrs = (model.ours ? ' class="our-model"' : '') + (tag === 'th' ? ' scope="col"' : '');
    return '<' + tag + attrs + '>' + render(model) + '</' + tag + '>';
  }).join('');
  function missingValue() {
    return '<span class="missing" aria-hidden="true">—</span><span class="sr-only">' + t('Unreported') + '</span>';
  }

  function renderModels(foundation) {
    let head = '<tr><th scope="col">' + t('Model') + '</th>' +
      modelCells('th', m => m.family + '<span>' + m.variant + '</span>') + '</tr>';
    if (!foundation) {
      const peak = Math.max(1, ...models.map(m => m.active ?? 0));
      head += '<tr><th scope="row">' + t('Total parameters') + '</th>' +
        modelCells('td', m => m.total == null ? missingValue() : m.total + 'B' + (m.id === 'deepseek' ? '¹' : '')) + '</tr>' +
        '<tr><th scope="row">' + t('Active during decoding') + '</th>' + modelCells('td', m => m.active == null ? missingValue() :
          '<span class="decode-size"><i aria-hidden="true" style="--size:' + 100*m.active/peak + '%"></i>' + m.active + 'B</span>'
        ) + '</tr>';
    }
    table.tHead.innerHTML = head;
  }

  let selected = domains[0];
  let mode = 'highlights';
  const chart = get('score-chart');
  const metricPicker = get('chart-metric');
  const chartButton = panel.querySelector('[data-results-mode="chart"]');
  const reportedValues = id => models.map(m => scores[id]?.[m.id]).filter(Number.isFinite);
  const bestValue = (values, direction) => direction === 'up' ? Math.max(...values) : Math.min(...values);

  // Use a zero origin and the metric's own scale. An unreported value
  // has no track at all, so a measured zero remains distinguishable.
  function drawChart(rows) {
    const chosen = metricPicker.value;
    metricPicker.replaceChildren(...rows.map(([id, name, metric = 'Task score',, unit = '%']) =>
      new Option(t(name) + ' · ' + t(metric) + (unit ? ' (' + unit + ')' : ''), id)
    ));
    if (rows.some(row => row[0] === chosen)) metricPicker.value = chosen;
    drawBars(rows[metricPicker.selectedIndex]);
    metricPicker.onchange = () => drawBars(rows[metricPicker.selectedIndex]);
  }
  function drawBars([id,,, direction = 'up', unit = '%']) {
    const values = reportedValues(id);
    const best = bestValue(values, direction);
    const limit = unit === '/5' ? 5 : unit === '%' || unit === '0–100' ? 100 : Math.max(1, ...values);
    get('chart-direction').textContent = direction === 'up' ? '↑ ' + t('Higher is better') : '↓ ' + t('Lower is better');
    get('chart-bars').innerHTML = models.map(model => {
      const value = scores[id][model.id];
      const available = Number.isFinite(value);
      const style = (model.ours ? 'our-model ' : '') + (value === best ? 'best-score' : '');
      const track = available ? '<i aria-hidden="true" style="--score:' + 100 * value / limit + '%"></i>' : '<span></span>';
      const result = available ? value + (unit === '%' || unit === '/5' ? unit : '') : t('Unreported');
      return '<li class="' + style + '"><span>' + model.family + ' ' + model.variant + '</span>' +
        track + '<span>' + result + '</span></li>';
    }).join('');
  }

  // Calculate the best value within one metric only. Missing entries never
  // enter the comparison, and identical results share the highlight.
  function renderMetric([id, benchmark, metric = 'Task score', direction = 'up', unit = '%']) {
    const values = reportedValues(id);
    const best = bestValue(values, direction);
    const arrow = direction === 'up' ? '↑' : '↓';
    const subtitle = metric === null ? t('Metric pending') :
      t(metric) + (unit ? ' (' + unit + ')' : '') + ' <b aria-hidden="true">' + arrow + '</b>' +
      '<span class="sr-only">' + t(direction === 'up' ? 'Higher is better' : 'Lower is better') + '</span>';
    const cells = modelCells('td', m => {
      const value = scores[id]?.[m.id];
      if (metric === null || !Number.isFinite(value)) {
        return missingValue();
      }
      const win = values.length > 1 && value === best;
      return win ? '<strong class="best-score">' + value + '</strong>' : String(value);
    });
    return '<tr data-metric="' + id + '"><th scope="row">' + t(benchmark) + '<small>' + subtitle + '</small></th>' + cells + '</tr>';
  }

  // The preview lists the measures without drawing blank columns of scores.
  // The same row definitions feed the table and chart when results arrive.
  function drawOverview(groups, foundation) {
    const blocks = foundation ? [
      ['safety', 'Index', selected.safety.slice(0, 2)],
      ['capability', 'Public components', selected.safety.slice(2, 6)],
      ['efficiency', 'Adversarial evaluation', selected.safety.slice(6)]
    ] : groups;
    overview.innerHTML = blocks.map(([type, label, rows]) => {
      const measures = rows.length ? rows : [
        ['','Output tokens', '', 'down'], ['','Interaction turns', '', 'down']
      ];
      const byBenchmark = new Map();
      for (const [, name, metric, direction = 'up'] of measures) {
        if (!byBenchmark.has(name)) byBenchmark.set(name, []);
        const label = metric ? t(metric) + ' ' : '';
        byBenchmark.get(name).push('<small>' + label + (direction === 'up' ? '↑' : '↓') + '</small>');
      }
      const items = [...byBenchmark].map(([name, measures]) =>
        '<li><span>' + t(name) + '</span>' + measures.join('') + '</li>').join('');
      return '<div class="plan-' + type + '"><h3>' + t(label) + '</h3><ul>' + items + '</ul></div>';
    }).join('');
  }

  function drawTable(groups, foundation) {
    const visible = groups.map(([type, label, rows]) =>
      [type, label, rows.filter(([id]) => mode === 'all' || selected.highlights.includes(id) ||
        selected.paired?.includes(id) || type === 'efficiency')]);
    const reported = visible.some(([, , rows]) =>
      rows.some(([id,,metric]) => metric !== null && reportedValues(id).length));
    const preview = !models.length || (mode === 'highlights' && !reported);
    overview.hidden = !preview;
    if (preview) drawOverview(visible, foundation);
    table.hidden = !models.length;
    renderModels(foundation);
    for (const body of [...table.tBodies]) body.remove();
    if (!preview) {
      for (const [type, label, rows] of visible) {
        if (!rows.length) continue;
        const body = table.createTBody();
        body.className = 'metric-' + type;
        body.innerHTML = '<tr class="metric-band"><th scope="rowgroup" colspan="' + (models.length+1) + '">' +
          t(label) + '</th></tr>' + rows.map(renderMetric).join('');
      }
    }
    get('result-status').textContent = t(reported
      ? 'Bold values mark the best reported score in each row. A dash means the score is unavailable.'
      : preview ? foundation ? 'The AA Safety Index scores and the list of models for comparison are pending.' : 'Model scores are pending. We will compare execution costs on the same tasks.'
      : 'Scores are pending. Each dash marks an unreported score.');
  }

  function render() {
    const foundation = selected.id === 'shield';
    models = foundation ? aaModels : agentModels;
    const groups = [
      ['capability', 'Capability', selected.capability || []],
      ['safety', foundation ? 'Foundational safety' : 'Safety & utility', selected.safety]
    ];
    if (!foundation) {
      const costs = selected.capability.filter(([id]) => selected.efficiencyBenchmarks.includes(id));
      groups.push(['efficiency', 'Execution efficiency', costs.flatMap(([id, name]) => [
        [id + 'Tokens', name, 'Output tokens', 'down', ''],
        [id + 'Turns', name, 'Interaction turns', 'down', '']
      ])]);
    }
    const comparable = groups.flatMap(group => group[2]).filter(([id,,metric]) =>
      metric !== null && reportedValues(id).length >= 2);
    chartButton.hidden = !comparable.length;
    if (mode === 'chart' && chartButton.hidden) mode = 'highlights';
    const plotting = mode === 'chart';
    overview.hidden = table.hidden = plotting;
    panel.querySelector('.result-mode').hidden = !models.length;
    chart.hidden = !plotting;
    panel.querySelector('.metric-key').hidden = plotting;
    document.querySelector('.model-note').hidden = plotting || foundation;
    if (plotting) drawChart(comparable);
    else drawTable(groups, foundation);
    get('result-description').textContent = t(selected.label) + ' · ' + t(!models.length ? 'All metrics' : plotting ? 'Chart' : mode === 'all' ? 'All metrics' : 'Highlights');
    get('result-context').textContent = t(selected.context);
    for (const tab of tabs.children) {
      const active = tab.id === 'results-' + selected.id;
      tab.setAttribute('aria-selected', String(active));
      tab.tabIndex = active ? 0 : -1;
      if (active) panel.setAttribute('aria-labelledby', tab.id);
    }
    for (const button of modes) {
      button.setAttribute('aria-pressed', String(button.dataset.resultsMode === mode));
    }
  }

  for (const domain of domains) {
    const button = document.createElement('button');
    button.id = 'results-' + domain.id;
    button.setAttribute('role','tab');
    button.setAttribute('aria-controls','result-panel');
    button.innerHTML = icon(domain.id);
    button.append(domain.label);
    button.addEventListener('click', () => {
      selected = domain;
      render();
    });
    tabs.append(button);
  }
  for (const button of modes) {
    button.addEventListener('click', () => {
      mode = button.dataset.resultsMode;
      render();
    });
  }
  bind(tabs);
  addEventListener('venus-language', render);
  render();
})();
