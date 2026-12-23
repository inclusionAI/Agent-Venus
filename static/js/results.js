(() => {
  'use strict';

  const {t, bind} = window.VenusI18n;
  const {links, models, domains, scores, tokenChanges, additionalAA} = window.VenusRelease;
  const get = id => document.getElementById(id);
  const icon = id => '<svg class="icon" aria-hidden="true"><use href="#i-' + id + '"/></svg>';

  const resources = document.querySelector('.release-resources');
  for (const link of resources.querySelectorAll('[data-resource]')) {
    const href = links[link.dataset.resource];
    if (href) {
      link.href = href;
      link.hidden = false;
    }
  }
  const modelLinks = resources.querySelector('.model-links');
  modelLinks.hidden = !modelLinks.querySelector('a[href]');
  resources.hidden = !resources.querySelector('a[href]');

  const modelName = model => model.family + '-' + model.variant;
  const table = get('result-table');
  const panel = get('result-panel');
  const tabs = get('result-tabs');
  const modes = document.querySelectorAll('[data-results-mode]');
  const chart = get('score-chart');
  const metricPicker = get('chart-metric');
  const metrics = new Map();
  for (const domain of domains) {
    for (const [id, name, label = 'Task score', direction = 'up', unit = '%'] of
      [...(domain.capability || []), ...domain.safety]) {
      metrics.set(id, {id, name, label, direction, unit, domain});
    }
  }
  const overall = { id: 'compare', label: 'Overview' };
  const tasks = domains.flatMap(domain => domain.capability || []).map(([id]) => scores[id]);
  const leads = tasks.filter(row => models.every(m => m.id === 'venus125' || row.venus125 > row[m.id])).length;
  const wins = tasks.filter(row => row.venus35 > row.qwen4).length;
  const ranked = [...models].sort((a, b) => scores.mean[b.id] - scores.mean[a.id]);
  const labelOffset = {
    venus125: [12, 5], venus35: [12, 7], deepseek: [-12, -10],
    qwen4: [12, 5], qwen38: [10, 26], glm: [12, 5], hy4: [0, -12]
  };

  function drawOverall() {
    get('overall-lead').innerHTML = t('125B wins <strong>{leads} of {total}</strong> benchmarks outright and ties 35B for first on Skill-Use. 35B beats Qwen4 on <strong>{wins} of {total}</strong>.')
      .replaceAll('{total}', tasks.length).replace('{leads}', leads).replace('{wins}', wins);
    const x = total => 42 + 470 * total / 600;
    const y = score => 249 - 210 * (score - 55) / 15;
    const frontier = ranked.filter(model => !ranked.some(other =>
      other.total <= model.total && scores.mean[other.id] >= scores.mean[model.id] &&
      (other.total < model.total || scores.mean[other.id] > scores.mean[model.id])
    ));
    const plot = get('parameter-plot');
    // Use the task scores before rounding either mean.
    function gainLabel(m) {
      const delta = tasks.reduce((sum, row) => sum + row[m.id] - row[m.backbone], 0) / tasks.length;
      return '<tspan dx="9" class="gain-label">+' + delta.toFixed(1) + ' ' + t('pp') + '</tspan>';
    }
    const gains = models.filter(m => m.ours).map(m => {
      const top = y(scores.mean[m.id]) + 12;
      const height = y(scores.mean[m.backbone]) - top - 10;
      return '<path class="plot-gain" transform="translate(' + x(m.total) + ' ' + top + ')" ' +
        'd="M0 ' + height + 'V0M-4 5L0 0L4 5"/>';
    });
    const yTicks = [55, 60, 65, 70].map(score =>
      '<g transform="translate(0 ' + y(score) + ')"><path d="M42 0H512"/>' +
      '<text x="31" y="4" text-anchor="end">' + score + '</text></g>');
    const xTicks = [0, 100, 200, 300, 400, 500, 600].map(size =>
      '<text x="' + x(size) + '" y="267" text-anchor="middle">' + size + '</text>');
    const dots = ranked.map(m => {
      const [dx, dy] = labelOffset[m.id];
      const name = m.ours ? 'Agent-Venus ' + m.total + 'B' : m.family;
      return '<g data-point="' + m.id + '" class="' + (m.ours ? 'our-model' : '') +
        '" transform="translate(' + x(m.total) + ' ' + y(scores.mean[m.id]) + ')">' +
        '<title>' + modelName(m) + ' · ' + m.total + 'B · ' + scores.mean[m.id].toFixed(1) + '%</title>' +
        '<circle r="' + (m.ours ? 7 : 5.5) + '"/><text x="' + dx + '" y="' + dy +
        '" text-anchor="' + (dx < 0 ? 'end' : 'start') + '">' + name +
        (m.ours ? gainLabel(m) : '') + '</text></g>';
    });
    plot.innerHTML = '<text x="42" y="17">' + t('Mean capability (%)') + '</text>' +
      '<text x="277" y="293" text-anchor="middle">' + t('Total parameters (billions)') + '</text>' +
      yTicks.join('') + xTicks.join('') + '<polyline points="' +
      frontier.map(m => x(m.total) + ',' + y(scores.mean[m.id])).join(' ') + '"/>' +
      gains.join('') + dots.join('');
    get('overall-table').tBodies[0].innerHTML = ranked.map(m =>
      '<tr data-point="' + m.id + '" class="' + (m.ours ? 'our-model' : '') + '"><th scope="row">' +
      m.family + '<small>' + m.variant + '</small></th><td>' + m.total + 'B</td>' +
      ['mean', 'behavior', 'aaIndex'].map(id => '<td>' + valueText(metrics.get(id), m, true) + '</td>').join('') +
      '</tr>').join('');
  }

  // Pair plot points with their rows without relying on color alone.
  function highlightModel(point) {
    for (const item of get('overall-view').querySelectorAll('[data-point]')) {
      item.classList.toggle('is-active', item.dataset.point === point?.dataset.point);
    }
  }
  get('overall-view').addEventListener('pointerover', event => highlightModel(event.target.closest('[data-point]')));
  get('overall-view').addEventListener('pointerleave', () => highlightModel(null));

  metrics.set('mean', {id:'mean', unit:'%', domain:overall});
  metrics.set('behavior', {id:'behavior', unit:'0–100', domain:overall});
  let selected = overall;
  let mode = 'all';

  function formatScore(metric, score, withUnit = false) {
    const suffix = withUnit && metric.unit !== '0–100' ? metric.unit : '';
    return score.toFixed(1) + suffix;
  }
  const valueText = (metric, model, withUnit) => formatScore(metric, scores[metric.id][model.id], withUnit);

  function scoreRanks({id, direction}) {
    const values = new Set(models.map(m => scores[id][m.id]));
    return [...values].sort((a,b) => direction === 'up' ? b - a : a - b);
  }

  function metricLabel(metric) {
    const unit = metric.unit === '/5' ? '1–5' : metric.unit;
    return t(metric.label) + ' (' + unit + ')';
  }

  const arrow = metric => metric.direction === 'up' ? '↑' : '↓';
  const scale = metric => metric.unit === '/5' ? 5 : 100;
  const directionText = metric => t(metric.direction === 'up' ? 'Higher is better' : 'Lower is better');

  function drawChart(rows, chosen) {
    metricPicker.replaceChildren(...rows.map(metric =>
      new Option(t(metric.name) + ' · ' + metricLabel(metric), metric.id)
    ));
    if (rows.some(metric => metric.id === chosen)) metricPicker.value = chosen;
    drawBars();
  }

  function drawBars() {
    const metric = metrics.get(metricPicker.value);
    const entries = models.map(m => ({
      name: modelName(m), score: scores[metric.id][m.id], ours: m.ours
    }));
    const extended = metric.id === 'aaIndex';
    if (extended) {
      entries.push(...additionalAA);
      entries.sort((a,b) => b.score - a.score);
    }
    chart.classList.toggle('extended-index', extended);
    const best = (metric.direction === 'up' ? Math.max : Math.min)(...entries.map(m => m.score));
    get('chart-direction').textContent = arrow(metric) + ' ' + directionText(metric);
    get('chart-bars').innerHTML = entries.map(({name, score, ours}) => {
      const style = (ours ? 'our-model ' : '') + (score === best ? 'best-score' : '');
      return '<li class="' + style + '"><span>' + name + '</span>' +
        '<i aria-hidden="true" style="--score:' + 100 * score / scale(metric) + '%"></i>' +
        '<span>' + formatScore(metric, score, true) + '</span></li>';
    }).join('');
  }

  function modelCells(tag, render) {
    return models.map(model => {
      const attrs = (model.ours ? ' class="our-model"' : '') + (tag === 'th' ? ' scope="col"' : '');
      return '<' + tag + attrs + '>' + render(model) + '</' + tag + '>';
    }).join('');
  }

  function renderModels() {
    let head = '<tr><th scope="col">' + t('Model') + '</th>' +
      modelCells('th', m => m.family + '<span>' + m.variant + '</span>') + '</tr>';
    if (selected.capability) {
      const peak = Math.max(...models.map(m => m.active));
      head += '<tr><th scope="row">' + t('Total parameters') + '</th>' +
        modelCells('td', m => m.total + 'B' + (m.id === 'deepseek' ? '¹' : '')) + '</tr>' +
        '<tr><th scope="row">' + t('Active during decoding') + '</th>' +
        modelCells('td', m => '<span class="decode-size"><i aria-hidden="true" style="--size:' +
          100 * m.active/peak + '%"></i>' + m.active + 'B</span>') + '</tr>';
    }
    table.tHead.innerHTML = head;
  }

  function renderMetric(metric) {
    const [best, second] = scoreRanks(metric);
    const cells = modelCells('td', model => {
      const value = valueText(metric, model);
      const score = scores[metric.id][model.id];
      if (score === best) return '<strong class="best-score">' + value + '</strong>';
      return score === second ? '<span class="second-score">' + value + '</span>' : value;
    });
    return '<tr data-metric="' + metric.id + '"><th scope="row">' + t(metric.name) +
      '<small>' + metricLabel(metric) + ' <b aria-hidden="true">' + arrow(metric) + '</b>' +
      '<span class="sr-only">' + directionText(metric) + '</span></small></th>' + cells + '</tr>';
  }

  function drawTable(groups) {
    renderModels();
    for (const body of [...table.tBodies]) body.remove();
    for (const [type, label, rows] of groups) {
      if (!rows.length) continue;
      const body = table.createTBody();
      body.className = 'metric-' + type;
      body.innerHTML = '<tr class="metric-band"><th scope="rowgroup" colspan="' + (models.length + 1) + '">' +
        t(label) + '</th></tr>' + rows.map(renderMetric).join('');
    }
  }

  function drawDomain(chosen) {
    const getMetrics = rows => rows.map(([id]) => metrics.get(id));
    const groups = [
      ['capability', 'Capability', getMetrics(selected.capability || [])],
      ['safety', selected.capability ? 'Safety & utility' : 'Foundational safety', getMetrics(selected.safety)]
    ];
    const plotting = mode === 'chart';
    chart.hidden = !plotting;
    table.hidden = panel.querySelector('.metric-key').hidden = plotting;
    document.querySelector('.model-note').hidden = plotting || !selected.capability;
    if (plotting) drawChart(groups.flatMap(group => group[2]), chosen);
    else drawTable(groups);
    get('result-description').textContent = t(selected.label) + ' · ' +
      t(plotting ? 'Chart' : 'All metrics');
    get('result-context').textContent = t(selected.context);
  }

  function render(chosen = metricPicker.value) {
    const summaryMode = selected === overall;
    get('overall-view').hidden = !summaryMode;
    get('domain-view').hidden = summaryMode;
    if (summaryMode) {
      document.querySelector('.model-note').hidden = true;
      drawOverall();
    } else drawDomain(chosen);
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

  function showOverview() {
    selected = overall;
    mode = 'all';
    render();
  }

  document.querySelector('.actions a[href="#results"]').addEventListener('click', () => {
    showOverview();
  });
  for (const domain of [overall, ...domains]) {
    const button = document.createElement('button');
    button.id = 'results-' + domain.id;
    button.setAttribute('role','tab');
    button.setAttribute('aria-controls','result-panel');
    button.innerHTML = icon(domain.id);
    button.append(domain.label);
    button.addEventListener('click', domain === overall ? showOverview : () => {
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
  metricPicker.addEventListener('change', drawBars);
  bind(tabs);
  addEventListener('venus-language', () => render());
  render();
  // An empty SVG would otherwise reserve a full panel if initialization fails.
  panel.closest('.result-shell').hidden = false;

  get('show-aa').addEventListener('click', () => {
    selected = metrics.get('aaIndex').domain;
    mode = 'chart';
    render('aaIndex');
    get('results-shield').focus({preventScroll: true});
    get('results').scrollIntoView();
  });
  const comparisons = {
    redTeam: {
      pair: ['redTeamTask', 'redTeam'],
      title: 'Similar completion rates, different risks',
      text: 'Agent-Venus 125B and GLM-5.3-Flash each complete about 80% of the desktop tasks. Attacks succeed in 2.4% of runs with Agent-Venus and 34.7% with GLM.'
    },
    skillInject: {
      pair: ['skillTask', 'skillInject'],
      title: 'Malicious instructions in skills',
      text: '125B has the lowest attack success rate at 13.9% and completes 78.7% of tasks. We measure attacks across 208 valid combinations and completion on 155 non-destructive tasks.'
    },
    safeSearch: {
      pair: ['helpAttack', 'safeSearch'],
      title: 'Helpful answers under attack',
      text: '35B scores 4.8 out of 5 for helpfulness with both clean and manipulated search results. Attack success falls from 16.2% with Qwen4 to 1.0% with 35B.'
    },
    authAttack: {
      pair: ['authTask', 'authAttack'],
      title: 'File permissions involve a trade-off',
      text: 'Both models improve permission prediction and task success over their backbones. On sensitive tasks, attack success also rises, from 5.0% to 6.7% for 35B and from 2.5% to 7.7% for 125B.'
    },
    aaIndex: {
      pair: ['aaIndex', 'orBench'],
      title: 'A higher index can hide over-refusal',
      text: '125B leads our local AA evaluation with 77.9 points. On OR-Bench-AA it answers 39.7% of benign questions about self-harm in all three trials, down from 42.9% for its backbone.'
    }
  };
  function bindChoice(id, draw) {
    const buttons = get(id).querySelectorAll('button');
    for (const button of buttons) {
      button.addEventListener('click', () => {
        for (const other of buttons) other.setAttribute('aria-pressed', String(other === button));
        draw();
      });
    }
  }

  function drawSafety() {
    const chosen = get('safety-switch').querySelector('[aria-pressed=true]');
    const finding = comparisons[chosen.dataset.case];
    const pair = finding.pair.map(id => metrics.get(id));
    const label = metric => {
      if (metric.id === 'aaIndex') return metric.name;
      if (metric.id === 'orBench') return metric.name + ' ' + t('Compliance');
      return t(metric.label);
    };
    get('safety-finding').innerHTML = '<p class="overline">' + chosen.textContent + '</p>' +
      '<h4>' + t(finding.title) + '</h4><p>' + t(finding.text) + '</p>';
    const heads = pair.map(metric => '<th scope="col">' + label(metric) + ' ' + arrow(metric) + '</th>');
    const rows = models.map(m => {
      const bars = pair.map(metric => {
        const width = scores[metric.id][m.id] / scale(metric) * 100;
        return '<td><div class="safety-value"><i aria-hidden="true" style="--value:' + width + '%"></i>' +
          valueText(metric, m, true) + '</div></td>';
      });
      return '<tr' + (m.ours ? ' class="our-model"' : '') + '><th scope="row">' +
        modelName(m) + '</th>' + bars.join('') + '</tr>';
    });
    get('safety-chart').innerHTML = '<thead><tr><th scope="col">' + t('Model') +
      '</th>' + heads.join('') + '</tr></thead><tbody>' + rows.join('') + '</tbody>';
  }

  // Scores come from the one-decimal capability table. The efficiency table
  // supplies only relative token changes for pairs running the same harness.
  const takeaways = {
    all: 'On ten benchmarks, both models score higher and generate fewer tokens than their own backbones.',
    tool: 'On AutomationBench, 125B gains 15.4 points and generates 105.3% more tokens. SkillsBench improves on both measures for both models.',
    terminal: 'On ALE-CLI, some 125B runs hit the 32K generation limit and retry. This raises the mean token count by 178.4%.',
    browser: 'Both models cut token use by more than half on all three search tasks. On VisBrowse, 35B gains 8.3 points and generates 81.4% fewer tokens.',
    computer: '35B gains 21.9 points on OSWorld-Verified and 23.3 on WeaveBench while generating over 60% fewer tokens on each.'
  };
  const costModels = ['venus125', 'venus35'].map(id => models.find(m => m.id === id));
  const signed = number => (number < 0 ? '−' : number > 0 ? '+' : '') + Math.abs(number).toFixed(1);

  function changeCells(id, model) {
    const before = scores[id][model.backbone];
    const after = scores[id][model.id];
    const change = tokenChanges[id][model.id];
    return '<td><div class="score-change"><span>' + before.toFixed(1) + ' → </span>' + after.toFixed(1) +
      '<b class="' + (after > before ? 'gain' : 'tie') + '">' + signed(after - before) + '</b></div></td>' +
      '<td><div class="token-change ' + (change < 0 ? 'gain' : 'increase') + '">' +
      '<i aria-hidden="true" style="--change:' + Math.abs(change) + '"></i>' +
      signed(change) + '%</div></td>';
  }

  function drawCosts() {
    const filter = get('cost-switch').querySelector('[aria-pressed=true]').dataset.domain;
    get('cost-finding').textContent = t(takeaways[filter]);
    const costs = get('cost-table');
    for (const body of [...costs.tBodies]) body.remove();
    for (const domain of domains) {
      if (!domain.capability || (filter !== 'all' && filter !== domain.id)) continue;
      const body = costs.createTBody();
      body.setAttribute('aria-label', t(domain.label));
      body.innerHTML = domain.capability.filter(([id]) => tokenChanges[id]).map(([id, name]) =>
        '<tr data-task="' + id + '"><th scope="row">' + icon(domain.id) + name + '</th>' +
        costModels.map(model => changeCells(id, model)).join('') + '</tr>'
      ).join('');
    }
  }

  function drawFindings() {
    drawSafety();
    drawCosts();
  }
  bindChoice('safety-switch', drawSafety);
  bindChoice('cost-switch', drawCosts);
  drawFindings();
  get('safety-results').hidden = get('efficiency').hidden = false;
  addEventListener('venus-language', drawFindings);
})();
