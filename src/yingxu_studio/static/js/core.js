/* 映序工坊 核心框架 v3 — Windows 工作区双层导航（中控 | 选题 | 剪辑 | 发布 | 复盘）+ 弹性滑块动效 */
(function () {
  'use strict';
  const PS = (window.PS = window.PS || {});
  const STORE_KEY = 'yingxu-studio:state:v4';

  PS.esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  PS.md = function (src) {
    const inline = s => {
      const links = [];
      let t = String(s || '').replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, (_, label, url) => {
        const idx = links.length;
        links.push(`<a href="${PS.esc(url)}" target="_blank" rel="noopener noreferrer">${PS.esc(label)}</a>`);
        return `\u0000L${idx}\u0000`;
      });
      t = PS.esc(t)
        .replace(/`([^`]+)`/g, '<code>$1</code>')
        .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
        .replace(/(https?:\/\/[^\s<]+)/g, u => `<a href="${u}" target="_blank" rel="noopener noreferrer">${u}</a>`);
      return t.replace(/\u0000L(\d+)\u0000/g, (_, i) => links[+i] || '');
    };
    const out = [];
    let list = null;
    const close = () => { if (list) { out.push(`</${list}>`); list = null; } };
    for (const raw of String(src || '').split('\n')) {
      const line = raw.trimEnd();
      let m;
      if (!line.trim()) { close(); continue; }
      if ((m = line.match(/^(#{1,4})\s+(.*)/))) { close(); out.push(m[1].length <= 2 ? `<h3>${inline(m[2])}</h3>` : `<h4>${inline(m[2])}</h4>`); continue; }
      if (/^-{3,}$/.test(line.trim())) { close(); out.push('<hr>'); continue; }
      if ((m = line.match(/^>\s?(.*)/))) { close(); out.push(`<blockquote>${inline(m[1])}</blockquote>`); continue; }
      if ((m = line.match(/^\s*[-*•]\s+(.*)/))) { if (list !== 'ul') { close(); out.push('<ul>'); list = 'ul'; } out.push(`<li>${inline(m[1])}</li>`); continue; }
      if ((m = line.match(/^\s*\d+[.)]\s+(.*)/))) { if (list !== 'ol') { close(); out.push('<ol>'); list = 'ol'; } out.push(`<li>${inline(m[1])}</li>`); continue; }
      if (list && /^\s{2,}\S/.test(raw) && out.length) { out[out.length - 1] = out[out.length - 1].replace(/<\/li>$/, `<br><span class="sub">${inline(line.trim())}</span></li>`); continue; }
      close();
      out.push(`<p>${inline(line)}</p>`);
    }
    close();
    return out.join('');
  };

  PS.fmt = n => (n == null || isNaN(n)) ? '–' : Math.round(n).toLocaleString('en-US');
  PS.kfmt = n => (n == null || isNaN(n)) ? '–' : n >= 10000 ? `${(n / 10000).toFixed(n >= 100000 ? 0 : 1)}万` : PS.fmt(n);
  PS.sgn = n => (n == null ? '–' : (n > 0 ? '+' : '') + PS.fmt(n));
  PS.pct = (a, b, d = 1) => b ? `${((a / b) * 100).toFixed(d)}%` : '–';

  PS.loadState = function () {
    const def = PS.defaultState();
    try {
      const raw = localStorage.getItem(STORE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw);
        return {
          ...def,
          ...parsed,
          meta: { ...def.meta, ...(parsed.meta || {}), version: def.meta.version },
          settings: { ...def.settings, ...(parsed.settings || {}), modules: { ...def.settings.modules, ...(parsed.settings?.modules || {}) } },
          daemon: { ...def.daemon, ...(parsed.daemon || {}) },
          platformStatus: { ...def.platformStatus, ...(parsed.platformStatus || {}) },
          followers: { ...def.followers, ...(parsed.followers || {}) },
        };
      }
    } catch (e) {}
    return def;
  };
  PS.S = PS.loadState();
  PS.save = function () {
    try { localStorage.setItem(STORE_KEY, JSON.stringify(PS.S, (k, v) => /^(apiKey|geminiApiKey|feishuWebhook|tikhubOptionalKey|communityKey)$/i.test(k) ? undefined : v)); } catch (e) {}
  };
  PS.resetDemo = function () {
    localStorage.removeItem(STORE_KEY);
    localStorage.removeItem('yingxu-studio:state:v3');
    PS.S = PS.defaultState();
    PS.save();
    PS.syncFromBackend().then(() => {
      PS.toast('已清空浏览器本地缓存并重新从 SQLite 同步', 'good');
      PS.route();
    });
  };

  // 人性化更新时间展示（精确时间 + 相对时间）
  PS.fmtRelTime = function (raw) {
    const s = String(raw || '').trim();
    if (!s || s === '未采集' || s === '未检查' || s === '未启用') return s || '未采集';
    const m = s.match(/^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})(?::(\d{2}))?/);
    if (!m) return s;
    const dt = new Date(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +(m[6] || 0));
    if (isNaN(dt.getTime())) return s;
    const diffSec = Math.floor((Date.now() - dt.getTime()) / 1000);
    const hm = `${m[4]}:${m[5]}`;
    if (diffSec < 0) return `${m[2]}-${m[3]} ${hm}`;
    if (diffSec < 60) return `刚刚 (${hm})`;
    if (diffSec < 3600) return `${Math.floor(diffSec / 60)} 分钟前 (${hm})`;
    const now = new Date();
    const sameDay = dt.getFullYear() === now.getFullYear() && dt.getMonth() === now.getMonth() && dt.getDate() === now.getDate();
    if (sameDay) return `今天 ${hm}`;
    return `${m[2]}-${m[3]} ${hm}`;
  };

  // 首次接入时只展示真实状态和下一步操作。
  PS.previewCard = function ({ title, desc, primaryBtn = '', secondaryHtml = '' }) {
    return `<section class="card ps-preview-card stack">
      <div class="row" style="flex-wrap:wrap;gap:10px;align-items:center">
        <span class="pill accent">尚未接入数据</span>
        <span class="grow"></span>
        ${secondaryHtml || ''}
        ${primaryBtn || ''}
      </div>
      <div>
        <h3 class="m0" style="font-size:16.5px">${PS.esc(title)}</h3>
        <p class="sub m0" style="margin-top:4px;line-height:1.6">${PS.esc(desc)}</p>
      </div>
    </section>`;
  };

  // 判断某个平台是否曾经成功接入过（有真实粉丝或真实作品记录；从未连过的账号不算掉线/异常）
  PS.platEverConnected = function (pid) {
    if (Object.keys(PS.S.followers?.[pid] || {}).length > 0) return true;
    if ((PS.S.analytics?.platformCounts?.[pid] || 0) > 0) return true;
    const st = PS.S.platformStatus?.[pid] || {};
    const fS = st.sync?.followers || PS.S.syncState?.[pid]?.followers || null;
    if (fS?.lastSuccessAt && (fS.count || 0) > 0) return true;
    return false;
  };

  // 单平台精确同步状态（区分：已同步 / 未接入 / 已掉线 / 采集异常 / 暂不支持）
  PS.platSyncInfo = function (pid, kind = 'works') {
    const st = PS.S.platformStatus?.[pid] || {};
    const s = st.sync?.[kind] || PS.S.syncState?.[pid]?.[kind] || null;
    const status = s?.status || (kind === 'works' && st.capabilities && st.capabilities.works === false ? 'unsupported' : 'never');
    const err = s?.error || '';
    const lastTry = s?.lastAttemptAt || '';
    const lastOk = s?.lastSuccessAt || '';
    const count = s?.count ?? 0;
    const everConn = PS.platEverConnected(pid);
    if (status === 'unsupported') return { status, label: '仅辅助发布', cls: '', detail: err || '该平台暂不支持此项自动采数', lastTry, lastOk, count, everConn };
    if (status === 'ok') return { status, label: lastOk ? `已更新 · ${PS.fmtRelTime(lastOk)}` : '已同步', cls: 'good', detail: '', lastTry, lastOk, count, everConn: true };
    if (!everConn && (status === 'not_logged_in' || status === 'error' || status === 'never')) {
      return { status: 'unconnected', label: '未接入', cls: '', detail: '暂未接入该账号，需要时去系统页登录即可', lastTry, lastOk, count, everConn: false };
    }
    if (status === 'not_logged_in') return { status, label: '已掉线', cls: 'wait', detail: err || '登录态已过期，请去系统页重新扫码', lastTry, lastOk, count, everConn: true };
    if (status === 'error') return { status, label: '采集异常', cls: 'warn', detail: err || '采集异常（可能页面改版或超时）', lastTry, lastOk, count, everConn: true };
    return { status: 'never', label: '未采集', cls: '', detail: '尚未执行过采集，点击「立即采数」开始', lastTry, lastOk, count, everConn };
  };

  // 紧凑掉线提醒条（只报「原来已接入、现在掉线/异常」的账号；从未登录过的账号不算异常）
  PS.syncAlertBanner = function (activePlats, opts = {}) {
    const plats = activePlats || PS.activePlats();
    const dropped = [];
    for (const pid of plats) {
      if (!PS.platEverConnected(pid)) continue;
      const name = PS.PLATFORMS[pid]?.name || pid;
      const wInfo = PS.platSyncInfo(pid, 'works');
      const fInfo = PS.platSyncInfo(pid, 'followers');
      if (wInfo.status === 'error' || fInfo.status === 'error') {
        const hit = wInfo.status === 'error' ? wInfo : fInfo;
        dropped.push({ pid, name, kind: '采集异常', cls: 'warn', err: hit.detail, at: hit.lastTry });
      } else if (wInfo.status === 'not_logged_in' || fInfo.status === 'not_logged_in') {
        const hit = wInfo.status === 'not_logged_in' ? wInfo : fInfo;
        dropped.push({ pid, name, kind: '已掉线', cls: 'wait', err: hit.detail, at: hit.lastTry });
      }
    }
    if (!dropped.length) return '';
    if (opts.verbose) {
      return `<section class="ps-err-banner warn" style="padding:10px 14px">
        <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
          <b style="font-size:13px">⚠ ${dropped.length} 个已接入平台掉线或异常</b>
          <span class="grow"></span>
          <a class="btn s" href="#settings">去重新登录 ›</a>
        </div>
        <div class="stack tight" style="gap:4px;margin-top:6px">
          ${dropped.map(d => `<div class="row" style="gap:8px;font-size:12px;flex-wrap:wrap">
            <span class="pill ${d.cls}" style="font-size:11px;padding:1px 6px">${PS.esc(d.name)} · ${d.kind}</span>
            <span class="sub">${PS.esc(d.err)}</span>
          </div>`).join('')}
        </div>
      </section>`;
    }
    const pills = dropped.map(d => `<span class="pill ${d.cls}" style="font-size:11px;padding:1px 7px" title="${PS.esc(d.err)}">${PS.esc(d.name)} · ${d.kind}</span>`).join('');
    return `<div class="row" style="padding:8px 12px;border-radius:11px;background:color-mix(in srgb,var(--hot-soft) 55%,var(--surface));border:1px solid color-mix(in srgb,var(--hot) 25%,var(--line-soft));gap:8px;flex-wrap:wrap">
      <b style="font-size:12.5px">⚠ 已接入账号掉线</b>
      ${pills}
      <span class="grow"></span>
      <a class="btn s" href="#settings" style="height:24px;padding:0 10px;font-size:11.5px">去系统页重连 ›</a>
    </div>`;
  };

  PS.fanStats = function (p) {
    const map = PS.S.followers[p] || {};
    const days = Object.keys(map).sort();
    if (!days.length) return { total: 0, today: 0, d7: 0, d30: 0 };
    const last = map[days[days.length - 1]];
    const prev = days.length > 1 ? map[days[days.length - 2]] : last;
    const d7 = map[days[Math.max(0, days.length - 8)]] ?? last;
    const d30 = map[days[0]] ?? last;
    return { total: last, today: last - prev, d7: last - d7, d30: last - d30 };
  };
  PS.activePlats = () => PS.PLAT_ORDER.filter(id => !PS.S.platformStatus[id]?.disabled);

  PS.toast = function (msg, kind = 'good') {
    const host = document.getElementById('toasts');
    const el = document.createElement('div');
    el.className = `toast ${kind}`;
    el.title = '点击关闭';
    el.style.cursor = 'pointer';
    el.textContent = PS.tr ? PS.tr(msg) : msg;
    el.onclick = () => el.remove();
    host.appendChild(el);
    const ms = (kind === 'warn' || kind === 'bad' || kind === 'error') ? 5500 : 3000;
    setTimeout(() => { el.style.opacity = '0'; setTimeout(() => el.remove(), 220); }, ms);
  };

  PS.modal = function ({ title, body, foot = '', wide = false, onOpen }) {
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = `<div class="modal-box ${wide ? 'wide' : ''}">
      <div class="modal-h"><h3>${PS.esc(title)}</h3><button class="btn ghost icon" aria-label="关闭" data-x>${PS.icon('x')}</button></div>
      <div class="modal-b">${body}</div>
      ${foot ? `<div class="modal-f">${foot}</div>` : ''}
    </div>`;
    let obs = null;
    const close = () => { if (obs) obs.disconnect(); bg.remove(); };
    bg.addEventListener('click', e => { if (e.target === bg || e.target.closest('[data-x],[data-close]')) close(); });
    document.body.appendChild(bg);
    PS.localizeDom?.(bg);
    if (onOpen) onOpen(bg, close);
    PS.localizeDom?.(bg);
    if (PS.lang === 'en' && window.MutationObserver) {
      let busy = false;
      obs = new MutationObserver(() => {
        if (busy) return;
        busy = true;
        PS.localizeDom?.(bg);
        busy = false;
      });
      obs.observe(bg, { childList: true, subtree: true, characterData: true });
    }
    return close;
  };

  PS.toggleTheme = function () {
    const cur = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    document.documentElement.dataset.theme = cur;
    try { localStorage.setItem('ps:theme', cur); } catch (e) {}
    PS.toast(cur === 'dark' ? '已切换深色模式' : '已切换浅色模式');
  };

  // 六大顶层悬浮玻璃胶囊 Tab：[ 中控 | 选题 | 剪辑 | 发布 | 复盘 | 运营 ]
  const WS_LIST = [
    { key: 'hub',     name: '中控', icon: 'dashboard', def: '#dashboard' },
    { key: 'topic',   name: '选题', icon: 'star',      def: '#source' },
    { key: 'cut',     name: '剪辑', icon: 'film',      def: '#cut' },
    { key: 'publish', name: '发布', icon: 'send',      def: '#pub-confirm' },
    { key: 'review',  name: '复盘', icon: 'chart',     def: '#review' },
    { key: 'ops',     name: '运营', icon: 'spark',     def: '#ops' },
  ];

  function wsOf(active) {
    if (['dashboard', 'home', 'pipeline'].includes(active)) return 'hub';
    if (['source', 'feed', 'chai', 'pool', 'write', 'audit', 'scripts', 'done'].includes(active)) return 'topic';
    if (['cut-todo', 'cut', 'cut-done', 'materials'].includes(active)) return 'cut';
    if (['pub-todo', 'pub-pack', 'pub-confirm', 'pub-sent'].includes(active)) return 'publish';
    if (['review', 'conversion'].includes(active)) return 'review';
    if (['ops', 'ops-avatar', 'clients'].includes(active)) return 'ops';
    return 'more';
  }

  // 统一工厂流水线进度条（把一条内容 Item 的全生命周期直观串起来：写稿 → 审稿 → 开拍剪辑 → 标题封面 → 发布 → 复盘）
  PS.itemPipelineBar = function (curKey, itemTitle = '') {
    const steps = [
      { key: 'write',   num: 1, label: '写稿',     hash: '#write' },
      { key: 'audit',   num: 2, label: '审稿',     hash: '#audit' },
      { key: 'cut',     num: 3, label: '开拍与剪辑', hash: '#cut' },
      { key: 'pack',    num: 4, label: '标题 / 封面', hash: '#pub-pack' },
      { key: 'publish', num: 5, label: '一键发布',  hash: '#pub-confirm' },
      { key: 'review',  num: 6, label: '复盘',     hash: '#review' },
    ];
    const curIdx = steps.findIndex(s => s.key === curKey);
    const titleTxt = String(itemTitle || PS.S.script?.title || PS.S.cutProject?.title || '').trim();
    return `<nav class="item-pipe" aria-label="单条内容生产流水线">
      ${titleTxt ? `<span class="item-pipe-title clip1" title="${PS.esc(titleTxt)}"><span class="pill" style="font-size:10.5px;padding:1px 6px;margin-right:6px">当前产品</span>${PS.esc(titleTxt)}</span>` : ''}
      <div class="item-pipe-steps">
        ${steps.map((s, idx) => {
          const isCur = idx === curIdx;
          const isDone = curIdx > idx;
          return `<a class="item-pipe-step ${isCur ? 'on' : isDone ? 'done' : ''}" href="${s.hash}"><i>${isDone ? '✓' : s.num}</i><span>${s.label}</span></a>`;
        }).join('<span class="item-pipe-arr">→</span>')}
      </div>
    </nav>`;
  };

  function countAwaitingUser() {
    const list = (PS.S.publishEpisodes && PS.S.publishEpisodes.length) ? PS.S.publishEpisodes : [];
    let n = 0;
    for (const ep of list) {
      if (ep.archived || ep.publishJson?.archived) continue;
      for (const [pid, t] of Object.entries(ep.tasks || {})) {
        if (!PS.S.platformStatus?.[pid]?.disabled && t?.state === 'awaiting_user') n++;
      }
    }
    return n;
  }

  function subTabsFor(ws, active) {
    const waitN = countAwaitingUser();
    const activeTopicsN = (PS.S.topics || []).filter(t => !t.trash).length;
    const kbN = PS.S.kb?.folders?.length || 0;
    const clientN = (PS.S.clients || []).length;

    if (ws === 'hub') {
      const pipeActiveN = (PS.S.pipeline?.counts?.active) ?? (PS.S.lifecycle || []).filter(x => x.currentStage !== 'review' && !x.archived).length;
      const pipeTrashN = (PS.S.pipeline?.counts?.trash) ?? 0;
      const badgeTxt = pipeActiveN ? `${pipeActiveN} 进行中` : (pipeTrashN ? `回收站 ${pipeTrashN}` : '');
      return [
        { id: 'dashboard', label: '总览',           href: '#dashboard', on: ['dashboard', 'home'].includes(active) },
        { id: 'pipeline',  label: '流水线 · 回收站', href: '#pipeline',  on: active === 'pipeline', count: badgeTxt },
      ];
    }
    if (ws === 'topic') {
      return [
        { id: 'source', label: '日报 · 对标', href: '#source', on: ['source', 'feed', 'chai'].includes(active) },
        { id: 'pool',   label: '选题与写稿',  href: '#pool',   on: ['pool', 'write', 'audit', 'scripts', 'done'].includes(active), count: activeTopicsN || '' },
      ];
    }
    if (ws === 'cut') {
      return [
        { id: 'cut',       label: '剪辑工作台', href: '#cut',       on: ['cut', 'cut-todo', 'cut-done'].includes(active) },
        { id: 'materials', label: '视觉素材库', href: '#materials', on: active === 'materials' },
      ];
    }
    if (ws === 'publish') {
      return [
        { id: 'pub-pack',    label: '1. 标题 / 封面 / 文案', href: '#pub-pack',    on: ['pub-pack', 'pub-todo'].includes(active) },
        { id: 'pub-confirm', label: '2. 一键填表发布',       href: '#pub-confirm', on: ['pub-confirm', 'pub-sent'].includes(active), count: waitN ? `${waitN} 待点发` : '', hot: !!waitN },
      ];
    }
    if (ws === 'review') {
      return [
        { id: 'review',     label: '同龄复盘 · 抖音分析', href: '#review',     on: active === 'review' },
        { id: 'conversion', label: '转化归因',            href: '#conversion', on: active === 'conversion' },
      ];
    }
    if (ws === 'ops') {
      const pendingHi = Number(PS.S.opsOverview?.funnel?.highIntentPending || 0);
      return [
        { id: 'ops',        label: '评论雷达 · 转化漏斗', href: '#ops',        on: active === 'ops', count: pendingHi ? `${pendingHi} 待承接` : '', hot: !!pendingHi },
        { id: 'ops-avatar', label: 'AI 分身控制台',       href: '#ops-avatar', on: active === 'ops-avatar' },
        { id: 'clients',    label: '咨询客户 CRM',        href: '#clients',    on: active === 'clients', count: clientN || '' },
      ];
    }
    return [
      { id: 'settings', label: '系统',     href: '#settings', on: active === 'settings' },
      { id: 'position', label: '我的定位', href: '#position', on: active === 'position' },
      { id: 'site',     label: '个人网站', href: '#site',     on: active === 'site' },
      { id: 'kb',       label: '知识库',   href: '#kb',       on: active === 'kb', count: kbN || '' },
      { id: 'releases', label: '关于',     href: '#releases', on: active === 'releases' },
    ];
  }

  // Ctrl+K 完整跨工作台索引
  PS.cmdk = function () {
    const items = [
      { label: '中控 · 正在做与运营大屏', kind: '中控', hash: '#dashboard' },
      { label: '日报 · 对标（AI 日报含搞钱亮点 / 开发 / 对标爆款 / 素材库）', kind: '选题', hash: '#source' },
      { label: '对标爆款榜 · 按几倍平时排 & AI 拆解', kind: '选题', hash: '#feed' },
      { label: '选题池 & 写稿骨架', kind: '选题', hash: '#pool' },
      { label: '审稿 / 改写（三路诊断）', kind: '选题', hash: '#audit' },
      { label: '定稿', kind: '选题', hash: '#scripts' },
      { label: '待剪', kind: '剪辑', hash: '#cut-todo' },
      { label: '剪辑中 · Hook / 镜头表 Spec Table / 独立剪辑 Agent', kind: '剪辑', hash: '#cut' },
      { label: '剪好了', kind: '剪辑', hash: '#cut-done' },
      { label: '视觉素材库（图片 / 视频动效 / 做视频）', kind: '剪辑', hash: '#materials' },
      { label: '待发 · 排期', kind: '发布', hash: '#pub-todo' },
      { label: '打包 · publish.json', kind: '发布', hash: '#pub-pack' },
      { label: '确认 · 专用 Chrome 自动填表', kind: '发布', hash: '#pub-confirm' },
      { label: '已发 · 全平台真实矩阵与日历', kind: '发布', hash: '#pub-sent' },
      { label: '复盘与抖音作品分析', kind: '复盘', hash: '#review' },
      { label: '转化归因 · 自有站 UTM 漏斗', kind: '复盘', hash: '#conversion' },
      { label: '运营 · 评论商机雷达与转化漏斗', kind: '运营', hash: '#ops' },
      { label: '运营 · 抖音 AI 分身控制台', kind: '运营', hash: '#ops-avatar' },
      { label: '咨询客户 CRM', kind: '运营', hash: '#clients' },
      { label: '个人网站接入与连通性检查', kind: '系统', hash: '#site' },
      { label: '知识库 · Obsidian 接入文件夹与笔记检索', kind: '系统', hash: '#kb' },
      { label: '我的定位（完整定位卡）', kind: '系统', hash: '#position' },
      { label: '系统 · 守护进程 / 12 平台体检 / 全局与独立剪辑 Agent', kind: '系统', hash: '#settings' },
      { label: '关于映序工坊', kind: '系统', hash: '#releases' },
    ];
    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.innerHTML = `<div class="cmdk-box"><input type="search" placeholder="搜索页面、选题和作品…" autofocus><ul class="cmdk-list"></ul></div>`;
    const inp = bg.querySelector('input'), ul = bg.querySelector('ul');
    let list = items, idx = 0;
    const draw = () => {
      const q = inp.value.trim().toLowerCase();
      const mapped = items.map(x => ({ ...x, _label: PS.tr ? PS.tr(x.label) : x.label, _kind: PS.tr ? PS.tr(x.kind) : x.kind }));
      list = mapped.filter(x => !q || x._label.toLowerCase().includes(q) || x._kind.toLowerCase().includes(q) || x.label.toLowerCase().includes(q)).slice(0, 14);
      idx = Math.min(idx, Math.max(0, list.length - 1));
      ul.innerHTML = list.length ? list.map((x, i) => `<li class="${i === idx ? 'on' : ''}" data-i="${i}"><span>${PS.esc(x._label)}</span><small class="sub">${PS.esc(x._kind)}</small></li>`).join('') : `<li class="sub">${PS.esc(PS.tr ? PS.tr('没有匹配的页面') : '没有匹配的页面')}</li>`;
    };
    const pick = i => { const x = list[i]; if (!x) return; bg.remove(); location.hash = x.hash; };
    inp.oninput = () => { idx = 0; draw(); };
    inp.onkeydown = e => {
      if (e.key === 'ArrowDown') { idx = Math.min(idx + 1, list.length - 1); draw(); e.preventDefault(); }
      if (e.key === 'ArrowUp') { idx = Math.max(idx - 1, 0); draw(); e.preventDefault(); }
      if (e.key === 'Enter') pick(idx);
      if (e.key === 'Escape') bg.remove();
    };
    ul.onclick = e => { const li = e.target.closest('[data-i]'); if (li) pick(+li.dataset.i); };
    bg.onclick = e => { if (e.target === bg) bg.remove(); };
    document.body.appendChild(bg);
    PS.localizeDom?.(bg);
    draw();
    inp.focus();
  };

  // Tooltip & 快捷键
  document.addEventListener('mousemove', e => {
    const t = e.target.closest?.('[data-tip]');
    const el = document.getElementById('tip');
    if (!el) return;
    if (!t) { el.style.display = 'none'; return; }
    el.textContent = t.dataset.tip;
    el.style.display = 'block';
    el.style.left = Math.max(8, Math.min(window.innerWidth - el.offsetWidth - 14, e.clientX + 14)) + 'px';
    el.style.top = Math.max(8, Math.min(window.innerHeight - el.offsetHeight - 14, e.clientY + 14)) + 'px';
  });
  document.addEventListener('keydown', e => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); PS.cmdk(); }
  });

  // 桌面版只接收 Windows 文件选择器返回的本机路径，浏览器模式可手动粘贴。
  PS.canPickPath = () => !!window.pywebview?.api?.pick_path;
  PS.pickNativePath = async function ({ mode = 'file', exts = [] } = {}) {
    try {
      if (!PS.canPickPath()) throw new Error('请从文件资源管理器复制路径并粘贴。');
      const result = await window.pywebview.api.pick_path(mode, exts);
      return (Array.isArray(result) ? result[0] : result) || '';
    } catch (err) {
      PS.toast(err.message || '无法打开文件选择器，请手动粘贴路径。', 'warn');
      return '';
    }
  };
  PS.dataDir = '';
  PS.dataPath = (relative = '') => {
    const base = PS.dataDir || '%LOCALAPPDATA%/YingXuStudio';
    if (!relative) return base;
    const sep = base.includes('\\') ? '\\' : '/';
    return base.replace(/[\\/]+$/, '') + sep + relative.replace(/[\\/]/g, sep);
  };
  PS.cleanPath = value => String(value || '').trim().replace(/^"([^"]+)"$/, '$1');
  PS.isMediaPath = value => typeof value === 'string' && /[\\/]/.test(value);

  // 物理弹性滑块定位（不销毁顶栏 DOM，切 Tab 丝滑弹过去）
  function moveThumb(bar, thumb, selector, instant = false) {
    if (!bar || !thumb) return;
    const target = bar.querySelector(selector);
    if (!target) {
      thumb.classList.remove('ready');
      return;
    }
    if (instant) thumb.classList.add('no-anim');
    else thumb.classList.remove('no-anim');
    thumb.style.transform = `translateX(${target.offsetLeft}px)`;
    thumb.style.width = `${target.offsetWidth}px`;
    thumb.classList.add('ready');
    if (instant) {
      void thumb.offsetWidth;
      thumb.classList.remove('no-anim');
    }
  }

  let chromeMounted = false;
  let lastWsKey = '';

  PS.rebuildChrome = function () {
    chromeMounted = false;
    lastWsKey = '';
  };

  function ensureChrome() {
    if (chromeMounted && document.getElementById('chromeTop')) return;
    chromeMounted = true;
    document.getElementById('app').innerHTML = `
      <div class="app">
        <header class="top-dock" id="chromeTop">
          <div class="top-dock-row">
            <div class="top-left">
              <a class="lg-brand lg-island" href="#dashboard" title="映序工坊 · Windows 创作工作台">
                <img class="brand-mark" src="/img/yingxu.svg" alt="">
                <b>映序工坊</b>
              </a>
            </div>

            <nav class="top-center" aria-label="主工作台">
              <div class="lg-pill" id="mainPill" role="tablist">
                <span class="lg-thumb" id="mainThumb" aria-hidden="true"></span>
                ${WS_LIST.map(w => `<button type="button" class="lg-tab" role="tab" data-ws="${w.key}">
                  ${PS.icon(w.icon)}<span>${w.name}</span><span class="tab-dot" data-badge="${w.key}" hidden></span>
                </button>`).join('')}
              </div>
            </nav>

            <div class="top-right">
              <button type="button" class="lg-btn lg-island circ" id="cmdkBtn" title="搜索页面和选题 (Ctrl+K)" aria-label="搜索">${PS.icon('search')}</button>
              <button type="button" class="lg-btn lg-island circ" id="soundQuickBtn" title="点击微音效开关" aria-label="点击微音效开关"></button>
              <button type="button" class="lg-btn lg-island" id="langQuickBtn" title="切换界面语言 (中 / EN)" aria-label="切换界面语言 (中 / EN)" style="font-size:12px;font-weight:700;padding:0 11px;min-width:38px;justify-content:center">${PS.lang === 'en' ? '中文' : 'EN'}</button>
              <button type="button" class="lg-btn lg-island circ" id="themeQuickBtn" title="切换深浅色外观" aria-label="切换深浅色"><svg class="i" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32 1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32 1.41-1.41"/></svg></button>
              <a class="lg-btn lg-island" id="sysNavBtn" href="#settings" title="系统 · 守护进程 / 12 平台体检 / 集成">
                <span class="dot live" id="sysDot"></span><span class="lbl">系统</span>
              </a>
              <div class="rel" id="moreHost">
                <button type="button" class="lg-btn lg-island circ rel" id="moreMenuBtn" title="更多模块、通知与深浅色" aria-label="更多">
                  ${PS.icon('menu')}<span class="badge" id="bellBadge" hidden></span>
                </button>
              </div>
            </div>
          </div>
          <div class="sub-dock" id="subDock"></div>
        </header>

        <div class="main">
          <main class="page" id="main"></main>
        </div>
      </div>
    `;

    document.querySelectorAll('#mainPill [data-ws]').forEach(btn => {
      btn.onclick = () => {
        const w = WS_LIST.find(x => x.key === btn.dataset.ws);
        if (!w) return;
        // 立刻触发滑块弹性移动，不等路由重绘
        document.querySelectorAll('#mainPill .lg-tab').forEach(el => el.classList.toggle('on', el === btn));
        moveThumb(document.getElementById('mainPill'), document.getElementById('mainThumb'), '.lg-tab.on', false);
        location.hash = w.def;
      };
    });
    document.getElementById('cmdkBtn').onclick = () => PS.cmdk();
    document.getElementById('soundQuickBtn').onclick = () => PS.fx?.toggle();
    PS.fx?.syncToggleBtn();
    document.getElementById('langQuickBtn').onclick = () => PS.toggleLang?.();
    document.getElementById('themeQuickBtn').onclick = () => PS.toggleTheme();
    document.getElementById('moreMenuBtn').onclick = e => {
      e.stopPropagation();
      const host = document.getElementById('moreHost');
      if (host.querySelector('.lg-menu')) return host.querySelector('.lg-menu').remove();
      const m = PS.S.settings.modules;
      const unread = PS.S.notifications.filter(n => !n.read).length;
      const onlineN = PS.activePlats().filter(p => PS.S.platformStatus[p]?.state === 'ok').length;
      const activeN = PS.activePlats().length;
      host.insertAdjacentHTML('beforeend', `<div class="lg-menu" role="menu">
        <div class="rp-lbl">系统与创作者中枢</div>
        <a href="#settings">${PS.icon('sliders', 'sm')}系统与体检 <span class="sub" style="margin-left:auto;font-size:11px">${onlineN}/${activeN}</span></a>
        <a href="#position">${PS.icon('star', 'sm')}我的定位</a>
        <a href="#clients">${PS.icon('users', 'sm')}咨询客户 ${(PS.S.clients || []).length ? `<span class="sub" style="margin-left:auto;font-size:11px">${PS.S.clients.length}</span>` : ''}</a>
        <a href="#site">${PS.icon('globe', 'sm')}个人网站</a>
        <a href="#kb">${PS.icon('book', 'sm')}知识库（Obsidian）</a>
        <a href="#materials">${PS.icon('layers', 'sm')}视觉素材库</a>
        <a href="#releases">${PS.icon('spark', 'sm')}关于映序工坊 <span class="pill accent" style="margin-left:auto">v0.7.0</span></a>
        <button type="button" id="openNotifBtn">${PS.icon('bell', 'sm')}通知中心 ${unread ? `<span class="pill warn" style="margin-left:auto">${unread}</span>` : ''}</button>
        <div class="rp-sep"></div>
        <button type="button" id="langToggleMenu">🌐 ${PS.lang === 'en' ? '切换为简体中文' : 'Switch to English'}</button>
        <button type="button" id="themeToggleMenu">◐ 切换深浅外观</button>
      </div>`);
      PS.localizeDom?.(host);
      host.querySelector('#langToggleMenu').onclick = () => { host.querySelector('.lg-menu')?.remove(); PS.toggleLang?.(); };
      host.querySelector('#themeToggleMenu').onclick = () => { host.querySelector('.lg-menu')?.remove(); PS.toggleTheme(); };
      host.querySelector('#openNotifBtn').onclick = () => {
        host.querySelector('.lg-menu')?.remove();
        PS.modal({
          title: '通知中心',
          body: `<div class="stack tight">${PS.S.notifications.map(n => `<a class="pop-item ${n.read ? '' : 'unread'}" style="border-radius:10px;border:1px solid var(--line-soft)" href="${n.link === '#publish' ? '#pub-confirm' : n.link}" data-close>
            ${PS.icon(n.kind === 'good' ? 'check' : 'alert')}
            <div><div>${PS.esc(n.title)}</div><small>${PS.esc(n.time)}</small></div>
          </a>`).join('')}</div>`,
          foot: `<button class="btn" id="markAllRead">全部已读</button><button class="btn primary" data-close>关闭</button>`,
          onOpen(mb, close) {
            mb.querySelector('#markAllRead').onclick = () => {
              PS.S.notifications.forEach(n => (n.read = true));
              PS.save();
              updateChromeBadges();
              close();
            };
          },
        });
      };
    };

    window.addEventListener('resize', () => {
      moveThumb(document.getElementById('mainPill'), document.getElementById('mainThumb'), '.lg-tab.on', true);
      moveThumb(document.getElementById('subBar'), document.getElementById('subThumb'), '.lg-subtab.on', true);
    });
  }

  function updateChromeBadges() {
    const waitN = countAwaitingUser();
    const pubBadge = document.querySelector('#mainPill [data-badge="publish"]');
    if (pubBadge) {
      pubBadge.hidden = !waitN;
      pubBadge.textContent = waitN ? String(waitN) : '';
    }
    const unread = (PS.S.notifications || []).filter(n => !n.read).length;
    const bellBadge = document.getElementById('bellBadge');
    if (bellBadge) {
      bellBadge.hidden = !unread;
      bellBadge.textContent = unread ? String(unread) : '';
    }
    const sysDot = document.getElementById('sysDot');
    if (sysDot) sysDot.className = `dot ${PS.backendOnline === false ? 'bad' : (PS.S.daemon.running ? 'live' : 'bad')}`;
  }

  function syncTopNav(ws, active) {
    const mainPill = document.getElementById('mainPill');
    const mainThumb = document.getElementById('mainThumb');
    const firstRender = !mainThumb.classList.contains('ready');
    mainPill.querySelectorAll('.lg-tab').forEach(el => {
      const isOn = el.dataset.ws === ws;
      el.classList.toggle('on', isOn);
      el.setAttribute('aria-selected', isOn ? 'true' : 'false');
    });
    document.getElementById('sysNavBtn')?.classList.toggle('on', ['settings', 'position', 'clients', 'site', 'kb', 'releases'].includes(active));
    document.getElementById('moreMenuBtn')?.classList.toggle('on', false);
    updateChromeBadges();
    requestAnimationFrame(() => moveThumb(mainPill, mainThumb, '.lg-tab.on', firstRender));

    // Row 2 二级毛玻璃分段栏（同工作台内保持 DOM，切换子页签同样有弹性滑动！）
    const subDock = document.getElementById('subDock');
    const subs = subTabsFor(ws, active);
    if (!subs.length) {
      subDock.innerHTML = '';
      lastWsKey = ws;
      return;
    }
    const sameWs = lastWsKey === ws && document.getElementById('subBar');
    if (sameWs) {
      const subBar = document.getElementById('subBar');
      subBar.querySelectorAll('.lg-subtab').forEach(el => {
        const meta = subs.find(s => s.id === el.dataset.subid);
        el.classList.toggle('on', !!meta?.on);
      });
      requestAnimationFrame(() => moveThumb(subBar, document.getElementById('subThumb'), '.lg-subtab.on', false));
    } else {
      subDock.innerHTML = `<div class="lg-subbar" id="subBar" role="tablist">
        <span class="lg-sub-thumb" id="subThumb" aria-hidden="true"></span>
        ${subs.map(s => `<a class="lg-subtab ${s.on ? 'on' : ''}" data-subid="${s.id}" href="${s.href}">
          <span>${PS.esc(s.label)}</span>${s.count ? `<span class="scnt ${s.hot ? 'hot' : ''}">${PS.esc(s.count)}</span>` : ''}
        </a>`).join('')}
      </div>`;
      PS.localizeDom?.(subDock);
      requestAnimationFrame(() => moveThumb(document.getElementById('subBar'), document.getElementById('subThumb'), '.lg-subtab.on', true));
    }
    lastWsKey = ws;
  }

  // 主外框 Shell（widthMode: '' | 'mid' | 'narrow'）
  let mainObs = null;
  PS.shell = function (active, crumbs, inner, widthMode = '') {
    ensureChrome();
    PS.localizeDom?.(document.getElementById('chromeTop'));
    const ws = wsOf(active);
    PS._lastWs = ws;
    syncTopNav(ws, active);
    document.querySelectorAll('.lg-menu,.pop').forEach(p => p.remove());
    const main = document.getElementById('main');
    if (mainObs) { mainObs.disconnect(); mainObs = null; }
    main.className = `page ${widthMode}`.trim();
    const offlineBar = PS.backendOnline === false
      ? `<div class="ps-err-banner danger" style="margin-bottom:14px"><div class="row" style="gap:8px;flex-wrap:wrap"><b>⚠ 本地后端服务未连接</b><span class="sub">当前无法访问本机 FastAPI 服务（${PS.esc(PS.lastSyncError || '请重启映序工坊')}）。所有读取与保存操作暂不可用。</span><span class="grow"></span><button type="button" class="btn s" onclick="PS.syncFromBackend().then(()=>PS.route())">重新连接</button></div></div>`
      : '';
    main.innerHTML = offlineBar + inner;
    PS.localizeDom?.(main);
    if (PS.lang === 'en' && window.MutationObserver) {
      let busy = false;
      mainObs = new MutationObserver(() => {
        if (busy || PS.lang !== 'en') return;
        busy = true;
        PS.localizeDom?.(main);
        busy = false;
      });
      mainObs.observe(main, { childList: true, subtree: true });
    }
    return main;
  };

  document.addEventListener('click', e => {
    document.querySelectorAll('.pop,.lg-menu').forEach(p => { if (!p.parentElement.contains(e.target)) p.remove(); });
  });

  PS.pages = {};
  PS.route = function () {
    const raw = (location.hash || '#dashboard').replace(/^#/, '');
    const [head, sub, arg] = raw.split('/');
    const fn = PS.pages[head] || PS.pages.dashboard;
    fn(sub, arg);
    window.scrollTo(0, 0);
  };
  PS.api = async function (method, url, body) {
    const opts = { method, headers: {} };
    if (body !== undefined) { opts.headers['Content-Type'] = 'application/json'; opts.body = JSON.stringify(body); }
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `请求失败 (${res.status})`);
    return data;
  };

  PS.syncFromBackend = async function () {
    try {
      const b = await PS.api('GET', '/api/bootstrap');
      PS.backendOnline = true;
      PS.dataDir = typeof b.dataDir === 'string' ? b.dataDir.trim() : '';
      PS.S.vaultStatus = b.vaultStatus;
      PS.S.configStatus = b.configStatus || {};
      PS.S.chromeStatus = b.chromeStatus;
      PS.S.agents = b.agents;
      if (b.newsletterIssue) PS._newsletterIssue = b.newsletterIssue;
      if (b.savedDaily) PS._savedDaily = b.savedDaily;
      if (b.devDaily) PS._devDaily = b.devDaily;
      if (b.chromeStatus) {
        PS.S.daemon.chromeOnline = !!b.chromeStatus.online;
        PS.S.daemon.chromePort = b.chromeStatus.port || PS.S.daemon.chromePort;
      }
      if (b.platformStatus) {
        PS.S.platformStatus = { ...PS.S.platformStatus, ...b.platformStatus };
      }
      if (Array.isArray(b.publishEpisodes)) {
        PS.S.publishEpisodes = b.publishEpisodes;
        // 同步最新 SQLite 发布任务状态到总览 episodes（按 episode 号对齐）
        for (const pe of b.publishEpisodes) {
          const hit = PS.S.episodes.find(e => e.episode === pe.episode);
          if (hit) {
            hit.dbId = pe.id;
            hit.videoPath = pe.videoPath;
            hit.publishJson = pe.publishJson;
            hit.preflight = pe.preflight;
            for (const [pid, t] of Object.entries(pe.tasks || {})) {
              hit.tasks[pid] = { ...(hit.tasks[pid] || {}), ...t, m: t.m || hit.tasks[pid]?.m || null };
            }
          }
        }
      }
      if (b.projects) PS.S.projects = b.projects;
      if (b.analytics) PS.S.analytics = b.analytics;
      if (b.lastMetricsAt) PS.S.daemon.lastMetricsAt = b.lastMetricsAt;
      PS.S.liveFollowerPlats = Object.keys(b.followersLive || {});
      if (b.hasLiveFollowers || PS.backendOnline) {
        // 真实后端在线时完全以 SQLite 实测粉丝为准，彻底清零 data.js 残留演示数字（如旧公众号 19,113）
        const cleanFollowers = {};
        for (const pid of PS.PLAT_ORDER) {
          const dayMap = b.followersLive?.[pid];
          cleanFollowers[pid] = (dayMap && Object.keys(dayMap).length) ? { ...dayMap } : {};
        }
        PS.S.followers = cleanFollowers;
      }
      if (b.config) {
        PS.S.settings = { ...PS.S.settings, ...b.config, modules: { ...PS.S.settings.modules, ...(b.config.modules || {}) } };
        PS.S.daemon.chromePort = b.config.chromePort || 19333;
        PS.S.daemon.chromeProfile = b.config.chromeProfile || PS.dataPath('chrome-profile');
        PS.S.daemon.feishuEnabled = !!b.config.feishuEnabled;
        PS.S.daemon.feishuWebhook = b.config.feishuWebhook || '';
        PS.S.daemon.wechatIlinkEnabled = !!b.config.wechatIlinkEnabled;
      }
      if (b.vault) {
        if (b.vault.newsletter?.length) PS.S.sources.newsletter = b.vault.newsletter;
        if (b.vault.saved?.length) PS.S.sources.saved = b.vault.saved;
        if (b.vault.writing?.length) PS.S.obsidianNotes = b.vault.writing;
        if (b.vault.kline?.length) PS.S.sources.klineNotes = b.vault.kline;
      }
      if (Array.isArray(b.topics)) {
        PS.S.topics = b.topics;
        const aliveTopics = b.topics.filter(t => !t.trash);
        const kept = PS.S.activeTopicId ? aliveTopics.find(t => t.id === PS.S.activeTopicId) : null;
        const activeTopic = kept || aliveTopics.find(t => !t.final_at) || aliveTopics[0] || null;
        if (activeTopic) {
          PS.S.activeTopicId = activeTopic.id;
          PS.S.script.id = activeTopic.id;
          PS.S.script.title = activeTopic.title || '';
          PS.S.script.body = activeTopic.body || '';
          PS.S.script.audit = (activeTopic.audit && Array.isArray(activeTopic.audit.revised))
            ? activeTopic.audit
            : { value: '', resonance: '', rhythm: '', revised: [] };
        } else {
          PS.S.activeTopicId = null;
          PS.S.script.id = null;
          PS.S.script.title = '';
          PS.S.script.body = '';
          PS.S.script.audit = { value: '', resonance: '', rhythm: '', revised: [] };
        }
      }
      if (b.cutProject) {
        PS.S.cutProject = { ...PS.S.cutProject, ...b.cutProject };
        const curT = PS.S.topics?.find(t => t.id === PS.S.activeTopicId && !t.trash);
        if (curT) {
          PS.S.cutProject.hooks = Array.isArray(curT.hooks) ? [...curT.hooks] : [];
          PS.S.cutProject.pickedHook = curT.picked_hook || 0;
        } else if (!b.cutProject.title) {
          PS.S.cutProject.hooks = [];
          PS.S.cutProject.pickedHook = 0;
        }
      }
      if (b.said) PS.S.said = b.said;
      if (b.clients) PS.S.clients = b.clients;
      if (b.syncState) PS.S.syncState = b.syncState;
      if (b.daemonLogs?.length) PS.S.daemonLogs = b.daemonLogs;
      if (b.positioning && Object.keys(b.positioning).length) PS.S.positioning = b.positioning;
      PS.S.studioPositioning = b.studioPositioning || null;
      if (b.benchmarks) PS.S.benchmarks = b.benchmarks;
      if (b.kb) PS.S.kb = b.kb;
      if (b.materials) PS.S.materials = b.materials;
      if (b.cutEnv) PS.S.cutEnv = b.cutEnv;
      if (b.deps) PS.S.deps = b.deps;
      if (b.lifecycle) PS.S.lifecycle = b.lifecycle;
      if (b.pipeline) PS.S.pipeline = b.pipeline;
      if ('workflowItem' in b) PS.S.workflowItem = b.workflowItem || null;
      if (Array.isArray(b.workflows)) PS.S.workflows = b.workflows;
      if (Array.isArray(b.inbox)) PS.S.inbox = b.inbox;
      if (b.cliAdapters) PS.S.cliAdapters = b.cliAdapters;
      if (b.opsOverview) PS.S.opsOverview = b.opsOverview;
      if (b.proactive) PS.S.proactive = b.proactive;
      PS.S.needsOnboarding = !!b.needsOnboarding;
      PS.lastSyncError = '';
      PS.save();
    } catch (e) {
      PS.backendOnline = false;
      PS.lastSyncError = e?.message || '无法连接本机后端';
    }
  };

  PS.setActivePubEp = function (id) {
    if (id) PS.S.activePubEpId = id;
  };

  PS.configWarning = function (id = 'configWarning') {
    const warning = PS.S.configStatus?.warning;
    return warning ? `<div id="${id}" role="alert" class="callout-warm" style="overflow-wrap:anywhere">${PS.esc(warning)}</div>` : '';
  };

  PS.transcriptionHint = function (env = PS.S.cutEnv || {}) {
    if (env.ffmpeg === false) return '未检测到 FFmpeg 和 ffprobe，请先安装完整工具后再导入和渲染。';
    if (env.transcribe === '') return '尚未安装转写引擎。可直接导入 SRT 字幕，或在系统设置中检查本机依赖。';
    if (env.modelReady === true) return '已检测到本地语音模型，可以离线转写。已有 SRT 字幕可直接导入。';
    return (env.modelReady === false ? '未检测到本地语音模型。' : '尚未确认本机是否有语音模型。') +
      '首次转写可能需要联网下载模型。要全程离线，可直接导入 SRT 字幕。';
  };

  PS.openOnboarding = function (initialStep = 1) {
    let step = initialStep; // 平台、AI 工具、对标账号、本机环境
    const selected = new Set(PS.activePlats());
    let pickedAi = PS.S.settings.aiBackend || 'gemini-api';
    let pickedCutAi = PS.S.settings.cutAgentBackend || 'inherit';
    let allowExec = !!PS.S.settings.cutAgentAllowExec;
    let depsState = PS.S.deps || null;
    let depJob = null;
    let depTimer = null;

    const corePlats = PS.PLAT_ORDER.filter(p => !['tiktok', 'instagram', 'threads', 'linkedin', 'meta'].includes(p));
    const globalPlats = PS.PLAT_ORDER.filter(p => ['tiktok', 'instagram', 'threads', 'linkedin', 'meta'].includes(p));
    const PRESETS = {
      cn4: ['douyin', 'xhs', 'bilibili', 'channels'],
      cn5: ['douyin', 'xhs', 'bilibili', 'channels', 'wechat'],
      mix7: ['douyin', 'xhs', 'bilibili', 'channels', 'youtube', 'x', 'wechat'],
      global5: ['youtube', 'x', 'tiktok', 'instagram', 'linkedin'],
      all12: [...PS.PLAT_ORDER],
      none: [],
    };
    const agents = PS.S.agents || {};

    const renderGrid = list => list.map(pid => {
      const p = PS.PLATFORMS[pid];
      const on = selected.has(pid);
      return `<button type="button" data-ob-plat="${pid}" aria-pressed="${on}" class="row" style="text-align:left;padding:9px 11px;border-radius:10px;border:1.5px solid ${on ? 'var(--accent)' : 'var(--line)'};background:${on ? 'color-mix(in srgb,var(--accent-soft) 45%,var(--surface))' : 'var(--surface)'};cursor:pointer;gap:8px;width:100%;transition:all .15s">
        ${PS.plogo(pid, 20)}
        <span class="min0 grow" style="display:flex;flex-direction:column;gap:1px">
          <b style="font-size:12.5px;color:var(--ink)">${PS.esc(p.name)}</b>
          <span class="sub" style="font-size:10.5px">${p.mode === 'manual' ? '只填不发' : '核对后发'}</span>
        </span>
        <span class="pill ${on ? 'accent' : ''}" style="font-size:10.5px;padding:1px 6px">${on ? '✓ 已选' : '未选'}</span>
      </button>`;
    }).join('');

    const existingUrls = new Set((PS.S.benchmarks?.tracked || []).map(x => x.url));
    const obBenchmarks = [];

    const stepBody = () => {
      const stepper = `<div class="row" style="gap:6px;margin-bottom:10px;flex-wrap:wrap">
        ${[
          [1, '01　发布平台'],
          [2, '02　AI 工具'],
          [3, '03　对标账号'],
          [4, '04　本机环境'],
        ].map(([n, lab]) => `<button type="button" data-ob-step="${n}" aria-current="${step === n ? 'step' : 'false'}" class="btn s ${step === n ? 'primary' : ''}">${lab}</button>`).join('')}
      </div>`;

      if (step === 1) {
        return `${stepper}
        <div class="callout-warm" style="font-size:13px;line-height:1.6">
          <b>你通常在哪些平台发布作品？</b><br>
          仅在工作台显示选中的平台。此步不会登录或发布内容，之后可以在「系统」中更改。
        </div>
        <div class="row" style="gap:6px;flex-wrap:wrap">
          <span class="sub" style="font-size:12px;font-weight:600">常用组合</span>
          <button type="button" class="btn s" data-ob-preset="cn4">国内 4 家</button>
          <button type="button" class="btn s" data-ob-preset="cn5">国内 5 家</button>
          <button type="button" class="btn s" data-ob-preset="mix7">国内外 7 家</button>
          <button type="button" class="btn s" data-ob-preset="global5">海外 5 家</button>
          <button type="button" class="btn s" data-ob-preset="all12">全部 12 家</button>
          <button type="button" class="btn primary s" data-ob-preset="none" title="保存零个平台并进入原片导入页">仅本地创作，直接导入</button>
        </div>
        <div class="stack tight">
          <div class="row"><b style="font-size:13px">中文与主流平台（7 家）</b><span class="grow"></span><span class="pill accent" id="obCount">已选 ${selected.size} / ${PS.PLAT_ORDER.length} 个平台</span></div>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px">${renderGrid(corePlats)}</div>
        </div>
        <div class="stack tight">
          <b style="font-size:13px">海外扩展平台（5 家）</b>
          <div style="display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));gap:8px">${renderGrid(globalPlats)}</div>
        </div>`;
      }

      if (step === 2) {
        return `${stepper}
        <div class="callout-warm" style="font-size:13px;line-height:1.6">
          <b>按需选择 AI 工具，也可跳过。</b><br>
          本地转写与粗剪无需外部 AI。勾号表示已检测到工具，使用外部模型可能发送稿件或素材，并消耗额度。
        </div>
        <div class="card stack tight" style="background:var(--sunk);border:0">
          <b style="font-size:13.5px">① 写稿 & 选题 Agent（拆解、写稿、审稿、中→英适配）</b>
          <div class="seg" style="flex-wrap:wrap">
            ${[
              ['gemini-api', 'Gemini API'],
              ['agy', 'Antigravity'],
              ['gemini', 'Gemini CLI'],
              ['claude', 'Claude Code'],
              ['codex', 'Codex'],
              ['api', '可选 API'],
            ].map(([id, lab]) => `<button type="button" class="${pickedAi === id ? 'on' : ''}" data-ob-ai="${id}">${lab}${agents[id]?.installed ? ' ✓' : ''}</button>`).join('')}
          </div>
        </div>
        <div class="card stack tight" style="background:var(--sunk);border:0">
          <b style="font-size:13.5px">② 全能剪辑 & 封面 Agent（动效精剪、B-roll、3 比例封面）</b>
          <div class="seg" style="flex-wrap:wrap">
            ${[
              ['inherit', '跟随写稿 Agent'],
              ['claude', 'Claude Code'],
              ['codex', 'Codex'],
              ['gemini', 'Gemini CLI'],
              ['agy', 'Antigravity'],
              ['custom', '自定义命令'],
            ].map(([id, lab]) => `<button type="button" class="${pickedCutAi === id ? 'on' : ''}" data-ob-cutai="${id}">${lab}${agents[id]?.installed ? ' ✓' : ''}</button>`).join('')}
          </div>
          <label class="row" style="gap:9px;margin-top:8px;padding:10px 12px;border-radius:10px;background:var(--surface);border:1px solid var(--line);cursor:pointer;font-size:13px">
            <input type="checkbox" id="obAllowExec" ${allowExec ? 'checked' : ''} style="accent-color:var(--accent);width:16px;height:16px">
            <span><b>允许剪辑 Agent 在视频工程目录内读写文件并执行本地剪辑/封面脚本</b><br><span class="sub" style="font-size:11.5px">仅在信任所选工具和脚本时开启。外部工具的权限取决于其自身配置。</span></span>
          </label>
        </div>`;
      }

      if (step === 3) {
        return `${stepper}
        <div class="callout-warm" style="font-size:13px;line-height:1.6">
          <b>添加想要持续关注的创作者，也可以跳过。</b><br>
          直接粘贴抖音 / 小红书 / B 站 / YouTube / X 的<b>主页链接、手机分享文案，或任意一条视频链接</b>，会自动反查作者主页（也可以稍后在「对标爆款库」里随时增删）。
        </div>
        <div class="card stack tight" style="background:var(--sunk);border:0">
          <div class="row" style="gap:8px;flex-wrap:wrap;align-items:flex-end">
            <div class="grow" style="min-width:220px">
              <label class="sub" style="display:block;font-size:11.5px;margin-bottom:3px">主页链接 / 分享口令 / 单条视频链接</label>
              <input type="text" id="obBmInput" placeholder="https://www.douyin.com/video/... 或主页链接 / @handle">
            </div>
            <div style="min-width:110px">
              <label class="sub" style="display:block;font-size:11.5px;margin-bottom:3px">角色</label>
              <select id="obBmKind"><option value="benchmark">对标账号</option><option value="teacher">老师账号</option></select>
            </div>
            <button type="button" class="btn primary s" id="obBmAdd" style="height:36px">+ 识别并添加</button>
          </div>
          <div id="obBmMsg" class="sub" style="font-size:12px"></div>
          ${obBenchmarks.length ? `<div class="stack tight" style="margin-top:6px">
            <b style="font-size:12.5px">已添加（${obBenchmarks.length} 个）：</b>
            <div class="row" style="gap:6px;flex-wrap:wrap">
              ${obBenchmarks.map((b, i) => `<span class="pill" style="display:inline-flex;align-items:center;gap:5px;padding:3px 9px">
                ${PS.plogo(b.platform || 'douyin', 13)}
                ${b.kind === 'teacher' ? '<span style="font-size:10px;color:var(--accent);font-weight:700">老师</span>' : ''}
                <b>${PS.esc(b.name || b.url)}</b>
                <button type="button" class="link-muted" data-ob-bmdel="${i}" style="font-size:11px">×</button>
              </span>`).join('')}
            </div>
          </div>` : '<div class="sub" style="font-size:12px;padding:4px 0">暂未添加对标账号（可现在贴 1~3 个，或先点下一步跳过）。</div>'}
        </div>`;
      }

      const items = depsState?.items || [];
      const missingN = (depsState?.missingInstallable || []).length;
      return `${stepper}
      <div class="callout-warm" style="font-size:13px;line-height:1.6">
        <b>检查 Windows 上可用的工具。</b><br>
        ${PS.esc(PS.transcriptionHint())}
      </div>
      <div class="card stack tight" style="background:var(--sunk);border:0">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <b style="font-size:13.5px">本机核心依赖体检</b>
          <span class="grow"></span>
          <button type="button" class="btn s" id="obRecheckDeps">重新检测</button>
          ${missingN ? `<button type="button" class="btn primary s" id="obInstallDeps" ${depJob?.state === 'running' ? 'disabled' : ''}>安装 ${missingN} 项依赖</button>` : (items.length && items.every(it => it.installed) ? '<span class="pill good">全部就绪</span>' : '')}
        </div>
        ${items.length ? items.map(it => `<div class="row" style="padding:8px 10px;border-radius:9px;background:var(--surface);border:1px solid var(--line-soft);gap:10px">
          <div class="min0 grow">
            <div class="row" style="gap:6px"><b style="font-size:13px">${PS.esc(it.name)}</b>${it.required ? '' : '<span class="pill" style="font-size:10px;padding:0 5px">可选</span>'}</div>
            <div class="sub" style="font-size:11.5px">${PS.esc(it.id === 'whisper' ? '本地语音转写引擎，模型文件需另行检测' : it.role)}</div>
          </div>
          ${it.installed
            ? '<span class="pill good">✓ 已安装</span>'
            : `<span class="pill wait">缺失 · <code class="mono">${PS.esc(it.hint)}</code></span>`}
        </div>`).join('') : '<div class="sub" style="padding:12px">正在体检本机依赖…</div>'}
        ${depJob ? `<div class="stack tight" style="margin-top:8px">
          <div class="row"><span class="pill ${depJob.state === 'done' ? 'good' : depJob.state === 'failed' ? 'warn' : 'accent'}">${depJob.state === 'running' ? '正在安装依赖…' : depJob.state === 'done' ? '安装完成 ✓' : '安装出错'}</span></div>
          <pre class="codebox" style="max-height:150px;font-size:11.5px">${PS.esc((depJob.logs || []).join('\n'))}</pre>
        </div>` : ''}
      </div>`;
    };

    PS.modal({
      title: '映序工坊 · 工作台设置',
      wide: true,
      body: `${PS.configWarning('obConfigWarning')}<div class="stack" id="obBodyHost">${stepBody()}</div>`,
      foot: `<button class="btn" id="obSkip">跳过设置</button><span class="grow"></span><button class="btn" id="obPrev" style="display:none">上一步</button><button class="btn primary" id="obNext">下一步 · AI 工具</button>`,
      onOpen(mb, close) {
        const stopDepPoll = () => { if (depTimer) { clearInterval(depTimer); depTimer = null; } };
        const fetchDeps = async () => {
          try {
            const [deps, env] = await Promise.all([
              PS.api('GET', '/api/deps'),
              PS.api('GET', '/api/cut/env').catch(() => null),
            ]);
            depsState = deps;
            if (env) PS.S.cutEnv = env;
            PS.S.deps = depsState;
            if (step === 4) render();
          } catch (e) { PS.toast(e.message || '依赖检测失败', 'warn'); }
        };
        if (!depsState || initialStep === 4) fetchDeps();

        let lastRenderedStep;
        const render = () => {
          const host = mb.querySelector('#obBodyHost');
          if (lastRenderedStep !== step) mb.querySelector('.modal-b').scrollTop = 0;
          lastRenderedStep = step;
          if (!host) return;
          host.innerHTML = stepBody();
          const prevBtn = mb.querySelector('#obPrev');
          const nextBtn = mb.querySelector('#obNext');
          prevBtn.style.display = step > 1 ? '' : 'none';
          if (step === 1) nextBtn.textContent = '下一步 · AI 工具';
          else if (step === 2) nextBtn.textContent = '下一步 · 对标账号';
          else if (step === 3) nextBtn.textContent = '下一步 · 本机环境';
          else nextBtn.textContent = selected.size ? `完成配置，进入工作台（已选 ${selected.size} 平台）` : '完成配置，进入工作台';

          host.querySelectorAll('[data-ob-step]').forEach(b => b.onclick = () => {
            step = +b.dataset.obStep;
            if (step === 4 && !depsState) fetchDeps();
            render();
          });
          host.querySelector('#obBmAdd')?.addEventListener('click', async e => {
            const btn = e.currentTarget;
            const raw = (host.querySelector('#obBmInput')?.value || '').trim();
            const kind = host.querySelector('#obBmKind')?.value || 'benchmark';
            const msg = host.querySelector('#obBmMsg');
            if (!raw) return PS.toast('请先粘贴主页或视频链接', 'warn');
            btn.disabled = true; btn.textContent = '识别中…';
            if (msg) msg.textContent = '正在识别作者 Profile…';
            try {
              const r = await PS.api('POST', '/api/benchmarks/accounts/resolve', { input: raw });
              if (existingUrls.has(r.url) || obBenchmarks.some(x => x.url === r.url)) {
                btn.disabled = false;
                btn.textContent = '+ 识别并添加';
                if (msg) msg.textContent = '该账号已添加。';
                return;
              }
              obBenchmarks.push({
                  name: r.name || r.externalId || '对标账号',
                  platform: r.platform || 'douyin',
                  url: r.url,
                  kind,
                  followers: r.followers || 0,
              });
              PS.toast(`已识别${r.fromVideo ? '（来自视频）' : ''}：${r.name || r.url} ✓`, 'good');
              render();
            } catch (err) {
              btn.disabled = false; btn.textContent = '+ 识别并添加';
              if (msg) msg.innerHTML = `<span style="color:var(--warn)">${PS.esc(err.message || '识别失败')}</span>`;
            }
          });
          host.querySelectorAll('[data-ob-bmdel]').forEach(b => b.onclick = () => {
            obBenchmarks.splice(+b.dataset.obBmdel, 1);
            render();
          });
          host.querySelectorAll('[data-ob-plat]').forEach(btn => btn.onclick = () => {
            const pid = btn.dataset.obPlat;
            if (selected.has(pid)) selected.delete(pid); else selected.add(pid);
            render();
          });
          host.querySelectorAll('[data-ob-preset]').forEach(btn => btn.onclick = () => {
            if (btn.dataset.obPreset === 'none') return complete(btn, true);
            selected.clear();
            for (const p of (PRESETS[btn.dataset.obPreset] || [])) selected.add(p);
            render();
          });
          host.querySelectorAll('[data-ob-ai]').forEach(btn => btn.onclick = () => { pickedAi = btn.dataset.obAi; render(); });
          host.querySelectorAll('[data-ob-cutai]').forEach(btn => btn.onclick = () => { pickedCutAi = btn.dataset.obCutai; render(); });
          host.querySelector('#obAllowExec')?.addEventListener('change', e => { allowExec = !!e.target.checked; });
          host.querySelector('#obRecheckDeps')?.addEventListener('click', fetchDeps);
          host.querySelector('#obInstallDeps')?.addEventListener('click', async () => {
            try {
              const r = await PS.api('POST', '/api/deps/install', {});
              depJob = r.job;
              render();
              stopDepPoll();
              depTimer = setInterval(async () => {
                try {
                  if (!mb.isConnected) { stopDepPoll(); return; }
                  const st = await PS.api('GET', `/api/cut/jobs/${depJob.id}`);
                  depJob = st;
                  if (st.state !== 'running') {
                    stopDepPoll();
                    await fetchDeps();
                  }
                  render();
                } catch (err) { stopDepPoll(); }
              }, 1100);
            } catch (err) {
              PS.toast(err.message || '安装启动失败', 'warn');
            }
          });
        };

        let saving = false;
        mb.querySelector('#obPrev').onclick = () => { if (step > 1) { step--; render(); } };
        mb.querySelector('#obSkip').onclick = async () => {
          if (saving) return;
          saving = true;
          stopDepPoll();
          try {
            await PS.api('PUT', '/api/settings', { onboardingDone: true });
          } catch (err) {
            saving = false;
            PS.toast(err.message || '未能保存设置', 'warn');
            return;
          }
          PS.S.needsOnboarding = false;
          PS.S.settings.onboardingDone = true;
          PS.save();
          close();
        };
        mb.querySelector('#obNext').onclick = async e => {
          if (step < 4) {
            step++;
            if (step === 4) fetchDeps();
            render();
            return;
          }
          return complete(e.currentTarget, false);
        };
        const complete = async (btn, localOnly) => {
          if (saving) return;
          saving = true;
          stopDepPoll();
          btn.disabled = true;
          btn.textContent = '正在保存配置…';
          try {
            const r = await PS.api('POST', '/api/onboarding/complete', localOnly ? { platforms: [], localOnly: true } : {
              platforms: [...selected],
              aiBackend: pickedAi,
              ...(pickedAi === PS.S.settings.aiBackend ? {} : { aiModel: '' }),
              cutAgentBackend: pickedCutAi,
              cutAgentAllowExec: allowExec,
              benchmarks: obBenchmarks.filter(b => !existingUrls.has(b.url)),
            });
            if (r.platformStatus) PS.S.platformStatus = { ...PS.S.platformStatus, ...r.platformStatus };
            if (r.config) PS.S.settings = { ...PS.S.settings, ...r.config };
            if (r.benchmarks) PS.S.benchmarks = r.benchmarks;
            if (r.daemonLogs) PS.S.daemonLogs = r.daemonLogs;
            PS.S.needsOnboarding = false;
            PS.save();
            close();
            if (localOnly) {
              PS.toast('已停用所有发布平台，可随时在系统设置中启用。', 'good');
              if (location.hash === '#cut/import') PS.route();
              else location.hash = '#cut/import';
            } else {
              PS.toast(`已保存 ${r.enabled?.length ?? selected.size} 个平台${r.benchmarksAdded ? ` · ${r.benchmarksAdded} 个对标账号` : ''}`, 'good');
              PS.route();
            }
          } catch (err) {
            saving = false;
            PS.toast(err.message || '保存失败', 'warn');
            btn.disabled = false;
            render();
          }
        };
        render();
      },
    });
  };

  // SSE Live Canvas 实时事件联动（外部 Agent 通过 MCP 操作时，桌面面板自动刷新并切到预览）
  PS.liveConnected = false;
  let liveES = null;
  PS.connectLiveEvents = function () {
    if (liveES || typeof EventSource === 'undefined' || location.search.includes('nosse=1')) return;
    try {
      liveES = new EventSource('/api/events');
      liveES.addEventListener('hello', () => { PS.liveConnected = true; });
      const onAgentEvent = async e => {
        let ev = {};
        try { ev = JSON.parse(e.data || '{}'); } catch (_) {}
        if (ev.episodeId) PS.setActivePubEp(ev.episodeId);
        await PS.syncFromBackend();
        if (ev.toast) PS.toast(`🤖 ${ev.toast}`, 'good');
        const activeEl = document.activeElement;
        const isTyping = activeEl && ['INPUT', 'TEXTAREA'].includes(activeEl.tagName);
        if (ev.autoFocus && ev.route && !isTyping && location.hash !== ev.route) {
          location.hash = ev.route;
        } else if (!isTyping) {
          PS.route();
        }
      };
      ['item_started', 'titles_ready', 'decisions_applied', 'editroom_handoff', 'package_ready', 'publish_ready', 'stage_changed', 'inbox_updated'].forEach(t => {
        liveES.addEventListener(t, onAgentEvent);
      });
      liveES.onerror = () => { PS.liveConnected = false; };
    } catch (_) {}
  };

  PS.boot = async function () {
    window.addEventListener('pagehide', () => { liveES?.close(); liveES = null; });
    window.addEventListener('pageshow', event => { if (event.persisted) PS.connectLiveEvents(); });
    window.addEventListener('hashchange', PS.route);
    if (!location.hash || location.hash === '#home') history.replaceState(null, '', '#dashboard');
    await PS.syncFromBackend();
    PS.route();
    PS.connectLiveEvents();
    if (PS.S.needsOnboarding) {
      setTimeout(() => PS.openOnboarding(), 180);
    }
  };
})();
