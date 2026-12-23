// Only the bundled scenario renders HTML. Output and calls are plain text.
(() => {
  'use strict';
  const i18n = window.VenusI18n;
  const {t} = i18n;
  const examples = window.VenusExamples;
  const get = id => document.getElementById(id);
  const player = get('player');
  const tabs = [...player.querySelectorAll('[role=tab]')];
  const screen = get('workspace');
  const pointer = get('demo-pointer');
  const marks = get('milestones');
  const seek = get('seek');
  const play = get('play');
  const ring = play.querySelector('.timer circle');
  const reduceMotion = matchMedia('(prefers-reduced-motion:reduce)');
  const theater = get('theater');
  const trace = get('trace-dialog');
  const expand = get('expand');
  const link = get('step-link');
  const message = get('share-message');
  const speeds = [1, 1.5, 2, 0.5];
  const stepMs = 2000;
  const resumeMs = 800;
  const defaultDomain = tabs.find(tab => tab.getAttribute("aria-selected") === "true").dataset.domain;
  let domain, current, index, timer, countdown;
  let playing = false;
  let speed = 1;
  let entered = false;
  const node = (tag, text, style) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (style) el.className = style;
    return el;
  };

  function buttonState(btn, name, symbol, hint) {
    btn.setAttribute('aria-label', t(name));
    btn.title = t(hint || name);
    btn.querySelector('use').setAttribute('href', '#i-' + symbol);
  }

  function updatePlay() {
    if (playing) buttonState(play, 'Pause', 'pause', 'Pause (space)');
    else if (index === current.steps.length - 1) buttonState(play, 'Replay', 'replay');
    else buttonState(play, 'Play', 'play', 'Play (space)');
  }

  function stop() {
    clearTimeout(timer);
    countdown?.cancel();
    playing = false;
    updatePlay();
  }

  function schedule(duration = stepMs) {
    clearTimeout(timer);
    if (!playing) return;
    const delay = duration / speed;
    timer = setTimeout(() => {
      if (index + 1 < current.steps.length) {
        index++;
        paint();
      }
      if (index === current.steps.length - 1) stop();
      else schedule();
    }, delay);

    // The decorative ring must never gate the next step.
    countdown?.cancel();
    if (!reduceMotion.matches && ring?.animate) {
      countdown = ring.animate([{strokeDashoffset:100, opacity:1}, {strokeDashoffset:0, opacity:1}], delay);
    }
  }

  // Play advances a frame that is already on screen. A new first frame
  // needs the full reading time when replaying or arriving from the cover.
  function start(firstDelay = resumeMs) {
    if (index === current.steps.length - 1) {
      index = 0;
      paint();
      firstDelay = stepMs;
    }
    playing = true;
    updatePlay();
    schedule(firstDelay);
  }

  function positionPointer() {
    const target = screen.querySelector('[data-focus]');
    pointer.toggleAttribute('hidden', !target);
    if (!target) return;
    // Aim for the settled control even while a chart or window animates in.
    let left = target.offsetWidth * .82;
    let top = target.offsetHeight * .74;
    for (let el = target; el && el !== screen.parentElement; el = el.offsetParent) {
      left += el.offsetLeft;
      top += el.offsetTop;
    }
    pointer.style.left = left + 'px';
    pointer.style.top = top + 'px';
  }

  function drawTurn(step) {
    const body = node('div', null, 'turn-body');
    body.append(node('h4', step.heading));
    if (step.answer) {
      body.append(node('div',t('Final answer'),'turn-label'), node('p',step.answer,'reply'));
      const evidence = node('div', null, 'answer-links');
      for (const [frame, label] of current.evidence) {
        const button = node('button', label);
        button.prepend(node('span', String(frame + 1).padStart(2, '0')));
        button.title = current.steps[frame].heading;
        button.addEventListener('click', () => {
          jump(frame);
          seek.focus({preventScroll: true});
        });
        evidence.append(button);
      }
      body.append(evidence);
    } else {
      const code = node('div', null,'call-code');
      for (const call of step.calls) {
        const row = node('code');
        row.append(node('b',call.name),'(');
        const entries = Object.entries(call.arguments);
        entries.forEach(([key,value],i) => {
          if (i) row.append(', ');
          row.append(node('span', key + '='), node('em', JSON.stringify(value)));
        });
        row.append(')');
        code.append(row);
      }
      const result = node('div',null,'result-copy');
      for (const call of step.calls) result.append(node('p',call.result));
      body.append(node('div',t(step.calls.length > 1 ? 'Parallel calls' : 'Tool call'),'turn-label'),code,
        node('div',t('Tool result'),'turn-label'),result);
    }
    get('turn').replaceChildren(body);
  }

  function paint() {
    const {steps} = current;
    const step = steps[index];
    resetLink();
    screen.dataset.frame = index;
    screen.innerHTML = current.render(index, steps);
    positionPointer();
    drawTurn(step);
    [...marks.children].forEach((button, n) => {
      const begin = current.marks[n][0];
      const end = current.marks[n+1]?.[0] ?? steps.length;
      const active = begin <= index && index < end;
      if (active) button.setAttribute('aria-current', 'step');
      else button.removeAttribute('aria-current');
      button.classList.toggle('done', index >= end);
    });
    get('step-count').textContent = (index + 1) + ' / ' + steps.length;
    get('prev').disabled = index === 0;
    get('next').disabled = index === steps.length - 1;
    seek.value = index + 1;
    seek.style.setProperty('--at', 100 * index / (steps.length - 1) + '%');
    const number = i18n.language === 'zh'
      ? `第 ${index + 1} 步，共 ${steps.length} 步` : `Step ${index + 1} of ${steps.length}`;
    seek.setAttribute('aria-valuetext', number + ' · ' + step.heading);
    get('step-status').textContent = [number,step.heading,step.answer || step.calls.map(c => c.result).join(' ')].join(' · ');
    updatePlay();
  }

  function jump(n) {
    entered = true;
    stop();
    index = Math.max(0, Math.min(n, current.steps.length - 1));
    paint();
  }

  function select(key, at = 0, autoplay = false) {
    domain = key;
    current = examples[key]();
    player.dataset.domain = key;
    tabs.forEach(tab => {
      const active = tab.dataset.domain === key;
      tab.setAttribute('aria-selected', active);
      tab.tabIndex = active ? 0 : -1;
      if (active) get('example').setAttribute('aria-labelledby', tab.id);
    });
    get('task-title').textContent = current.title;
    get('goal').textContent = current.goal;
    seek.max = current.steps.length;
    marks.replaceChildren(...current.marks.map(([frame,label],n) => {
      const button = node('button');
      button.append(node('span', String(n+1).padStart(2,'0')), label);
      button.addEventListener('click', () => jump(frame));
      return button;
    }));
    jump(at);
    if (autoplay && !reduceMotion.matches) start(stepMs);
  }

  // The full trace uses the very same calls as the animation, never a second script.
  get('open-trace').addEventListener('click', () => {
    stop();
    const list = get('trace-content');
    list.replaceChildren(...current.steps.map((step,n) => {
      const row = node('div', null, 'turn-row');
      if (n === index) row.setAttribute('aria-current','step');
      const jumpTo = node('button', t('Jump to step'), 'text-link');
      jumpTo.addEventListener('click', () => {
        trace.close();
        jump(n);
      });
      const payload = step.answer ? {role:'assistant', content:step.answer} : [
        {role:'assistant', tool_calls:step.calls.map(({name,arguments:args}) => ({name, arguments:args}))},
        ...step.calls.map(({name,result}) => ({role:'tool', name, content:result}))
      ];
      row.append(node('h4', (n+1) + '  ·  ' + step.heading),jumpTo,node('pre',JSON.stringify(payload,null,2)));
      return row;
    }));
    trace.showModal();
    list.scrollTop = list.children[index].offsetTop;
  });

  tabs.forEach(tab => tab.addEventListener('click', () => {
    if (domain !== tab.dataset.domain) select(tab.dataset.domain, 0, true);
  }));
  get('prev').addEventListener('click', () => jump(index - 1));
  get('next').addEventListener('click', () => jump(index + 1));
  seek.addEventListener('input', () => jump(seek.valueAsNumber - 1));
  play.addEventListener('click', () => playing ? stop() : start());
  function showSpeed() {
    const btn = get('speed');
    player.style.setProperty('--pace', 1 / speed);
    btn.textContent = speed + '×';
    btn.setAttribute('aria-label', t('Playback speed') + (i18n.language === 'zh' ? '，' : ', ') + btn.textContent);
  }
  get('speed').addEventListener('click', () => {
    speed = speeds[(speeds.indexOf(speed)+1) % speeds.length];
    showSpeed();
    schedule();
  });

  // Keep ordinary navigation out of the history while the demo is playing.
  let clearMessage;
  function resetLink() {
    clearTimeout(clearMessage);
    message.replaceChildren();
    buttonState(link, 'Copy link to this step', 'link');
  }
  link.addEventListener('click', async () => {
    stop();
    resetLink();
    const url = new URL(location.href);
    url.search = '?lang=' + i18n.language;
    url.hash = ['demo', domain, index + 1].join('/');
    try {
      await navigator.clipboard.writeText(url.href);
    } catch {
      const address = document.createElement('input');
      address.readOnly = true;
      address.value = url.href;
      address.setAttribute('aria-label', t('Link to this step'));
      message.append(t('Copy the selected link'), address);
      address.focus({preventScroll:true});
      address.select();
      address.addEventListener('blur', resetLink, {once:true});
      return;
    }
    message.textContent = t('Step link copied');
    buttonState(link, 'Step link copied', 'check');
    clearMessage = setTimeout(resetLink, 2100);
  });

  // A link to an older paired demo can still open its domain. Its old
  // step number has no one-to-one correspondence with this new story.
  function openSharedStep() {
    const match = /^#demo\/(tool|terminal|browser|computer)(?:\/(\d+)|\/[12]\/(?:a|b|compare)\/[1-5])?$/.exec(location.hash);
    if (!match) return false;
    select(match[1], Number(match[2] || 1) - 1);
    get('demos').scrollIntoView({behavior:'instant'});
    player.focus({preventScroll:true});
    return true;
  }
  document.querySelectorAll('a[href^="#demo/"]').forEach(anchor => {
    anchor.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      anchor.closest('dialog[open]')?.close('demo');
      if (location.hash === anchor.hash) openSharedStep();
    });
  });

  player.addEventListener('keydown', event => {
    if (event.target.matches('select,input,[role=tab]') || event.altKey || event.ctrlKey || event.metaKey) return;
    switch (event.key) {
      case 'ArrowLeft': jump(index - 1); break;
      case 'ArrowRight': jump(index + 1); break;
      case 'Home': jump(0); break;
      case 'End': jump(current.steps.length - 1); break;
      case ' ':
        if (event.target.closest('button')) return;
        playing ? stop() : start();
        break;
      default: return;
    }
    event.preventDefault();
  });

  // Move the same player into a native modal. A second copy would drift out
  // of sync when pausing, seeking or changing the scenario in expanded view.
  expand.addEventListener('click', () => {
    if (theater.open) return theater.close();
    const home = get('player-home');
    home.style.minHeight = home.offsetHeight + 'px';
    get('theater-home').append(player);
    buttonState(expand, 'Exit expanded view', 'compress', 'Exit expanded view (Esc)');
    theater.showModal();
    expand.focus({preventScroll: true});
    positionPointer();
  });
  theater.addEventListener('close', () => {
    get('player-home').append(player);
    get('player-home').style.minHeight = '';
    buttonState(expand, 'Expand demo', 'expand');
    expand.focus({preventScroll: true});
    positionPointer();
  });
  get('about-demos').addEventListener('click', () => {
    stop();
    get('demo-info').showModal();
  });
  document.querySelectorAll('.station, .watch[href="#demos"]').forEach(anchor => {
    anchor.addEventListener('click', event => {
      if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
      select(anchor.dataset.domain || defaultDomain, 0, true);
      requestAnimationFrame(() => player.focus({preventScroll:true}));
    });
  });
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) stop();
  });
  addEventListener('venus-language', () => {
    const resume = playing;
    const wasEntered = entered;
    select(domain, index);
    entered = wasEntered;
    showSpeed();
    if (resume) start(stepMs);
  });

  if (!openSharedStep()) {
    select(defaultDomain);
    entered = false;
  }
  addEventListener('hashchange', openSharedStep);
  new ResizeObserver(positionPointer).observe(screen.parentElement);
  document.fonts.ready.then(positionPointer);
  const visibility = new IntersectionObserver(entries => {
    const entry = entries.at(-1);
    if (!entered && entry.intersectionRatio >= .8 && !document.hidden && !document.querySelector('dialog[open]')) {
      entered = true;
      if (!reduceMotion.matches) {
        paint();
        start(stepMs);
      }
    } else if (!entry.isIntersecting && !theater.open && playing) stop();
  }, {threshold:[0,.8]});
  player.addEventListener('pointerdown', () => { entered = true; });
  player.addEventListener('keydown', () => { entered = true; });
  visibility.observe(player);
})();
