/* 首页（对齐线上版极简留白） + 复盘工作台 · 运营大屏 */
(function () {
  'use strict';
  const PS = window.PS;

  function epTotals(ep) {
    let views = 0, inter = 0, pub = 0, total = 0, todo = 0;
    for (const [p, t] of Object.entries(ep.tasks || {})) {
      if (PS.S.platformStatus[p]?.disabled) continue;
      total++;
      if (t.state === 'published') pub++;
      if (t.state === 'awaiting_user') todo++;
      if (t.m) {
        views += t.m.views || 0;
        inter += (t.m.likes || 0) + (t.m.comments || 0) + (t.m.favorites || 0) + (t.m.shares || 0);
      }
    }
    return { views, inter, pub, total, todo };
  }

  // ==================== 首页入口统一并入「中控」（#dashboard） ====================
  PS.pages.home = function () {
    return PS.pages.dashboard();
  };

  function openQuickImportModal() {
    PS.modal({
      title: '导入素材或草稿',
      body: `<div class="stack">
        <div class="row card">
          <div class="grow"><b>本机视频和字幕</b><div class="sub">支持 MP4、MOV、MKV、M4V 和 SRT 字幕。</div></div>
          <a class="btn" href="#cut/import" data-close>前往导入</a>
        </div>
        <label for="mPasteTxt">也可以粘贴文字，新建一篇口播稿</label>
        <textarea id="mPasteTxt" rows="6" placeholder="第一行将作为标题，正文会完整保留。"></textarea>
      </div>`,
      foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="mPasteGo">保存并写稿</button>`,
      onOpen(mb, close) {
        const btn = mb.querySelector('#mPasteGo');
        btn.onclick = async () => {
          const body = mb.querySelector('#mPasteTxt').value.trim();
          if (!body) return PS.toast('请先粘贴草稿。', 'warn');
          btn.disabled = true;
          try {
            const title = body.split(/\r?\n/)[0].slice(0, 48);
            const topic = await PS.api('POST', '/api/topics', { title, body, source_ref: '导入草稿' });
            PS.S.topics.unshift(topic);
            PS.selectTopicForWrite(topic.id);
            close();
            location.hash = `#write/${topic.id}`;
          } catch (err) {
            PS.toast(err.message || '无法保存草稿', 'warn');
            btn.disabled = false;
          }
        };
      },
    });
  }

  // ==================== 上来就拍 · 一键全自动（Autopilot）弹窗 ====================
  function openAutopilotModal() {
    let pollTimer = null;
    PS.modal({
      title: '从原片自动制作',
      wide: true,
      body: `<div class="stack" id="apHost">
        <div class="callout-warm" style="font-size:13px;line-height:1.6">
          <b>从原片自动创建发布草稿。</b><br>
          系统会尝试转写、筛选口误、渲染视频并生成标题。需要 FFmpeg、语音模型与已配置的 AI 工具。外部模型可能接收文稿或素材，并消耗额度。
        </div>
        <div>
          <label class="sub" style="display:block;margin-bottom:4px">本机原片路径（.mp4 / .mov）</label>
          <div class="row" style="gap:6px">
            <input type="text" id="apVideoIn" class="mono grow" placeholder="D:/视频/原片.mp4">
            ${PS.canPickPath() ? '<button type="button" class="btn s" id="apPickBtn">选文件…</button>' : ''}
          </div>
        </div>
        <div>
          <label class="sub" style="display:block;margin-bottom:4px">临时主题名（可选，留空自动用文件名并由 AI 用逐字稿重起 6 个爆款标题）</label>
          <input type="text" id="apTitleIn" placeholder="留空也可以，AI 会直接听你的口播起标题">
        </div>
        <div class="row" style="gap:16px;flex-wrap:wrap;font-size:13px">
          <label class="row" style="gap:6px;cursor:pointer"><input type="checkbox" id="apSubs" checked style="accent-color:var(--accent)"> 烧录口播字幕</label>
          <label class="row" style="gap:6px;cursor:pointer"><input type="checkbox" id="apCovers" checked style="accent-color:var(--accent)"> 自动出 3 比例封面</label>
          <label class="row" style="gap:6px;cursor:pointer"><input type="checkbox" id="apLocalize" checked style="accent-color:var(--accent)"> 自动适配各平台中/英文案与标签</label>
        </div>
        <div id="apProgress" hidden class="stack tight">
          <div class="row"><span class="pill accent" id="apStatePill">全自动流水线运行中…</span><span class="grow"></span><a class="btn primary s" id="apGoPack" href="#pub-pack" hidden data-close>去打包页挑标题 & 点发布 ›</a></div>
          <pre class="codebox" id="apLogs" style="max-height:200px;font-size:11.5px"></pre>
        </div>
      </div>`,
      foot: `<button class="btn" data-close id="apCancel">关闭</button><button class="btn primary" id="apRunBtn">开始自动制作</button>`,
      onOpen(mb, close) {
        const stop = () => { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } };
        mb.querySelector('#apCancel')?.addEventListener('click', stop);
        mb.querySelector('#apPickBtn')?.addEventListener('click', async () => {
          const p = await PS.pickNativePath({ mode: 'file', exts: ['mp4', 'mov', 'mkv', 'm4v'] });
          if (p) mb.querySelector('#apVideoIn').value = p;
        });
        mb.querySelector('#apRunBtn').onclick = async e => {
          const vp = PS.cleanPath(mb.querySelector('#apVideoIn').value);
          if (!vp) return PS.toast('请先选择一条本机原片视频', 'warn');
          const btn = e.currentTarget;
          btn.disabled = true; btn.textContent = '全自动运行中…';
          mb.querySelector('#apProgress').hidden = false;
          try {
            const res = await PS.api('POST', '/api/autopilot/from-video', {
              video_path: vp,
              title: mb.querySelector('#apTitleIn').value.trim(),
              burn_subs: !!mb.querySelector('#apSubs').checked,
              generate_covers: !!mb.querySelector('#apCovers').checked,
              localize_copy: !!mb.querySelector('#apLocalize').checked,
            });
            const jobId = res.job.id;
            const logEl = mb.querySelector('#apLogs');
            const pillEl = mb.querySelector('#apStatePill');
            const goEl = mb.querySelector('#apGoPack');
            logEl.textContent = (res.job.logs || []).join('\n');
            stop();
            pollTimer = setInterval(async () => {
              try {
                if (!mb.isConnected) { stop(); return; }
                const st = await PS.api('GET', `/api/cut/jobs/${jobId}`);
                logEl.textContent = (st.logs || []).join('\n');
                logEl.scrollTop = logEl.scrollHeight;
                if (st.state !== 'running') {
                  stop();
                  if (st.state === 'done') {
                    pillEl.className = 'pill good';
                    pillEl.textContent = '自动制作已完成，请核对结果。';
                    if (st.result?.episodeId) PS.setActivePubEp(st.result.episodeId);
                    await PS.syncFromBackend();
                    goEl.hidden = false;
                    btn.textContent = '已完成 ✓';
                    PS.toast('Autopilot 全部完成！点击去打包页挑标题 & 点发布 ✓', 'good');
                  } else {
                    pillEl.className = 'pill warn';
                    pillEl.textContent = `运行失败：${st.error || '请查看日志'}`;
                    btn.disabled = false; btn.textContent = '重试全自动出片';
                  }
                }
              } catch (err) { stop(); }
            }, 1100);
          } catch (err) {
            PS.toast(err.message || '启动失败', 'warn');
            btn.disabled = false; btn.textContent = '开始自动制作';
          }
        };
      },
    });
  }

  // ==================== 共用：流水线单条推进跳转与归档 ====================
  const PIPE_STAGES = [
    ['script', '写稿'],
    ['shoot', '开拍'],
    ['cut', '剪辑'],
    ['package', '打包'],
    ['publish', '发布'],
    ['review', '复盘'],
  ];

  function renderStageTrack(it) {
    return `<div class="focus-stages" aria-label="阶段进度">
      ${PIPE_STAGES.map(([sk, sl], idx) => {
        const cur = it.currentStage === sk || (it.currentStage === 'topic' && sk === 'script');
        const done = !!it.stages?.[sk] && !cur;
        return `<span class="focus-st ${cur ? 'cur' : done ? 'done' : ''}"><i>${done ? '✓' : idx + 1}</i><span>${sl}</span></span>`;
      }).join('')}
    </div>`;
  }

  async function goPipelineItem(it) {
    if (!it) return;
    if (it.episodeId) PS.setActivePubEp(it.episodeId);
    if (it.topicId && it.nextHash.startsWith('#write')) PS.selectTopicForWrite?.(it.topicId);
    if (it.nextHash === '#audit' && it.topicId) PS.selectTopicForWrite?.(it.topicId);
    if (it.nextHash.startsWith('#cut') && it.title && PS.S.cutProject) {
      if (it.topicId) PS.selectTopicForWrite?.(it.topicId);
      const titleChanged = (PS.S.cutProject.title || '').trim() !== it.title.trim();
      if (PS.S.cutProject.id) {
        const updated = await PS.api('PATCH', `/api/cut/${PS.S.cutProject.id}`, titleChanged ? { title: it.title, reset_media: true } : { title: it.title }).catch(() => null);
        if (updated) PS.S.cutProject = { ...PS.S.cutProject, ...updated };
      }
      if (titleChanged) {
        PS.S.cutProject.title = it.title;
        PS.S.cutProject.sourceFile = '';
        PS.S.cutProject.lines = [];
        PS.S.cutProject.shots = [];
        PS.S.cutProject.outputPath = '';
        PS.S.cutProject.videoInfo = null;
        PS.S.cutProject.hasRealTranscript = false;
      }
      PS.save();
    }
    location.hash = it.nextHash;
  }

  async function archivePipelineItem(it, onDone) {
    if (!it || !it.rawId) return;
    const res = await PS.api('POST', '/api/lifecycle/archive', { kind: it.kind, id: it.rawId, action: 'drop' });
    if (res.lifecycle) PS.S.lifecycle = res.lifecycle;
    if (res.pipeline) PS.S.pipeline = res.pipeline;
    if (Array.isArray(res.topics)) PS.S.topics = res.topics;
    if (Array.isArray(res.publishEpisodes)) PS.S.publishEpisodes = res.publishEpisodes;
    if (it.kind === 'cut' && PS.S.cutProject) {
      PS.S.cutProject.title = '';
      PS.S.cutProject.sourceFile = '';
      PS.S.cutProject.lines = [];
      PS.S.cutProject.shots = [];
    }
    PS.save();
    PS.toast(`已将「${(it.title || '').slice(0, 16)}」移入回收站 ✓`, 'good');
    if (onDone) onDone();
  }

  // ==================== 中控 · 总览（#dashboard：异常 + [当前推进 | 目标与进度] + 数据趋势 + 各平台趋势） ====================
  let fansChartMode = 'reach'; // reach | delta | total

  PS.pages.dashboard = function () {
    const active = PS.activePlats();
    const iss = PS._newsletterIssue;
    const newsCount = iss?.total || PS.S.sources.newsletter.length;

    const an = PS.S.analytics || {};
    const realEps = an.episodes || [];
    const goals = an.goals || {};

    const pStats = active.map(id => ({ id, ...PS.fanStats(id) }));
    const totFans = pStats.reduce((s, x) => s + x.total, 0);
    const totToday = pStats.reduce((s, x) => s + x.today, 0);
    const tot7 = pStats.reduce((s, x) => s + x.d7, 0);
    const tot30 = pStats.reduce((s, x) => s + x.d30, 0);
    const gpCls = n => (n < 0 ? 'neg' : n === 0 ? 'zero' : '');
    const fanShareList = pStats.filter(x => x.total > 0).sort((a, b) => b.total - a.total);

    // 目标与进度（Where we intend to go vs Where I am now）
    const weeklyGoal = Math.max(1, Number(PS.S.settings.weeklyVideoGoal || 3));
    const reachGoal = Math.max(10000, Number(PS.S.settings.reach30dGoal || 1000000));
    const weeklyDone = Number(goals.weeklyPublished || 0);
    const weeklyMet = weeklyDone >= weeklyGoal;
    const weeklyLeft = Math.max(0, weeklyGoal - weeklyDone);
    const daysSince = goals.daysSinceLastPublish;
    const reach30d = Number(goals.reach30d || 0);
    const reachAll = Number(goals.reachAllTime || 0);
    const avgReach = Number(goals.avgReachPerEp || 0);
    const medReach = Number(goals.medianReachPerEp || 0);
    const reachPct = Math.min(100, Math.round((reach30d / reachGoal) * 1000) / 10);
    const needByAvg = avgReach > 0 ? Math.ceil(reachGoal / avgReach) : null;
    const needByMed = medReach > 0 ? Math.ceil(reachGoal / medReach) : null;
    const needAt100k = Math.max(1, Math.ceil(reachGoal / 100000));

    const platViewsMap = an.platformViews || {};
    const viewPlatsSummary = active
      .filter(pid => (platViewsMap[pid] || 0) > 0)
      .sort((a, b) => (platViewsMap[b] || 0) - (platViewsMap[a] || 0))
      .map(pid => `${PS.PLATFORMS[pid]?.name || pid} ${PS.kfmt(platViewsMap[pid])}`)
      .join(' · ');

    const fanMarksEps = realEps.map(e => ({ episode: e.index, nick: e.nick, schedule: e.published_at || '' }));

    const lcItemsAll = PS.S.pipeline?.active || (PS.S.lifecycle || []).filter(x => x.currentStage !== 'review' && !x.archived);
    const focusItem = lcItemsAll[0] || null;
    const extraCount = Math.max(0, lcItemsAll.length - 1);
    const trashCount = (PS.S.pipeline?.counts?.trash)
      ?? ((PS.S.topics || []).filter(t => t.trash).length + (PS.S.publishEpisodes || []).filter(e => e.archived || e.publishJson?.archived).length);

    const rawLastAt = an.lastMetricsAt || PS.S.daemon.lastMetricsAt || '未采集';
    const lastAtDisp = PS.fmtRelTime(rawLastAt);
    const alertBanner = PS.syncAlertBanner(active);

    const wfItem = PS.S.workflowItem || null;
    const wfBadge = wfItem?.awaitingHuman && wfItem?.step === 'decide'
      ? '<span class="pill accent">🤖 Agent 已出 6 标题 & 前3秒Hook · 等你拍板</span>'
      : wfItem?.motionLevel
        ? `<span class="pill" style="font-size:11px">${wfItem.videoStyle || '口播'} · ${wfItem.motionLevel === 'light' ? '轻动效' : wfItem.motionLevel === 'heavy' ? '重动效' : '中等动效'}</span>`
        : '';

    const focusCardBody = focusItem ? `
      <div class="row" style="gap:8px;flex-wrap:wrap">
        <span class="pill ${focusItem.currentStage === 'publish' ? 'wait' : 'accent'}">${PS.esc(focusItem.currentLabel)}</span>
        ${wfBadge}
        ${focusItem.meta ? `<span class="sub" style="font-size:12px">${PS.esc(focusItem.meta)}</span>` : ''}
      </div>
      <div style="font-size:16px;font-weight:700;line-height:1.4;color:var(--ink)">${PS.esc(focusItem.title)}</div>
      ${renderStageTrack(focusItem)}
      <div class="focus-next-box">
        <b>下一步要做什么：</b>${PS.esc(focusItem.nextAction || '点击下方按钮进入下一道工序，直到发出进入复盘。')}
      </div>
      <div class="row" style="gap:8px;flex-wrap:wrap;margin-top:auto;padding-top:2px">
        <button type="button" class="btn primary s" id="focusGoBtn">${PS.esc(focusItem.nextLabel)}</button>
        <button type="button" class="btn ghost s" id="focusTrashBtn" title="不想继续了？移入回收站">移入回收站</button>
        <span class="grow"></span>
        ${extraCount ? `<a class="sub" href="#pipeline" style="font-size:12px">还有 ${extraCount} 条排队 · 管理 ›</a>` : ''}
      </div>
    ` : `
      <div class="row" style="gap:8px;flex-wrap:wrap">
        ${trashCount ? `<a class="sub" href="#pipeline">回收站中有 ${trashCount} 条作品</a>` : ''}
      </div>
      <div class="yx-start">
        <h2>开始创作</h2>
        <div class="sub">从一个选题、一段文字或一条原片开始。</div>
      </div>
      <div class="yx-actions">
        <a class="btn primary" href="#pool">${PS.icon('plus')}新建选题</a>
        <a class="btn" href="#cut/import">${PS.icon('upload')}导入视频</a>
        <a class="btn" href="#materials">${PS.icon('layers')}视觉素材库</a>
      </div>
      <div class="row yx-shortcuts">
        <button class="btn ghost s" id="focusImportBtn">粘贴草稿</button>
        <button class="btn ghost s" id="focusAutopilotBtn">自动制作</button>
        <a class="btn ghost s" href="#source">今日信源 (${newsCount})</a>
      </div>
    `;

    const slotCount = Math.min(7, weeklyGoal);
    const weekSlotsHtml = Array.from({ length: slotCount }, (_, i) =>
      `<span class="goal-slot ${i < weeklyDone ? 'hit' : ''}">${i < weeklyDone ? '✓' : i + 1}</span>`
    ).join('');
    const weekStatusPill = weeklyMet
      ? `<span class="pill good">✓ 本周 KPI 已达标</span>`
      : weeklyDone > 0
        ? `<span class="pill accent">本周还差 ${weeklyLeft} 条 · 继续推进</span>`
        : `<span class="pill">本周还差 ${weeklyLeft} 条${daysSince != null ? `（已停更 ${daysSince} 天）` : ''}</span>`;

    const main = PS.shell('dashboard', [['中控', '#dashboard'], ['总览', '#dashboard']], `
      <div class="ph">
        <div>
          <h1>创作总览</h1>
          <p>已收录 ${an.totalWorks || 0} 条作品 · <span title="${PS.esc(rawLastAt)}">上次采数：<b>${PS.esc(lastAtDisp)}</b></span> · 已发作品统一在 <a href="#review">复盘</a> 查看。</p>
        </div>
        <div class="acts">
          <button class="btn primary" id="dashCollect">${PS.icon('refresh', 'sm')}同步平台数据</button>
        </div>
      </div>

      <section class="dash-top" aria-label="核心关注">
        <div class="card focus-card">
          <div class="card-h" style="margin-bottom:0">
            <h3>当前作品</h3>
            <a class="sub" href="#pipeline">流水线 · 回收站${trashCount ? ` (${trashCount})` : ''} ›</a>
          </div>
          ${focusCardBody}
        </div>

        <div class="card goal-card">
          <div class="card-h" style="margin-bottom:0">
            <h3>发布目标</h3>
            <button type="button" class="btn ghost s" id="editGoalsBtn" style="height:24px;padding:0 8px;font-size:12px">设置目标</button>
          </div>

          <div class="goal-block">
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <b style="font-size:13px">本周发布</b>
              <span class="sub mono" style="font-size:11.5px">${PS.esc(goals.weekRangeLabel || '本周')}</span>
              <span class="grow"></span>
              ${weekStatusPill}
            </div>
            <div class="row" style="gap:12px;align-items:center;flex-wrap:wrap">
              <span class="mono" style="font-size:22px;font-weight:800;letter-spacing:-.02em">${weeklyDone} <span class="sub" style="font-size:13px;font-weight:600">/ ${weeklyGoal} 条</span></span>
              <div class="goal-slots">${weekSlotsHtml}</div>
              <span class="grow"></span>
              <span class="sub" style="font-size:11.5px">${goals.lastPublishDate ? `最近发布：${PS.esc(goals.lastPublishDate)}` : '尚未采到发布记录'}</span>
            </div>
          </div>

          <div class="goal-block">
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <b style="font-size:13px">近 30 天播放量</b>
              <span class="grow"></span>
              <span class="mono" style="font-size:12.5px;font-weight:700;color:${reachPct >= 100 ? 'var(--good)' : 'var(--ink)'}">${PS.kfmt(reach30d)} / ${PS.kfmt(reachGoal)}（${reachPct}%）</span>
            </div>
            <div class="goal-prog-track"><div class="goal-prog-fill ${reachPct >= 100 ? 'good' : ''}" style="width:${Math.max(reach30d > 0 ? 3 : 0, reachPct)}%"></div></div>
            <div class="goal-formula">
              ${avgReach > 0
                ? `倒推公式：当前单期均触达 <b>${PS.kfmt(avgReach)}</b>（中位 <b>${PS.kfmt(medReach)}</b>）→ 达成 <b>${PS.kfmt(reachGoal)}</b> 需发 <b>${needByAvg}</b> 条；若单条打到 <b>10万</b> 触达，只需发 <b>${needAt100k}</b> 条。`
                : `设定 30 天触达目标 <b>${PS.kfmt(reachGoal)}</b>：若单条做到 <b>10万</b> 触达，只需发 <b>${needAt100k}</b> 条。`}
              <div class="sub" style="font-size:11px;margin-top:3px">历史实测累计触达 <b>${PS.kfmt(reachAll)}</b>${viewPlatsSummary ? `（${PS.esc(viewPlatsSummary)}）` : ''}</div>
            </div>
          </div>
        </div>
      </section>

      <section class="card">
        <div class="card-h" style="flex-wrap:wrap;gap:8px">
          <h3>数据趋势</h3>
          <span class="sub">左：全平台粉丝构成（${PS.fmt(totFans)}） · 右：${fansChartMode === 'reach' ? '每期全平台实测触达（播放量）' : fansChartMode === 'delta' ? '每日涨粉（向上）与掉粉（向下）' : '全平台累计总粉丝'}</span>
          <span class="grow"></span>
          <div class="seg" id="fansModeSeg">
            <button type="button" class="${fansChartMode === 'reach' ? 'on' : ''}" data-fmode="reach">每期触达</button>
            <button type="button" class="${fansChartMode === 'delta' ? 'on' : ''}" data-fmode="delta">每日涨掉粉</button>
            <button type="button" class="${fansChartMode === 'total' ? 'on' : ''}" data-fmode="total">累计总粉丝</button>
          </div>
        </div>
        <div class="fans-overview-grid">
          <div class="stack tight">
            <div class="row" style="align-items:baseline;flex-wrap:wrap;gap:8px">
              <div class="kpi-val xl">${PS.fmt(totFans)}</div>
              <span class="gpill ${gpCls(totToday)}">今日<b>${PS.sgn(totToday)}</b></span>
              <span class="gpill ${gpCls(tot7)}">7日<b>${PS.sgn(tot7)}</b></span>
              <span class="gpill ${gpCls(tot30)}">30日<b>${PS.sgn(tot30)}</b></span>
            </div>
            ${fanShareList.length ? `
              <div class="fans-share-bar" aria-label="各平台粉丝占比" style="margin-top:6px">
                ${fanShareList.map(x => {
                  const pct = totFans ? (x.total / totFans) * 100 : 0;
                  const col = `var(--p-${x.id}, ${PS.PLATFORMS[x.id]?.color || '#3E63DD'})`;
                  return `<span class="fans-share-seg" style="width:${Math.max(1.5, pct).toFixed(2)}%;background:${col}" title="${PS.esc(PS.PLATFORMS[x.id]?.name || x.id)}：${PS.fmt(x.total)} (${pct.toFixed(1)}%)"></span>`;
                }).join('')}
              </div>
              <div class="fans-share-list">
                ${fanShareList.map(x => {
                  const pct = totFans ? (x.total / totFans) * 100 : 0;
                  const col = `var(--p-${x.id}, ${PS.PLATFORMS[x.id]?.color || '#3E63DD'})`;
                  return `<div class="fans-share-item">
                    <i class="fans-share-dot" style="background:${col}"></i>
                    <span class="clip1">${PS.esc(PS.PLATFORMS[x.id]?.name || x.id)}</span>
                    <span class="grow"></span>
                    <b class="mono">${PS.fmt(x.total)}</b>
                    <span class="sub mono" style="font-size:11px;min-width:38px;text-align:right">${pct >= 0.1 ? pct.toFixed(1) + '%' : '<0.1%'}</span>
                  </div>`;
                }).join('')}
              </div>
            ` : '<div class="sub" style="padding:12px 0">尚未采集到各平台粉丝，点击右上角「立即采数」开始记录。</div>'}
          </div>
          <div class="stack tight">
            <div class="chart-box" id="fansChart"></div>
            <div class="sub" style="font-size:11.5px;text-align:right">${fansChartMode === 'reach' ? '柱子 = 每期跨平台实测播放量 · 高亮柱 = 10万+ 爆款 · 悬停查看标题' : fansChartMode === 'delta' ? '彩色向上柱 = 当日涨粉 · 红色向下柱 = 当日掉粉（悬停查看分平台明细）' : '按所有已采集平台的实测快照累加展示'}</div>
          </div>
        </div>
      </section>

      <section class="stack tight">
        <div class="card-h" style="margin-bottom:4px">
          <h3>各平台趋势（${active.length} 家启用中）</h3>
          <a class="sub" href="#settings">管理专用 Chrome 与平台开关 ›</a>
        </div>
        ${alertBanner}
        <div class="plat-cards">
          ${pStats.map(ps => {
            const p = PS.PLATFORMS[ps.id], st = PS.S.platformStatus[ps.id] || { state: 'warn' };
            const wc = an.platformCounts?.[ps.id] || 0;
            const pv = platViewsMap[ps.id] || 0;
            const hasFol = Object.keys(PS.S.followers[ps.id] || {}).length > 0;
            const fSync = PS.platSyncInfo(ps.id, 'followers');
            const wSync = PS.platSyncInfo(ps.id, 'works');
            const everConn = PS.platEverConnected(ps.id);
            const isDropped = everConn && (fSync.status === 'error' || wSync.status === 'error' || fSync.status === 'not_logged_in' || wSync.status === 'not_logged_in');
            const dotCls = isDropped ? 'bad' : (everConn ? 'live' : '');
            const wTag = !everConn
              ? '<span class="pill" style="font-size:10px;padding:0 6px;color:var(--ink-3)">未接入</span>'
              : wSync.status === 'unsupported'
                ? '<span class="pill" style="font-size:10px;padding:0 5px" title="该平台支持辅助发布与粉丝采集，暂不支持作品明细">仅发布+粉</span>'
                : isDropped
                  ? `<span class="pill warn" style="font-size:10px;padding:0 5px" title="${PS.esc(wSync.detail || fSync.detail)}">已掉线</span>`
                  : (wc ? `<span class="sub" style="font-size:11px">${wc} 作品${pv > 0 ? ` · 播 ${PS.kfmt(pv)}` : ''}</span>` : '<span class="sub" style="font-size:10.5px">已接入</span>');
            const tsText = fSync.lastSuccessAt || wSync.lastSuccessAt || fSync.lastTry || wSync.lastTry;
            const footHtml = !everConn
              ? '<div class="ps-sync-meta">暂未登录 · <a href="#settings" style="color:var(--ink-2)">去接入 ›</a></div>'
              : isDropped
                ? '<div class="ps-sync-err">登录已掉线 · <a href="#settings" style="color:inherit;text-decoration:underline">去重连</a></div>'
                : `<div class="ps-sync-meta">${tsText ? `更新于 ${PS.esc(PS.fmtRelTime(tsText))}` : '已就绪'}</div>`;
            return `<div class="pc" style="${isDropped ? 'border-color:color-mix(in srgb,#e5484d 45%,var(--line))' : !everConn ? 'opacity:.76' : ''}">
              <div class="row" style="gap:7px">${PS.plogo(ps.id, 22)}<b style="font-size:13.5px">${p.name}</b><span class="grow"></span>${wTag}${dotCls ? `<i class="dot ${dotCls}"></i>` : ''}</div>
              <div class="pc-val">${hasFol ? PS.fmt(ps.total) : '–'}</div>
              <div class="row" style="gap:5px;flex-wrap:wrap">${hasFol ? `<span class="gpill ${gpCls(ps.today)}">今<b>${PS.sgn(ps.today)}</b></span><span class="gpill ${gpCls(ps.d7)}">7日<b>${PS.sgn(ps.d7)}</b></span>` : `<span class="sub" style="font-size:11.5px">${everConn ? '待采粉丝' : '尚未接入该账号'}</span>`}</div>
              <div class="pc-sp">${PS.sparklineSVG(ps.id, PS.S.followers[ps.id])}</div>
              ${footHtml}
            </div>`;
          }).join('')}
        </div>
      </section>
    `);

    if (fansChartMode === 'reach') {
      PS.drawEpisodeReach(main.querySelector('#fansChart'), goals.recentReachSeries || [], avgReach);
    } else {
      PS.drawStackedFans(main.querySelector('#fansChart'), PS.S.followers, active, fanMarksEps, fansChartMode);
    }
    main.querySelectorAll('[data-fmode]').forEach(b => b.onclick = () => {
      fansChartMode = b.dataset.fmode;
      PS.pages.dashboard();
    });
    main.querySelector('#editGoalsBtn')?.addEventListener('click', () => {
      PS.modal({
        title: '设定我的发布 KPI 与 30 天触达目标',
        body: `<div class="stack">
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">每周至少发布（条 / 周）</label>
            <input type="number" id="gWeeklyIn" min="1" max="30" value="${weeklyGoal}">
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">30 天全平台总触达目标（播放量）</label>
            <input type="number" id="gReachIn" min="10000" step="50000" value="${reachGoal}">
            <div class="row" style="gap:6px;margin-top:6px;flex-wrap:wrap">
              ${[[100000, '10万'], [300000, '30万'], [500000, '50万'], [1000000, '100万'], [3000000, '300万']].map(([v, lab]) =>
                `<button type="button" class="btn s" data-gpreset="${v}">${lab}</button>`
              ).join('')}
            </div>
          </div>
        </div>`,
        foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="gSaveBtn">保存目标</button>`,
        onOpen(mb, close) {
          mb.querySelectorAll('[data-gpreset]').forEach(b => b.onclick = () => {
            mb.querySelector('#gReachIn').value = b.dataset.gpreset;
          });
          mb.querySelector('#gSaveBtn').onclick = async e => {
            const w = Math.max(1, parseInt(mb.querySelector('#gWeeklyIn').value, 10) || 3);
            const r = Math.max(10000, parseInt(mb.querySelector('#gReachIn').value, 10) || 1000000);
            e.currentTarget.disabled = true;
            try {
              await PS.api('PUT', '/api/settings', { weeklyVideoGoal: w, reach30dGoal: r });
              PS.S.settings.weeklyVideoGoal = w;
              PS.S.settings.reach30dGoal = r;
              PS.save();
              close();
              PS.toast(`目标已保存：每周 ${w} 条 · 30 天触达 ${PS.kfmt(r)} ✓`, 'good');
              PS.pages.dashboard();
            } catch (err) {
              PS.toast(err.message || '保存失败', 'warn');
              e.currentTarget.disabled = false;
            }
          };
        },
      });
    });
    main.querySelector('#focusAutopilotBtn')?.addEventListener('click', openAutopilotModal);
    main.querySelector('#focusImportBtn')?.addEventListener('click', openQuickImportModal);
    main.querySelector('#focusGoBtn')?.addEventListener('click', () => goPipelineItem(focusItem));
    main.querySelector('#focusTrashBtn')?.addEventListener('click', async e => {
      e.currentTarget.disabled = true;
      try {
        await archivePipelineItem(focusItem, () => PS.pages.dashboard());
      } catch (err) {
        PS.toast(err.message || '移入回收站失败', 'warn');
        e.currentTarget.disabled = false;
      }
    });
    main.querySelector('#dashCollect').onclick = async e => {
      const btn = e.currentTarget;
      const old = btn.innerHTML;
      btn.disabled = true;
      btn.textContent = '正在采集粉丝与作品流量…';
      try {
        const resF = await PS.api('POST', '/api/collect/followers', {});
        if (resF.followersLive) {
          PS.S.liveFollowerPlats = Object.keys(resF.followersLive);
          for (const [pid, dayMap] of Object.entries(resF.followersLive)) {
            if (dayMap && Object.keys(dayMap).length) PS.S.followers[pid] = { ...dayMap };
          }
        }
        if (resF.platformStatus) PS.S.platformStatus = { ...PS.S.platformStatus, ...resF.platformStatus };
        if (resF.syncState) PS.S.syncState = resF.syncState;
        const resM = await PS.api('POST', '/api/collect/metrics', {});
        if (resM.chromeStatus) {
          PS.S.chromeStatus = resM.chromeStatus;
          PS.S.daemon.chromeOnline = !!resM.chromeStatus.online;
        }
        if (resM.platformStatus) PS.S.platformStatus = { ...PS.S.platformStatus, ...resM.platformStatus };
        if (resM.syncState) PS.S.syncState = resM.syncState;
        if (resM.daemonLogs) PS.S.daemonLogs = resM.daemonLogs;
        if (resM.last_metrics_at) PS.S.daemon.lastMetricsAt = resM.last_metrics_at;
        if (resM.analytics) PS.S.analytics = resM.analytics;
        PS.save();
        const allErrs = [...(resF.errors || []), ...(resM.errors || [])];
        if (allErrs.length) {
          const names = [...new Set(allErrs.map(x => x.name))].join('、');
          PS.toast(`采数完成（${resF.collected || 0} 家粉丝 + ${resM.collected || 0} 条作品），但 ${names} 存在异常或未登录，详见顶部提醒条`, 'warn');
        } else {
          PS.toast(`采数完成：${resF.collected || 0} 家粉丝 + ${resM.collected || 0} 条真实作品已入库 ✓`, (resF.collected || resM.collected) ? 'good' : 'warn');
        }
        PS.pages.dashboard();
      } catch (err) {
        PS.toast(err.message || '采数失败', 'warn');
        btn.disabled = false;
        btn.innerHTML = old;
      }
    };
  };

  // ==================== 中控 · 流水线与回收站（#pipeline · 一眼看全当前进度 + 彻底清理测试记录） ====================
  PS.pages.pipeline = async function () {
    let pipe = PS.S.pipeline;
    try {
      pipe = await PS.api('GET', '/api/pipeline');
      PS.S.pipeline = pipe;
      PS.save();
    } catch (e) {}
    pipe = pipe || { active: [], trash: [], counts: { active: 0, trash: 0 } };
    const activeItems = pipe.active || [];
    const trashItems = pipe.trash || [];

    const main = PS.shell('pipeline', [['中控', '#dashboard'], ['流水线 · 回收站', '#pipeline']], `
      <div class="ph">
        <div>
          <h1>流水线 · 回收站</h1>
          <p>一页看清工厂里正在推进的内容处于哪一道工序、下一步要做什么；同时集中管理回收站里的测试/废弃记录，随时彻底清空。</p>
        </div>
        <div class="acts" style="flex-wrap:wrap">
          <a class="btn" href="#source">从信源挑一题 ›</a>
          <a class="btn primary" href="#pool">+ 新建选题开写</a>
        </div>
      </div>

      <section class="stack">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <h2 class="m0" style="font-size:16px">① 当前流水线（进行中 ${activeItems.length} 条）</h2>
          ${activeItems.length > 1 ? '<span class="pill wait">建议同时只保留 1 条在制，其余可先移入回收站保持专注</span>' : ''}
        </div>

        ${activeItems.length ? activeItems.map((it, idx) => `
          <div class="card focus-card">
            <div class="row" style="gap:8px;flex-wrap:wrap">
              ${idx === 0 ? '<span class="pill accent">★ 当前主推</span>' : `<span class="pill">排队 #${idx + 1}</span>`}
              <span class="pill ${it.currentStage === 'publish' ? 'wait' : 'info'}">${PS.esc(it.currentLabel)}</span>
              ${it.meta ? `<span class="sub" style="font-size:12px">${PS.esc(it.meta)}</span>` : ''}
              <span class="grow"></span>
              <button type="button" class="btn ghost s" data-pipe-trash="${idx}">移入回收站</button>
            </div>
            <div style="font-size:16.5px;font-weight:700;line-height:1.4">${PS.esc(it.title)}</div>
            ${renderStageTrack(it)}
            <div class="focus-next-box">
              <b>下一步要做什么才能发出去：</b>${PS.esc(it.nextAction || '继续进入下一道工序。')}
            </div>
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <button type="button" class="btn primary s" data-pipe-go="${idx}">${PS.esc(it.nextLabel)}</button>
            </div>
          </div>
        `).join('') : `
          <div class="card stack" style="padding:26px 24px">
            <div class="row" style="gap:8px;flex-wrap:wrap">
              <span class="pill good">✓ 0 条进行中</span>
              <b style="font-size:15.5px">当前流水线完全清空（Clean Slate）</b>
            </div>
            <p class="sub m0" style="line-height:1.65">现在没有任何半成品悬在中间。你可以安心挑一条新选题，从写稿一路推进到发布；已发作品的实测播放与涨粉都会保留在「复盘」。</p>
            <div class="row" style="gap:8px;margin-top:4px;flex-wrap:wrap">
              <a class="btn primary s" href="#source">去日报 / 对标挑一题 ›</a>
              <a class="btn s" href="#pool">手动新建一条选题 ›</a>
              <a class="btn s" href="#review">去复盘看已发作品 ›</a>
            </div>
          </div>
        `}
      </section>

      <section class="card stack" style="margin-top:6px">
        <div class="row" style="gap:10px;flex-wrap:wrap">
          <div>
            <h2 class="m0" style="font-size:16px">② 回收站 / 已归档（${trashItems.length} 条）</h2>
            <p class="sub m0" style="font-size:12px;margin-top:3px">所有被移出的测试选题、废弃草稿与已归档发布单都集中在这里。彻底删除只清理测试/历史流程单，绝不影响「复盘」里的真实已发作品和涨粉数据。</p>
          </div>
          <span class="grow"></span>
          ${trashItems.length ? '<button type="button" class="btn warn s" id="emptyTrashBtn">清空回收站（彻底删除全部）</button>' : '<span class="pill good">✓ 回收站已清空</span>'}
        </div>

        ${trashItems.length ? `<div class="stack tight">
          ${trashItems.map((t, idx) => `<div class="trash-row">
            <span class="pill" style="font-size:11px;padding:1px 7px;flex:none">${PS.esc(t.kindLabel)}</span>
            <div class="min0 grow">
              <b class="clip1" style="display:block;font-size:13.5px">${PS.esc(t.title)}</b>
              <div class="sub" style="font-size:11.5px">${PS.esc(t.reason)}${t.updatedAt ? ` · ${PS.esc(t.updatedAt)}` : ''}</div>
            </div>
            <button type="button" class="btn s" data-trash-restore="${idx}">恢复到流水线</button>
            <button type="button" class="btn ghost s" data-trash-purge="${idx}" style="color:var(--warn)">彻底删除</button>
          </div>`).join('')}
        </div>` : '<div class="sub" style="padding:10px 2px;font-size:13px">回收站里干干净净，没有任何测试残留。</div>'}
      </section>
    `, 'mid');

    const applyPipeRes = res => {
      if (res.lifecycle) PS.S.lifecycle = res.lifecycle;
      if (res.pipeline) PS.S.pipeline = res.pipeline;
      if (Array.isArray(res.topics)) PS.S.topics = res.topics;
      if (Array.isArray(res.publishEpisodes)) PS.S.publishEpisodes = res.publishEpisodes;
      PS.save();
    };

    main.querySelectorAll('[data-pipe-go]').forEach(b => b.onclick = () => goPipelineItem(activeItems[+b.dataset.pipeGo]));
    main.querySelectorAll('[data-pipe-trash]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try {
        await archivePipelineItem(activeItems[+b.dataset.pipeTrash], () => PS.pages.pipeline());
      } catch (err) {
        PS.toast(err.message || '移入回收站失败', 'warn');
        b.disabled = false;
      }
    });
    main.querySelectorAll('[data-trash-restore]').forEach(b => b.onclick = async () => {
      const t = trashItems[+b.dataset.trashRestore];
      if (!t) return;
      b.disabled = true;
      try {
        const res = await PS.api('POST', '/api/lifecycle/restore', { kind: t.kind, id: t.id });
        applyPipeRes(res);
        PS.toast(`已恢复「${t.title.slice(0, 16)}」回流水线 ✓`, 'good');
        PS.pages.pipeline();
      } catch (err) {
        PS.toast(err.message || '恢复失败', 'warn');
        b.disabled = false;
      }
    });
    main.querySelectorAll('[data-trash-purge]').forEach(b => b.onclick = async () => {
      const t = trashItems[+b.dataset.trashPurge];
      if (!t) return;
      b.disabled = true;
      try {
        const res = await PS.api('POST', '/api/lifecycle/purge', { kind: t.kind, id: t.id });
        applyPipeRes(res);
        PS.toast(`已彻底删除「${t.title.slice(0, 16)}」✓`, 'good');
        PS.pages.pipeline();
      } catch (err) {
        PS.toast(err.message || '删除失败', 'warn');
        b.disabled = false;
      }
    });
    main.querySelector('#emptyTrashBtn')?.addEventListener('click', () => {
      PS.modal({
        title: `确认清空回收站（共 ${trashItems.length} 条）？`,
        body: `<p class="m0" style="line-height:1.65">将永久删除回收站中的 <b>${trashItems.length} 条</b>测试选题与历史发布单，让你从 0 干净开局（Clean Slate）。<br><span class="sub">提示：「复盘」里的真实已发作品播放和全平台涨粉记录完全不受影响。</span></p>`,
        foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="confirmPurgeAll">确认彻底清空</button>`,
        onOpen(mb, close) {
          mb.querySelector('#confirmPurgeAll').onclick = async e => {
            e.currentTarget.disabled = true;
            e.currentTarget.textContent = '正在清空…';
            try {
              const res = await PS.api('POST', '/api/lifecycle/purge', { all: true });
              applyPipeRes(res);
              close();
              PS.toast('回收站已清空', 'good');
              PS.pages.pipeline();
            } catch (err) {
              PS.toast(err.message || '清空失败', 'warn');
              e.currentTarget.disabled = false;
            }
          };
        },
      });
    });
  };
})();
