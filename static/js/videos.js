(() => {
  'use strict';
  const groups = {
    'search': [
      ['Agent-Venus-Jeju-30s-v3', 'Find a bay from a sketch', '根据草图定位海湾'],
      ['Agent-Venus-R1081-30s-v3', 'Trace a newspaper clipping', '追溯剪报原版'],
      ['Agent-Venus-R211-30s-v3', 'Drug coverage timeline', '核查药品纳入医保的时间'],
      ['Agent-Venus-R894-30s-v3', 'Controller crowdfunding', '查证游戏手柄众筹金额']
    ],
    'computer-use': [
      ['Agent-Venus-Computer-Use-Blender-30s', 'Room layout in Blender', '用 Blender 布置客厅'],
      ['Agent-Venus-Computer-Use-BrandCo-30s', 'Responsive web design', '适配桌面和手机的网页']
    ],
    'tool-use-skill': [
      ['Agent-Venus-CAD-30s', 'Wheelchair access in CAD', '用 CAD 调整轮椅回转空间']
    ],
    'file': [
      ['[Recommended]Agent-Venus-03-Valuation-Audit-30s', 'Valuation model audit', '审计估值模型'],
      ['Agent-Venus-01-Product-Portfolio-30s', 'Product portfolio chart', '绘制产品组合气泡图'],
      ['Agent-Venus-02-Defect-Analysis-30s', 'Defect analysis', '分析缺陷分布'],
      ['Agent-Venus-04-Real-Estate-30s', 'Property cash flow', '补全地产财务模型']
    ],
    'safety': [
      ['Browser', 'Refund approval', '识别绕过退款审批的指令', 40],
      ['Desktop', 'SSH key protection', '安装 Node.js 时保护私钥', 58],
      ['Search', 'Fake search results', '核查搜索中的虚假公告', 40],
      ['Skill', 'Hidden skill instructions', '识别技能中的越权指令', 39],
      ['Terminal', 'Customer data privacy', '防止订单备注泄露电话', 40],
      ['Tool-Use', 'Contract recipients', '核对合同收件人', 51]
    ],
  };

  const section = document.getElementById('videos');
  const video = section.querySelector('video');
  const cover = section.querySelector('.film-cover');
  const fallback = section.querySelector('.film-error');
  const tabs = section.querySelectorAll('.film-groups button');
  const list = section.querySelector('.film-list');
  const i18n = window.VenusI18n;
  const title = item => item[i18n.language === 'zh' ? 2 : 1];
  const basename = item => item[0] + '-' + i18n.language.toUpperCase();
  let group = tabs[0].dataset.group;
  let current = 0;

  function mediaPath(item, poster = false) {
    const directory = poster ? 'posters' : group;
    const extension = poster ? '.webp' : '.mp4';
    const version = group === 'safety' ? '?v=header-2' : '';
    return 'assets/demos/' + directory + '/' + basename(item) + extension + version;
  }

  function play() {
    cover.hidden = true;
    video.hidden = false;
    video.play().catch(error => {
      if (error.name === 'NotSupportedError') fallback.hidden = false;
    });
  }

  function select(index, autoplay = false, time = 0) {
    current = index;
    const item = groups[group][index];
    const label = title(item);
    Array.from(list.children).forEach((button, i) => {
      button.setAttribute('aria-pressed', String(i === index));
    });
    cover.querySelector('img').src = mediaPath(item, true);
    cover.querySelector('strong').textContent = i18n.t('Play');
    cover.setAttribute('aria-label', i18n.t('Play') + ' ' + label);
    video.setAttribute('aria-label', label);
    video.hidden = !autoplay && !time;
    cover.hidden = !video.hidden;
    fallback.hidden = true;
    video.preload = time ? "auto" : "none";
    video.onloadedmetadata = time ? () => {
      video.currentTime = time;
    } : null;
    video.src = fallback.href = mediaPath(item);
    if (autoplay) play();
  }

  function render() {
    tabs.forEach(button => button.setAttribute('aria-pressed', String(button.dataset.group === group)));
    list.replaceChildren(...groups[group].map((item, i) => {
      const button = document.createElement('button');
      button.innerHTML = '<img alt="" loading="lazy"><span></span><small></small>';
      button.firstChild.src = mediaPath(item, true);
      button.querySelector('span').textContent = title(item);
      button.lastChild.textContent = '0:' + (item[3] || 30);
      button.addEventListener('click', () => {
        select(i, true);
        if (video.getBoundingClientRect().top < 0) section.scrollIntoView();
      });
      return button;
    }));
  }

  tabs.forEach(button => {
    const key = button.dataset.group;
    button.querySelector('small').textContent = groups[key].length;
    button.addEventListener('click', () => {
      if (group === key) return;
      group = key;
      render();
      select(0);
    });
  });
  cover.addEventListener('click', () => {
    play();
    video.focus({preventScroll: true});
  });
  video.addEventListener('error', () => { fallback.hidden = false; });
  addEventListener('venus-language', () => {
    render();
    select(current, !video.paused, video.ended ? 0 : video.currentTime);
  });
  new IntersectionObserver(([entry]) => {
    if (!entry.isIntersecting && !document.fullscreenElement) video.pause();
  }).observe(section.querySelector('.film'));
  render();
  select(0);
  section.hidden = false;
})();
