/* 映序工坊 交互体验增强层：
 * 1. 现代毛玻璃自定义下拉菜单（自动无感接管全站 <select>，居中对齐、键盘导航、防裁切浮层）
 * 2. 全局实时活动进度条 + 右下角动态等待胶囊 + 按钮自动 Spinner + 骨架屏
 * 3. Web Audio 轻量微交互音效（零外部音频依赖，顶栏一键静音）+ 点击水波纹反馈
 */
(function () {
  'use strict';
  const PS = (window.PS = window.PS || {});

  // ==================== 1. Web Audio 轻量微交互音效 + 点击波纹 ====================
  let audioCtx = null;
  const SOUND_KEY = 'ps:sound';
  const getSoundEnabled = () => {
    try {
      const v = localStorage.getItem(SOUND_KEY);
      return v === null ? true : v === '1';
    } catch { return true; }
  };

  function ensureAudio() {
    if (!getSoundEnabled()) return null;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    if (!audioCtx) {
      try { audioCtx = new AC(); } catch { return null; }
    }
    if (audioCtx.state === 'suspended') {
      audioCtx.resume().catch(() => {});
    }
    return audioCtx;
  }

  function playTone(freqStart, freqEnd, durationMs, gainPeak, type = 'sine', delaySec = 0) {
    const ctx = ensureAudio();
    if (!ctx) return;
    try {
      const now = ctx.currentTime + delaySec;
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freqStart, now);
      if (freqEnd !== freqStart) {
        osc.frequency.exponentialRampToValueAtTime(Math.max(40, freqEnd), now + durationMs / 1000);
      }
      gain.gain.setValueAtTime(0.0001, now);
      gain.gain.linearRampToValueAtTime(gainPeak, now + 0.004);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + durationMs / 1000);
      osc.connect(gain);
      gain.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + durationMs / 1000 + 0.01);
    } catch (_) {}
  }

  PS.fx = {
    enabled: getSoundEnabled,
    toggle() {
      const next = !getSoundEnabled();
      try { localStorage.setItem(SOUND_KEY, next ? '1' : '0'); } catch (_) {}
      if (next) PS.fx.success();
      PS.fx.syncToggleBtn();
      PS.toast?.(next ? '已开启交互微音效' : '已静音交互微音效');
      return next;
    },
    tap() {
      // 柔和温润的轻触机械嗒声（~14ms，不刺耳）
      playTone(620, 290, 16, 0.045, 'triangle');
    },
    pop() {
      playTone(460, 680, 32, 0.04, 'sine');
    },
    success() {
      playTone(587.3, 587.3, 75, 0.045, 'sine', 0);
      playTone(880.0, 880.0, 110, 0.04, 'sine', 0.055);
    },
    warn() {
      playTone(320, 240, 65, 0.045, 'triangle', 0);
      playTone(250, 200, 75, 0.035, 'triangle', 0.06);
    },
    syncToggleBtn() {
      const btn = document.getElementById('soundQuickBtn');
      if (!btn) return;
      const on = getSoundEnabled();
      btn.classList.toggle('on', on);
      btn.title = on ? '点击微音效：已开启（点击静音）' : '点击微音效：已静音（点击开启）';
      btn.setAttribute('aria-label', btn.title);
      btn.innerHTML = on
        ? '<svg class="i" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><path d="M15.54 8.46a5 5 0 0 1 0 7.07"/><path d="M19.07 4.93a10 10 0 0 1 0 14.14"/></svg>'
        : '<svg class="i" viewBox="0 0 24 24"><polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/><line x1="23" y1="9" x2="17" y2="15"/><line x1="17" y1="9" x2="23" y2="15"/></svg>';
    },
  };

  function spawnRipple(el, evt) {
    if (!el || el.disabled) return;
    const rect = el.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    const rip = document.createElement('span');
    rip.className = 'ps-rip';
    rip.style.left = `${(evt.clientX || (rect.left + rect.width / 2)) - rect.left}px`;
    rip.style.top = `${(evt.clientY || (rect.top + rect.height / 2)) - rect.top}px`;
    el.appendChild(rip);
    setTimeout(() => rip.remove(), 460);
  }

  document.addEventListener('pointerdown', e => {
    if (e.button !== 0) return;
    const target = e.target.closest('.btn, .lg-tab, .lg-subtab, .lg-btn, .seg button, .utab, .ps-sel-btn, .ps-sel-opt, .src-row, .wd-chip');
    if (!target || target.disabled) return;
    PS.fx.tap();
    if (target.matches('.btn, .seg button, .ps-sel-btn')) {
      spawnRipple(target, e);
    }
  }, { passive: true });

  // 包装 PS.toast：成功/警告自动伴随轻量反馈音效
  if (typeof PS.toast === 'function') {
    const rawToast = PS.toast;
    PS.toast = function (msg, kind) {
      if (kind === 'good') PS.fx.success();
      else if (kind === 'warn') PS.fx.warn();
      return rawToast.apply(this, arguments);
    };
  }

  // ==================== 2. 全局实时活动进度条 + 动态等待胶囊 + 骨架屏 ====================
  PS.skeleton = function (label = '正在加载…', lines = 4) {
    const widths = [78, 94, 62, 86, 52, 74];
    return `<div class="ps-skel-wrap">
      <div class="ps-skel-head"><span class="ps-spin" style="color:var(--accent)"></span><span>${PS.esc(label)}</span></div>
      ${Array.from({ length: lines }, (_, i) => `<div class="ps-skel-bar" style="width:${widths[i % widths.length]}%"></div>`).join('')}
    </div>`;
  };

  const ROUTE_LABELS = [
    ['/api/ops/avatar/profile', '正在向抖音提交分身人设审核…'],
    ['/api/ops/avatar/scene', '正在切换抖音 AI 分身场景…'],
    ['/api/ops/avatar', '正在同步抖音 AI 分身实时状态…'],
    ['/api/ops/comments/open-creator', '正在专用 Chrome 打开抖音评论管理…'],
    ['/api/ops/comments/reclassify', '正在重新归类评论商机…'],
    ['/api/ops/comments', '正在处理评论数据…'],
    ['/api/benchmarks/auto-teardown', '正在自动转写并拆解近 7 天对标新片…'],
    ['/api/benchmarks/sync-all', '正在全量抓取对标最新作品…'],
    ['/api/benchmarks/accounts/resolve', '正在识别博主主页与作者信息…'],
    ['/api/benchmarks/teardown', 'AI 正在拆解对标视频…'],
    ['/api/benchmarks/from-url', '正在抓字幕并拆解视频…'],
    ['/api/benchmarks/detail', '正在读取完整拆解与逐字稿…'],
    ['/api/benchmarks', '正在加载对标爆款库…'],
    ['/api/source/newsletter/item', '正在读取日报原文…'],
    ['/api/source/newsletter', '正在加载每日 AI 情报…'],
    ['/api/cut/transcribe', '正在离线转写音轨…'],
    ['/api/cut/render', '正在渲染剪辑成片…'],
    ['/api/cut/', '正在处理剪辑任务…'],
    ['/api/publish/', '正在连接平台准备发布…'],
    ['/api/collect/', '正在同步平台实时数据…'],
    ['/api/platforms/', '正在检测平台登录状态…'],
    ['/api/cli-adapters/', '正在与官方 CLI 通信…'],
    ['/api/deps/install', '正在安装本地依赖…'],
    ['/api/ai/', 'AI 正在生成内容…'],
    ['/api/topics', '正在保存选题进度…'],
    ['/api/onboarding/complete', '正在保存初始配置…'],
    ['/api/bootstrap', '正在同步工作台数据…'],
  ];

  function labelForApi(method, url) {
    const clean = String(url || '').split('?')[0];
    for (const [prefix, label] of ROUTE_LABELS) {
      if (clean.startsWith(prefix)) return label;
    }
    return method === 'GET' ? '正在加载数据…' : '正在处理请求…';
  }

  let topBarEl = null;
  let livePillEl = null;
  let elapsedTimer = null;
  const activeJobs = new Map(); // id -> { label, startedAt, visible }
  let jobSeq = 0;

  function ensureIndicators() {
    if (!topBarEl) {
      topBarEl = document.createElement('div');
      topBarEl.id = 'ps-top-bar';
      document.body.appendChild(topBarEl);
    }
    if (!livePillEl) {
      livePillEl = document.createElement('div');
      livePillEl.id = 'ps-live-status';
      livePillEl.setAttribute('role', 'status');
      livePillEl.setAttribute('aria-live', 'polite');
      livePillEl.innerHTML = '<span class="ps-spin"></span><span class="ps-live-txt"></span><span class="ps-elapsed"></span>';
      document.body.appendChild(livePillEl);
    }
  }

  function renderBusy() {
    ensureIndicators();
    const visible = [...activeJobs.values()].filter(j => j.visible);
    const hasAny = visible.length > 0;
    topBarEl.classList.toggle('on', hasAny);
    livePillEl.classList.toggle('on', hasAny);
    if (!hasAny) {
      if (elapsedTimer) { clearInterval(elapsedTimer); elapsedTimer = null; }
      return;
    }
    const latest = visible[visible.length - 1];
    livePillEl.querySelector('.ps-live-txt').textContent = latest.label + (visible.length > 1 ? ` (+${visible.length - 1})` : '');
    const sec = Math.floor((Date.now() - latest.startedAt) / 1000);
    livePillEl.querySelector('.ps-elapsed').textContent = sec >= 2 ? `${sec}s` : '';
    if (!elapsedTimer) {
      elapsedTimer = setInterval(renderBusy, 1000);
    }
  }

  PS.busy = {
    start(label = '正在处理…', { delayMs = 0 } = {}) {
      const id = ++jobSeq;
      const job = { label, startedAt: Date.now(), visible: delayMs <= 0, timer: null };
      activeJobs.set(id, job);
      if (delayMs > 0) {
        job.timer = setTimeout(() => {
          if (activeJobs.has(id)) {
            job.visible = true;
            renderBusy();
          }
        }, delayMs);
      } else {
        renderBusy();
      }
      return () => {
        if (job.timer) clearTimeout(job.timer);
        activeJobs.delete(id);
        renderBusy();
      };
    },
  };

  // 自动拦截 PS.api：写操作即时显示状态胶囊，慢读 (>180ms) 自动显示进度条与状态胶囊
  if (typeof PS.api === 'function') {
    const rawApi = PS.api;
    PS.api = async function (method, url, body) {
      const m = String(method || 'GET').toUpperCase();
      // 轮询日志/作业状态的小接口不弹出全局胶囊以免闪烁
      const silentPoll = m === 'GET' && /\/api\/cut\/jobs\//.test(String(url || ''));
      const done = silentPoll
        ? () => {}
        : PS.busy.start(labelForApi(m, url), { delayMs: m === 'GET' ? 180 : 0 });
      try {
        return await rawApi.apply(this, arguments);
      } finally {
        done();
      }
    };
  }

  // 自动检测所有按钮的忙碌态（disabled + 文案含「中 / …」）→ 自动注入旋转 Spinner
  function syncBtnSpinner(btn) {
    if (!btn || btn.tagName !== 'BUTTON' || !btn.classList.contains('btn')) return;
    const txt = (btn.textContent || '').trim();
    const looksBusy = !!btn.disabled && /(?:…|\.\.\.|中$|中…|中\s*\()/.test(txt);
    btn.classList.toggle('is-loading', looksBusy);
  }

  // ==================== 3. 现代毛玻璃自定义下拉菜单（自动接管全站 <select>） ====================
  let openMenu = null;
  let openWrap = null;

  function closeSelectMenu() {
    if (openMenu) { openMenu.remove(); openMenu = null; }
    if (openWrap) { openWrap.classList.remove('open'); openWrap = null; }
  }

  function enhanceOneSelect(sel) {
    if (!sel || sel.tagName !== 'SELECT' || sel.dataset.psEnhanced === '1' || sel.multiple) return;
    sel.dataset.psEnhanced = '1';

    const wrap = document.createElement('div');
    wrap.className = 'ps-sel';
    const inlineW = sel.style.width || '';
    const inlineMaxW = sel.style.maxWidth || '';
    const inlineMinW = sel.style.minWidth || '';
    const inHeader = !!sel.closest('.src-issue-h');
    const isCompact = !!(sel.style.fontSize && parseFloat(sel.style.fontSize) <= 12.5);
    if (isCompact) wrap.classList.add('compact');
    if (inlineW) wrap.style.width = inlineW;
    else if (!inHeader && !inlineMaxW) wrap.classList.add('full');
    if (inlineMaxW) wrap.style.maxWidth = inlineMaxW;
    if (inlineMinW) wrap.style.minWidth = inlineMinW;

    sel.parentNode.insertBefore(wrap, sel);
    wrap.appendChild(sel);
    sel.classList.add('ps-sel-native');
    sel.tabIndex = -1;

    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'ps-sel-btn';
    btn.setAttribute('aria-haspopup', 'listbox');
    btn.setAttribute('aria-expanded', 'false');
    if (sel.getAttribute('aria-label')) btn.setAttribute('aria-label', sel.getAttribute('aria-label'));
    btn.innerHTML = `<span class="ps-sel-val"></span><svg class="ps-sel-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>`;
    wrap.appendChild(btn);

    const valSpan = btn.querySelector('.ps-sel-val');
    const syncLabel = () => {
      const opt = sel.options[sel.selectedIndex] || sel.options[0];
      valSpan.textContent = opt ? opt.textContent : '';
      btn.disabled = !!sel.disabled;
    };
    syncLabel();

    sel.addEventListener('change', syncLabel);

    const open = () => {
      if (openWrap === wrap) { closeSelectMenu(); return; }
      closeSelectMenu();
      PS.fx.pop();
      wrap.classList.add('open');
      btn.setAttribute('aria-expanded', 'true');
      openWrap = wrap;

      const menu = document.createElement('div');
      menu.className = 'ps-sel-menu';
      menu.setAttribute('role', 'listbox');
      const opts = [...sel.options];
      menu.innerHTML = opts.map((o, idx) => `
        <button type="button" class="ps-sel-opt ${idx === sel.selectedIndex ? 'on' : ''}" role="option" aria-selected="${idx === sel.selectedIndex}" data-idx="${idx}" ${o.disabled ? 'disabled' : ''}>
          <span class="clip1">${PS.esc(o.textContent)}</span>
          <svg class="ps-sel-chk" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>
        </button>
      `).join('');
      document.body.appendChild(menu);
      openMenu = menu;

      // 智能定位：按最长选项自适应宽度（防止长博主名截断），并视口防溢出与上下翻转
      const rect = btn.getBoundingClientRect();
      const minW = Math.max(rect.width, 152);
      const maxW = Math.min(340, window.innerWidth - 20);
      menu.style.minWidth = `${minW}px`;
      menu.style.maxWidth = `${maxW}px`;
      menu.style.width = 'max-content';
      const actualW = Math.min(Math.max(menu.offsetWidth || minW, minW), maxW);
      const left = Math.min(Math.max(10, rect.left), window.innerWidth - actualW - 10);
      menu.style.left = `${left}px`;
      const spaceBelow = window.innerHeight - rect.bottom - 12;
      const spaceAbove = rect.top - 12;
      const menuH = Math.min(menu.scrollHeight || 240, 296);
      if (spaceBelow >= menuH || spaceBelow >= spaceAbove) {
        menu.style.top = `${rect.bottom + 6}px`;
        menu.style.maxHeight = `${Math.min(296, Math.max(120, spaceBelow))}px`;
      } else {
        menu.style.bottom = `${window.innerHeight - rect.top + 6}px`;
        menu.style.maxHeight = `${Math.min(296, Math.max(120, spaceAbove))}px`;
      }

      // 滚动选中项到视野中
      const activeOpt = menu.querySelector('.ps-sel-opt.on');
      if (activeOpt) activeOpt.scrollIntoView({ block: 'nearest' });

      menu.addEventListener('click', ev => {
        const ob = ev.target.closest('.ps-sel-opt');
        if (!ob || ob.disabled) return;
        const idx = Number(ob.dataset.idx);
        if (sel.selectedIndex !== idx) {
          sel.selectedIndex = idx;
          syncLabel();
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        closeSelectMenu();
        btn.focus();
      });
    };

    btn.addEventListener('click', e => {
      e.stopPropagation();
      open();
    });
    btn.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        open();
      } else if (e.key === 'Escape') {
        closeSelectMenu();
      }
    });
  }

  PS.enhanceSelects = function (root = document) {
    if (!root || !root.querySelectorAll) return;
    root.querySelectorAll('select:not([data-ps-enhanced="1"])').forEach(enhanceOneSelect);
    root.querySelectorAll('button.btn').forEach(syncBtnSpinner);
  };

  document.addEventListener('click', e => {
    if (openMenu && !openMenu.contains(e.target) && (!openWrap || !openWrap.contains(e.target))) {
      closeSelectMenu();
    }
  });
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && openMenu) closeSelectMenu();
  });
  window.addEventListener('resize', closeSelectMenu);
  window.addEventListener('scroll', e => {
    if (openMenu && e.target !== openMenu && !openMenu.contains(e.target)) closeSelectMenu();
  }, true);

  // 全局轻量 MutationObserver：动态渲染的任何页面、弹框、按钮状态变化自动增强
  let scanQueued = false;
  const domObs = new MutationObserver(muts => {
    for (const m of muts) {
      if (m.type === 'attributes' && m.target.tagName === 'BUTTON') {
        syncBtnSpinner(m.target);
        continue;
      }
      if (m.type === 'childList' && m.addedNodes.length) {
        if (!scanQueued) {
          scanQueued = true;
          requestAnimationFrame(() => {
            scanQueued = false;
            PS.enhanceSelects(document);
            PS.fx.syncToggleBtn();
          });
        }
      }
    }
  });

  if (document.body) {
    domObs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
    PS.enhanceSelects(document);
  } else {
    document.addEventListener('DOMContentLoaded', () => {
      domObs.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] });
      PS.enhanceSelects(document);
    });
  }
})();
