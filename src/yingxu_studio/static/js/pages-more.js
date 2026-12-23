/* 系统与集成· 上新动态 · 知识树 · 我说过的话 · 咨询客户 · 个人网站 · 我的定位 */
(function () {
  'use strict';
  const PS = window.PS;

  // ==================== 1. 系统页（#settings / #system） ====================
  PS.pages.settings = function () {
    const d = PS.S.daemon;
    const s = PS.S.settings;
    const active = PS.activePlats();
    const okCount = active.filter(pid => PS.S.platformStatus[pid]?.state === 'ok').length;
    const warnPlats = active.filter(pid => PS.S.platformStatus[pid]?.state !== 'ok');
    const curEp = (PS.S.publishEpisodes && PS.S.publishEpisodes[0]) || (PS.S.episodes && PS.S.episodes[0]) || null;

    const stChip = (pid, st) => {
      if (st.disabled) return '<span class="pill">已停用</span>';
      const wSync = PS.platSyncInfo(pid, 'works');
      const fSync = PS.platSyncInfo(pid, 'followers');
      if (wSync.status === 'error' || fSync.status === 'error') return '<span class="pill warn">⚠ 采集失败</span>';
      if (st.state === 'ok') return '<span class="pill good">✓ 已登录</span>';
      if (st.checkedAt === '未检查') return '<span class="pill">未检查</span>';
      return '<span class="pill wait">未登录</span>';
    };

    const capChips = st => {
      const c = st.capabilities || {};
      const tags = [];
      if (c.publish !== false) tags.push('<span class="pill" style="font-size:10px;padding:0 5px">发布</span>');
      if (c.followers !== false) tags.push('<span class="pill" style="font-size:10px;padding:0 5px">粉丝</span>');
      if (c.works === false) tags.push('<span class="pill" style="font-size:10px;padding:0 5px;opacity:.65">暂不采作品</span>');
      else if (c.worksTier === 'experimental') tags.push('<span class="pill wait" style="font-size:10px;padding:0 5px">作品(实验性)</span>');
      else tags.push('<span class="pill good" style="font-size:10px;padding:0 5px">作品</span>');
      if (c.retention) tags.push('<span class="pill accent" style="font-size:10px;padding:0 5px">2s·5s留存</span>');
      return tags.join('');
    };

    const corePlats = PS.PLAT_ORDER.filter(pid => !['tiktok', 'instagram', 'threads', 'linkedin', 'meta'].includes(pid));
    const globalPlats = PS.PLAT_ORDER.filter(pid => ['tiktok', 'instagram', 'threads', 'linkedin', 'meta'].includes(pid));

    const renderPlatRow = pid => {
      const p = PS.PLATFORMS[pid];
      const st = PS.S.platformStatus[pid] || { state: 'unknown', detail: '尚未检查', checkedAt: '未检查', disabled: false };
      const wSync = PS.platSyncInfo(pid, 'works');
      const fSync = PS.platSyncInfo(pid, 'followers');
      const syncErr = wSync.status === 'error' ? wSync.detail : (fSync.status === 'error' ? fSync.detail : '');
      const lastUpd = wSync.lastSuccessAt || fSync.lastSuccessAt || '';
      const subTxt = st.disabled
        ? '不体检、不发布、不采粉丝（点右侧可启用）'
        : (syncErr
          ? `⚠ ${syncErr}`
          : `${st.detail} · 检查 ${PS.fmtRelTime(st.checkedAt)}${lastUpd ? ` · 数据更新 ${PS.fmtRelTime(lastUpd)}` : ' · 尚未采数'}`);
      return `<div class="prow ${st.disabled ? 'off' : ''}">
        ${PS.plogo(pid, 24)}
        <span class="pname">
          <span class="row" style="gap:5px;flex-wrap:wrap"><b>${p.name}</b>${capChips(st)}</span>
          <span class="psub" style="${syncErr ? 'color:var(--warn)' : ''}">${PS.esc(subTxt)}</span>
        </span>
        ${stChip(pid, st)}
        ${st.disabled ? '' : `<button class="btn s" data-doc="${pid}">检查</button>`}
        ${st.disabled ? '' : `<button class="btn s" data-login="${pid}">${st.state === 'ok' ? '打开后台' : '去登录'}</button>`}
        <button class="btn s" data-tog="${pid}">${st.disabled ? '启用' : '停用'}</button>
      </div>`;
    };

    const main = PS.shell('settings', [['系统', '#settings']], `
      <div class="ph">
        <div>
          <h1>系统</h1>
          <p>映序工坊 本机运行状态、${PS.PLAT_ORDER.length} 平台专用浏览器体检（已启用 ${active.length} 家）、本地 Agent / 可选 API 与通知集成。</p>
        </div>
        <div class="acts">
          <button class="btn" id="btnOnboardingTop">${PS.icon('spark', 'sm')}选平台引导</button>
          <a class="btn" href="#position">${PS.icon('star', 'sm')}我的定位</a>
          <a class="btn" href="#releases">${PS.icon('spark', 'sm')}关于映序工坊</a>
        </div>
      </div>

      ${PS.configWarning()}
      <section class="sys-tiles">
        <div class="stile">
          <div class="lab">本机服务</div>
          <div class="val ok">${d.running ? '运行中' : '已暂停'}</div>
          <div class="dl">随桌面应用启动</div>
        </div>
        <div class="stile">
          <div class="lab">本地目录 / Obsidian</div>
          <div class="val ${PS.S.vaultStatus?.mounted === false ? 'warn' : 'ok'}">${PS.S.vaultStatus?.mounted === false ? '未找到' : '已挂载'}</div>
          <div class="dl mono">${PS.esc(s.obsidianPath)}${PS.S.vaultStatus?.counts ? ` · ${Object.values(PS.S.vaultStatus.counts).reduce((a, b) => a + b, 0)} 篇` : ''}</div>
        </div>
        <div class="stile">
          <div class="lab">专用浏览器</div>
          <div class="val ${d.chromeOnline ? 'ok' : 'warn'}">${d.chromeOnline ? '在线' : '未启动'}</div>
          <div class="dl">独立 Profile · CDP :${d.chromePort}${PS.S.chromeStatus?.tabs ? ` · ${PS.S.chromeStatus.tabs} 标签` : ''}</div>
        </div>
        <div class="stile">
          <div class="lab">平台登录</div>
          <div class="val ${warnPlats.length ? 'warn' : 'ok'}">${active.length ? `${okCount}/${active.length} 已登录` : '仅本地创作'}</div>
          <div class="dl">${!active.length ? '当前没有启用发布平台' : warnPlats.length ? `${warnPlats.map(p => PS.PLATFORMS[p].name).join('、')} 的登录状态待确认` : '全部已启用的平台均通过检查'}</div>
        </div>
      </section>

      <div class="sys-sec">
        <h2>平台</h2>
        <span>登录、体检和常用操作；扫码要人在这台电脑前</span>
      </div>
      <section class="card stack">
        <div class="row" style="flex-wrap:wrap">
          <button class="btn primary" id="btnDocAll">${PS.icon('check', 'sm')}全部检查</button>
          <button class="btn" id="btnLoginAll">${PS.icon('chrome', 'sm')}打开全部登录页</button>
          <button class="btn" id="btnOnboarding">${PS.icon('spark', 'sm')}按需重选平台</button>
          ${curEp ? `<button class="btn" id="btnSyncCur">取「${PS.esc(curEp.nick)}」的链接</button>` : ''}
          <button class="btn" id="btnMetrics">采流量</button>
          <button class="btn" id="btnFollowers">采粉丝</button>
          ${s.siteUrl ? '<a class="btn" href="#site">个人网站</a>' : ''}
        </div>
        ${PS.syncAlertBanner(active)}
        <div>
          ${corePlats.map(renderPlatRow).join('')}
        </div>
        <div style="border-top:1px dashed var(--line-soft);padding-top:12px">
          <div class="row" style="margin-bottom:8px;gap:8px">
            <b style="font-size:13px">可选海外平台（${globalPlats.length} 家）</b>
            <span class="sub" style="font-size:12px">TikTok / Instagram / Threads / LinkedIn / Meta Business Suite 默认停用，按需一键启用即可纳入体检与填表发布</span>
          </div>
          ${globalPlats.map(renderPlatRow).join('')}
        </div>
        ${(() => {
          const dyCli = PS.S.cliAdapters?.douyin || null;
          const badge = !dyCli
            ? '<span class="pill">未检测</span>'
            : (dyCli.ready
              ? '<span class="pill good">✓ 官方 CLI 已就绪</span>'
              : (dyCli.installed ? '<span class="pill wait">已安装 · 待扫码</span>' : '<span class="pill">未安装</span>'));
          return `<div style="border-top:1px solid var(--line-soft);padding-top:12px" class="row" data-cli-box>
            <div class="grow min0">
              <div class="row" style="gap:8px;flex-wrap:wrap">
                <b style="font-size:13px">官方平台 CLI 通道（优先官方 CLI · 自动融合 CDP 深度留存）</b>
                ${badge}
                ${dyCli?.version ? `<span class="pill mono" style="font-size:10.5px">${PS.esc(dyCli.version)}</span>` : ''}
              </div>
              <div class="sub" style="font-size:12px;margin-top:3px">${PS.esc(dyCli?.hint || '抖音官方 douyin-open-cli 就绪后，评论雷达、AI 分身、粉丝与投稿优先走官方通道；专用 Chrome 在线时自动补全播放与 2s/5s 留存')}</div>
            </div>
            <button class="btn s" id="btnCliRefresh">刷新状态</button>
            <button class="btn primary s" id="btnDyCliLogin">${dyCli?.ready ? '重新扫码授权' : '扫码连接抖音 CLI'}</button>
            <a class="btn s" href="#ops">打开运营雷达 ›</a>
          </div>`;
        })()}
      </section>

      <div class="sys-sec">
        <h2>本地 AI Agent、目录与通知</h2>
        <span>全局写作 Agent 与独立剪辑 Agent 自由拆分，零强制付费 API</span>
      </div>
      <section class="sys-2col">
        <div class="card stack">
          <div class="card-h">
            <h3>全局 Agent（选题 / 写稿 / 审稿 / 拆解）</h3>
            <span class="pill good">${PS.S.agents?.[s.aiBackend]?.installed ? '已检测到工具' : '待验证'}</span>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:6px">写稿与选题工具</label>
            <div class="seg" style="flex-wrap:wrap">
              <button class="${s.aiBackend === 'gemini-api' ? 'on' : ''}" data-aib="gemini-api">Gemini API${PS.S.agents?.['gemini-api']?.installed ? ' ✓' : ''}</button>
              <button class="${s.aiBackend === 'agy' ? 'on' : ''}" data-aib="agy">Antigravity (agy)${PS.S.agents?.agy?.installed ? ' ✓' : ''}</button>
              <button class="${s.aiBackend === 'gemini' ? 'on' : ''}" data-aib="gemini">Gemini CLI${PS.S.agents?.gemini?.installed ? ' ✓' : ''}</button>
              <button class="${s.aiBackend === 'claude' ? 'on' : ''}" data-aib="claude">Claude Code${PS.S.agents?.claude?.installed ? ' ✓' : ''}</button>
              <button class="${s.aiBackend === 'codex' ? 'on' : ''}" data-aib="codex">Codex${PS.S.agents?.codex?.installed ? ' ✓' : ''}</button>
              <button class="${s.aiBackend === 'api' ? 'on' : ''}" data-aib="api">可选 API</button>
            </div>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">全局模型名称（Gemini API 默认 gemini-2.5-flash；留空走该引擎默认）</label>
            <input type="text" id="aiModelIn" class="mono" value="${PS.esc(s.aiModel || '')}" placeholder="gemini-2.5-pro / gemini-2.5-flash / 留空走默认">
          </div>
          ${s.aiBackend === 'gemini-api' ? `
          <div style="padding:10px 12px;border-radius:10px;background:var(--sunk)" class="stack tight">
            <label class="sub" style="display:block">Gemini API Key（可选，留空自动读取本机环境变量 <code>GOOGLE_API_KEY</code> / <code>GEMINI_API_KEY</code>）</label>
            <input type="password" id="geminiKeyIn" class="mono" value="${PS.esc(s.geminiApiKey || '')}" placeholder="AIza...（留空则走环境变量）">
          </div>` : ''}
          ${s.aiBackend === 'api' ? `
          <div style="padding:12px;border-radius:10px;background:var(--sunk)" class="stack tight">
            <div class="row" style="gap:6px;flex-wrap:wrap">
              <span class="sub" style="font-size:12px;font-weight:600">一键预设：</span>
              <button type="button" class="btn s" data-api-preset="deepseek">DeepSeek</button>
              <button type="button" class="btn s" data-api-preset="openai">OpenAI</button>
              <button type="button" class="btn s" data-api-preset="openrouter">OpenRouter</button>
              <button type="button" class="btn s" data-api-preset="ollama">Ollama 本机</button>
            </div>
            <div><label class="sub" style="display:block;margin-bottom:4px">API Base URL（OpenAI 兼容接口）</label><input type="url" id="apiBaseUrlIn" class="mono" value="${PS.esc(s.apiBaseUrl || 'https://api.deepseek.com/v1')}" placeholder="https://api.deepseek.com/v1"></div>
            <div class="sys-2col">
              <div><label class="sub" style="display:block;margin-bottom:4px">API Key（Ollama 本机可留空）</label><input type="password" id="apiKeyIn" class="mono" value="${PS.esc(s.apiKey || '')}" placeholder="sk-..."></div>
              <div><label class="sub" style="display:block;margin-bottom:4px">API 模型名</label><input type="text" id="apiModelIn" class="mono" value="${PS.esc(s.apiModel || 'deepseek-chat')}" placeholder="deepseek-chat / gpt-4o-mini"></div>
            </div>
          </div>` : ''}
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <button type="button" class="btn s" id="testAiBtn">${PS.icon('spark', 'sm')}测试 AI 连通性</button>
            <span class="sub" id="testAiStatus" style="font-size:12px">切换引擎或填写 API Key 后可立即验证是否可用</span>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">Obsidian 知识库根目录（只读 · <a href="#kb">去选接入文件夹 ›</a>）</label>
            <div class="row" style="gap:6px">
              <input type="text" id="obPath" class="grow" value="${PS.esc(s.obsidianPath)}">
              ${PS.canPickPath() ? '<button type="button" class="btn s" id="pickObBtn">选文件夹…</button>' : ''}
            </div>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">统一视频工程根目录（定稿自动建目录 / 打包自动扫描）</label>
            <div class="row" style="gap:6px">
              <input type="text" id="projRootIn" class="grow" value="${PS.esc(s.projectRoot || '~/Videos/YingXuStudio')}">
              ${PS.canPickPath() ? '<button type="button" class="btn s" id="pickProjBtn">选文件夹…</button>' : ''}
            </div>
          </div>
          <div>
            <label class="row" style="gap:8px;margin-bottom:8px"><input type="checkbox" id="proactiveEnabledIn" ${s.proactiveEnabled ? 'checked' : ''}>启用后台巡检</label>
            <p class="sub" style="margin-bottom:12px">开启后会扫描收件目录与运营信号，也可能连接已配置的对标平台。关闭时仍可手动导入视频。</p>
            <label class="sub" for="watchDirIn" style="display:block;margin-bottom:4px">原片收件目录（启用监听后从此处发现新视频）</label>
            <div class="row" style="gap:6px">
              <input type="text" id="watchDirIn" class="grow mono" value="${PS.esc(s.watchDir || '')}" placeholder="请选择用于接收原片的目录">
              ${PS.canPickPath() ? '<button type="button" class="btn s" data-pick-dir="watchDirIn">选文件夹…</button>' : ''}
            </div>
          </div>
          <div>
            <label class="sub" for="chromeProfileIn" style="display:block;margin-bottom:4px">专用浏览器数据目录（关闭专用浏览器后重新打开生效）</label>
            <div class="row" style="gap:6px">
              <input type="text" id="chromeProfileIn" class="grow mono" value="${PS.esc(s.chromeProfile || '')}" placeholder="选择独立目录，避免使用个人浏览器目录">
              ${PS.canPickPath() ? '<button type="button" class="btn s" data-pick-dir="chromeProfileIn">选文件夹…</button>' : ''}
            </div>
            <div class="sub" style="margin-top:5px">建议使用独立的空文件夹。更换目录后，需在专用浏览器中重新登录平台。</div>
          </div>
        </div>

        <div class="card stack">
          <div class="card-h">
            <h3>独立剪辑 Agent（剪辑工作台专用）</h3>
            <span class="pill accent">${(s.cutAgentBackend && s.cutAgentBackend !== 'inherit') ? s.cutAgentBackend : '跟随全局'}</span>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:6px">可与写作拆分（例如写作和剪辑都用 Gemini，或剪辑单独挂自定义剪辑 Agent）</label>
            <div class="seg" style="flex-wrap:wrap">
              <button class="${(!s.cutAgentBackend || s.cutAgentBackend === 'inherit') ? 'on' : ''}" data-caib="inherit">跟随全局</button>
              <button class="${s.cutAgentBackend === 'gemini-api' ? 'on' : ''}" data-caib="gemini-api">Gemini API</button>
              <button class="${s.cutAgentBackend === 'agy' ? 'on' : ''}" data-caib="agy">Antigravity</button>
              <button class="${s.cutAgentBackend === 'gemini' ? 'on' : ''}" data-caib="gemini">Gemini CLI</button>
              <button class="${s.cutAgentBackend === 'claude' ? 'on' : ''}" data-caib="claude">Claude Code</button>
              <button class="${s.cutAgentBackend === 'codex' ? 'on' : ''}" data-caib="codex">Codex</button>
              <button class="${s.cutAgentBackend === 'custom' ? 'on' : ''}" data-caib="custom">自定义命令</button>
            </div>
          </div>
          <div><label class="sub" style="display:block;margin-bottom:4px">剪辑 Agent 模型（留空则沿用所选引擎默认）</label><input type="text" id="cutModelIn" class="mono" value="${PS.esc(s.cutAgentModel || '')}" placeholder="如 claude-sonnet-4-5 / neon / 留空"></div>
          <div><label class="sub" style="display:block;margin-bottom:4px">自定义剪辑 CLI / Skill 命令（选「自定义命令」时生效）</label><input type="text" id="cutCmdIn" class="mono" value="${PS.esc(s.cutAgentCmd || '')}" placeholder="自定义命令及参数"></div>
          <div><label class="sub" style="display:block;margin-bottom:4px">本地语音转写引擎（原片转带时间戳逐字稿）</label>
            <select id="trEng"><option value="faster-whisper">faster-whisper（Windows 本地转写）</option></select>
          </div>
          <label class="row" style="gap:8px;padding:9px 11px;border-radius:9px;background:var(--sunk);cursor:pointer;font-size:12.5px">
            <input type="checkbox" id="cutAllowExecIn" ${s.cutAgentAllowExec ? 'checked' : ''} style="accent-color:var(--accent)">
            <span><b>授权剪辑工具执行脚本</b>（允许在当前期次工程目录内跑动效剪辑与封面脚本）</span>
          </label>
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <button class="btn s primary" id="saveAiCfg">保存 AI 与目录配置并重扫 Obsidian</button>
            <button class="btn s" id="btnCheckDeps">检查本机环境与可选依赖</button>
          </div>
        </div>

        <div class="card stack">
          <div class="card-h">
            <h3>🤖 外部 Agent MCP 接入（边聊边操控面板）</h3>
            <span class="pill good">MCP · SSE 实时联动</span>
          </div>
          <p class="sub m0" style="font-size:12.5px;line-height:1.6">
            接入后，你可以直接在 <b>Antigravity / Claude Code / Codex</b> 里用自然语言驱动 映序工坊：读 KPI 与当前进度、接管录好的原片（转写 / A-B roll / 前 3 秒 Hook / 6 动机标题）、按轻/中/重动效出片做封面、自动填表，本桌面窗口会通过 SSE 实时同步弹出预览。
          </p>
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <button type="button" class="btn primary s" data-mcp-install="antigravity">一键接入 Antigravity</button>
            <button type="button" class="btn s" data-mcp-install="claude">一键接入 Claude Code</button>
            <button type="button" class="btn s" data-mcp-install="codex">一键接入 Codex</button>
            <button type="button" class="btn s" id="btnCopyMcpJson">复制 MCP JSON 配置</button>
          </div>
          <div class="sub mono" style="font-size:11.5px">注册前可先复制并查看配置。接入后请重启对应客户端。</div>
        </div>

        <div class="card stack">
          <div class="card-h">
            <h3>飞书通知</h3>
            <span class="pill ${d.feishuEnabled ? 'good' : ''}">${d.feishuEnabled ? '✓ 已连接' : '未启用'}</span>
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">群机器人 Webhook（平台掉线、每日采数完成后自动提醒）</label>
            <input type="url" id="fsHook" value="${PS.esc(d.feishuWebhook)}" placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/...">
          </div>
          <div class="row">
            <button class="btn primary s" id="fsTest">测试发送</button>
            <button class="btn s" id="fsSave">保存</button>
            <span class="sub">保存后立即生效，不用重启</span>
          </div>
        </div>

        <div class="card stack">
          <div class="card-h">
            <h3>本地维护</h3>
          </div>
          <div class="sub">切换电脑时请优先重新登录平台账号。导出的 Cookies 包含登录凭据，仅限自己保管和迁移。</div>
          <div class="row" style="border-top:1px solid var(--line-soft);padding-top:10px;flex-wrap:wrap;gap:8px">
            <button class="btn s" id="btnExportCookies">导出 Cookies（迁移到新电脑）</button>
            <button class="btn s" id="btnImportCookies">导入旧电脑 Cookies</button>
            <span class="grow"></span>
            <button class="btn danger s" id="resetDemo">重置本地浏览器缓存</button>
          </div>
        </div>
      </section>

      <div class="sys-sec">
        <h2>本机服务实时动态</h2>
        <span>最近 ${PS.S.daemonLogs.length} 条本地执行记录</span>
      </div>
      <section class="card">
        <div class="sys-scroll">
          ${PS.S.daemonLogs.map(l => `<div class="flog">
            <span class="tm">${PS.esc(l.ts)}</span>
            <b>${PS.esc(l.ep)}</b>
            <span class="pill">${PS.esc(l.plat)}</span>
            <span class="sub clip1 grow">${PS.esc(l.action)} · ${PS.esc(l.result)}</span>
          </div>`).join('')}
        </div>
      </section>
    `);

    const applySysRes = res => {
      if (res.chromeStatus) {
        PS.S.chromeStatus = res.chromeStatus;
        PS.S.daemon.chromeOnline = !!res.chromeStatus.online;
        PS.S.daemon.chromePort = res.chromeStatus.port || PS.S.daemon.chromePort;
      }
      if (res.platformStatus) PS.S.platformStatus = { ...PS.S.platformStatus, ...res.platformStatus };
      if (res.daemonLogs) PS.S.daemonLogs = res.daemonLogs;
      if (res.last_metrics_at) PS.S.daemon.lastMetricsAt = res.last_metrics_at;
      if (res.analytics) PS.S.analytics = res.analytics;
      if (res.followersLive) {
        PS.S.liveFollowerPlats = Object.keys(res.followersLive);
        for (const [pid, dayMap] of Object.entries(res.followersLive)) {
          if (dayMap && Object.keys(dayMap).length) PS.S.followers[pid] = { ...dayMap };
        }
      }
      PS.save();
    };

    const runBtn = async (btn, busyText, fn) => {
      const old = btn.innerHTML;
      btn.disabled = true;
      btn.textContent = busyText;
      try {
        await fn();
      } catch (err) {
        PS.toast(err.message || '操作失败', 'warn');
      } finally {
        btn.disabled = false;
        btn.innerHTML = old;
      }
    };

    if (!active.length) {
      main.querySelectorAll('#btnDocAll, #btnLoginAll, #btnSyncCur, #btnMetrics, #btnFollowers').forEach(btn => {
        btn.disabled = true;
        btn.title = '请先启用需要使用的平台';
      });
    }
    main.querySelector('#btnDocAll').onclick = e => runBtn(e.currentTarget, `正在探活 ${active.length} 平台…`, async () => {
      const res = await PS.api('POST', '/api/platforms/check', {});
      applySysRes(res);
      const okN = Object.values(res.results || {}).filter(r => r.state === 'ok').length;
      const totN = Object.keys(res.results || {}).length;
      PS.toast(`真实探活完成：${okN}/${totN} 个平台已登录`, okN === totN ? 'good' : 'warn');
      PS.pages.settings();
    });

    main.querySelector('#btnLoginAll').onclick = e => runBtn(e.currentTarget, '正在拉起专用 Chrome…', async () => {
      const res = await PS.api('POST', '/api/platforms/login', { platforms: active });
      applySysRes(res);
      PS.toast(`已在专用 Chrome (:${PS.S.daemon.chromePort}) 打开 ${res.opened?.length || 0} 个平台登录页，扫码后长期记住`, 'good');
      PS.pages.settings();
    });

    main.querySelector('#btnSyncCur')?.addEventListener('click', e => runBtn(e.currentTarget, '正在扫描后台链接…', async () => {
      const pe = (PS.S.publishEpisodes || [])[0];
      if (!pe) return PS.toast('暂无发布期次', 'warn');
      let hits = 0;
      for (const pid of active) {
        const st = pe.tasks?.[pid]?.state;
        if (st === 'awaiting_user' || st === 'scheduled') {
          const r = await PS.api('POST', `/api/publish/${pe.id}/sync`, { platform: pid });
          applySysRes(r);
          if (r.found) hits++;
        }
      }
      PS.toast(hits ? `已自动取回 ${hits} 个平台作品链接` : '扫描完毕，暂未发现新回填链接', hits ? 'good' : 'warn');
      PS.pages.settings();
    }));
    main.querySelector('#btnExportCookies')?.addEventListener('click', e => runBtn(e.currentTarget, '导出中…', async () => {
      if (!confirm('导出文件包含本机平台登录凭据，请保存在私密位置。确定导出吗？')) return;
      const res = await PS.api('POST', '/api/chrome/cookies/export', {});
      applySysRes(res);
      PS.toast(`已导出 ${res.count} 条 Cookies（${res.domainsCount} 域名）-> ${res.path}`, 'good');
      PS.pages.settings();
    }));
    main.querySelector('#btnImportCookies')?.addEventListener('click', () => {
      PS.modal({
        title: '导入旧电脑导出的 Cookies JSON',
        body: `<div class="stack">
          <p class="sub m0">选择本人的登录数据文件。迁移完成后请妥善清理导出的文件。</p>
          <div class="row">
            <input type="text" id="ckPathIn" class="mono grow" placeholder="D:/迁移/cookies-export.json">
            ${PS.canPickPath() ? '<button class="btn s" id="ckPathBtn">选文件…</button>' : ''}
          </div>
        </div>`,
        foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="ckImpGo">注入本机专用 Chrome</button>`,
        onOpen(mb, close) {
          mb.querySelector('#ckPathBtn')?.addEventListener('click', async () => {
            const path = await PS.pickNativePath({ exts: ['json'] });
            if (path) mb.querySelector('#ckPathIn').value = path;
          });
          mb.querySelector('#ckImpGo').onclick = async () => {
            const p = PS.cleanPath(mb.querySelector('#ckPathIn').value);
            if (!p) return PS.toast('请先填写 Cookie JSON 文件路径', 'warn');
            try {
              const res = await PS.api('POST', '/api/chrome/cookies/import', { path: p });
              applySysRes(res);
              close();
              PS.toast(`已注入 ${res.imported} 条 Cookies（跳过 ${res.failed} 条），点「全部检查」验证登录态 ✓`, 'good');
              PS.pages.settings();
            } catch (err) {
              PS.toast(err.message || '导入失败', 'warn');
            }
          };
        },
      });
    });
    main.querySelector('#btnMetrics').onclick = e => runBtn(e.currentTarget, '正在采集各平台作品流量…', async () => {
      const res = await PS.api('POST', '/api/collect/metrics', {});
      applySysRes(res);
      PS.toast(res.collected ? `已实测采集 ${res.collected} 条真实作品流量并写入 SQLite` : '暂未读到已登录平台作品，请确认登录态后重试', res.collected ? 'good' : 'warn');
      PS.pages.settings();
    });
    main.querySelector('#btnFollowers').onclick = e => runBtn(e.currentTarget, '正在采集粉丝…', async () => {
      const res = await PS.api('POST', '/api/collect/followers', {});
      applySysRes(res);
      PS.toast(res.collected ? `粉丝实测完成：成功采集 ${res.collected} 家平台并写入 SQLite` : '暂无已登录平台可采集，请先点「打开全部登录页」扫码', res.collected ? 'good' : 'warn');
      PS.pages.settings();
    });
    main.querySelector('#btnSyncSite')?.addEventListener('click', () => {
      PS.toast(`已检查 ${s.siteName} 站点配置`, 'good');
    });
    main.querySelectorAll('[data-mcp-install]').forEach(b => b.onclick = async e => {
      const target = b.dataset.mcpInstall;
      const btn = e.currentTarget;
      const old = btn.textContent;
      btn.disabled = true; btn.textContent = '写入配置中…';
      try {
        const res = await PS.api('POST', '/api/mcp/install', { target });
        PS.toast(`已注册 yingxu-studio MCP 到 ${res.target}（${res.path}），重启客户端生效 ✓`, 'good');
      } catch (err) {
        PS.toast(err.message || 'MCP 写入失败', 'warn');
      } finally {
        btn.disabled = false; btn.textContent = old;
      }
    });
    main.querySelector('#btnCopyMcpJson')?.addEventListener('click', async () => {
      try {
        const res = await PS.api('GET', '/api/mcp/config');
        await navigator.clipboard?.writeText(res.jsonSnippet || '');
        PS.toast(`已复制 映序工坊 MCP 配置（含 ${res.toolsCount} 个工具）✓`, 'good');
      } catch (err) {
        PS.toast(err.message || '复制失败', 'warn');
      }
    });

    main.querySelectorAll('[data-doc]').forEach(b => b.onclick = e => {
      const pid = b.dataset.doc;
      runBtn(e.currentTarget, '检查中…', async () => {
        const res = await PS.api('POST', '/api/platforms/check', { platforms: [pid] });
        applySysRes(res);
        const r = res.results?.[pid];
        PS.toast(`${PS.PLATFORMS[pid].name}：${r?.detail || '检查完成'}`, r?.state === 'ok' ? 'good' : 'warn');
        PS.pages.settings();
      });
    });
    main.querySelectorAll('[data-login]').forEach(b => b.onclick = e => {
      const pid = b.dataset.login;
      runBtn(e.currentTarget, '打开中…', async () => {
        const res = await PS.api('POST', '/api/platforms/login', { platforms: [pid] });
        applySysRes(res);
        PS.toast(`已在专用 Chrome 打开 ${PS.PLATFORMS[pid].name}，登录完成后点「检查」即可`, 'good');
        PS.pages.settings();
      });
    });
    main.querySelectorAll('[data-tog]').forEach(b => b.onclick = async () => {
      const pid = b.dataset.tog;
      const nextDisabled = !PS.S.platformStatus[pid].disabled;
      try {
        const res = await PS.api('PATCH', `/api/platforms/${pid}`, { disabled: nextDisabled });
        applySysRes(res);
      } catch {
        PS.S.platformStatus[pid].disabled = nextDisabled;
        PS.save();
      }
      PS.pages.settings();
    });

    main.querySelector('#fsTest').onclick = e => runBtn(e.currentTarget, '发送中…', async () => {
      const hook = main.querySelector('#fsHook').value.trim();
      const res = await PS.api('POST', '/api/feishu/test', { webhook: hook });
      applySysRes(res);
      PS.toast('飞书测试消息已发送 ✓', 'good');
      PS.pages.settings();
    });
    main.querySelector('#fsSave').onclick = async () => {
      d.feishuWebhook = main.querySelector('#fsHook').value.trim();
      d.feishuEnabled = !!d.feishuWebhook;
      try {
        await PS.api('PUT', '/api/settings', { feishuWebhook: d.feishuWebhook, feishuEnabled: d.feishuEnabled });
      } catch (err) { return PS.toast(err.message || '保存失败', 'warn'); }
      PS.save();
      PS.toast(`飞书配置已写入 ${PS.dataPath('config.yaml')}`, 'good');
      PS.pages.settings();
    };
    main.querySelectorAll('[data-aib]').forEach(b => b.onclick = async () => {
      if (s.aiBackend === b.dataset.aib) return;
      try {
        await PS.api('PUT', '/api/settings', { aiBackend: b.dataset.aib, aiModel: '' });
        s.aiBackend = b.dataset.aib;
        s.aiModel = '';
      } catch (err) { return PS.toast(err.message || '保存失败', 'warn'); }
      PS.save(); PS.pages.settings();
    });
    main.querySelectorAll('[data-caib]').forEach(b => b.onclick = async () => {
      if (s.cutAgentBackend === b.dataset.caib) return;
      try {
        await PS.api('PUT', '/api/settings', { cutAgentBackend: b.dataset.caib, cutAgentModel: '' });
        s.cutAgentBackend = b.dataset.caib;
        s.cutAgentModel = '';
      } catch (err) { return PS.toast(err.message || '保存失败', 'warn'); }
      PS.save(); PS.pages.settings();
    });
    const API_PRESETS = {
      deepseek: { base: 'https://api.deepseek.com/v1', model: 'deepseek-chat' },
      openai: { base: 'https://api.openai.com/v1', model: 'gpt-4o-mini' },
      openrouter: { base: 'https://openrouter.ai/api/v1', model: 'google/gemini-2.5-flash' },
      ollama: { base: 'http://127.0.0.1:11434/v1', model: 'qwen2.5:14b' },
    };
    main.querySelector('#apiBaseUrlIn')?.addEventListener('input', () => {
      const keyEl = main.querySelector('#apiKeyIn');
      if (keyEl && keyEl.value && keyEl.value === s.apiKey) keyEl.value = '';
    });
    main.querySelectorAll('[data-api-preset]').forEach(b => b.onclick = () => {
      const p = API_PRESETS[b.dataset.apiPreset];
      if (!p) return;
      const baseEl = main.querySelector('#apiBaseUrlIn');
      const modEl = main.querySelector('#apiModelIn');
      if (baseEl && baseEl.value.trim() !== p.base) {
        const keyEl = main.querySelector('#apiKeyIn');
        if (keyEl) keyEl.value = '';
        baseEl.value = p.base;
      }
      if (modEl) modEl.value = p.model;
      PS.toast(`已填入 ${b.textContent} 预设（填好 Key 后点「测试 AI 连通性」或保存）`, 'good');
    });

    main.querySelector('#testAiBtn')?.addEventListener('click', e => runBtn(e.currentTarget, '正在测试连通性…', async () => {
      const statusEl = main.querySelector('#testAiStatus');
      const payload = {
        aiBackend: s.aiBackend,
        aiModel: main.querySelector('#aiModelIn')?.value.trim() ?? s.aiModel,
      };
      if (main.querySelector('#apiBaseUrlIn')) payload.apiBaseUrl = main.querySelector('#apiBaseUrlIn').value.trim();
      if (main.querySelector('#apiKeyIn')) payload.apiKey = main.querySelector('#apiKeyIn').value.trim();
      if (main.querySelector('#apiModelIn')) payload.apiModel = main.querySelector('#apiModelIn').value.trim();
      if (main.querySelector('#geminiKeyIn')) payload.geminiApiKey = main.querySelector('#geminiKeyIn').value.trim();
      try {
        const r = await PS.api('POST', '/api/ai/test', payload);
        if (statusEl) {
          statusEl.style.color = 'var(--good)';
          statusEl.textContent = `✓ 连通成功：${r.backend} / ${r.model}（${r.latencyMs}ms）`;
        }
        PS.toast(`AI 连通测试通过：${r.backend}/${r.model} · ${r.latencyMs}ms ✓`, 'good');
      } catch (err) {
        if (statusEl) {
          statusEl.style.color = 'var(--warn)';
          statusEl.textContent = `✗ ${err.message || '测试失败'}`;
        }
        throw err;
      }
    }));

    main.querySelector('#saveAiCfg').onclick = async e => {
      const button = e.currentTarget;
      const s = { ...PS.S.settings };
      s.aiModel = main.querySelector('#aiModelIn').value.trim();
      if (main.querySelector('#apiBaseUrlIn')) s.apiBaseUrl = main.querySelector('#apiBaseUrlIn').value.trim();
      if (main.querySelector('#apiKeyIn')) s.apiKey = main.querySelector('#apiKeyIn').value.trim();
      if (main.querySelector('#apiModelIn')) s.apiModel = main.querySelector('#apiModelIn').value.trim();
      if (main.querySelector('#geminiKeyIn')) s.geminiApiKey = main.querySelector('#geminiKeyIn').value.trim();
      s.cutAgentModel = main.querySelector('#cutModelIn').value.trim();
      s.cutAgentCmd = main.querySelector('#cutCmdIn').value.trim();
      s.cutAgentAllowExec = !!main.querySelector('#cutAllowExecIn')?.checked;
      s.obsidianPath = PS.cleanPath(main.querySelector('#obPath').value);
      s.projectRoot = PS.cleanPath(main.querySelector('#projRootIn').value);
      s.proactiveEnabled = !!main.querySelector('#proactiveEnabledIn')?.checked;
      s.watchDir = PS.cleanPath(main.querySelector('#watchDirIn').value);
      s.chromeProfile = PS.cleanPath(main.querySelector('#chromeProfileIn').value);
      s.transcribeEngine = main.querySelector('#trEng').value;
      button.disabled = true;
      try {
        await PS.api('PUT', '/api/settings', {
          aiBackend: s.aiBackend,
          aiModel: s.aiModel,
          apiBaseUrl: s.apiBaseUrl,
          apiKey: s.apiKey,
          apiModel: s.apiModel,
          geminiApiKey: s.geminiApiKey,
          cutAgentBackend: s.cutAgentBackend || 'inherit',
          cutAgentModel: s.cutAgentModel,
          cutAgentCmd: s.cutAgentCmd,
          cutAgentAllowExec: s.cutAgentAllowExec,
          obsidianPath: s.obsidianPath,
          projectRoot: s.projectRoot,
          proactiveEnabled: s.proactiveEnabled,
          watchDir: s.watchDir,
          chromeProfile: s.chromeProfile,
          transcribeEngine: s.transcribeEngine,
        });
        await PS.syncFromBackend();
        if (!PS.backendOnline) {
          PS.toast('配置已提交，但未能重新读取，请稍后刷新并核对目录。', 'warn');
          return;
        }
        PS.toast(`全局与独立剪辑 Agent 配置已写入 ${PS.dataPath('config.yaml')} ✓`, 'good');
      } catch (err) {
        PS.toast(err.message || '无法保存本地配置', 'warn');
        return;
      } finally {
        button.disabled = false;
      }
      PS.save(); PS.pages.settings();
    };
    main.querySelector('#pickObBtn')?.addEventListener('click', async () => {
      const p = await PS.pickNativePath({ mode: 'dir' });
      if (p) main.querySelector('#obPath').value = p;
    });
    main.querySelector('#pickProjBtn')?.addEventListener('click', async () => {
      const p = await PS.pickNativePath({ mode: 'dir' });
      if (p) main.querySelector('#projRootIn').value = p;
    });
    main.querySelectorAll('[data-pick-dir]').forEach(btn => btn.onclick = async () => {
      const p = await PS.pickNativePath({ mode: 'dir' });
      if (p) main.querySelector('#' + btn.dataset.pickDir).value = p;
    });
    main.querySelector('#btnCheckDeps')?.addEventListener('click', () => PS.openOnboarding(4));
    main.querySelector('#btnCliRefresh')?.addEventListener('click', async () => {
      try {
        const res = await PS.api('GET', '/api/cli-adapters');
        if (res.adapters) PS.S.cliAdapters = res.adapters;
        PS.save();
        PS.toast('已刷新官方 CLI 状态 ✓', 'good');
        PS.pages.settings();
      } catch (err) { PS.toast(err.message || '刷新失败', 'warn'); }
    });
    main.querySelector('#btnDyCliLogin')?.addEventListener('click', async () => {
      PS.toast('正在向抖音官方 CLI 申请扫码二维码…', 'accent');
      try {
        const res = await PS.api('POST', '/api/cli-adapters/douyin/login-begin');
        if (res.alreadyLoggedIn) {
          await PS.syncFromBackend().catch(() => {});
          PS.toast('抖音官方 CLI 已处于有效登录态 ✓', 'good');
          return PS.pages.settings();
        }
        PS.modal({
          title: '扫码连接抖音官方 CLI',
          body: `<div class="stack" style="align-items:center;text-align:center">
            <p class="sub m0" style="text-align:left;line-height:1.6">请用手机抖音 App「扫一扫」扫描下方二维码完成授权。使用前请知悉<a href="https://lf3-cdn-tos.draftstatic.com/obj/ies-hotsoon-draft/microapp/86028a46-aa98-44d8-96eb-7b6add11cbe9.html" target="_blank" rel="noopener">抖音 CLI 使用说明</a>；手机端确认后，点下方「我已扫码，完成授权」。</p>
            ${res.qrDataUrl
              ? `<div style="padding:12px;background:#fff;border-radius:14px;border:1px solid var(--line);display:inline-flex;align-items:center;justify-content:center;margin:4px 0"><img src="${res.qrDataUrl}" alt="抖音官方 CLI 登录二维码" style="width:220px;height:220px;display:block"></div>`
              : (res.verificationUrl ? `<div class="card" style="width:100%;text-align:left"><div class="sub">未能直接加载二维码图片，请用手机扫码打开：</div><code class="mono" style="font-size:11.5px;word-break:break-all">${PS.esc(res.verificationUrl)}</code></div>` : '<div class="sub">未返回二维码，请重试</div>')}
            ${res.expiresAt ? `<div class="sub mono" style="font-size:11px">二维码有效期至：${PS.esc(res.expiresAt)}</div>` : ''}
          </div>`,
          foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="btnDyCliDone">我已扫码，完成授权</button>`,
          onOpen(mb, close) {
            mb.querySelector('#btnDyCliDone').onclick = async () => {
              try {
                const fin = await PS.api('POST', '/api/cli-adapters/douyin/login-complete');
                if (fin.adapters) PS.S.cliAdapters = fin.adapters;
                if (fin.loggedIn) {
                  PS.save(); close();
                  PS.toast('抖音官方 CLI 授权成功 ✓', 'good');
                  PS.pages.settings();
                } else if (fin.pending) {
                  PS.toast('尚未检测到扫码确认，请在手机端确认后再点一次', 'wait');
                } else {
                  PS.toast(fin.error || '授权未完成，请重试', 'warn');
                }
              } catch (e) { PS.toast(e.message || '校验失败', 'warn'); }
            };
          },
        });
      } catch (err) { PS.toast(err.message || '发起扫码失败', 'warn'); }
    });
    main.querySelector('#btnOnboardingTop')?.addEventListener('click', () => PS.openOnboarding(1));
    main.querySelector('#btnOnboarding')?.addEventListener('click', () => PS.openOnboarding(1));
    main.querySelector('#resetDemo')?.addEventListener('click', () => PS.resetDemo());
  };
  PS.pages.system = PS.pages.settings;

  // 关于 Windows 版及本地数据
  PS.pages.releases = function () {
    PS.shell('releases', [['系统', '#settings'], ['关于映序工坊', '#releases']], `
      <div class="ph">
        <div class="row">
          <img src="/img/yingxu.svg" width="46" height="46" alt="">
          <div><h1>映序工坊</h1><p>Windows 版 · v0.7.0</p></div>
        </div>
        <a class="btn" href="#settings">返回系统设置</a>
      </div>
      <section class="card stack">
        <h3 class="m0">从哪里开始</h3>
        <div><a href="#pool">新建选题</a>，撰写口播稿，定稿后用提词器录制视频。</div>
        <div><a href="#cut/import">导入原片</a>，选择视频和可选的 SRT 字幕。已载入字幕时可以直接剪辑。</div>
        <div>导入字幕或完成本地转写后，在剪辑台点「手动校对」，按时间逐句修改并一次保存。校对无需外部 AI，已导出的视频需重新渲染。</div>
        <div><a href="#materials">浏览视觉素材</a>，按主题筛选参考案例。第三方作品使用范围以原作者授权为准。</div>
        <div><a href="#settings">检查本机环境</a>，配置模型与发布平台。调用外部工具可能消耗额度。</div>
      </section>
      <section class="card stack">
        <h3 class="m0">本机数据</h3>
        <div>视频工程保存在 <code class="mono">${PS.esc(PS.S.settings.projectRoot)}</code></div>
        <div>${PS.dataDir ? '当前数据目录为' : '默认数据目录为'} <code class="mono" id="aboutDataDir">${PS.esc(PS.dataPath())}</code></div>
        <div>本机配置文件为 <code class="mono" id="aboutConfigPath">${PS.esc(PS.dataPath('config.yaml'))}</code></div>
        <div class="sub">迁移前请关闭程序并备份工程与数据目录。配置文件可能包含密钥，请勿公开分享。</div>
      </section>
      <section class="card stack">
        <h3 class="m0">开源声明</h3>
        <div>映序工坊基于 Park Studio 开源项目适配。原项目采用 MIT 许可证。</div>
        <div class="sub">Copyright (c) 2026 Park (zinan92) · 完整许可见随附文件。</div>
      </section>
    `, 'narrow');
  };

  // ==================== 3. 知识库（Obsidian 接入文件夹总览与检索，取代零散「说过的话」） ====================
  let kbFolder = '';
  let kbQuery = '';
  let kbNoteIdx = 0;

  PS.pages.kb = async function () {
    let kb = PS.S.kb;
    try {
      kb = await PS.api('GET', '/api/kb/folders');
      PS.S.kb = kb;
    } catch (e) {}
    kb = kb || { path: PS.S.settings.obsidianPath, mounted: false, totalNotes: 0, folders: [] };
    const folders = kb.folders || [];
    if (kbFolder && !folders.some(f => f.name === kbFolder)) kbFolder = '';
    if (!kbFolder && !kbQuery && folders.length) {
      kbFolder = (folders.find(f => /原始输出|writing|定位/i.test(f.name)) || folders[0]).name;
    }

    let notes = [];
    try {
      const r = await PS.api('GET', `/api/kb/notes?folder=${encodeURIComponent(kbFolder)}&q=${encodeURIComponent(kbQuery)}&limit=60`);
      notes = r.items || [];
    } catch (e) {}
    if (kbNoteIdx >= notes.length) kbNoteIdx = 0;
    const curNote = notes[kbNoteIdx] || null;
    const enabledN = folders.filter(f => f.enabled).length;

    const main = PS.shell('kb', [['系统', '#settings'], ['知识库 · Obsidian', '#kb']], `
      <div class="ph">
        <div>
          <h1>知识库（Obsidian）</h1>
          <p>直接展示本机 Obsidian 挂载的文件夹（<span class="mono">${PS.esc(kb.path)}</span> · ${folders.length} 个目录 · 共 ${kb.totalNotes} 篇笔记 · 已启用 ${enabledN} 个供 AI 写稿/审稿参考）。</p>
        </div>
        <div class="acts">
          <input type="search" id="kbSearch" value="${PS.esc(kbQuery)}" placeholder="搜索当前或全库笔记…" style="width:220px">
          <a class="btn" href="#settings">改目录路径</a>
        </div>
      </div>

      ${!kb.mounted ? `<div class="card stack">
        <b>尚未找到 Obsidian 知识库目录</b>
        <p class="sub m0">当前路径 <code class="mono">${PS.esc(kb.path)}</code> 不存在。点击右上角「改目录路径」指向你的 Obsidian Vault 根目录即可只读接入。</p>
      </div>` : `
      <div class="kb-grid">
        <div class="card flush stack tight" style="padding:10px;max-height:72vh;overflow-y:auto">
          <div class="row" style="padding:4px 6px 8px;border-bottom:1px solid var(--line-soft)">
            <b style="font-size:13px">接入的文件夹</b>
            <span class="grow"></span>
            <button type="button" class="link-muted" id="kbAllBtn" style="font-size:11.5px">${kbFolder ? '看全部' : '全部已选'}</button>
          </div>
          ${folders.map(f => `<div class="row" style="padding:6px 8px;border-radius:8px;background:${kbFolder === f.name ? 'var(--accent-soft)' : 'transparent'};cursor:pointer;gap:8px" data-kbf="${PS.esc(f.name)}">
            <input type="checkbox" data-kb-en="${PS.esc(f.name)}" ${f.enabled ? 'checked' : ''} title="允许 AI 写稿/审稿参考此文件夹" style="cursor:pointer;accent-color:var(--accent)">
            <span class="clip1 grow" style="font-size:13px;font-weight:${kbFolder === f.name ? 700 : 500}">${PS.esc(f.name)}</span>
            <span class="sub mono" style="font-size:11px">${f.count}</span>
          </div>`).join('')}
        </div>

        <div class="card flush src-list" style="max-height:72vh;overflow-y:auto">
          <div class="src-issue-h">
            <div class="min0">
              <div class="sub" style="font-size:11.5px">${kbQuery ? `搜索「${PS.esc(kbQuery)}」` : (kbFolder ? '当前文件夹' : '全部已启用文件夹')}</div>
              <b class="clip1" style="font-size:14px">${PS.esc(kbFolder || '全库检索')} · ${notes.length} 篇</b>
            </div>
          </div>
          ${notes.map((n, i) => `<div class="src-row ${i === kbNoteIdx ? 'on' : ''}" data-kbi="${i}">
            <div class="src-meta"><span class="sub">${PS.esc(n.tag)} · ${PS.esc(n.date.slice(0, 10))}</span></div>
            <div><button class="src-t" type="button" data-kbi="${i}">${PS.esc(n.title)}</button></div>
            ${n.excerpt ? `<p class="src-x">${PS.esc(n.excerpt)}</p>` : ''}
          </div>`).join('') || '<div style="padding:24px" class="sub">该目录下暂无匹配笔记</div>'}
        </div>

        <div class="card src-read" style="max-height:72vh;overflow-y:auto">
          ${curNote ? `
            <div class="stack tight" style="padding-bottom:12px;border-bottom:1px solid var(--line-soft)">
              <div class="row">
                <span class="pill">${PS.esc(curNote.tag)}</span>
                <span class="sub mono" style="font-size:11.5px">${PS.esc(curNote.file)} · ${curNote.words} 字</span>
                <span class="grow"></span>
                <button class="btn primary s" id="kbAddTopic">+ 加入选题池</button>
              </div>
              <h2 class="m0" style="font-size:18px">${PS.esc(curNote.title)}</h2>
            </div>
            <div class="md-body" style="margin-top:12px">${PS.md(curNote.body || '')}</div>
          ` : '<div style="padding:28px" class="sub">左侧选择文件夹和笔记查看全文。</div>'}
        </div>
      </div>`}
    `);

    main.querySelector('#kbSearch')?.addEventListener('keydown', e => {
      if (e.key === 'Enter') { kbQuery = e.target.value.trim(); kbNoteIdx = 0; PS.pages.kb(); }
    });
    main.querySelector('#kbAllBtn')?.addEventListener('click', () => { kbFolder = ''; kbNoteIdx = 0; PS.pages.kb(); });
    main.querySelectorAll('[data-kbf]').forEach(row => row.onclick = e => {
      if (e.target.matches('input[type=checkbox]')) return;
      kbFolder = row.dataset.kbf;
      kbNoteIdx = 0;
      PS.pages.kb();
    });
    main.querySelectorAll('[data-kb-en]').forEach(box => box.onchange = async () => {
      const enabled = [...main.querySelectorAll('[data-kb-en]:checked')].map(x => x.dataset.kbEn);
      const r = await PS.api('PUT', '/api/kb/folders', { enabled });
      PS.S.kb = r.kb;
      PS.toast(`已更新 AI 知识库接入范围（${enabled.length} 个文件夹）`, 'good');
    });
    main.querySelectorAll('[data-kbi]').forEach(el => el.onclick = () => {
      kbNoteIdx = +el.dataset.kbi;
      PS.pages.kb();
    });
    main.querySelector('#kbAddTopic')?.addEventListener('click', async () => {
      if (!curNote) return;
      const created = await PS.api('POST', '/api/topics', { title: curNote.title, source_ref: `知识库 · ${curNote.tag}`, body: curNote.body || '' });
      PS.S.topics.unshift(created);
      PS.save();
      PS.toast('已从知识库加入「选题池」 ✓', 'good');
    });
  };
  // 知识树已彻底移除（旧链接静默重定向到知识库）
  PS.pages.said = PS.pages.kb;
  PS.pages.tree = PS.pages.kb;

  // ==================== 4. 咨询客户 CRM（#clients · SQLite 持久化，零虚构客户） ====================
  PS.pages.clients = function () {
    const list = PS.S.clients || [];
    const STAGES = ['新线索', '已约时间', '已成交', '已暂停'];
    const totalAmt = list.filter(c => c.stage === '已成交').reduce((a, c) => a + (Number(c.amount) || 0), 0);

    const main = PS.shell('clients', [['运营', '#ops'], ['咨询客户 CRM', '#clients']], `
      <div class="ph">
        <div>
          <h1>咨询客户 CRM</h1>
          <p>记录从内容流量转化的 1v1 咨询与合作线索（SQLite 本地持久化，零虚构示例客户）。</p>
        </div>
        <div class="acts">
          <button class="btn primary" id="addClientBtn">${PS.icon('plus', 'sm')}新增客户</button>
        </div>
      </div>

      ${!list.length ? PS.previewCard({
        badge: '空状态 · 零虚构客户数据',
        title: '还没有录入咨询客户',
        desc: `点击右上角「新增客户」开始追踪你的咨询线索、来源作品、阶段与成交金额。所有记录仅保存在本机 ${PS.dataPath('studio.db')}。`,
        img: '',
        primaryBtn: `<button class="btn primary s" id="addClientBtn2">${PS.icon('plus', 'sm')}录入第一位客户</button>`,
      }) : `
        <div class="kpi-row" style="grid-template-columns:repeat(3,minmax(0,1fr))">
          <div class="kpi-card"><div class="kpi-lab">客户总数</div><div class="kpi-val">${list.length}</div></div>
          <div class="kpi-card"><div class="kpi-lab">已成交</div><div class="kpi-val" style="color:var(--good)">${list.filter(c => c.stage === '已成交').length}</div></div>
          <div class="kpi-card"><div class="kpi-lab">累计成交金额</div><div class="kpi-val" style="color:var(--accent)">¥${PS.fmt(totalAmt)}</div></div>
        </div>
        <section class="card pad-0">
          <div class="tbl-wrap"><table class="tbl">
            <thead><tr><th>客户</th><th>领域</th><th>来源</th><th>阶段</th><th class="n">金额</th><th>下一步</th><th>备注</th><th class="n">操作</th></tr></thead>
            <tbody>${list.map(c => `<tr>
              <td><b>${PS.esc(c.name)}</b></td>
              <td class="sub">${PS.esc(c.niche || '–')}</td>
              <td class="sub">${PS.esc(c.source || '–')}</td>
              <td>
                <select data-cstage="${c.id}" style="width:105px;padding:3px 6px;font-size:12px">
                  ${STAGES.map(st => `<option value="${st}" ${c.stage === st ? 'selected' : ''}>${st}</option>`).join('')}
                </select>
              </td>
              <td class="n mono">¥${PS.fmt(c.amount || 0)}</td>
              <td class="sub">${PS.esc(c.next || '–')}</td>
              <td class="sub" style="max-width:220px">${PS.esc(c.note || '')}</td>
              <td class="n"><button type="button" class="btn s" data-cdel="${c.id}">删除</button></td>
            </tr>`).join('')}</tbody>
          </table></div>
        </section>
      `}
    `, 'mid');

    const openAdd = () => {
      PS.modal({
        title: '新增咨询客户',
        body: `<div class="stack tight">
          <div class="sys-2col">
            <div><label class="sub">客户姓名 *</label><input type="text" id="clName" placeholder="例如：张三"></div>
            <div><label class="sub">所在领域</label><input type="text" id="clNiche" placeholder="如 AI 独立开发 / 知识IP"></div>
          </div>
          <div class="sys-2col">
            <div><label class="sub">来源渠道 / 作品</label><input type="text" id="clSrc" placeholder="如 抖音 / YouTube / X"></div>
            <div><label class="sub">预估或成交金额（元）</label><input type="number" id="clAmt" value="0" min="0"></div>
          </div>
          <div><label class="sub">下一步动作</label><input type="text" id="clNext" placeholder="如 预约本周五沟通"></div>
          <div><label class="sub">备注</label><textarea id="clNote" rows="2" placeholder="需求痛点与背景…"></textarea></div>
        </div>`,
        foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="clSave">保存客户</button>`,
        onOpen(mb, close) {
          mb.querySelector('#clSave').onclick = async () => {
            const name = mb.querySelector('#clName').value.trim();
            if (!name) return PS.toast('请填写客户姓名', 'warn');
            try {
              const created = await PS.api('POST', '/api/clients', {
                name,
                niche: mb.querySelector('#clNiche').value.trim() || '知识IP',
                source: mb.querySelector('#clSrc').value.trim() || '自然流量',
                amount: Number(mb.querySelector('#clAmt').value) || 0,
                next_step: mb.querySelector('#clNext').value.trim() || '待沟通',
                note: mb.querySelector('#clNote').value.trim(),
              });
              PS.S.clients.unshift(created);
              PS.save();
              close();
              PS.toast(`已录入客户：${created.name} ✓`, 'good');
              PS.pages.clients();
            } catch (err) {
              PS.toast(err.message || '保存失败', 'warn');
            }
          };
        },
      });
    };
    main.querySelector('#addClientBtn')?.addEventListener('click', openAdd);
    main.querySelector('#addClientBtn2')?.addEventListener('click', openAdd);
    main.querySelectorAll('[data-cstage]').forEach(sel => sel.onchange = async () => {
      const id = +sel.dataset.cstage;
      const stage = sel.value;
      try {
        const upd = await PS.api('PATCH', `/api/clients/${id}`, { stage });
        const hit = PS.S.clients.find(x => x.id === id);
        if (hit) Object.assign(hit, upd);
        PS.save();
        PS.toast(`客户阶段已更新为「${stage}」 ✓`, 'good');
        PS.pages.clients();
      } catch (err) { PS.toast(err.message || '更新失败', 'warn'); }
    });
    main.querySelectorAll('[data-cdel]').forEach(b => b.onclick = async () => {
      const id = +b.dataset.cdel;
      try {
        await PS.api('DELETE', `/api/clients/${id}`);
        PS.S.clients = PS.S.clients.filter(x => x.id !== id);
        PS.save();
        PS.toast('客户记录已删除', 'good');
        PS.pages.clients();
      } catch (err) { PS.toast(err.message || '删除失败', 'warn'); }
    });
  };

  // ==================== 5. 个人网站接入（#site · 零硬编码域名，支持连通性与转化接口体检） ====================
  PS.pages.site = function () {
    const s = PS.S.settings || {};
    const main = PS.shell('site', [['系统', '#settings'], ['个人网站', '#site']], `
      <div class="ph">
        <div>
          <h1>个人网站与转化接口</h1>
          <p>配置你自己的个人主页、知识站或独立产品域名（零硬编码域名），联通「复盘 → 转化归因」的真实 UTM 数据。</p>
        </div>
        <div class="acts">
          <a class="btn" href="#conversion">查看转化归因 ›</a>
        </div>
      </div>

      <section class="card stack">
        <div class="sys-2col">
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">站点名称</label>
            <input type="text" id="siteNameIn" value="${PS.esc(s.siteName || '')}" placeholder="例如：我的个人站 / 产品名">
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">站点地址（URL）</label>
            <input type="url" id="siteUrlIn" class="mono" value="${PS.esc(s.siteUrl || '')}" placeholder="https://your-domain.com">
          </div>
        </div>
        <div class="sys-2col">
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">后台路径（可选）</label>
            <input type="text" id="siteAdminIn" class="mono" value="${PS.esc(s.siteAdminPath || '/admin')}" placeholder="/admin">
          </div>
          <div>
            <label class="sub" style="display:block;margin-bottom:4px">只读转化统计接口（返回 JSON { channels: [...] }）</label>
            <input type="text" id="siteDashIn" class="mono" value="${PS.esc(s.siteDashApi || '/api/admin/dashboard')}" placeholder="/api/admin/dashboard">
          </div>
        </div>
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <button class="btn primary" id="siteSaveBtn">保存站点配置</button>
          <button class="btn" id="siteTestBtn">${PS.icon('refresh', 'sm')}测试站点连通性</button>
          ${s.siteUrl ? `<a class="btn" href="${PS.esc(s.siteUrl)}" target="_blank" rel="noopener">打开我的网站 ↗</a>` : ''}
        </div>
        <div id="siteTestRes" hidden></div>
      </section>
    `, 'narrow');

    main.querySelector('#siteSaveBtn').onclick = async () => {
      const patch = {
        siteName: main.querySelector('#siteNameIn').value.trim(),
        siteUrl: main.querySelector('#siteUrlIn').value.trim(),
        siteAdminPath: main.querySelector('#siteAdminIn').value.trim() || '/admin',
        siteDashApi: main.querySelector('#siteDashIn').value.trim() || '/api/admin/dashboard',
        siteEnabled: !!main.querySelector('#siteUrlIn').value.trim(),
      };
      try {
        await PS.api('PUT', '/api/settings', patch);
        Object.assign(PS.S.settings, patch);
        PS.save();
        PS.toast(`个人网站配置已写入 ${PS.dataPath('config.yaml')} ✓`, 'good');
        PS.pages.site();
      } catch (err) { PS.toast(err.message || '保存失败', 'warn'); }
    };

    main.querySelector('#siteTestBtn').onclick = async e => {
      const btn = e.currentTarget;
      const box = main.querySelector('#siteTestRes');
      const old = btn.innerHTML;
      btn.disabled = true; btn.textContent = '探测站点中…';
      box.hidden = true;
      try {
        const res = await PS.api('POST', '/api/site/test', {
          siteUrl: main.querySelector('#siteUrlIn').value.trim(),
          siteDashApi: main.querySelector('#siteDashIn').value.trim(),
        });
        if (res.channels?.length) {
          PS.S.siteChannels = res.channels;
          PS.save();
        }
        box.hidden = false;
        box.className = res.ok ? 'callout-warm' : 'ps-err-banner danger';
        box.innerHTML = res.ok
          ? `<b>✓ 站点连通成功（HTTP ${res.statusCode}）</b><div class="sub">${PS.esc(res.url)} · ${res.channels?.length ? `已读到 ${res.channels.length} 个渠道转化数据` : '已连通（接口未返回 channels 字段）'}</div>`
          : `<b>⚠ 站点返回异常（HTTP ${res.statusCode}）</b><div class="sub">${PS.esc(res.error || '')}</div>`;
        PS.toast(res.ok ? '个人网站测试连通 ✓' : (res.error || '站点异常'), res.ok ? 'good' : 'warn');
      } catch (err) {
        box.hidden = false;
        box.className = 'ps-err-banner danger';
        box.innerHTML = `<b>⚠ 无法连接个人网站</b><div class="sub">${PS.esc(err.message || '连接失败')}</div>`;
        PS.toast(err.message || '测试失败', 'warn');
      } finally {
        btn.disabled = false; btn.innerHTML = old;
      }
    };
  };

  // ==================== 我的定位（有本机定位正本 positioning.json 时原样呈现 7 页签完整定位系统；否则走简洁 5 格编辑卡） ====================
  const SP_TABS = [
    ['overview', '定位三问'],
    ['growth', '增长飞轮'],
    ['difference', '差异化'],
    ['offers', '服务与定价'],
    ['profile', '对外简介'],
    ['principles', '原则与自测'],
    ['persona', '我的形象'],
  ];
  const SP_ICON = {
    video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3z"/>',
    eye: '<path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    funnel: '<path d="M3 5h18l-7 8v6l-4 2v-8z"/>',
    hand: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1.2-4 4.3-6 8-6s6.8 2 8 6"/>',
    files: '<path d="M8 3h8l4 4v12a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z"/><path d="M15 3v5h5M9 13h6M9 17h4"/>',
    check: '<circle cx="12" cy="12" r="9"/><path d="M8 12.5l2.5 2.5L16 9.5"/>',
    copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
    cycle: '<path d="M20 12a8 8 0 0 1-14 5.3M4 12a8 8 0 0 1 14-5.3"/><path d="M18 3v4h-4M6 21v-4h4"/>',
    arrow: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  };
  const spState = { tab: 'overview', pf: 'cn', editing: {} };
  const spWeekKey = () => { const d = new Date(); d.setDate(d.getDate() - ((d.getDay() + 6) % 7)); return d.toLocaleDateString('sv-SE'); };
  const loadSpChecks = () => { try { const x = JSON.parse(localStorage.getItem('ps-sp-checks') || '{}'); return x.week === spWeekKey() ? x.done || [] : []; } catch (_) { return []; } };
  let spChecks = loadSpChecks();

  PS.pages.position = function (sub) {
    const studio = PS.S.studioPositioning;
    if (!studio || !studio.positioning) {
      const pos = PS.S.positioning;
      const rows = [['你是谁（定位卡）', 'who'], ['你怎么赚钱', 'money'], ['你和别人哪里不一样', 'diff'], ['你守的规矩', 'rules'], ['对外简介', 'bio']];
      const main = PS.shell('position', [['系统', '#settings'], ['我的定位', '#position']], `
        <div class="ph"><div><h1>我的定位</h1><p>每次写稿、生成钩子和三路审稿都会自动带上这份定位（持久化到本地 SQLite）。</p></div><div class="acts"><button class="btn primary" id="savePos">保存定位</button></div></div>
        <div class="card stack">${rows.map(([l, k]) => `<div><label style="font-weight:600;font-size:13px;display:block;margin-bottom:4px">${l}</label><textarea data-pk="${k}" rows="2">${PS.esc(pos[k])}</textarea></div>`).join('')}</div>
      `, 'narrow');
      main.querySelector('#savePos').onclick = async () => {
        main.querySelectorAll('[data-pk]').forEach(t => { pos[t.dataset.pk] = t.value.trim(); });
        try {
          await PS.api('PUT', '/api/positioning', pos);
          PS.toast('定位已写入本地 SQLite ✓', 'good');
        } catch {
          PS.toast('定位已保存', 'good');
        }
        PS.save();
      };
      return;
    }

    if (SP_TABS.some(([k]) => k === sub)) spState.tab = sub;
    const tab = spState.tab;
    const p = studio.positioning;
    const pg = p.page || {};
    const ic = (name, cls = '') => `<svg class="sp-i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${SP_ICON[name] || SP_ICON.files}</svg>`;
    const ed = (path, text, cls = '') => `<span class="sp-ed ${cls}" contenteditable="plaintext-only" spellcheck="false" data-sp="${PS.esc(JSON.stringify(path))}">${PS.esc(text || '')}</span>`;
    const pill = text => (text ? `<span class="sp-pill">${ic('check')}${PS.esc(text)}</span>` : '');
    const secHead = (title, s, meta = '') => `<div class="sp-sh"><div><h3>${title}</h3>${s ? `<p>${s}</p>` : ''}</div>${meta}</div>`;
    const tabText = (key, field, fallback) => {
      const v = ((p.tabs || {})[key] || {})[field];
      return v ? ed(['positioning', 'tabs', key, field], v) : PS.esc(fallback);
    };
    const lead = (x, key, fallback) => {
      x = x || {};
      const base = ['positioning', 'tabs', key];
      return `<div class="sp-lead">${x.eyeline ? `<div class="sp-eyeline">${ed([...base, 'eyeline'], x.eyeline)}</div>` : ''}<h2>${x.h1 ? ed([...base, 'h1'], x.h1, 'pre') : PS.esc(fallback)}</h2>${x.lead ? `<p>${ed([...base, 'lead'], x.lead)}</p>` : ''}</div>`;
    };
    const flowHtml = compact => {
      const f = p.flow || { nodes: (p.flywheel ? p.flywheel.nodes : []).map(n => ({ t: n.t, s: n.s })) };
      const at = p.flow ? ['positioning', 'flow', 'nodes'] : ['positioning', 'flywheel', 'nodes'];
      const icons = ['video', 'eye', 'funnel', 'hand', 'files'];
      const steps = (f.nodes || []).map((n, i) => `${i ? `<span class="sp-flow-arrow">${ic('arrow')}</span>` : ''}
        <div class="sp-flow-step ${n.hot ? 'hot' : ''}"><span class="sp-tile tone-${i + 1}">${ic(n.icon || icons[i])}</span><b>${ed([...at, i, 't'], n.t)}</b><small>${ed([...at, i, 's'], n.s)}</small></div>`).join('');
      const br = f.branch;
      return `<div class="sp-flow ${compact ? 'compact' : ''}">
        <div class="sp-flow-track">${steps}</div>
        ${f.return ? `<div class="sp-flow-return">${ic('cycle')}<span>${ed(['positioning', 'flow', 'return'], f.return)}</span></div>` : ''}
        ${br ? `<div class="sp-flow-branch"><span>${ed(['positioning', 'flow', 'branch', 'label'], br.label)}</span><span class="sp-branch-steps">${(br.steps || []).map((x, i) => `${i ? ic('arrow') : ''}<b>${ed(['positioning', 'flow', 'branch', 'steps', i], x)}</b>`).join('')}</span></div>` : ''}
      </div>`;
    };

    let body = '';
    if (tab === 'overview') {
      const c = p.company || {}, tb = (p.tabs || {}).overview || {};
      const status = tb.status || ((p.questions || [])[(p.questions || []).length - 1] || {}).status;
      const coreKey = c.core_title ? 'core_title' : c.tagline_lead ? 'tagline_lead' : 'name';
      const lineKey = c.core_line ? 'core_line' : 'tagline';
      body = `
        <div class="sp-card-head"><h2>${tabText('overview', 'title', '核心定位')}</h2>${pill(status)}</div>
        <div class="sp-identity"><h2>${ed(['positioning', 'company', coreKey], c[coreKey])}</h2><p>${ed(['positioning', 'company', lineKey], c[lineKey] || '')}</p></div>
        <div class="sp-questions">${(p.questions || []).map((q, i) => `<article class="sp-question">
          <span class="sp-num">0${i + 1}</span>
          <div><div class="sp-q-label">${q.label ? ed(['positioning', 'questions', i, 'label'], q.label) : PS.esc(String(q.k || '').replace(/^.+?·\s*/, ''))}</div>
            <h3>${ed(['positioning', 'questions', i, 'title'], q.title)}</h3>
            <p>${ed(['positioning', 'questions', i, 'body'], q.body)}</p>
            ${q.bold ? `<span class="sp-note-line">${ed(['positioning', 'questions', i, 'bold'], q.bold)}</span>` : ''}</div>
        </article>`).join('')}</div>
        <div class="sp-entry"><span>对外的统一入口</span><b>私信「${ed(['positioning', 'company', 'keyword'], c.keyword)}」</b><button class="sp-text-btn" type="button" id="spCopyKw">${ic('copy')}复制</button></div>
        <div class="sp-divider"></div>
        ${secHead(tabText('overview', 'flow_title', '增长飞轮'), tb.flow_sub ? tabText('overview', 'flow_sub', '') : '', `<button class="sp-text-btn" type="button" data-sp-tab="growth">展开查看 ${ic('arrow')}</button>`)}
        ${flowHtml(true)}`;
    } else if (tab === 'growth') {
      const tb = (p.tabs || {}).growth || {};
      body = `${lead(tb, 'growth', '增长飞轮')}
        ${flowHtml(false)}
        <div class="sp-values">${(p.creed || []).map((x, i) => `<article><h3>${ed(['positioning', 'creed', i, 'h'], x.h)}${ed(['positioning', 'creed', i, 'hi'], x.hi)}</h3><p>${ed(['positioning', 'creed', i, 'p'], x.p)}</p></article>`).join('')}</div>
        <div class="sp-divider"></div>
        ${secHead(tabText('growth', 'steps_title', '从第一单走起来'), tb.steps_sub ? tabText('growth', 'steps_sub', '') : '')}
        <ol class="sp-seq">${(p.bootstrap || []).map((x, i) => `<li><span class="sp-num">${i + 1}</span><div><b>${ed(['positioning', 'bootstrap', i, 'b'], x.b)}</b><p>${ed(['positioning', 'bootstrap', i, 's'], x.s)}</p></div></li>`).join('')}</ol>`;
    } else if (tab === 'difference') {
      const tb = (p.tabs || {}).difference || {};
      body = `${lead(tb, 'difference', '差异化')}
        <div class="sp-questions">${(p.diff || []).map((x, i) => `<article class="sp-question"><span class="sp-num">0${i + 1}</span>
          <div><div class="sp-q-label">${ed(['positioning', 'diff', i, 'vs'], x.vs)}</div><h3>${ed(['positioning', 'diff', i, 'h'], x.h)}</h3><p>${ed(['positioning', 'diff', i, 'p'], x.p)}</p></div></article>`).join('')}</div>`;
    } else if (tab === 'offers') {
      const tb = (p.tabs || {}).offers || {};
      const rows = ((p.pricing || {}).rows || []).map((r, i) => `<tr>
        <td class="svc"><i class="sp-dot tone-${PS.esc(r.tone || 'base')}"></i>${ed(['positioning', 'pricing', 'rows', i, 'role'], r.role)}</td>
        <td><span class="sp-price tone-${PS.esc(r.tone || 'base')}">${ed(['positioning', 'pricing', 'rows', i, 'price'], r.price)}</span></td>
        <td class="unit">${ed(['positioning', 'pricing', 'rows', i, 'unit'], r.unit || '')}</td>
        <td>${ed(['positioning', 'pricing', 'rows', i, 'what'], r.what)}</td>
      </tr>`).join('');
      body = `<div class="sp-lead">${tb.eyeline ? `<div class="sp-eyeline">${ed(['positioning', 'tabs', 'offers', 'eyeline'], tb.eyeline)}</div>` : ''}<h2>${tabText('offers', 'h1', '服务与定价')}</h2>
          <p>${tb.lead ? ed(['positioning', 'tabs', 'offers', 'lead'], tb.lead) : ed(['positioning', 'pricing', 'sub'], (p.pricing || {}).sub)}</p></div>
        ${tb.note ? `<div class="sp-offer-note"><span class="sp-tile tone-4">${ic('hand')}</span><span>${ed(['positioning', 'tabs', 'offers', 'note'], tb.note)}</span></div>` : ''}
        <div class="sp-table"><table><thead><tr><th>服务</th><th>价格</th><th>规格</th><th>交付内容</th></tr></thead><tbody>${rows}</tbody></table></div>
        <p class="sp-foot">${ed(['positioning', 'pricing', 'note'], (p.pricing || {}).note)}</p>
        <div class="sp-divider"></div>
        ${secHead(tabText('offers', 'products_title', '产品线'), tb.products_sub ? tabText('offers', 'products_sub', '') : '')}
        <div class="sp-products">${(p.products || []).map((x, i) => `<div><b>${ed(['positioning', 'products', i, 'b'], x.b)}</b><span>${ed(['positioning', 'products', i, 's'], x.s)}</span><small class="sp-tag ${x.first ? 'hot' : ''}">${PS.esc(x.first ? (x.em || '先卖这一条') : (x.tag || '作品集'))}</small></div>`).join('')}</div>`;
    } else if (tab === 'principles') {
      const tb = (p.tabs || {}).principles || {};
      const items = (p.selftest || {}).items || [];
      const done = items.filter((_, i) => spChecks.includes(i)).length;
      body = `${lead(tb, 'principles', '原则与自测')}
        <div class="sp-check">
          <div class="sp-check-head"><h3>${tabText('principles', 'check_title', '这周的四个问题')}</h3><span>${done} / ${items.length} 已检查</span></div>
          <div class="sp-progress"><i style="--w:${Math.round((done / Math.max(1, items.length)) * 100)}%"></i></div>
          ${items.map((q, i) => `<label class="${spChecks.includes(i) ? 'on' : ''}"><input type="checkbox" data-sp-check="${i}" ${spChecks.includes(i) ? 'checked' : ''}><span>${PS.esc(q)}</span></label>`).join('')}
        </div>
        ${secHead(tabText('principles', 'principles_title', '通用原则'), tb.principles_sub ? tabText('principles', 'principles_sub', '') : '')}
        <ol class="sp-principles">${(p.principles || []).map((x, i) => `<li><span class="sp-num small">0${i + 1}</span><p><b>${ed(['positioning', 'principles', i, 'b'], x.b)}</b>${x.s ? ' ' + ed(['positioning', 'principles', i, 's'], x.s) : ''}</p></li>`).join('')}</ol>`;
    } else if (tab === 'profile') {
      const PF = [['cn', '国内版', {}], ['x', 'X 版', { name: 50, bio: 160 }]];
      const [key, , limits] = PF.find(([k]) => k === spState.pf) || PF[0];
      const cur = (studio.profile || {})[key] || { name: '', bio: '' };
      const avatar = PS.esc(((cur.name || '').match(/[A-Za-z]+/) || [(cur.name || '我').slice(0, 1)])[0]);
      const cnt = f => `<i class="${limits[f] && (cur[f] || '').length > limits[f] ? 'over' : ''}"><b data-pf-count="${f}">${(cur[f] || '').length}</b>${limits[f] ? ' / ' + limits[f] : ''}</i>`;
      const card = (cur.name || cur.bio) && !spState.editing[key]
        ? `<div class="sp-pf-sheet">
            <div class="sp-pf-head"><span class="sp-pf-avatar">${avatar}</span><div><h3>${PS.esc(cur.name)}</h3><span class="sp-pill">${ic('check')}已定稿</span></div><button class="btn s" type="button" data-pf-copy="name">复制名字</button></div>
            <p class="sp-pf-bio">${PS.esc(cur.bio)}</p>
            <div class="sp-pf-acts"><button class="btn s primary" type="button" data-pf-copy="bio">复制简介</button><button class="btn s" type="button" id="pfUnlock">改这一版</button></div>
          </div>`
        : `<div class="sp-pf-sheet sp-pf-edit">
            <label><span class="sp-pf-lab">名字 ${cnt('name')}</span><input data-pf-f="name" value="${PS.esc(cur.name)}" placeholder="主页上显示的名字"></label>
            <label><span class="sp-pf-lab">简介 ${cnt('bio')}</span><textarea data-pf-f="bio" rows="${key === 'x' ? 5 : 7}">${PS.esc(cur.bio)}</textarea></label>
            <div class="sp-pf-acts"><button class="btn s primary" type="button" id="pfSave">存好</button><button class="btn s" type="button" data-pf-copy="bio">复制简介</button>${cur.name || cur.bio ? '<button class="btn s ghost" type="button" id="pfCancel">不改了</button>' : ''}</div>
          </div>`;
      const plats = (studio.platforms || []).filter(x => x.variant === key);
      const syncRows = plats.map(x => `<div class="sp-pf-row">
        <b>${PS.esc(x.label)}</b>
        <span class="sp-pf-state ${x.state === 'synced' ? 'hot' : ''}">${x.state === 'synced' ? `已同步 · ${PS.esc(x.applied_at)}` : '待确认同步'}</span>
        <small>${PS.esc(x.where)}</small>
        <span class="acts">${x.edit_url ? `<a class="sp-text-btn" href="${PS.esc(x.edit_url)}" target="_blank" rel="noopener">打开 ↗</a>` : ''}${x.state === 'synced' ? '' : `<button class="btn s" type="button" data-pf-applied="${PS.esc(x.key)}">我贴好了</button>`}</span>
      </div>`).join('');
      body = `${lead((p.tabs || {}).profile, 'profile', '对外简介')}
        <section class="sp-pf">
          <div class="sp-seg" role="tablist">${PF.map(([k, label]) => `<button type="button" role="tab" class="${k === spState.pf ? 'on' : ''}" data-pf-tab="${k}">${label}</button>`).join('')}</div>
          ${card}
          ${secHead('平台同步', plats.map(x => x.label).join('、'))}
          <div class="sp-pf-sync">${syncRows}</div>
          <p class="sp-foot">内容来源：本机 Obsidian <code>${PS.esc(studio.profilePath || '个人定位.md')}</code>（在线修改持久化到 SQLite）。</p>
        </section>`;
    } else if (tab === 'persona') {
      const pe = studio.persona || { base: [], gallery: [] };
      const imgTag = (file, label) => {
        const u = `/api/studio-positioning/file?path=${encodeURIComponent(file)}`;
        return `<a class="sp-pe-img" href="${u}" target="_blank" rel="noopener"><img src="${u}" alt="${PS.esc(label)}" loading="lazy" decoding="async"></a>`;
      };
      const baseHtml = pe.base?.length
        ? `<div class="sp-pe-base">${pe.base.map(b => `<figure>${imgTag(b.file, b.label)}<figcaption>${PS.esc(b.label)}</figcaption></figure>`).join('')}</div>`
        : '<div style="padding:16px" class="sub">还没有定稿形象</div>';
      const groups = [];
      for (const g of pe.gallery || []) {
        const dir = g.file.split(/[\\/]/).slice(0, -1).join('/');
        let last = groups[groups.length - 1];
        if (!last || last.dir !== dir) { last = { dir, title: g.title || dir, at: g.at || '', items: [] }; groups.push(last); }
        last.items.unshift(g);
      }
      const galleryHtml = groups.length
        ? groups.map(g => `<details class="sp-pe-group"><summary class="sp-pe-gh"><b>${PS.esc(g.title)}</b><small>${PS.esc((g.at || '').slice(0, 10))} · ${g.items.length} 张 · 点开查看</small></summary>
            <div class="sp-pe-grid">${g.items.map(i => `<figure>${imgTag(i.file, i.caption)}<figcaption>${PS.esc(i.caption)}</figcaption></figure>`).join('')}</div></details>`).join('')
        : '<div style="padding:16px" class="sub">还没有文章配图记录</div>';
      body = `<div class="sp-persona">
        <div class="sp-panel"><div class="sp-panel-h"><h2>定稿形象（${pe.base?.length || 0} 张）</h2><small>${PS.esc(pe.skill ? `配图 Skill：${pe.skill} · 主角 ${pe.name}` : (pe.name || '本地只读读取'))}</small></div>${baseHtml}</div>
        <details class="sp-panel"><summary class="sp-panel-h"><h2>配图里的形象（${pe.gallery?.length || 0} 张）</h2><small>按文章分组 · 点开查看</small></summary>${galleryHtml}</details>
      </div>`;
    }

    const main = PS.shell('position', [['系统', '#settings'], ['我的定位', '#position']], `
      <div class="sp">
        <header class="sp-page-head">
          <div>
            <div class="sp-eyeline">${pg.eyeline ? ed(['positioning', 'page', 'eyeline'], pg.eyeline) : '定位'} · ${PS.esc(p.company?.name || '')}</div>
            <h1>${pg.h1 ? ed(['positioning', 'page', 'h1'], pg.h1) : PS.esc(p.company?.name || '我的定位')}</h1>
            <p>${pg.lead ? ed(['positioning', 'page', 'lead'], pg.lead) : PS.esc(`${p.company?.tagline_lead || ''}${p.company?.tagline || ''}`)}</p>
          </div>
          <div class="sp-actions">
            <button class="btn" type="button" id="spCopyBio">复制对外简介</button>
            <button class="sp-text-btn faint" type="button" id="spReload">从本机重读</button>
          </div>
        </header>
        <div class="utabs">
          ${SP_TABS.map(([k, l]) => `<button type="button" class="utab ${tab === k ? 'on' : ''}" data-sp-tab="${k}">${l}</button>`).join('')}
        </div>
        <div class="sp-doc-card">${body}</div>
      </div>
    `);

    const copyText = txt => {
      if (!txt) return PS.toast('内容为空', 'warn');
      navigator.clipboard?.writeText(txt);
      PS.toast('已复制到剪贴板 ✓', 'good');
    };
    main.querySelectorAll('[data-sp-tab]').forEach(b => b.onclick = () => {
      spState.tab = b.dataset.spTab;
      PS.pages.position(spState.tab);
    });
    main.querySelector('#spCopyKw')?.addEventListener('click', () => copyText(p.company?.keyword || ''));
    main.querySelector('#spCopyBio').onclick = () => copyText((studio.profile?.cn || {}).bio || '');
    main.querySelector('#spReload').onclick = async () => {
      try {
        const res = await PS.api('POST', '/api/studio-positioning/reload', {});
        PS.S.studioPositioning = res.studio;
        PS.save();
        PS.toast('已从本机定位正本重新加载 ✓', 'good');
        PS.pages.position(tab);
      } catch (err) { PS.toast(err.message || '重载失败', 'warn'); }
    };
    main.querySelectorAll('.sp-ed').forEach(el => {
      let before = el.textContent;
      el.onkeydown = e => {
        if (e.key === 'Enter' && !el.classList.contains('pre')) { e.preventDefault(); el.blur(); }
        if (e.key === 'Escape') { el.textContent = before; el.blur(); }
      };
      el.onblur = async () => {
        const value = el.innerText.replace(/\n$/, '');
        if (value === before) return;
        try {
          const res = await PS.api('PUT', '/api/studio-positioning', { path: JSON.parse(el.dataset.sp), value });
          PS.S.studioPositioning = res.studio;
          PS.save();
          before = value;
          PS.toast('定位已保存 ✓', 'good');
        } catch (err) {
          el.textContent = before;
          PS.toast(err.message || '保存失败', 'warn');
        }
      };
    });
    main.querySelectorAll('[data-sp-check]').forEach(box => box.onchange = () => {
      const i = Number(box.dataset.spCheck);
      spChecks = box.checked ? [...new Set([...spChecks, i])] : spChecks.filter(x => x !== i);
      try { localStorage.setItem('ps-sp-checks', JSON.stringify({ week: spWeekKey(), done: spChecks })); } catch (_) {}
      PS.pages.position(tab);
    });
    main.querySelectorAll('[data-pf-tab]').forEach(b => b.onclick = () => { spState.pf = b.dataset.pfTab; PS.pages.position('profile'); });
    main.querySelector('#pfUnlock')?.addEventListener('click', () => { spState.editing[spState.pf] = true; PS.pages.position('profile'); });
    main.querySelector('#pfCancel')?.addEventListener('click', () => { delete spState.editing[spState.pf]; PS.pages.position('profile'); });
    main.querySelectorAll('[data-pf-f]').forEach(el => el.oninput = () => {
      const c = main.querySelector(`[data-pf-count="${el.dataset.pfF}"]`);
      if (c) c.textContent = String(el.value.length);
    });
    main.querySelectorAll('[data-pf-copy]').forEach(b => b.onclick = () => {
      const field = main.querySelector(`[data-pf-f="${b.dataset.pfCopy}"]`);
      copyText(field ? field.value : ((studio.profile || {})[spState.pf] || {})[b.dataset.pfCopy] || '');
    });
    main.querySelectorAll('[data-pf-applied]').forEach(b => b.onclick = async () => {
      try {
        const res = await PS.api('POST', '/api/studio-positioning/applied', { key: b.dataset.pfApplied });
        PS.S.studioPositioning = res.studio;
        PS.save();
        PS.toast('已记下同步日期 ✓', 'good');
        PS.pages.position('profile');
      } catch (err) { PS.toast(err.message || '保存失败', 'warn'); }
    });
    main.querySelector('#pfSave')?.addEventListener('click', async () => {
      try {
        for (const el of main.querySelectorAll('[data-pf-f]')) {
          const res = await PS.api('PUT', '/api/studio-positioning', { path: ['profile', spState.pf, el.dataset.pfF], value: el.value });
          PS.S.studioPositioning = res.studio;
        }
        delete spState.editing[spState.pf];
        PS.save();
        PS.toast('对外简介已保存 ✓', 'good');
        PS.pages.position('profile');
      } catch (err) { PS.toast(err.message || '保存失败', 'warn'); }
    });
  };

  // ==================== 7. 运营 · 评论商机雷达与转化漏斗（#ops） ====================
  let opsFilter = 'high_intent';
  let opsCluster = '';
  const UNSAFE_RE = [
    { re: /(微信|微信号|v信|vx|加v|加微|wechat|绿泡泡)/i, msg: '含微信/站外联系方式词，易触发评论区限流' },
    { re: /(https?:\/\/|www\.|\.com\b|\.cn\b|\.io\b)/i, msg: '含外部网址链接，抖音评论区禁止直接贴外链' },
    { re: /(qq群|加qq|加群|拉群|二维码|扫码加|公众号)/i, msg: '含跨平台或拉群导流词，建议改为引导抖音站内私信' },
    { re: /(1[3-9]\d{9})/, msg: '疑似含手机号，存在隐私与违规引流风险' },
  ];
  function checkDraftSafe(txt) {
    const warns = [];
    for (const r of UNSAFE_RE) if (r.re.test(txt || '')) warns.push(r.msg);
    return { safe: !warns.length, warns };
  }

  function pickDraftForLead(lead, tpl) {
    if (!tpl) return lead.draftReply || '';
    if (lead.intentTag === '问价格/咨询' || lead.intentTag === '求合作/对接') return tpl.text_consult || tpl.text_default;
    if (lead.intentTag === '求清单/教程') return tpl.text_list || tpl.text_default;
    if (lead.intentTag === '痛点提问') return tpl.text_pain || tpl.text_default;
    return tpl.text_default || '';
  }

  PS.pages.ops = function () {
    const ov = PS.S.opsOverview || { funnel: {}, intelligence: {}, workEfficiency: [], templateStats: [], leads: [], templates: [], lastSyncAt: '' };
    const f = ov.funnel || {};
    const intel = ov.intelligence || { total: 0, clusters: [], categoryBreakdown: [], insights: [] };
    const works = ov.workEfficiency || [];
    const leads = ov.leads || [];
    const tplStats = ov.templateStats || [];
    const templates = ov.templates || [];
    const dyReady = !!PS.S.cliAdapters?.douyin?.ready;
    const commentApiOk = !!ov.commentApiAvailable;
    const creatorCommentUrl = ov.creatorCommentUrl || 'https://creator.douyin.com/creator-micro/interactive/comment';

    const filteredLeads = leads.filter(l => {
      if (opsCluster) {
        if (!Array.isArray(l.clusterIds) || !l.clusterIds.includes(opsCluster)) return false;
      }
      if (opsFilter === 'high_intent') return l.intent === 'high_intent' && l.status !== 'ignored';
      if (opsFilter === 'question') return l.intent === 'question' && l.status !== 'ignored';
      if (opsFilter === 'pending') return l.status === 'pending';
      if (opsFilter === 'done') return l.status === 'replied' || l.status === 'converted';
      return true;
    });
    const pendingInView = filteredLeads.filter(l => !l.repliedText && l.status === 'pending');

    const intentBadge = l => {
      if (l.intent === 'high_intent') return `<span class="pill hot">${PS.esc(l.intentTag || '高意向')}</span>`;
      if (l.intent === 'question') return `<span class="pill accent">${PS.esc(l.intentTag || '痛点提问')}</span>`;
      return `<span class="pill">${PS.esc(l.intentTag || '泛互动')}</span>`;
    };
    const statusBadge = l => {
      if (l.status === 'converted') return '<span class="pill good">✓ 已入客户</span>';
      if (l.status === 'replied') return '<span class="pill good">✓ 已回评</span>';
      if (l.status === 'ignored') return '<span class="pill">已忽略</span>';
      return '<span class="pill wait">待承接</span>';
    };

    const main = PS.shell('ops', [['运营', '#ops'], ['评论雷达 · 转化漏斗', '#ops']], `
      <div class="ph">
        <div>
          <h1>运营 · 流量到转化闭环</h1>
          <p>用真实转化率而非纯播放量评估作品：抓取抖音评论高意向潜客 → 合规引导站内私信（由 AI 分身承接）→ 一键入客户并反向复盘作品与话术。</p>
        </div>
        <div class="acts">
          <a class="btn" href="#ops-avatar">${PS.icon('spark', 'sm')}AI 分身控制台</a>
          ${commentApiOk
            ? `<button class="btn primary" id="btnSyncComments">${PS.icon('check', 'sm')}扫描抖音评论</button>`
            : `<button class="btn primary" id="btnOpenCreatorComment">${PS.icon('check', 'sm')}打开抖音评论管理 ↗</button>`}
        </div>
      </div>

      ${!commentApiOk ? `<div class="card" style="padding:10px 14px;border-left:3px solid var(--accent)">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <b style="font-size:13px">抖音官方 CLI（v1.0.11）已下线评论读写接口</b>
          <span class="sub">现有 ${f.scannedComments || 0} 条评论情报与话术库完整保留 · 点击每条右侧「复制回复」后在专用 Chrome 的抖音评论管理页粘贴，再点「已回」即可继续闭环复盘。</span>
        </div>
      </div>` : (!dyReady ? `<div class="ps-err-banner warn" style="padding:10px 14px">
        <div class="row" style="gap:8px;flex-wrap:wrap">
          <b style="font-size:13px">抖音官方 CLI 尚未授权</b>
          <span class="sub">连接后即可 1 秒扫描作品评论、筛选高意向潜客并在确认后合规回评。</span>
          <span class="grow"></span>
          <a class="btn primary s" href="#settings">去系统页扫码连接 ›</a>
        </div>
      </div>` : '')}

      <section class="kpi-row" style="grid-template-columns:repeat(4,minmax(0,1fr))">
        <div class="kpi-card">
          <div class="kpi-lab">L1 流量层 · 抖音累计播放</div>
          <div class="kpi-val">${f.totalViews ? PS.kfmt(f.totalViews) : '待补全'}</div>
          <div class="sub" style="font-size:11.5px;margin-top:4px">${f.worksCount || 0} 条作品 · ${f.totalViews ? 'CLI+CDP 实测' : '打开专用 Chrome 采流可补全播放与留存'}</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-lab">L2 意向层 · 高意向潜客</div>
          <div class="kpi-val" style="color:var(--hot)">${f.highIntent || 0}</div>
          <div class="sub" style="font-size:11.5px;margin-top:4px">
            已扫 ${f.scannedComments || 0} 评 · 占评 ${f.intentSharePct || 0}%${f.intentPer1kViews != null ? ` · 千播 ${f.intentPer1kViews} 人` : ''}
          </div>
        </div>
        <div class="kpi-card">
          <div class="kpi-lab">L3 承接层 · 合规回评率</div>
          <div class="kpi-val" style="color:var(--accent)">${f.replyRatePct || 0}%</div>
          <div class="sub" style="font-size:11.5px;margin-top:4px">已回 ${f.highIntentReplied || 0} / ${f.highIntent || 0} · 待承接 ${f.highIntentPending || 0} 位</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-lab">L4 转化层 · 客户与成交</div>
          <div class="kpi-val" style="color:var(--good)">${f.totalClients || 0} 线索 · ${f.wonClients || 0} 成交</div>
          <div class="sub" style="font-size:11.5px;margin-top:4px">评论直转 ${f.convertedFromComments || 0} 人 · 累计成交 ¥${PS.fmt(f.wonAmount || 0)}</div>
        </div>
      </section>

      <section class="card stack">
        <div class="card-h">
          <div>
            <h3>单条作品转化效率榜（Keep vs. Revisit）</h3>
            <span class="sub">按高意向潜客与转化效率排序，而非播放量 —— 帮你留下“少播高转”的好钩子，复盘“高播低转”的作品</span>
          </div>
          <span class="sub" style="font-size:12px">${ov.lastSyncAt ? `上次扫评 ${PS.fmtRelTime(ov.lastSyncAt)}` : '尚未扫描评论'}</span>
        </div>
        ${!works.length ? `<div class="sub" style="padding:12px 0">还没有抖音作品记录。点击右上角「扫描抖音评论」即可自动拉取你的抖音作品与评论数据。</div>` : `
          <div class="tbl-wrap"><table class="tbl" style="table-layout:fixed;width:100%">
            <colgroup>
              <col style="width:34%">
              <col style="width:9%">
              <col style="width:9%">
              <col style="width:8%">
              <col style="width:9%">
              <col style="width:8%">
              <col style="width:8%">
              <col style="width:15%">
            </colgroup>
            <thead>
              <tr>
                <th>作品</th>
                <th class="n">播放</th>
                <th class="n">已扫评论</th>
                <th class="n">高意向</th>
                <th class="n">千播意向</th>
                <th class="n">已回复</th>
                <th class="n">转入客户</th>
                <th>闭环判定</th>
              </tr>
            </thead>
            <tbody>
              ${works.map(w => `<tr>
                <td style="overflow:hidden">
                  <div style="display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:600" title="${PS.esc(w.title)}">${PS.esc(w.title)}</div>
                  <div class="sub" style="font-size:11px">${PS.esc(w.publishedAt || '–')}</div>
                </td>
                <td class="n mono" style="white-space:nowrap">${w.views ? PS.kfmt(w.views) : '–'}</td>
                <td class="n mono" style="white-space:nowrap">${w.scannedComments}</td>
                <td class="n mono" style="white-space:nowrap;color:${w.highIntent ? 'var(--hot)' : 'inherit'};font-weight:${w.highIntent ? '700' : '400'}">${w.highIntent}</td>
                <td class="n mono" style="white-space:nowrap">${w.intentPer1k != null ? w.intentPer1k : '–'}</td>
                <td class="n mono" style="white-space:nowrap">${w.replied}</td>
                <td class="n mono" style="white-space:nowrap;color:${w.converted ? 'var(--good)' : 'inherit'}">${w.converted}</td>
                <td style="white-space:nowrap"><span class="pill ${w.verdictCls}">${PS.esc(w.verdictLabel)}</span></td>
              </tr>`).join('')}
            </tbody>
          </table></div>
        `}
      </section>

      ${(intel.clusters?.length || intel.insights?.length) ? `
      <section class="card stack" aria-label="评论情报摘要">
        <div class="card-h" style="flex-wrap:wrap;gap:8px">
          <div>
            <h3>评论情报摘要（Statistical Summary）</h3>
            <span class="sub">从 ${intel.total || leads.length} 条真实评论里抽象高频需求与建议打法 · 点击关键词芯片直接筛选</span>
          </div>
          <div class="row" style="gap:6px">
            ${opsCluster ? `<button class="btn ghost s" id="btnClearCluster">清除聚类筛选 ×</button>` : ''}
            <button class="btn ghost s" id="btnReclassify" title="用最新分类规则与话术重新归类已扫评论">重跑分类</button>
          </div>
        </div>
        ${intel.categoryBreakdown?.length ? `
          <div class="row" style="gap:8px;flex-wrap:wrap">
            ${intel.categoryBreakdown.map(c => `<div style="padding:7px 11px;border-radius:9px;background:var(--sunk);font-size:12px;display:flex;align-items:center;gap:6px">
              <b>${PS.esc(c.tag)}</b>
              <span class="mono" style="font-weight:700">${c.count}</span>
              <span class="sub">(${c.sharePct}%)</span>
              <span class="pill" style="font-size:10.5px;padding:0 5px" title="${PS.esc(c.strategy)}">推「${PS.esc(c.recommendedShort)}」</span>
            </div>`).join('')}
          </div>
        ` : ''}
        ${intel.clusters?.length ? `
          <div class="row" style="gap:6px;flex-wrap:wrap">
            ${intel.clusters.map(cl => {
              const activeCls = opsCluster === cl.id ? 'primary' : '';
              return `<button type="button" class="btn s ${activeCls}" data-cluster="${PS.esc(cl.id)}" title="${PS.esc(cl.strategy)}" style="height:28px;font-size:12px">
                ${PS.esc(cl.label)} <span class="mono" style="opacity:.8">${cl.count}</span>
                <span style="opacity:.65;font-size:11px">· ${PS.esc(cl.recommendedShort)}</span>
              </button>`;
            }).join('')}
          </div>
        ` : ''}
        ${intel.insights?.length ? `
          <div class="stack tight" style="padding:8px 12px;border-radius:10px;background:var(--sunk);font-size:12.5px;line-height:1.6">
            ${intel.insights.map(line => `<div>• ${PS.esc(line)}</div>`).join('')}
          </div>
        ` : ''}
      </section>
      ` : ''}

      <section class="card stack">
        <div class="card-h" style="flex-wrap:wrap;gap:10px">
          <div>
            <h3>评论商机雷达${opsCluster ? ` · 已筛「${PS.esc((intel.clusters || []).find(c => c.id === opsCluster)?.label || opsCluster)}」` : ''}</h3>
            <span class="sub">输入框内点 <b>钩</b>（私信钩子）/ <b>干</b>（干货直答）/ <b>问</b>（痛点追问）一键切换 · 严禁站外引流词</span>
          </div>
          <div class="row" style="gap:8px;flex-wrap:wrap">
            <div class="seg">
              <button class="${opsFilter === 'high_intent' ? 'on' : ''}" data-of="high_intent">高意向 (${f.highIntent || 0})</button>
              <button class="${opsFilter === 'question' ? 'on' : ''}" data-of="question">痛点 (${f.questions || 0})</button>
              <button class="${opsFilter === 'pending' ? 'on' : ''}" data-of="pending">待承接 (${f.highIntentPending || 0})</button>
              <button class="${opsFilter === 'done' ? 'on' : ''}" data-of="done">已回复</button>
              <button class="${opsFilter === 'all' ? 'on' : ''}" data-of="all">全部 (${leads.length})</button>
            </div>
            ${(commentApiOk && pendingInView.length) ? `<button class="btn primary s" id="btnBatchReply" ${!dyReady ? 'disabled' : ''}>⚡ 一键自动回复 (${Math.min(pendingInView.length, 40)})</button>` : ''}
          </div>
        </div>

        ${!filteredLeads.length ? `<div class="sub" style="padding:14px 0">当前筛选下暂无评论记录。${opsCluster ? '点击上方「清除聚类筛选」查看全部，或' : ''}点击右上角「扫描抖音评论」抓取最新评论。</div>` : `
          <div class="stack tight">
            ${filteredLeads.slice(0, 40).map((l, idx) => {
              const cidKey = `${l.workId}::${l.commentId}`;
              const safeInfo = l.compliance || checkDraftSafe(l.draftReply);
              const curKey = l.templateKey || 'dm_guide';
              return `<div style="padding:12px 0;border-bottom:1px solid var(--line-soft);display:flex;flex-direction:column;gap:8px" data-lead-card="${PS.esc(cidKey)}">
                <div class="row" style="gap:8px;flex-wrap:wrap;align-items:center">
                  <b style="font-size:13px">@${PS.esc(l.authorName)}</b>
                  ${intentBadge(l)}
                  <span class="sub" style="font-size:11.5px">《${PS.esc((l.workTitle || '').slice(0, 22))}》${l.diggCount ? ` · ${l.diggCount}赞` : ''}</span>
                  <span class="grow"></span>
                  ${l.repliedText ? '<span class="pill good" style="font-size:11px">✓ 已回复</span>' : (l.status === 'pending' ? `<button class="btn ghost s" data-ignore-lead="${idx}" style="height:24px;padding:0 8px;font-size:11.5px;opacity:.7">忽略</button>` : statusBadge(l))}
                </div>
                <div style="font-size:14px;line-height:1.55;color:var(--ink)">${PS.esc(l.text)}</div>
                ${l.repliedText ? `<div class="sub" style="font-size:12.5px;color:var(--good)">↳ 我的回复：${PS.esc(l.repliedText)}</div>` : `
                  <div class="row" style="gap:8px;align-items:stretch">
                    <div class="grow" style="position:relative;border:1px solid var(--line);border-radius:10px;background:var(--surface);padding:6px 10px 8px">
                      <div class="row" style="gap:4px;margin-bottom:4px;align-items:center">
                        ${templates.map(t => {
                          const on = curKey === t.key;
                          const ch = t.short || t.label.slice(0, 1);
                          return `<button type="button" data-lead-chip="${idx}" data-tpl-key="${PS.esc(t.key)}" title="${PS.esc(t.label + '：' + (t.desc || ''))}" style="height:20px;min-width:22px;padding:0 6px;border-radius:5px;border:1px solid ${on ? 'var(--accent)' : 'var(--line-soft)'};background:${on ? 'var(--accent)' : 'transparent'};color:${on ? '#fff' : 'var(--sub)'};font-size:11px;font-weight:700;cursor:pointer;line-height:1">${PS.esc(ch)}</button>`;
                        }).join('')}
                        <span class="sub" data-lead-safe="${idx}" style="font-size:11px;margin-left:6px;color:var(--warn)" ${safeInfo.safe ? 'hidden' : ''}>
                          ${safeInfo.safe ? '' : `⚠ ${PS.esc((safeInfo.warnings || []).join('；'))}`}
                        </span>
                      </div>
                      <textarea rows="2" data-lead-draft="${idx}" data-active-tpl="${PS.esc(curKey)}" style="width:100%;border:0;outline:0;background:transparent;padding:0;resize:vertical;font-size:13px;line-height:1.5;color:var(--ink)">${PS.esc(l.draftReply)}</textarea>
                    </div>
                    ${commentApiOk
                      ? `<button class="btn primary s" data-send-reply="${idx}" ${!dyReady ? 'disabled' : ''} style="align-self:flex-end;height:36px;padding:0 14px">发送</button>`
                      : `<div class="row" style="gap:6px;align-self:flex-end">
                          <button class="btn primary s" data-copy-reply="${idx}" style="height:36px;padding:0 12px" title="合规校验并复制到剪贴板">复制回复</button>
                          <button class="btn s" data-mark-replied="${idx}" style="height:36px;padding:0 10px" title="已在抖音评论页粘贴后点此记入统计">✓ 已回</button>
                        </div>`}
                  </div>
                `}
              </div>`;
            }).join('')}
          </div>
        `}
      </section>

      <section class="card stack">
        <div class="card-h">
          <div>
            <h3>回复话术复盘（保留高转化 · 淘汰低效话术）</h3>
            <span class="sub">统计每套合规回复模板的发送量与转入客户池比例</span>
          </div>
        </div>
        ${!tplStats.length ? `<div class="sub">发送过合规回复并开始跟进线索后，这里会自动沉淀每套话术的转化对比。</div>` : `
          <div class="tbl-wrap"><table class="tbl">
            <thead><tr><th>话术模板</th><th class="n">已发回复</th><th class="n">转入客户</th><th class="n">线索转化率</th><th>建议动作</th></tr></thead>
            <tbody>
              ${tplStats.map(t => `<tr>
                <td><b>${PS.esc(t.label)}</b></td>
                <td class="n mono">${t.sent}</td>
                <td class="n mono" style="color:var(--good)">${t.converted}</td>
                <td class="n mono">${t.convRate}%</td>
                <td><span class="pill ${t.verdict === '保留' ? 'good' : (t.verdict === '建议优化' ? 'warn' : '')}">${PS.esc(t.verdict)}</span></td>
              </tr>`).join('')}
            </tbody>
          </table></div>
        `}
      </section>
    `, 'wide');

    main.querySelectorAll('[data-of]').forEach(b => b.onclick = () => { opsFilter = b.dataset.of; PS.pages.ops(); });
    main.querySelectorAll('[data-cluster]').forEach(b => b.onclick = () => {
      const cid = b.dataset.cluster;
      opsCluster = (opsCluster === cid) ? '' : cid;
      if (opsCluster) opsFilter = 'all';
      PS.pages.ops();
    });
    main.querySelector('#btnClearCluster')?.addEventListener('click', () => { opsCluster = ''; PS.pages.ops(); });
    main.querySelector('#btnReclassify')?.addEventListener('click', async e => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = '归类中…';
      try {
        const res = await PS.api('POST', '/api/ops/comments/reclassify', {});
        if (res.overview) PS.S.opsOverview = res.overview;
        PS.save();
        PS.toast(`已重新归类 ${res.reclassified || 0} 条评论（新捞出 ${res.newlySurfaced || 0} 条意向/痛点） ✓`, 'good');
        PS.pages.ops();
      } catch (err) {
        btn.disabled = false; btn.textContent = '重跑分类';
        PS.toast(err.message || '重新归类失败', 'warn');
      }
    });

    main.querySelector('#btnOpenCreatorComment')?.addEventListener('click', async e => {
      const btn = e.currentTarget;
      btn.disabled = true; btn.textContent = '正在专用 Chrome 打开…';
      try {
        await PS.api('POST', '/api/ops/comments/open-creator', {});
        PS.toast('已在专用 Chrome 打开抖音创作者中心评论管理页 ✓', 'good');
      } catch (err) {
        window.open(creatorCommentUrl, '_blank', 'noopener');
        PS.toast('已尝试在浏览器打开抖音评论管理页', 'warn');
      } finally {
        btn.disabled = false; btn.textContent = '打开抖音评论管理 ↗';
      }
    });

    main.querySelector('#btnSyncComments')?.addEventListener('click', async () => {
      const btn = main.querySelector('#btnSyncComments');
      btn.disabled = true; btn.textContent = '扫描中…';
      try {
        const res = await PS.api('POST', '/api/ops/comments/sync', { limitWorks: 8, pageSize: 30 });
        if (!res.ok) {
          PS.toast(res.error || '扫描失败', 'warn');
        } else {
          if (res.overview) PS.S.opsOverview = res.overview;
          PS.save();
          PS.toast(`扫描 ${res.worksScanned} 条作品、${res.synced} 条评论，新增 ${res.highIntentNew} 位高意向潜客 ✓`, 'good');
        }
      } catch (err) {
        PS.toast(err.message || '扫描评论失败', 'warn');
      } finally {
        PS.pages.ops();
      }
    });

    // 内嵌单字切换（钩 / 干 / 问）
    main.querySelectorAll('[data-lead-chip]').forEach(btn => btn.onclick = () => {
      const idx = +btn.dataset.leadChip;
      const key = btn.dataset.tplKey;
      const lead = filteredLeads[idx];
      const tpl = templates.find(t => t.key === key);
      const ta = main.querySelector(`[data-lead-draft="${idx}"]`);
      if (!tpl || !ta) return;
      ta.value = pickDraftForLead(lead, tpl);
      ta.dataset.activeTpl = key;
      main.querySelectorAll(`[data-lead-chip="${idx}"]`).forEach(c => {
        const on = c.dataset.tplKey === key;
        c.style.borderColor = on ? 'var(--accent)' : 'var(--line-soft)';
        c.style.background = on ? 'var(--accent)' : 'transparent';
        c.style.color = on ? '#fff' : 'var(--sub)';
      });
      ta.dispatchEvent(new Event('input'));
    });

    main.querySelectorAll('[data-lead-draft]').forEach(ta => ta.oninput = () => {
      const idx = +ta.dataset.leadDraft;
      const tip = main.querySelector(`[data-lead-safe="${idx}"]`);
      if (!tip) return;
      const chk = checkDraftSafe(ta.value);
      tip.hidden = chk.safe;
      tip.textContent = chk.safe ? '' : `⚠ ${chk.warns.join('；')}`;
    });

    main.querySelectorAll('[data-copy-reply]').forEach(b => b.onclick = async () => {
      const idx = +b.dataset.copyReply;
      const lead = filteredLeads[idx];
      const ta = main.querySelector(`[data-lead-draft="${idx}"]`);
      const text = (ta?.value || '').trim();
      const chk = checkDraftSafe(text);
      if (!text) return PS.toast('回复内容不能为空', 'warn');
      if (!chk.safe) return PS.toast(`合规拦截：${chk.warns.join('；')}`, 'warn');
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        ta?.select();
        document.execCommand('copy');
      }
      b.textContent = '已复制 ✓';
      PS.toast(`已复制给 @${lead.authorName} 的合规回复，粘贴到抖音评论页后点「✓ 已回」`, 'good');
      setTimeout(() => { b.textContent = '复制回复'; }, 2200);
    });

    main.querySelectorAll('[data-mark-replied]').forEach(b => b.onclick = async () => {
      const idx = +b.dataset.markReplied;
      const lead = filteredLeads[idx];
      const ta = main.querySelector(`[data-lead-draft="${idx}"]`);
      const text = (ta?.value || '').trim();
      const chk = checkDraftSafe(text);
      if (!text) return PS.toast('回复内容不能为空', 'warn');
      if (!chk.safe) return PS.toast(`合规拦截：${chk.warns.join('；')}`, 'warn');
      b.disabled = true; b.textContent = '记录中…';
      try {
        const res = await PS.api('POST', '/api/ops/comments/mark-replied', {
          workId: lead.workId,
          commentId: lead.commentId,
          text,
          templateKey: ta?.dataset?.activeTpl || 'custom',
        });
        if (res.overview) PS.S.opsOverview = res.overview;
        PS.save();
        PS.toast(`已记为回复 @${lead.authorName} ✓`, 'good');
        PS.pages.ops();
      } catch (err) {
        b.disabled = false; b.textContent = '✓ 已回';
        PS.toast(err.message || '记录失败', 'warn');
      }
    });

    main.querySelectorAll('[data-send-reply]').forEach(b => b.onclick = async () => {
      const idx = +b.dataset.sendReply;
      const lead = filteredLeads[idx];
      const ta = main.querySelector(`[data-lead-draft="${idx}"]`);
      const text = (ta?.value || '').trim();
      const chk = checkDraftSafe(text);
      if (!text) return PS.toast('回复内容不能为空', 'warn');
      if (!chk.safe) return PS.toast(`合规拦截：${chk.warns.join('；')}`, 'warn');
      b.disabled = true; b.textContent = '发送中…';
      try {
        const res = await PS.api('POST', '/api/ops/comments/reply', {
          workId: lead.workId,
          commentId: lead.commentId,
          text,
          templateKey: ta?.dataset?.activeTpl || 'custom',
          confirmed: true,
        });
        if (res.overview) PS.S.opsOverview = res.overview;
        PS.save();
        PS.toast(`已合规回复 @${lead.authorName} ✓`, 'good');
        PS.pages.ops();
      } catch (err) {
        b.disabled = false; b.textContent = '发送';
        PS.toast(err.message || '发送回复失败', 'warn');
      }
    });

    // 一键批量自动回复（先弹确认预览，安全限速发送）
    main.querySelector('#btnBatchReply')?.addEventListener('click', () => {
      const batch = [];
      filteredLeads.slice(0, 40).forEach((l, idx) => {
        if (l.repliedText || l.status !== 'pending') return;
        const ta = main.querySelector(`[data-lead-draft="${idx}"]`);
        const txt = (ta?.value || l.draftReply || '').trim();
        if (!txt || !checkDraftSafe(txt).safe) return;
        batch.push({
          workId: l.workId,
          commentId: l.commentId,
          authorName: l.authorName,
          origText: l.text,
          text: txt,
          templateKey: ta?.dataset?.activeTpl || l.templateKey || 'dm_guide',
        });
      });
      if (!batch.length) return PS.toast('当前列表没有待发送的合规草稿', 'warn');
      PS.modal({
        title: `确认批量回复 ${batch.length} 条评论`,
        wide: true,
        body: `<div class="stack">
          <div class="sub" style="line-height:1.6">将通过抖音官方 CLI 串行限速发送以下 <b>${batch.length}</b> 条合规站内回复（已跳过已回复及含敏感词条目）。请抽检前几条确认无误：</div>
          <div class="stack tight" style="max-height:280px;overflow:auto">
            ${batch.slice(0, 8).map(it => `<div style="padding:8px 10px;border-radius:8px;background:var(--sunk);font-size:12.5px">
              <div><b>@${PS.esc(it.authorName)}</b>：<span class="sub">${PS.esc(it.origText.slice(0, 60))}</span></div>
              <div style="margin-top:3px;color:var(--ink)">↳ ${PS.esc(it.text)}</div>
            </div>`).join('')}
            ${batch.length > 8 ? `<div class="sub" style="text-align:center;font-size:12px">… 其余 ${batch.length - 8} 条将按相同合规策略发送</div>` : ''}
          </div>
        </div>`,
        foot: `<button class="btn" data-close>取消</button><button class="btn primary" id="btnConfirmBatch">确认批量发送 (${batch.length} 条)</button>`,
        onOpen(mb, close) {
          mb.querySelector('#btnConfirmBatch').onclick = async e => {
            const btn = e.currentTarget;
            btn.disabled = true; btn.textContent = `正在限速发送 (${batch.length} 条)…`;
            try {
              const res = await PS.api('POST', '/api/ops/comments/batch-reply', {
                items: batch.map(it => ({ workId: it.workId, commentId: it.commentId, text: it.text, templateKey: it.templateKey })),
                confirmed: true,
                delaySec: 0.5,
              });
              if (res.overview) PS.S.opsOverview = res.overview;
              PS.save();
              close();
              PS.toast(`批量回复完成：成功 ${res.sent} 条，跳过 ${res.skipped} 条${res.failed ? `，失败 ${res.failed} 条` : ''} ✓`, res.failed ? 'warn' : 'good');
              PS.pages.ops();
            } catch (err) {
              btn.disabled = false; btn.textContent = `确认批量发送 (${batch.length} 条)`;
              PS.toast(err.message || '批量发送失败', 'warn');
            }
          };
        },
      });
    });

    main.querySelectorAll('[data-ignore-lead]').forEach(b => b.onclick = async () => {
      const lead = filteredLeads[+b.dataset.ignoreLead];
      try {
        const res = await PS.api('POST', '/api/ops/comments/status', { workId: lead.workId, commentId: lead.commentId, status: 'ignored' });
        if (res.overview) PS.S.opsOverview = res.overview;
        PS.save();
        PS.pages.ops();
      } catch (err) { PS.toast(err.message || '操作失败', 'warn'); }
    });
  };

  // ==================== 8. 运营 · 抖音 AI 分身控制台（#ops-avatar） ====================
  let cachedAvatar = null;
  PS.pages['ops-avatar'] = async function () {
    const renderView = av => {
      const scenes = av?.scenes || [];
      const main = PS.shell('ops-avatar', [['运营', '#ops'], ['AI 分身控制台', '#ops-avatar']], `
        <div class="ph">
          <div>
            <h1>抖音 AI 分身控制台</h1>
            <p>24 小时端内被动承接粉丝私信与 AI 聊天（绝不主动群发私信），支持从「官方托管」无缝热切到「自己写代码定制」。</p>
          </div>
          <div class="acts">
            <button class="btn" id="btnAvRefresh">${PS.icon('check', 'sm')}刷新实时状态</button>
            <a class="btn primary" href="#ops">回到评论商机雷达 ›</a>
          </div>
        </div>

        ${!av ? `<section class="card">${PS.skeleton ? PS.skeleton('正在从抖音官方 CLI 同步 AI 分身实时状态（约 10–25 秒）…', 4) : '<div class="sub">正在从抖音官方 CLI 读取 AI 分身实时状态…</div>'}</section>` : `
          <section class="kpi-row" style="grid-template-columns:repeat(4,minmax(0,1fr))">
            <div class="kpi-card">
              <div class="kpi-lab">当前授权账号</div>
              <div class="kpi-val" style="font-size:18px">${PS.esc(av.nickname || '未授权')}</div>
              <div class="sub" style="font-size:11.5px;margin-top:4px">${av.ready ? '官方 CLI 已就绪' : '请先去系统页扫码连接'}</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-lab">分身状态</div>
              <div class="kpi-val" style="font-size:18px;color:${av.exists ? 'var(--good)' : 'var(--wait)'}">${av.exists ? '已创建' : '生成中 / 未创建'}</div>
              <div class="sub" style="font-size:11.5px;margin-top:4px">${PS.esc(av.hint || '')}</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-lab">已开通场景</div>
              <div class="kpi-val">${av.activeCount || 0} / 3</div>
              <div class="sub" style="font-size:11.5px;margin-top:4px">推荐先开「AI 聊天 + 私信」</div>
            </div>
            <div class="kpi-card">
              <div class="kpi-lab">音色与定制代码</div>
              <div class="kpi-val" style="font-size:18px">${av.hasVoice ? '已克隆音色' : '默认音色'}</div>
              <div class="sub" style="font-size:11.5px;margin-top:4px">${av.hasCustomCode ? '已部署自建代码包' : '尚未部署自建代码（官方托管）'}</div>
            </div>
          </section>

          <section class="card stack">
            <div class="card-h">
              <div>
                <h3>三大端内承接场景（独立开关 · 合规被动触发）</h3>
                <span class="sub">所有场景均由粉丝在抖音端内主动触发，支持先用「官方托管」跑通，再把单个场景热切到「自己写代码定制」</span>
              </div>
            </div>
            <div class="stack">
              ${scenes.map(sc => `<div class="row" style="padding:10px 12px;border-radius:10px;border:1px solid var(--line-soft);gap:10px;flex-wrap:wrap">
                <div class="grow min0">
                  <div class="row" style="gap:8px;flex-wrap:wrap">
                    <b>${PS.esc(sc.label)}</b>
                    <span class="pill ${sc.active ? 'good' : ''}">${PS.esc(sc.modeLabel)}</span>
                  </div>
                  <div class="sub" style="font-size:12px;margin-top:3px">${PS.esc(sc.desc)}</div>
                </div>
                <button class="btn ${sc.active ? '' : 'primary'} s" data-av-toggle="${PS.esc(sc.id)}" data-av-en="${sc.active ? '0' : '1'}" ${!av.ready ? 'disabled' : ''}>
                  ${sc.active ? '关闭场景' : '开通（官方托管）'}
                </button>
              </div>`).join('')}
            </div>
          </section>

          <section class="sys-2col">
            <div class="card stack">
              <div class="card-h" style="flex-wrap:wrap;gap:8px">
                <h3>官方托管 · 在线人设</h3>
                ${av.recommendedPersonaV2 ? `<button class="btn s" id="btnAvLoadV2" type="button">✨ 填入「3 阶转化承接版」人设</button>` : '<span class="pill">随时可改</span>'}
              </div>
              <textarea id="avProfileIn" rows="8" placeholder="等待官方按历史视频生成人设，或直接输入你的分身介绍与回复口径…">${PS.esc(av.profile || '')}</textarea>
              <div class="row">
                <span class="sub" style="font-size:12px">${av.profile ? '✓ 线上已生效（随时可编辑覆盖，无需锁定）' : '仅作用于「官方托管」场景，修改后需通过抖音内容审核'}</span>
                <span class="grow"></span>
                <button class="btn primary s" id="btnAvSaveProfile" ${!av.ready ? 'disabled' : ''}>保存并提交审核</button>
              </div>
            </div>

            <div class="card stack">
              <div class="card-h">
                <h3>升级路线：自己写代码定制能走多远？</h3>
                <span class="pill accent">开发者模式</span>
              </div>
              <ul class="sub" style="margin:0;padding-left:18px;line-height:1.75;font-size:13px">
                <li><b>自定义开场白与推荐问题</b>：如「领功能清单」「预约 1v1 咨询」「看开源地址」一键点击触发。</li>
                <li><b>私信 / AI 聊天直发官方卡片</b>：支持服务卡（含价格与跳转）、小程序卡、商品卡、作品卡、关注名片。</li>
                <li><b>作品评论区精准筛选</b>：代码决定哪些评论回复、哪些跳过，避免刷屏。</li>
                <li><b>补齐 L3 私信转化漏斗</b>：自建服务可统计关键词与卡片触发次数，反哺 映序工坊 复盘。</li>
              </ul>
            </div>
          </section>
        `}
      `, 'wide');

      main.querySelector('#btnAvRefresh')?.addEventListener('click', () => { cachedAvatar = null; PS.pages['ops-avatar'](); });
      main.querySelectorAll('[data-av-toggle]').forEach(b => b.onclick = async () => {
        const sc = b.dataset.avToggle;
        const en = b.dataset.avEn === '1';
        if (!confirm(`确认${en ? '开通（官方托管）' : '关闭'}「${b.closest('.row').querySelector('b').textContent}」场景吗？`)) return;
        const origText = b.textContent;
        b.disabled = true; b.textContent = en ? '开通中…' : '关闭中…';
        try {
          const res = await PS.api('POST', '/api/ops/avatar/scene', { scene: sc, enable: en, confirmed: true });
          cachedAvatar = res.avatar || null;
          PS.toast(`场景已${en ? '开通' : '关闭'} ✓`, 'good');
          renderView(cachedAvatar);
        } catch (err) {
          b.disabled = false; b.textContent = origText;
          PS.toast(err.message || '切换失败（若分身刚创建，请等待人设生成完成后再试）', 'warn');
        }
      });
      main.querySelector('#btnAvLoadV2')?.addEventListener('click', () => {
        const ta = main.querySelector('#avProfileIn');
        if (ta && av.recommendedPersonaV2) {
          ta.value = av.recommendedPersonaV2;
          PS.toast('已填入「3 阶转化承接版」人设，核对微调后点「保存并提交审核」即可生效', 'good');
        }
      });
      main.querySelector('#btnAvSaveProfile')?.addEventListener('click', async e => {
        const btn = e.currentTarget;
        const profile = (main.querySelector('#avProfileIn')?.value || '').trim();
        if (!profile) return PS.toast('人设内容不能为空', 'warn');
        if (!confirm('确认更新官方托管分身的在线人设？')) return;
        btn.disabled = true; btn.textContent = '提交审核中…';
        try {
          const res = await PS.api('POST', '/api/ops/avatar/profile', { profile, confirmed: true });
          cachedAvatar = res.avatar || null;
          PS.toast('分身人设已保存并在抖音线上生效 ✓', 'good');
          renderView(cachedAvatar);
        } catch (err) {
          btn.disabled = false; btn.textContent = '保存并提交审核';
          PS.toast(err.message || '更新失败', 'warn');
        }
      });
    };

    renderView(cachedAvatar);
    if (!cachedAvatar) {
      try {
        cachedAvatar = await PS.api('GET', '/api/ops/avatar');
      } catch (err) {
        cachedAvatar = { ok: false, ready: false, exists: false, scenes: [], hint: err.message || '读取失败' };
      }
      if ((location.hash || '').startsWith('#ops-avatar')) renderView(cachedAvatar);
    }
  };
})();
