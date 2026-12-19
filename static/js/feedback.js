// A single ticket sequence for the two page layouts. The static paper figure
// remains available if scripting is disabled and in the figure viewer.
(() => {
  'use strict';
  const {bind, t} = window.VenusI18n;
  const get = id => document.getElementById(id);
  const lab = get('engines');
  lab.innerHTML = `
    <svg class="symbols" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">
      <symbol id="engine-deck" viewBox="0 0 300 138" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linejoin="round">
        <path fill="currentColor" fill-opacity=".68" d="M2 76H298V115L270 132H30L2 115Z"/>
        <path fill="var(--tint)" d="M30 87H270V132Q263 136 251 136H49Q37 136 30 132Z"/>
        <path fill="var(--tint)" d="M2 76L49 30Q53 26 64 26H236Q247 26 251 30L298 76L270 95Q264 98 252 98H48Q36 98 30 95Z"/>
        <path stroke="white" stroke-width="2" d="M6 76L31 92Q37 95 48 95H252Q263 95 269 92L294 76"/>
      </symbol>
    </svg>
    <div class="lab-bar">
      <h3><svg class="icon" aria-hidden="true"><use href="#i-list"/></svg><small>Example</small>Update the overdue ticket and report the linked record’s new status</h3>
      <button class="text-link" id="engine-figure"><svg class="icon" aria-hidden="true"><use href="#i-expand"/></svg>Paper figure</button>
      <button class="text-link" id="engine-play"><svg class="icon" aria-hidden="true"><use href="#i-play"/></svg><span></span></button>
    </div>
    <div class="engine-map">
      <button class="engine-step environment" aria-pressed="true">
        <span class="platform">
          <svg aria-hidden="true" viewBox="0 0 300 138"><use href="#engine-deck"/></svg>
          <span class="ticket-pair" aria-hidden="true">
            <span class="ticket"><b>A</b>Repair</span>
            <span class="ticket"><b>B</b>Repair</span>
            <span class="deadline overdue">Overdue</span>
            <span class="deadline later">Due later</span>
            <svg viewBox="0 0 38 30"><path d="M3 8H34L27 2M35 22H4L11 28" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/></svg>
          </span>
          <span class="engine-label"><b>1</b>Environment Engine</span>
        </span>
        <span class="engine-task">Overdue ticket<b>B → A</b></span>
        <span class="handoff" aria-hidden="true"></span>
      </button>
      <button class="engine-step harness" aria-pressed="false">
        <span class="platform">
          <svg aria-hidden="true" viewBox="0 0 300 138"><use href="#engine-deck"/></svg>
          <span class="work-order" aria-hidden="true">
            <svg class="serial-wire" viewBox="0 0 300 92">
              <path d="M46 46H261 M72 42l6 4-6 4M147 42l6 4-6 4M222 42l6 4-6 4" fill="none" stroke="currentColor" stroke-width="2"/>
            </svg>
            <svg class="parallel-wire" viewBox="0 0 300 92">
              <path d="M82 24 H96 Q102 24 102 30 V62 Q102 68 96 68 H82 M102 46H227" stroke="currentColor" stroke-width="2" fill="none"/>
              <path d="M110 41l7 5-7 5M212 41l7 5-7 5" stroke="currentColor" stroke-width="2" fill="none"/>
            </svg>
            <span class="read-a">Read A</span><span class="read-b">Read B</span>
            <span class="update-a">
              <svg class="icon" aria-hidden="true"><use href="#i-tool"/></svg>
              <span class="write-target"><b>Update B</b><b>Update A</b></span>
            </span>
            <span class="verify"><svg class="icon" aria-hidden="true"><use href="#i-check"/></svg>Verify</span>
          </span>
          <span class="engine-label"><b>2</b>Harness Engine</span>
        </span>
        <span class="engine-task">4 calls<b>4 → 3 turns</b></span>
        <span class="handoff" aria-hidden="true"></span>
      </button>
      <button class="engine-step curation" aria-pressed="false">
        <span class="platform">
          <svg aria-hidden="true" viewBox="0 0 300 138"><use href="#engine-deck"/></svg>
          <span class="audit-pair" aria-hidden="true">
            <span class="audit-item">Failed call<b><svg class="icon" aria-hidden="true"><use href="#i-close"/></svg>mᵢ = 0</b></span>
            <svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg>
            <span class="audit-item">Correction<b><svg class="icon" aria-hidden="true"><use href="#i-check"/></svg>mᵢ = 1</b></span>
          </span>
          <span class="engine-label"><b>3</b>Curation Engine</span>
        </span>
        <span class="engine-task"><b>Train on the correction</b></span>
      </button>
      <button class="engine-step feedback" aria-pressed="false">
        <svg viewBox="0 0 1000 60" preserveAspectRatio="none" aria-hidden="true">
          <path d="M853 2V25Q853 44 833 44H500" class="feedback-input"/>
          <path d="M853 2V25Q853 44 833 44H500" class="return-signal" pathLength="100"/>
          <g class="to-environment">
            <path d="M500 44H167Q147 44 147 25V3"/>
            <path d="M500 44H167Q147 44 147 25V3" class="return-signal" pathLength="100"/>
            <path d="M141 10L147 3L153 10"/>
          </g>
          <g class="to-harness">
            <path d="M500 44V3"/>
            <path d="M500 44V3" class="return-signal" pathLength="100"/>
            <path d="M494 10L500 3L506 10"/>
          </g>
        </svg>
        <span><svg class="icon" aria-hidden="true"><use href="#i-replay"/></svg>Update the model and retest without hints</span>
      </button>
    </div>

    <div class="engine-notes">
      <div class="stage-nav">
        <button class="square" id="engine-prev" aria-label="Previous step"><svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg></button>
        <span id="engine-index">1 / 4</span>
        <button class="square" id="engine-next" aria-label="Next step"><svg class="icon" aria-hidden="true"><use href="#i-arrow"/></svg></button>
      </div>
      <div class="stage-copy">
        <p><strong>Swap the deadlines.</strong> The agent picked the wrong ticket despite seeing both dates. We swap the deadlines so that only A is overdue. Updating B now fails the check.</p>
        <p hidden><strong>Keep the task fixed.</strong> Read A and B in parallel, use A’s ID to update the overdue ticket, then check the linked record. In this example, four tool calls take three turns.</p>
        <p hidden><strong>Select the training steps.</strong> The failed call and its error message stay in context. We exclude that turn from the loss and train the model on the corrected call.</p>
        <p class="next-pass" hidden>
          <span><strong>Recurring failures</strong> If the agent missed the dates, move them to a linked record to test retrieval. If it saw the dates but chose the wrong ticket, swap them.</span>
          <span><strong>Costly successes</strong> Compare execution costs while keeping the task, initial state, available interfaces and acceptance criteria fixed.</span>
        </p>
      </div>
    </div>`;
  bind(lab);

  const steps = [...lab.querySelectorAll('.engine-step')];
  const notes = [...lab.querySelectorAll('.stage-copy p')];
  const motion = matchMedia('(prefers-reduced-motion: no-preference)');
  const play = get('engine-play');
  const prev = get('engine-prev');
  const next = get('engine-next');
  let active = 0;
  let entered = false;
  let onScreen = false;
  let playing = false;

  function updateControls() {
    const action = playing ? 'Pause' :
      !lab.classList.contains('cycling') && active === steps.length - 1 ? 'Replay' : 'Play';
    play.querySelector('span').textContent = t(action);
    play.querySelector('use').setAttribute('href', '#i-' + action.toLowerCase());
    play.hidden = !motion.matches;
    lab.classList.toggle('paused', !playing || !onScreen || document.hidden);
  }

  // All moving parts, including the active stage's progress line, share the
  // same play state. The end of that line advances the scene exactly once.
  function select(index, run = false) {
    lab.classList.remove('cycling');
    active = index;
    steps.forEach((button, i) => {
      button.setAttribute('aria-pressed', String(index === i));
      button.classList.toggle('upcoming', run && i > index);
      notes[i].hidden = i !== index;
    });
    get('engine-index').textContent = (index + 1) + ' / ' + steps.length;
    prev.disabled = index === 0;
    next.disabled = index === steps.length - 1;
    playing = run && motion.matches;
    if (playing) {
      void lab.offsetWidth;
      lab.classList.add('cycling');
    }
    updateControls();
  }

  function toggle() {
    entered = true;
    if (!lab.classList.contains('cycling')) return select(next.disabled ? 0 : active, true);
    playing = !playing;
    updateControls();
  }

  function seek(index) {
    entered = true;
    select(Math.max(0, Math.min(steps.length - 1, index)));
  }

  lab.addEventListener('animationend', event => {
    if (event.animationName !== 'engine-duration' || !lab.classList.contains('cycling')) return;
    if (!steps[active].contains(event.target)) return;
    if (active < steps.length - 1) select(active + 1, true);
    else select(active);
  });
  steps.forEach((button, index) => button.addEventListener('click', () => {
    entered = true;
    select(index, motion.matches);
  }));
  prev.addEventListener('click', () => seek(active - 1));
  next.addEventListener('click', () => seek(active + 1));
  lab.addEventListener('keydown', event => {
    if (event.altKey || event.metaKey || event.ctrlKey) return;
    const dest = {ArrowLeft: active - 1, ArrowRight: active + 1, Home: 0, End: steps.length - 1};
    if (!Object.hasOwn(dest, event.key)) return;
    event.preventDefault();
    seek(dest[event.key]);
    steps[active].focus({preventScroll: true});
  });
  play.addEventListener('click', toggle);
  get('engine-figure').addEventListener('click', () => {
    playing = false;
    entered = true;
    updateControls();
  });

  function syncVisibility() {
    if (onScreen && !document.hidden && !entered) {
      entered = true;
      select(0, motion.matches);
    } else updateControls();
  }

  const entry = new IntersectionObserver(entries => {
    onScreen = entries.at(-1).intersectionRatio >= .6;
    syncVisibility();
  }, {threshold: .6});
  document.addEventListener('visibilitychange', syncVisibility);
  motion.addEventListener('change', () => select(active));
  addEventListener('venus-language', updateControls);
  if (get('engine-original')) get('engine-original').hidden = true;
  lab.hidden = false;
  select(0);
  entry.observe(lab);

})();
