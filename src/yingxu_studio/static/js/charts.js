/* 纯 SVG 交互图表库：按平台堆叠涨粉柱状图（带发布日标注与悬停提示）、Sparkline、抖音时长×播放散点图 */
(function () {
  'use strict';
  const PS = (window.PS = window.PS || {});

  const niceMax = v => {
    const p = Math.pow(10, Math.floor(Math.log10(Math.max(v, 1))));
    const m = v / p;
    return (m <= 1 ? 1 : m <= 1.5 ? 1.5 : m <= 2 ? 2 : m <= 3 ? 3 : m <= 5 ? 5 : 10) * p;
  };

  PS.drawStackedFans = function (el, followers, activePlats, episodes, mode = 'delta') {
    if (!el) return;
    // 取所有启用平台的日期并集（不再只看抖音一家导致日期缺失）
    const daySet = new Set();
    for (const p of activePlats) {
      for (const d of Object.keys(followers[p] || {})) daySet.add(d);
    }
    const allDays = [...daySet].sort();
    // 过滤到最近 24 个有记录的日期
    const days = allDays.slice(-24);
    if (days.length < 2) {
      el.innerHTML = '<div class="sub" style="padding:28px 0;text-align:center">暂无足够历史数据（连续采数 2 天以上自动绘出趋势）</div>';
      return;
    }

    const marks = {};
    for (const ep of (episodes || [])) {
      if (ep.schedule) marks[ep.schedule.slice(0, 10)] = `EP${ep.episode} ${ep.nick}`;
    }

    // 遍历所有历史日期维护每家平台“上一次实测值”，确保跨日采数也能算出真实增减（含正增长与掉粉）
    const lastVal = {};
    const snapByDay = new Map();
    for (const d of allDays) {
      const pos = [];
      const neg = [];
      for (const p of activePlats) {
        const cur = followers[p]?.[d];
        if (cur == null) continue;
        if (lastVal[p] != null) {
          const diff = cur - lastVal[p];
          if (diff > 0) pos.push({ p, v: diff });
          else if (diff < 0) neg.push({ p, v: Math.abs(diff) });
        }
        lastVal[p] = cur;
      }
      const totalNow = activePlats.reduce((s, p) => s + (lastVal[p] || 0), 0);
      snapByDay.set(d, {
        d,
        pos,
        neg,
        posTot: pos.reduce((s, x) => s + x.v, 0),
        negTot: neg.reduce((s, x) => s + x.v, 0),
        net: pos.reduce((s, x) => s + x.v, 0) - neg.reduce((s, x) => s + x.v, 0),
        totalNow,
      });
    }

    const rows = days.map(d => snapByDay.get(d)).filter(Boolean);
    const W = Math.max(360, el.clientWidth || 640);
    const H = Math.max(185, el.clientHeight || 195);
    const L = 46, R = 14, T = 22, B = 24;
    const pw = W - L - R, ph = H - T - B;

    if (mode === 'total') {
      const vals = rows.map(r => r.totalNow);
      const loRaw = Math.min(...vals);
      const hiRaw = Math.max(...vals);
      const pad = Math.max(10, Math.round((hiRaw - loRaw) * 0.15) || Math.round(hiRaw * 0.05));
      const lo = Math.max(0, loRaw - pad);
      const hi = Math.max(lo + 10, hiRaw + pad);
      const X = i => L + (rows.length === 1 ? pw / 2 : (i / (rows.length - 1)) * pw);
      const Y = v => T + ph - ((v - lo) / (hi - lo)) * ph;

      let svg = `<svg viewBox="0 0 ${W} ${H}">`;
      for (const tk of [lo, Math.round((lo + hi) / 2), hi]) {
        const y = Y(tk).toFixed(1);
        svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--line-soft)" stroke-dasharray="${tk === lo ? '' : '3 3'}"/>`;
        svg += `<text x="${L - 6}" y="${+y + 4}" text-anchor="end">${PS.kfmt(tk)}</text>`;
      }
      const pts = rows.map((r, i) => `${X(i).toFixed(1)},${Y(r.totalNow).toFixed(1)}`).join(' ');
      svg += `<defs><linearGradient id="totFanGrad" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity="0.22"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>`;
      svg += `<polygon points="${X(0).toFixed(1)},${(T + ph).toFixed(1)} ${pts} ${X(rows.length - 1).toFixed(1)},${(T + ph).toFixed(1)}" fill="url(#totFanGrad)"/>`;
      svg += `<polyline points="${pts}" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/>`;

      const stepLbl = rows.length <= 8 ? 1 : rows.length <= 16 ? 3 : 5;
      rows.forEach((r, i) => {
        const cx = X(i), cy = Y(r.totalNow);
        const tip = `${r.d}\n全平台累计总粉：${PS.fmt(r.totalNow)}\n当日净变化：${PS.sgn(r.net)}`;
        svg += `<circle cx="${cx.toFixed(1)}" cy="${cy.toFixed(1)}" r="${i === rows.length - 1 ? 4 : 2.6}" fill="var(--accent)" stroke="var(--surface)" stroke-width="1.5" data-tip="${PS.esc(tip)}"/>`;
        if (i === 0 || i === rows.length - 1 || (i % stepLbl === 0 && rows.length - 1 - i >= 2)) {
          svg += `<text x="${cx.toFixed(1)}" y="${H - 6}" text-anchor="${i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle'}">${r.d.slice(5)}</text>`;
        }
      });
      svg += '</svg>';
      el.innerHTML = svg;
      return;
    }

    // 每日净增减模式（双向柱状图：向上为各平台涨粉堆叠，向下为掉粉，不再把掉粉抹成空白）
    const band = pw / rows.length;
    const bw = Math.min(26, Math.max(6, band - 6));
    const maxPos = Math.max(...rows.map(r => r.posTot), 0);
    const maxNeg = Math.max(...rows.map(r => r.negTot), 0);
    const botVal = maxNeg > 0 ? niceMax(maxNeg) : 0;
    const minTopForGap = botVal > 0 ? niceMax(Math.max(5, Math.round(botVal * 0.25))) : 10;
    const topVal = Math.max(maxPos > 0 ? niceMax(maxPos) : 0, minTopForGap);
    const span = Math.max(1, topVal + botVal);
    const Y = v => T + ((topVal - v) / span) * ph;
    const y0 = Y(0);

    let svg = `<svg viewBox="0 0 ${W} ${H}">`;
    const ticks = botVal > 0 ? [topVal, 0, -botVal] : [topVal, topVal / 2, 0];
    for (const tk of ticks) {
      const y = Y(tk).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="${tk === 0 ? 'var(--line)' : 'var(--line-soft)'}" stroke-dasharray="${tk === 0 ? '' : '3 3'}"/>`;
      const lbl = tk > 0 ? `+${Math.round(tk)}` : tk < 0 ? `${Math.round(tk)}` : '0';
      svg += `<text x="${L - 6}" y="${+y + 4}" text-anchor="end">${lbl}</text>`;
    }

    let lastMarkX = -999;
    const stepLbl = rows.length <= 8 ? 1 : rows.length <= 16 ? 3 : 5;
    rows.forEach((r, i) => {
      const x = L + i * band + (band - bw) / 2;
      const cx = x + bw / 2;

      // 向上堆叠：当日涨粉
      let accP = 0;
      r.pos.forEach((g, j) => {
        const y1 = Y(accP), y2 = Y(accP + g.v);
        const hh = Math.max(2, y1 - y2 - (j < r.pos.length - 1 ? 1 : 0));
        accP += g.v;
        const col = `var(--p-${g.p}, ${PS.PLATFORMS[g.p]?.color || '#3E63DD'})`;
        svg += `<rect x="${x.toFixed(1)}" y="${y2.toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}" rx="${j === r.pos.length - 1 ? 3 : 1}" fill="${col}" fill-opacity="0.88"/>`;
      });

      // 向下堆叠：当日掉粉（诚实显示，不再变空白）
      let accN = 0;
      r.neg.forEach((g, j) => {
        const y1 = Y(-accN), y2 = Y(-(accN + g.v));
        const hh = Math.max(2, y2 - y1 - (j < r.neg.length - 1 ? 1 : 0));
        accN += g.v;
        svg += `<rect x="${x.toFixed(1)}" y="${y1.toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}" rx="${j === r.neg.length - 1 ? 3 : 1}" fill="#e5484d" fill-opacity="0.72"/>`;
      });

      // 当有变化且柱子较稀疏时直接标出净值数字，不悬停也能看懂
      if (rows.length <= 16 && (r.posTot > 0 || r.negTot > 0)) {
        if (r.posTot > 0) {
          svg += `<text x="${cx.toFixed(1)}" y="${(Y(r.posTot) - 4).toFixed(1)}" text-anchor="middle" style="font-size:10px;fill:var(--good);font-weight:600">+${r.posTot}</text>`;
        }
        if (r.negTot > 0) {
          svg += `<text x="${cx.toFixed(1)}" y="${(Y(-r.negTot) + 11).toFixed(1)}" text-anchor="middle" style="font-size:10px;fill:#e5484d;font-weight:600">-${r.negTot}</text>`;
        }
      }

      const mk = marks[r.d];
      if (mk) {
        svg += `<line x1="${cx.toFixed(1)}" x2="${cx.toFixed(1)}" y1="${T - 6}" y2="${T + ph}" stroke="var(--accent)" stroke-opacity="0.45" stroke-dasharray="3 3"/>`;
        if (cx - lastMarkX > 52) {
          lastMarkX = cx;
          const shortMk = mk.split(' ')[0];
          svg += `<text x="${cx.toFixed(1)}" y="${T - 8}" text-anchor="${i > rows.length - 3 ? 'end' : 'middle'}" style="fill:var(--accent);font-weight:700;font-size:10px">${PS.esc(shortMk)}</text>`;
        }
      }

      if (i === 0 || i === rows.length - 1 || (i % stepLbl === 0 && rows.length - 1 - i >= 2)) {
        svg += `<text x="${cx.toFixed(1)}" y="${H - 5}" text-anchor="${i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle'}">${r.d.slice(5)}</text>`;
      }

      const tipLines = [
        `${r.d}${mk ? ' · ' + mk + ' 发布' : ''}`,
        ...r.pos.map(g => `${PS.PLATFORMS[g.p]?.name || g.p}  +${g.v}`),
        ...r.neg.map(g => `${PS.PLATFORMS[g.p]?.name || g.p}  -${g.v}`),
        `当日净变化  ${PS.sgn(r.net)} · 总粉 ${PS.fmt(r.totalNow)}`,
      ].join('\n');
      svg += `<rect x="${(L + i * band).toFixed(1)}" y="${T}" width="${band.toFixed(1)}" height="${ph}" fill="transparent" data-tip="${PS.esc(tipLines)}"/>`;
    });

    svg += '</svg>';
    el.innerHTML = svg;
  };

  // 单期全平台实测触达（播放量）柱状图（标出均播虚线，10 万+ 爆款高亮）
  PS.drawEpisodeReach = function (el, series, avgReach = 0) {
    if (!el) return;
    const rows = Array.isArray(series) ? series.filter(x => (x.views || 0) > 0) : [];
    if (!rows.length) {
      el.innerHTML = '<div class="sub" style="padding:28px 0;text-align:center">暂无作品实测播放数据，点右上角「立即采数」拉取抖音 / 视频号 / B站 / YouTube 播放量。</div>';
      return;
    }
    const W = Math.max(360, el.clientWidth || 640);
    const H = Math.max(185, el.clientHeight || 195);
    const L = 48, R = 14, T = 22, B = 24;
    const pw = W - L - R, ph = H - T - B;
    const band = pw / rows.length;
    const bw = Math.min(28, Math.max(8, band - 7));
    const maxV = niceMax(Math.max(...rows.map(r => r.views || 0), avgReach || 10000));
    const Y = v => T + ph - (Math.min(v, maxV) / maxV) * ph;

    let svg = `<svg viewBox="0 0 ${W} ${H}">`;
    for (const tk of [0, maxV / 2, maxV]) {
      const y = Y(tk).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="${tk === 0 ? 'var(--line)' : 'var(--line-soft)'}" stroke-dasharray="${tk === 0 ? '' : '3 3'}"/>`;
      svg += `<text x="${L - 6}" y="${+y + 4}" text-anchor="end">${tk ? PS.kfmt(tk) : '0'}</text>`;
    }
    if (avgReach > 0) {
      const ay = Y(avgReach).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${ay}" y2="${ay}" stroke="var(--accent)" stroke-dasharray="4 4" stroke-opacity="0.65"/>`;
      svg += `<text x="${W - R - 2}" y="${(+ay - 5).toFixed(1)}" text-anchor="end" style="fill:var(--accent);font-size:10.5px;font-weight:600">单期均触达 ${PS.kfmt(avgReach)}</text>`;
    }

    const stepLbl = rows.length <= 8 ? 1 : rows.length <= 14 ? 2 : 3;
    rows.forEach((r, i) => {
      const x = L + i * band + (band - bw) / 2;
      const cx = x + bw / 2;
      const y2 = Y(r.views);
      const hh = Math.max(2, T + ph - y2);
      const isHit = r.views >= 100000;
      const fill = isHit ? 'var(--accent)' : 'var(--ink)';
      const op = isHit ? '0.92' : '0.68';
      svg += `<rect x="${x.toFixed(1)}" y="${y2.toFixed(1)}" width="${bw.toFixed(1)}" height="${hh.toFixed(1)}" rx="3" fill="${fill}" fill-opacity="${op}"/>`;
      if (rows.length <= 12 && (isHit || i === rows.length - 1)) {
        svg += `<text x="${cx.toFixed(1)}" y="${(y2 - 4).toFixed(1)}" text-anchor="middle" style="font-size:10px;fill:${isHit ? 'var(--accent)' : 'var(--ink-2)'};font-weight:600">${PS.kfmt(r.views)}</text>`;
      }
      if (i === 0 || i === rows.length - 1 || (i % stepLbl === 0 && rows.length - 1 - i >= 2)) {
        svg += `<text x="${cx.toFixed(1)}" y="${H - 5}" text-anchor="${i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle'}">${(r.date || '').slice(5) || `#${i + 1}`}</text>`;
      }
      const tip = `${r.date || '近期'} · 《${r.title}》\n全平台实测触达：${PS.fmt(r.views)} 播放（${r.platformCount} 个平台）`;
      svg += `<rect x="${(L + i * band).toFixed(1)}" y="${T}" width="${band.toFixed(1)}" height="${ph}" fill="transparent" data-tip="${PS.esc(tip)}"/>`;
    });

    svg += '</svg>';
    el.innerHTML = svg;
  };

  PS.sparklineSVG = function (platId, seriesMap) {
    const days = Object.keys(seriesMap || {}).sort().slice(-30);
    if (days.length < 3) return '';
    const vals = days.map(d => seriesMap[d]);
    const lo = Math.min(...vals), hi = Math.max(...vals);
    const W = 200, H = 38;
    const X = i => (i / (vals.length - 1)) * W;
    const Y = v => H - 3 - (hi === lo ? 0.5 : (v - lo) / (hi - lo)) * (H - 8);
    const pts = vals.map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ');
    const col = `var(--p-${platId}, ${PS.PLATFORMS[platId]?.color || '#3E63DD'})`;
    const gid = `sp-${platId}`;
    const tip = `${PS.PLATFORMS[platId].name} 近 ${days.length} 天\n${PS.fmt(vals[0])} → ${PS.fmt(vals[vals.length - 1])} (+${PS.fmt(vals[vals.length - 1] - vals[0])})`;
    return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" data-tip="${PS.esc(tip)}">
      <defs><linearGradient id="${gid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${col}" stop-opacity="0.24"/><stop offset="1" stop-color="${col}" stop-opacity="0"/></linearGradient></defs>
      <polygon points="0,${H} ${pts} ${W},${H}" fill="url(#${gid})"/>
      <polyline points="${pts}" fill="none" stroke="${col}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke"/>
    </svg>`;
  };

  PS.drawDouyinScatter = function (el, rawPts, medViews) {
    if (!el) return;
    const pts = Array.isArray(rawPts) ? rawPts.filter(p => (p.views || 0) > 0 || (p.sec || 0) > 0) : [];
    if (!pts.length) {
      el.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:180px;color:var(--ink-3);font-size:13px">暂无抖音作品实测数据 · 点击右上角「立即采流量」即可自动绘制真实散点图</div>';
      return;
    }
    const W = Math.max(400, el.clientWidth || 620), H = 250;
    const L = 56, R = 20, T = 18, B = 32;
    const pw = W - L - R, ph = H - T - B;
    const maxSecRaw = Math.max(120, ...pts.map(p => p.sec || 60));
    const maxSec = Math.ceil(maxSecRaw / 120) * 120;
    const maxVRaw = Math.max(1000, ...pts.map(p => p.views || 0));
    const stepV = maxVRaw <= 10000 ? 2500 : maxVRaw <= 50000 ? 10000 : maxVRaw <= 200000 ? 50000 : Math.ceil(maxVRaw / 4 / 50000) * 50000;
    const maxV = Math.ceil(maxVRaw / stepV) * stepV;
    const med = medViews || 0;
    const X = s => L + (Math.min(s, maxSec) / maxSec) * pw;
    const Y = v => T + ph - (Math.min(v, maxV) / maxV) * ph;

    const isEn = PS.lang === 'en';
    let svg = `<svg viewBox="0 0 ${W} ${H}">`;
    for (let i = 0; i <= 4; i++) {
      const v = Math.round((maxV / 4) * i);
      const y = Y(v).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--line-soft)" stroke-dasharray="${v ? '3 3' : ''}"/>`;
      const lbl = v === 0 ? '0' : (isEn ? PS.kfmt(v) : (v >= 10000 ? `${(v / 10000).toFixed(v % 10000 === 0 ? 0 : 1)}万` : PS.fmt(v)));
      svg += `<text x="${L - 8}" y="${+y + 4}" text-anchor="end">${lbl}</text>`;
    }
    for (let i = 1; i <= 5; i++) {
      const s = Math.round((maxSec / 5) * i);
      const x = X(s).toFixed(1);
      svg += `<text x="${x}" y="${H - 8}" text-anchor="middle">${(s / 60).toFixed(s % 60 === 0 ? 0 : 1)}${isEn ? 'm' : '分钟'}</text>`;
    }
    if (med > 0) {
      const my = Y(med).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${my}" y2="${my}" stroke="var(--ink-3)" stroke-dasharray="5 4" stroke-opacity="0.55"/>`;
      svg += `<text x="${W - R - 4}" y="${+my - 5}" text-anchor="end" style="fill:var(--ink-3)">${isEn ? 'Account Median ' : '账号中位数 '}${PS.kfmt(med)}</text>`;
    }

    for (const p of pts) {
      const sec = p.sec || 60;
      const cx = X(sec).toFixed(1), cy = Y(p.views || 0).toFixed(1);
      const mult = Number(p.mult || 1);
      const gold = mult >= 3;
      const r = gold ? 8 : 5.5;
      const durStr = sec >= 60 ? `${Math.floor(sec / 60)}分${sec % 60}秒` : `${sec}秒`;
      const retLine = p.completion5sPct != null
        ? `\n2秒留存 ${p.stay2sPct ?? '–'}% · 5秒完播 ${p.completion5sPct}% · 均看 ${p.avgViewS ?? '–'}s`
        : '';
      const growLine = (p.coverCtrPct != null || p.fansGained != null)
        ? `\n封面点击 ${p.coverCtrPct ?? '–'}% · 单条涨粉 +${PS.fmt(p.fansGained || 0)}`
        : '';
      const tip = `${p.title}\n发布：${p.published_at || '未知'} · 时长：${durStr}\n播放：${PS.fmt(p.views)}（${mult}× 中位数）\n赞 ${PS.fmt(p.likes)} · 收藏 ${PS.fmt(p.favorites)} · 评 ${PS.fmt(p.comments)}${retLine}${growLine}`;
      svg += `<circle cx="${cx}" cy="${cy}" r="${r}" fill="${gold ? '#E2A21B' : 'var(--accent)'}" fill-opacity="${gold ? 0.92 : 0.7}" stroke="var(--surface)" stroke-width="2" data-tip="${PS.esc(tip)}" style="cursor:pointer"/>`;
    }
    svg += '</svg>';
    el.innerHTML = svg;
  };

  // 抖音开头留存体检图（2秒留存 vs 5秒完播 + 封面点击率标点）
  PS.drawDouyinRetention = function (el, rawPts, med5s) {
    if (!el) return;
    const pts = (Array.isArray(rawPts) ? rawPts : [])
      .filter(p => p.completion5sPct != null || p.stay2sPct != null)
      .slice(0, 14)
      .reverse();
    if (!pts.length) {
      el.innerHTML = '<div style="display:flex;align-items:center;justify-content:center;height:210px;color:var(--ink-3);font-size:13px;text-align:center;padding:0 18px">暂无 2 秒留存 / 5 秒完播数据 · 点右上角「立即采流量」即可从抖音创作者后台同步</div>';
      return;
    }
    const W = Math.max(440, el.clientWidth || 620), H = 250;
    const L = 44, R = 16, T = 22, B = 32;
    const pw = W - L - R, ph = H - T - B;
    const band = pw / pts.length;
    const bw = Math.min(20, Math.max(8, band * 0.44));
    const Y = v => T + ph - (Math.min(100, Math.max(0, v)) / 100) * ph;

    let svg = `<svg viewBox="0 0 ${W} ${H}">`;
    for (const tk of [0, 25, 50, 75, 100]) {
      const y = Y(tk).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${y}" y2="${y}" stroke="var(--line-soft)" stroke-dasharray="${tk ? '3 3' : ''}"/>`;
      svg += `<text x="${L - 7}" y="${+y + 4}" text-anchor="end">${tk}%</text>`;
    }
    if (med5s != null && med5s > 0) {
      const my = Y(med5s).toFixed(1);
      svg += `<line x1="${L}" x2="${W - R}" y1="${my}" y2="${my}" stroke="#E2A21B" stroke-dasharray="5 4" stroke-opacity="0.78"/>`;
      svg += `<text x="${W - R}" y="${T - 7}" text-anchor="end" style="fill:#B8820A;font-weight:700">--- 5s 完播中位 ${med5s}%</text>`;
    }

    pts.forEach((p, i) => {
      const cx = L + i * band + band / 2;
      const x = cx - bw / 2;
      const stay2 = Number(p.stay2sPct ?? 0);
      const comp5 = Number(p.completion5sPct ?? 0);
      const ctr = p.coverCtrPct != null ? Number(p.coverCtrPct) : null;
      const gold = Number(p.mult || 1) >= 3;

      // 背景柱：2秒留存
      if (stay2 > 0) {
        const y2 = Y(stay2), h2 = Math.max(2, Y(0) - y2);
        svg += `<rect x="${x.toFixed(1)}" y="${y2.toFixed(1)}" width="${bw.toFixed(1)}" height="${h2.toFixed(1)}" rx="3" fill="var(--accent)" fill-opacity="0.22"/>`;
      }
      // 前景柱：5秒完播（3×爆款标金）
      if (comp5 > 0) {
        const y5 = Y(comp5), h5 = Math.max(2, Y(0) - y5);
        svg += `<rect x="${x.toFixed(1)}" y="${y5.toFixed(1)}" width="${bw.toFixed(1)}" height="${h5.toFixed(1)}" rx="3" fill="${gold ? '#E2A21B' : 'var(--accent)'}" fill-opacity="0.92"/>`;
      }
      // 绿点：封面点击率
      if (ctr != null) {
        svg += `<circle cx="${cx.toFixed(1)}" cy="${Y(ctr).toFixed(1)}" r="3.6" fill="#22A06B" stroke="var(--surface)" stroke-width="1.5"/>`;
      }
      const lbl = (p.published_at || '').slice(5) || `#${i + 1}`;
      if (pts.length <= 10 || i % 2 === 0 || i === pts.length - 1) {
        svg += `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle">${PS.esc(lbl)}</text>`;
      }
      const tip = [
        p.title,
        `发布：${p.published_at || '未知'} · 播放：${PS.fmt(p.views)}（${p.mult}×）`,
        `2秒留存：${p.stay2sPct ?? '–'}%（2秒跳出 ${p.bounce2sPct ?? '–'}%）`,
        `5秒完播：${p.completion5sPct ?? '–'}% · 全片完播：${p.completionPct ?? '–'}%`,
        `均看时长：${p.avgViewS ?? '–'}s · 封面点击：${p.coverCtrPct ?? '–'}%`,
        `单条涨粉：+${PS.fmt(p.fansGained || 0)} · 主页访问：${PS.fmt(p.homeVisits || 0)}`,
      ].join('\n');
      svg += `<rect x="${(L + i * band).toFixed(1)}" y="${T}" width="${band.toFixed(1)}" height="${ph}" fill="transparent" data-tip="${PS.esc(tip)}" style="cursor:pointer"/>`;
    });

    svg += '</svg>';
    el.innerHTML = svg;
  };
})();
