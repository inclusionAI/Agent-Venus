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

  const gallery = get('gallery');
  const plates = get('plates');
  const figures = [...plates.querySelectorAll('figure')];
  const topics = [...document.querySelectorAll('[data-topic]')];
  const lightbox = get('figure-dialog');
  const close = get('close-gallery');
  const zoom = get('zoom-toggle');
  let figureIndex = 0;
  let returnTarget;
  const ticketExample = get('ticket-example');
  const engineFigure = get('engine-figure');

  function showTopic(group) {
    const example = group === '0' && !!engineFigure;
    topics.forEach(button => button.setAttribute('aria-pressed', button.dataset.topic === group));
    ticketExample.hidden = !example;
    get('figures').hidden = example;
    for (const copy of document.querySelectorAll('[data-group-copy]')) {
      copy.hidden = copy.dataset.groupCopy !== group;
    }
  }

  function setZoom(zoomed, x = .5, y = .5) {
    const image = figures[figureIndex].querySelector('.zoom-image');
    image.classList.toggle('zoomed', zoomed);
    zoom.setAttribute('aria-pressed', zoomed);
    zoom.setAttribute('aria-label', t(zoomed ? 'Zoom out' : 'Zoom in'));
    plates.scrollLeft = Math.max(0, x*image.offsetWidth - plates.clientWidth/2);
    plates.scrollTop = Math.max(0, y*image.offsetHeight - plates.clientHeight/2);
  }
  function showFigure(index) {
    const returnFocus = plates.contains(document.activeElement);
    const fromGallery = gallery.contains(document.activeElement);
    setZoom(false);
    figureIndex = (index + figures.length) % figures.length;
    const selected = figures[figureIndex];
    figures.forEach(figure => { figure.hidden = selected !== figure; });
    if (!lightbox.open) showTopic(selected.dataset.group);
    get('figure-count').textContent = (figureIndex + 1) + ' / ' + figures.length;
    plates.scrollTop = 0;
    if (fromGallery && get('figures').hidden && !lightbox.open) {
      topics[0].focus({preventScroll:true});
      topics[0].scrollIntoView({block: 'nearest'});
    } else if (returnFocus) {
      selected.querySelector('button').focus({preventScroll:true});
    }
  }
  showTopic('0');
  addEventListener('hashchange', () => {
    if (!['#feedback-paths', '#engines'].includes(location.hash) || !ticketExample.hidden) return;
    showFigure(0);
    get(location.hash.slice(1)).scrollIntoView({block: 'start'});
  });
  topics.forEach(button => button.addEventListener('click', () => {
    showFigure(figures.findIndex(figure => figure.dataset.group === button.dataset.topic));
  }));
  get('prev-figure').addEventListener('click', () => showFigure(figureIndex - 1));
  get('next-figure').addEventListener('click', () => showFigure(figureIndex + 1));
  gallery.addEventListener('keydown', event => {
    if (!['ArrowLeft','ArrowRight'].includes(event.key) || zoom.getAttribute('aria-pressed') === 'true') return;
    event.preventDefault();
    showFigure(figureIndex + (event.key === 'ArrowRight' ? 1 : -1));
  });
  plates.addEventListener('click', event => {
    const button = event.target.closest('.zoom-image');
    if (!button) return;
    if (lightbox.open) {
      const rect = button.getBoundingClientRect();
      const x = event.detail ? (event.clientX - rect.left)/rect.width : .5;
      const y = event.detail ? (event.clientY - rect.top)/rect.height : .5;
      setZoom(!button.classList.contains('zoomed'), x, y);
      return;
    }
    openGallery(button);
  });
  function openGallery(trigger) {
    returnTarget = trigger;
    get('figures').style.minHeight = get('figures').offsetHeight + 'px';
    close.hidden = zoom.hidden = false;
    lightbox.append(gallery);
    lightbox.returnValue = '';
    lightbox.showModal();
    close.focus({preventScroll:true});
  }
  engineFigure?.addEventListener('click', () => {
    showFigure(0);
    openGallery(engineFigure);
  });
  zoom.addEventListener('click', () => setZoom(zoom.getAttribute('aria-pressed') !== 'true'));
  close.addEventListener('click', () => lightbox.close());
  lightbox.addEventListener('close', () => {
    setZoom(false);
    close.hidden = zoom.hidden = true;
    get('figures').append(gallery);
    get('figures').style.minHeight = '';
    const fromEngine = returnTarget === engineFigure;
    if (fromEngine) showFigure(0);
    else showTopic(figures[figureIndex].dataset.group);
    if (lightbox.returnValue === 'demo') get('player').focus({preventScroll:true});
    else if (fromEngine || get('figures').hidden) engineFigure.focus({preventScroll:true});
    else figures[figureIndex].querySelector('button').focus({preventScroll:true});
  });
})();
