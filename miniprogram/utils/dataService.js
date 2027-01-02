const mockData = require('./mockData.js');

const STORAGE_KEY = 'left_side_watchlist';
const RIGHT_STORAGE_KEY = 'left_side_right_watchlist';
const EVAL_STATE_KEY = 'left_side_right_eval_state';
const RIGHT_FAIL_KEY = 'left_side_right_failed';

// 右侧观察评估时间：每个交易日 16:00 起（北京时间），收盘价与资金流日线已定格
const EVAL_HOUR = 16;
const EVAL_MINUTE = 0;

// 当日大盘环境与消息面上下文（由 syncRightSideWatchlist(result.market) 注入）
let _market = null;

/**
 * 右侧观察触发规则（两步走，仅从左侧观察池中产生）：
 *   第一步 · 突破确认（前置门槛，必须同时满足）：
 *     A. 有效脱离左侧整理区：相对加入左侧观察时的收盘价上涨 ≥ 3%，或当日涨幅 ≥ 3%
 *     B. 触及/突破阶段压力：平台/近高信号通过，且距 60 日高点 ≤ 3% 或明细出现「突破」
 *   第二步 · 突破后再评估（全部通过才转入）：
 *     ① 均线多头排列（trend_alignment 通过，MA5 > MA10 > MA20）
 *     ② 股价贴近均价线且重心上移（price_position ≥ 11/15 分）
 *     ③ 至少满足以下任意 1 项确认：
 *        - 温和放量上涨（5日/20日均量比 ≥ 0.85 且当日涨幅 ≥ 1.5%）
 *        - 主力资金持续净流入（近 6 日净流入 ≥ 3 天且该信号通过）
 *        - 等级升至 A 级或评分 ≥ 75 分
 *   第三步 · 右侧阶段过滤（排除末期）：任一命中则不评估转入，继续留在左侧观察
 *     - 较加入价已涨 ≥ 20%（主升段已过半）
 *     - 偏离 MA5 ≥ 7%（短线乖离过大、加速赶顶）
 *     - 连涨 ≥ 4 天且当日涨幅 ≥ 4%（连续加速拉升）
 *     - 5日/20日均量比 ≥ 2.0 且近5日平均振幅 ≥ 6%（高位放量剧烈震荡）
 *     - MA5/10/20 离散度 ≥ 10%（趋势已充分发散，不再是右侧初期/中期）
 *   仅在数据日期晚于加入左侧观察日期时判定，命中即自动转入右侧观察并移出左侧观察。
 */

/**
 * 读取筛选结果：
 * 1) 优先尝试读取本地生成的数据文件（data/result.json 内容复制到 miniprogram/utils/result.js 时生效）
 * 2) 其次尝试请求后端接口（如已部署）
 * 3) 最后使用内置演示数据
 */
function loadResult(callback) {
  // 1) 尝试本地 result.js（screener.py 生成的 result.json 复制覆盖）
  try {
    const local = require('./result.js');
    if (local && (Array.isArray(local.items) || Array.isArray(local.today) || Array.isArray(local.watch))) {
      callback(normalize(local));
      return;
    }
  } catch (e) {
    // 忽略
  }

  // 2) 尝试网络接口
  wx.request({
    url: 'http://127.0.0.1:8000/api/result',
    method: 'GET',
    timeout: 1500,
    success(res) {
      if (res.statusCode === 200 && res.data && (Array.isArray(res.data.items) || Array.isArray(res.data.today) || Array.isArray(res.data.watch))) {
        callback(normalize(res.data));
      } else {
        callback(normalize(mockData));
      }
    },
    fail() {
      callback(normalize(mockData));
    }
  });
}

function normalize(data) {
  // 兼容两种结构：旧版 { items } 与新版 { today, watch }
  const rawItems = Array.isArray(data.items)
    ? data.items
    : [].concat(data.today || [], data.watch || []);
  const items = rawItems.map((it) => ({
    ...it,
    tag: it.type === 'pre_breakout'
      ? `拉升前${it.days_before_breakout || '3~4'}天信号`
      : '最新左侧信号'
  }));
  return {
    generated_at: data.generated_at || '',
    as_of: data.as_of || '',
    count: items.length,
    items,
    market: data.market || null
  };
}

function setMarketContext(m) {
  _market = (m && typeof m === 'object') ? m : null;
}

function getMarketInfo() {
  return _market;
}

function getNewsFor(code) {
  return (_market && _market.stock_news && _market.stock_news[code]) || null;
}

function getMarketGate() {
  const lv = _market ? _market.level : 'strong';
  if (lv === 'risk_off') return { blocked: true, minConfirms: 99, minScore: 0, note: '大盘弱势，暂停新增右侧转入' };
  if (lv === 'weak') return { blocked: false, minConfirms: 2, minScore: 75, note: '大盘偏弱，需 ≥2 项确认且评分 ≥75' };
  if (lv === 'neutral') return { blocked: false, minConfirms: 2, minScore: 0, note: '大盘中性，需 ≥2 项确认' };
  return { blocked: false, minConfirms: 1, minScore: 0, note: '大盘强势，维持正常门槛' };
}

/** 把大盘环境 + 个股消息面格式化成一行摘要，供界面展示 */
function getMarketSummary() {
  const m = _market;
  if (!m) return null;
  const g = getMarketGate();
  const sign = (v) => (v === null || v === undefined) ? '-' : ((v > 0 ? '+' : '') + v + '%');
  const idx = (m.indices || []).slice(0, 3).map(x => `${x.name} ${sign(x.change_pct)}`).join(' · ');
  const breadth = m.up_ratio !== null && m.up_ratio !== undefined
    ? `上涨 ${m.up_count || '-'}/${m.total_count || '-'}（${m.up_ratio}%）` : '';
  const amount = m.amount_yi ? `两市成交 ${m.amount_yi} 亿` : '';
  const sectors = (m.hot_sectors || []).slice(0, 4).map(s => s.name).join('、');
  return {
    date: m.date || '',
    level: m.level || 'neutral',
    level_text: m.level_text || '中性',
    score: m.score,
    policy: m.policy || g.note,
    gate_note: g.note,
    metrics: [idx, breadth, amount].filter(Boolean).join(' ｜ '),
    sectors,
    top_sector: m.top_sector || ''
  };
}

function getNewsSummary(code) {
  const n = getNewsFor(code);
  if (!n || (!n.positive.length && !n.negative.length && !n.headline)) return null;
  const parts = [];
  if (n.positive.length) parts.push('利好：' + n.positive.join('、'));
  if (n.negative.length) parts.push('利空：' + n.negative.join('、'));
  if (!parts.length) parts.push('近期无重大公告关键词');
  return {
    level: n.level || 'neutral',
    text: parts.join(' ｜ '),
    headline: n.headline || ''
  };
}

function getWatchlist() {
  try {
    const saved = wx.getStorageSync(STORAGE_KEY);
    return Array.isArray(saved) ? saved : [];
  } catch (e) {
    return [];
  }
}

function saveWatchlist(list) {
  try {
    wx.setStorageSync(STORAGE_KEY, list);
  } catch (e) {
    // 忽略
  }
}

function isInWatchlist(code) {
  return getWatchlist().some((x) => x.code === code);
}

function pad2(n) {
  return n < 10 ? '0' + n : String(n);
}

function dateKey(d) {
  return d.getFullYear() + '-' + pad2(d.getMonth() + 1) + '-' + pad2(d.getDate());
}

/**
 * 计算「已加入左侧观察的天数」，按自然日算：加入当天记为第 1 天。
 * 兼容旧记录：没有 added_at 时补写为今天。
 */
function calcWatchDays(addedAt) {
  const ts = Number(addedAt);
  if (!ts || isNaN(ts)) return 1;
  const parts = dateKey(new Date(ts)).split('-').map(Number);
  const start = new Date(parts[0], parts[1] - 1, parts[2]);
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const diff = Math.floor((today.getTime() - start.getTime()) / 86400000);
  return Math.max(1, diff + 1);
}

/** 返回 { code: 已加入天数 }，并给旧观察记录补上 added_at / added_date */
function getWatchDaysMap() {
  const list = getWatchlist();
  const map = {};
  let changed = false;
  list.forEach((x) => {
    if (!x.added_at) {
      x.added_at = Date.now();
      x.added_date = dateKey(new Date(x.added_at));
      changed = true;
    }
    map[x.code] = calcWatchDays(x.added_at);
  });
  if (changed) saveWatchlist(list);
  return map;
}

function toggleWatchlist(item) {
  const list = getWatchlist();
  const idx = list.findIndex((x) => x.code === item.code);
  if (idx >= 0) {
    list.splice(idx, 1);
  } else {
    list.push({
      code: item.code,
      name: item.name,
      sector: item.sector,
      date: item.date,
      close: item.close,
      change_pct: item.change_pct,
      score: item.score,
      grade: item.grade,
      type: item.type,
      added_close: Number(item.close) || null,
      added_at: Date.now(),
      added_date: dateKey(new Date())
    });
  }
  saveWatchlist(list);
  return list;
}

/* ---------------- 右侧观察 ---------------- */

function getRightWatchlist() {
  try {
    const saved = wx.getStorageSync(RIGHT_STORAGE_KEY);
    return Array.isArray(saved) ? saved : [];
  } catch (e) {
    return [];
  }
}

function saveRightWatchlist(list) {
  try {
    wx.setStorageSync(RIGHT_STORAGE_KEY, list);
  } catch (e) {
    // 忽略
  }
}

function isInRightWatchlist(code) {
  return getRightWatchlist().some((x) => x.code === code);
}

function removeRightWatchlist(code) {
  const list = getRightWatchlist().filter((x) => x.code !== code);
  saveRightWatchlist(list);
  return list;
}

function getRightDaysMap() {
  const map = {};
  getRightWatchlist().forEach((x) => {
    map[x.code] = calcWatchDays(x.trigger_at || x.added_at);
  });
  return map;
}

/** 北京时间（UTC+8）当前时间，避免手机时区设置影响评估时点 */
function cstNow() {
  return new Date(Date.now() + 8 * 3600 * 1000);
}

function cstDateKey(d) {
  return d.getUTCFullYear() + '-' + pad2(d.getUTCMonth() + 1) + '-' + pad2(d.getUTCDate());
}

/** 是否已到每日 16:00 评估时间 */
function isEvalWindowOpen(now) {
  const t = now || cstNow();
  return (t.getUTCHours() * 60 + t.getUTCMinutes()) >= (EVAL_HOUR * 60 + EVAL_MINUTE);
}

function getEvalState() {
  try {
    const saved = wx.getStorageSync(EVAL_STATE_KEY);
    return saved && typeof saved === 'object' ? saved : {};
  } catch (e) {
    return {};
  }
}

function saveEvalState(state) {
  try {
    wx.setStorageSync(EVAL_STATE_KEY, state);
  } catch (e) {
    // 忽略
  }
}

function getEvalInfo() {
  const st = getEvalState();
  const now = cstNow();
  let lastText = '';
  if (st.last_eval_at) {
    const d = new Date(Number(st.last_eval_at) + 8 * 3600 * 1000);
    lastText = (d.getUTCMonth() + 1) + '月' + d.getUTCDate() + '日 ' +
      pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes());
  }
  return {
    windowOpen: isEvalWindowOpen(now),
    lastEvalDataDate: st.last_eval_data_date || '',
    lastEvalText: lastText
  };
}

function pickNumber(text, re) {
  const m = String(text || '').match(re);
  if (!m) return null;
  const n = Number(m[1]);
  return isNaN(n) ? null : n;
}

function signalMap(item) {
  const map = {};
  (item.signals || []).forEach((s) => { map[s.key] = s; });
  return map;
}

/**
 * 判断是否已进入右侧末期（高位加速/趋势充分兑现），命中任一即排除。
 * 返回 { late, flags }
 */
function checkLateStage(item, addedClose) {
  const s = signalMap(item);
  const vol = s.shrink_volume || {};
  const ma = s.ma_flat || {};
  const pos = s.price_position || {};
  const plat = s.platform_high || {};

  const close = Number(item.close);
  const base = Number(addedClose);
  const gainPct = (base > 0 && close > 0)
    ? Math.round((close / base - 1) * 1000) / 10
    : null;
  const devMa5 = pickNumber(pos.detail, /偏离MA5=([+-]?[0-9.]+)%/);
  const volRatio = pickNumber(vol.detail, /5日均量\/20日均量=([0-9.]+)/);
  const amplitude = pickNumber(vol.detail, /近5日平均振幅=([0-9.]+)%/);
  const maSpread = pickNumber(ma.detail, /MA5\/10\/20离散度=([0-9.]+)%/);
  const upDays = pickNumber(plat.detail, /连涨=([0-9.]+)天/);
  const change = Number(item.change_pct);

  const flags = [
    {
      key: 'gain',
      label: `较加入价已涨 ${gainPct !== null ? gainPct + '%' : '-'}（≥20%，处在右侧末期）`,
      hit: gainPct !== null && gainPct >= 20
    },
    {
      key: 'deviation',
      label: `偏离 MA5 ${devMa5 !== null ? devMa5 + '%' : '-'}（≥7%，短线乖离过大）`,
      hit: devMa5 !== null && devMa5 >= 7
    },
    {
      key: 'streak',
      label: `连涨 ${upDays !== null ? upDays : '-'} 天且当日 ${isNaN(change) ? '-' : change + '%'}（加速赶顶）`,
      hit: upDays !== null && upDays >= 4 && !isNaN(change) && change >= 4
    },
    {
      key: 'volume',
      label: `量比 ${volRatio !== null ? volRatio : '-'}、振幅 ${amplitude !== null ? amplitude + '%' : '-'}（高位放量震荡）`,
      hit: volRatio !== null && amplitude !== null && volRatio >= 2.0 && amplitude >= 6
    },
    {
      key: 'spread',
      label: `均线离散度 ${maSpread !== null ? maSpread + '%' : '-'}（≥10%，趋势充分发散）`,
      hit: maSpread !== null && maSpread >= 10
    }
  ];
  const hits = flags.filter((x) => x.hit);
  return { late: hits.length > 0, flags: hits };
}

/**
 * 三步判定：先确认「已突破」→ 突破后做右侧评估 → 排除右侧末期高位。
 * 返回 { hit, breakout, evaluated, lateStage, excludedReasons, reasons, checks }
 */
/**
 * 转入前识别疑似假突破：冲高回落 / 长上影滞涨 / 放量滞涨。
 * 依赖 screener.py 输出的 K 线质量指标，旧数据缺字段时自动降级不误伤。
 */
function detectFakeBreakout(item) {
  const ind = (item && item.indicators) || {};
  const fromHigh = Number(ind.close_from_high_pct), pos = Number(ind.close_pos_in_bar);
  const upper = Number(ind.upper_shadow_pct), volRatio = Number(ind.vol_ratio_5_20);
  const change = Number(item && item.change_pct);
  const reasons = [];
  if (!isNaN(fromHigh) && !isNaN(pos) && fromHigh >= 2.5 && pos <= 65) {
    reasons.push(`冲高回落（收盘距最高 ${fromHigh}%，收在当日 ${pos}% 位置）`);
  }
  if (!isNaN(upper) && !isNaN(pos) && upper >= 2.0 && pos <= 55) {
    reasons.push(`长上影线 ${upper}% 且收盘偏弱`);
  }
  if (!isNaN(volRatio) && !isNaN(change) && !isNaN(pos) && volRatio >= 1.5 && change < 1.5 && pos <= 55) {
    reasons.push(`放量滞涨（量比 ${volRatio}、涨幅 ${change}%）`);
  }
  return { fake: reasons.length > 0, reasons };
}

function getRightFailHistory() {
  try {
    const saved = wx.getStorageSync(RIGHT_FAIL_KEY);
    return Array.isArray(saved) ? saved : [];
  } catch (e) { return []; }
}

/**
 * 转入后逐日跟踪：待确认 → 有效突破 / 突破失败（失败自动移出右侧观察池）。
 * 按数据日期推进，每个数据日期最多推进一天。
 */
function verifyRightEntries(dataDate, byCode) {
  let failHistory = getRightFailHistory();
  const right = getRightWatchlist();
  const failedNow = [];
  if (!dataDate) return { right, failedNow, failHistory };
  const kept = [];
  let changed = false;
  right.forEach((entry) => {
    if (!entry.trigger_close) { entry.trigger_close = Number(entry.close) || null; changed = true; }
    if (!entry.breakout_base_close) { entry.breakout_base_close = Number(entry.close) * 0.96; changed = true; }
    if (!entry.verify_state) { entry.verify_state = 'pending'; entry.verify_days = 0; changed = true; }
    const latest = byCode[entry.code];
    if (!latest || String(dataDate) <= String(entry.trigger_date || '')) { kept.push(entry); return; }
    const close = Number(latest.close), trigger = Number(entry.trigger_close), base = Number(entry.breakout_base_close);
    const s = signalMap(latest);
    const trend = s.trend_alignment || {};
    const ma5 = Number((latest.indicators || {}).ma5);
    const distHigh = Number((latest.indicators || {}).distance_to_high60);
    const fails = [];
    if (base > 0 && close > 0 && close <= base) fails.push('跌回左侧加入价，突破涨幅全部回吐');
    if (trigger > 0 && close > 0 && close < trigger * 0.97) fails.push('较突破确认价回落 ≥3%');
    if (!isNaN(distHigh) && distHigh >= 6) fails.push(`距 60 日高点回落 ${distHigh}%，冲高走弱`);
    if (trend.passed === false && !isNaN(ma5) && close < ma5) fails.push('均线多头被破坏且跌破 MA5');
    if (fails.length) {
      failHistory.unshift({ code: entry.code, name: entry.name, fail_date: dataDate,
        trigger_date: entry.trigger_date, trigger_close: trigger, close: close, reasons: fails });
      failHistory = failHistory.slice(0, 8);
      wx.setStorageSync(RIGHT_FAIL_KEY, failHistory);
      failedNow.push({ name: entry.name, reasons: fails });
      changed = true;
      return;
    }
    entry.verify_days = (Number(entry.verify_days) || 0) + 1;
    entry.verify_history = (entry.verify_history || []).concat([{ date: dataDate, close: close }]).slice(-7);
    const fake = detectFakeBreakout(latest);
    const needDays = getMarketGate().blocked ? 3 : 2;
    if (entry.verify_state === 'pending' && entry.verify_days >= needDays && !!trend.passed &&
        (!trigger || close >= trigger * 0.97) && !fake.fake) {
      entry.verify_state = 'confirmed';
      entry.confirm_note = `连续 ${needDays} 个交易日站稳突破位，均线多头保持`;
    } else if (entry.verify_state === 'pending') {
      entry.confirm_note = fake.fake
        ? ('当日疑似冲高回落：' + fake.reasons.join('；'))
        : `待确认：已跟踪 ${entry.verify_days} 个交易日，需连续 ${needDays} 日站稳突破位`;
    } else {
      entry.confirm_note = '有效突破：已站稳突破位；若跌破确认价 3% 或回到加入价将自动移出';
    }
    kept.push(entry);
    changed = true;
  });
  if (changed) saveRightWatchlist(kept);
  return { right: kept, failedNow, failHistory };
}

function checkRightSide(item, watchRec) {
  const s = signalMap(item);
  const trend = s.trend_alignment || {};
  const pos = s.price_position || {};
  const plat = s.platform_high || {};
  const vol = s.shrink_volume || {};
  const cap = s.capital_inflow || {};

  const volRatio = pickNumber(vol.detail, /5日均量\/20日均量=([0-9.]+)/);
  const highDist = pickNumber(plat.detail, /距60日高点=([0-9.]+)%/);
  const inflowDays = pickNumber(cap.detail, /近6日净流入天数=([0-9.]+)/);
  const change = Number(item.change_pct);
  const close = Number(item.close);
  const addedClose = Number(watchRec && watchRec.added_close);
  const gainPct = (addedClose > 0 && close > 0)
    ? Math.round((close / addedClose - 1) * 1000) / 10
    : null;

  // 第一步：突破确认
  const breakout = [
    {
      key: 'escape',
      label: `脱离左侧整理区（较加入价 ${gainPct !== null ? gainPct + '%' : '-'} 或当日 ${isNaN(change) ? '-' : change + '%'} ≥ 3%）`,
      short: gainPct !== null && gainPct >= 3 ? `突破上涨 ${gainPct}%` : '放量脱离整理区',
      passed: (gainPct !== null && gainPct >= 3) || (!isNaN(change) && change >= 3)
    },
    {
      key: 'resistance',
      label: '触及/突破阶段压力（平台信号通过且距60日高点≤3%或出现「突破」）',
      short: '触及阶段高点',
      passed: !!plat.passed && (
        (highDist !== null && highDist <= 3) || /突破/.test(plat.detail || '')
      )
    }
  ];

  // 第二步：突破后再评估是否具备右侧趋势
  const core = [
    {
      key: 'trend',
      label: '均线多头排列（MA5>MA10>MA20）',
      short: '均线多头排列',
      passed: !!trend.passed
    },
    {
      key: 'position',
      label: '股价贴近均价线且重心上移（≥11分）',
      short: '重心上移',
      passed: (Number(pos.score) || 0) >= 11
    }
  ];

  const confirms = [
    {
      key: 'volume',
      label: '温和放量上涨（量比≥0.85 且 涨幅≥1.5%）',
      short: '温和放量上涨',
      passed: volRatio !== null && volRatio >= 0.85 && !isNaN(change) && change >= 1.5
    },
    {
      key: 'capital',
      label: '主力资金持续净流入（近6日≥3天）',
      short: '主力资金净流入',
      passed: !!cap.passed && inflowDays !== null && inflowDays >= 3
    },
    {
      key: 'strength',
      label: '等级升至 A 或 评分≥75',
      short: 'A级/≥75分',
      passed: item.grade === 'A' || (Number(item.score) || 0) >= 75
    }
  ];

  const news = getNewsFor(item.code);
  const newsLevel = (news && news.level) || 'neutral';
  if (newsLevel === 'positive' && news.positive && news.positive.length) {
    confirms.push({
      key: 'news',
      label: `消息面利好（${news.positive.join('、')}）`,
      short: '消息面利好（' + news.positive[0] + '）',
      passed: true
    });
  }

  const gate = getMarketGate();
  const needConfirms = Math.max(1, gate.minConfirms + (newsLevel === 'negative' ? 1 : 0));
  const scoreOk = gate.minScore <= 0 || (Number(item.score) || 0) >= gate.minScore;
  const breakoutOk = breakout.every((x) => x.passed);
  const hitCore = core.filter((x) => x.passed);
  const hitConfirm = confirms.filter((x) => x.passed);
  const evaluated = hitCore.length === 2 && hitConfirm.length >= needConfirms && scoreOk;
  const stage = checkLateStage(item, watchRec && watchRec.added_close);
  const fake = detectFakeBreakout(item);
  const newsBlocked = newsLevel === 'major_negative';
  const hit = breakoutOk && evaluated && !stage.late && !fake.fake && !newsBlocked && !gate.blocked;
  const thresholdNote = gate.blocked ? gate.note
    : (needConfirms > 1 || !scoreOk
      ? `环境/消息面门槛：≥${needConfirms} 项确认${gate.minScore ? '且评分 ≥' + gate.minScore : ''}`
      : '');
  const reasons = hit
    ? ['突破确认'].concat(hitCore, hitConfirm).map((x) => x.short || x)
    : [];

  return {
    hit,
    breakout: breakoutOk,
    evaluated,
    lateStage: stage.late,
    fakeBreakout: fake.fake,
    newsBlocked,
    marketBlocked: gate.blocked,
    newsLevel,
    thresholdNote,
    excludedReasons: stage.flags.map((x) => x.label),
    fakeReasons: fake.reasons,
    reasons,
    checks: breakout.concat(core, confirms)
  };
}

/**
 * 用最新结果检查左侧观察池，命中右侧条件的股票自动转入右侧观察池并移出左侧观察。
 * 时间门禁：仅每个交易日 16:00 起（北京时间）评估一次，且每份数据日期只评估一次。
 * 数据日期还需晚于加入左侧观察的日期，避免刚加入时按旧数据立刻转出。
 */
function syncRightSideWatchlist(result, options) {
  const opts = options || {};
  setMarketContext(result && result.market);
  const left = getWatchlist();
  const right = getRightWatchlist();
  const items = (result && result.items) || [];
  const byCode = {};
  items.forEach((it) => { byCode[it.code] = it; });

  const dataDate = result.as_of || (items[0] && items[0].date) || '';
  if (!opts.force) {
    if (!isEvalWindowOpen()) {
      return { moved: [], left, right, evaluated: false, skipped: 'before_1600' };
    }
    const st = getEvalState();
    if (!dataDate) {
      return { moved: [], left, right, evaluated: false, skipped: 'no_data_date' };
    }
    if (st.last_eval_data_date && String(dataDate) <= String(st.last_eval_data_date)) {
      return { moved: [], left, right, evaluated: false, skipped: 'already_evaluated' };
    }
  }

  const moved = [];
  const skippedLate = [];
  const skippedFake = [];
  const skippedNews = [];
  const skippedMarket = [];
  const kept = [];
  let leftChanged = false;
  left.forEach((rec) => {
    const latest = byCode[rec.code];
    if (!latest) { kept.push(rec); return; }
    // 旧观察记录没有加入时收盘价：以当前价作为基准，避免把历史涨幅误判为「刚突破」
    if (!rec.added_close && latest.close !== undefined) {
      rec.added_close = Number(latest.close) || null;
      leftChanged = true;
    }
    const dataDate = result.as_of || latest.date || '';
    if (!dataDate || !rec.added_date || String(dataDate) <= String(rec.added_date)) {
      kept.push(rec);
      return;
    }
    const verdict = checkRightSide(latest, rec);
    if (verdict.lateStage) {
      skippedLate.push({ name: latest.name || rec.name, reasons: verdict.excludedReasons });
      kept.push(rec);
      return;
    }
    if (verdict.fakeBreakout) {
      skippedFake.push({ name: latest.name || rec.name, reasons: verdict.fakeReasons });
      kept.push(rec);
      return;
    }
    if (verdict.newsBlocked) {
      const n = getNewsFor(rec.code) || {};
      skippedNews.push({ name: latest.name || rec.name,
        reasons: ['重大利空公告：' + (n.negative || []).join('、')] });
      kept.push(rec);
      return;
    }
    if (verdict.marketBlocked) {
      skippedMarket.push({ name: latest.name || rec.name, reasons: [verdict.thresholdNote] });
      kept.push(rec);
      return;
    }
    if (!verdict.hit) {
      if (verdict.thresholdNote && verdict.breakout && verdict.evaluated) {
        skippedMarket.push({ name: latest.name || rec.name, reasons: [verdict.thresholdNote] });
      }
      kept.push(rec);
      return;
    }

    const now = Date.now();
    const entry = {
      code: rec.code,
      name: latest.name || rec.name,
      sector: latest.sector || rec.sector,
      grade: latest.grade,
      score: latest.score,
      close: latest.close,
      change_pct: latest.change_pct,
      date: dataDate,
      left_added_date: rec.added_date,
      left_days: calcWatchDays(rec.added_at),
      breakout_base_close: rec.added_close,
      trigger_date: dataDate,
      trigger_at: now,
      breakout: verdict.breakout,
      reasons: verdict.reasons,
      signals: latest.signals || [],
      indicators: latest.indicators || {},
      trigger_close: Number(latest.close) || null,
      verify_state: 'pending',
      verify_days: 0,
      verify_history: [],
      confirm_note: `待确认：需连续 ${getMarketGate().blocked ? 3 : 2} 个交易日站稳突破位（今日转入）`,
      news_level: verdict.newsLevel,
      market_level: (_market && _market.level) || ''
    };
    const idx = right.findIndex((x) => x.code === rec.code);
    if (idx >= 0) right[idx] = entry; else right.unshift(entry);
    moved.push(entry);
  });

  // 同步右侧观察池的最新评分/收盘价，保留首次转入信息
  let rightChanged = moved.length > 0;
  right.forEach((entry) => {
    const latest = byCode[entry.code];
    if (!latest) return;
    const dataDate = result.as_of || latest.date || '';
    if (dataDate && entry.date !== dataDate) {
      entry.grade = latest.grade;
      entry.score = latest.score;
      entry.close = latest.close;
      entry.change_pct = latest.change_pct;
      entry.date = dataDate;
      if (latest.signals && latest.signals.length) entry.signals = latest.signals;
      if (latest.indicators) entry.indicators = latest.indicators;
      rightChanged = true;
    }
  });

  const verified = verifyRightEntries(dataDate, byCode);
  if (verified.failedNow.length) rightChanged = true;

  if (moved.length || leftChanged) saveWatchlist(kept);
  if (rightChanged && !verified.failedNow.length) saveRightWatchlist(right);
  if (dataDate) {
    saveEvalState({ last_eval_data_date: dataDate, last_eval_at: Date.now() });
  }

  return { moved, skippedLate, skippedFake, skippedNews, skippedMarket,
    failedNow: verified.failedNow, failHistory: verified.failHistory,
    left: moved.length ? kept : left, right: verified.right, evaluated: true, skipped: '' };
}

module.exports = {
  loadResult,
  getWatchlist,
  saveWatchlist,
  isInWatchlist,
  toggleWatchlist,
  calcWatchDays,
  getWatchDaysMap,
  getRightWatchlist,
  saveRightWatchlist,
  isInRightWatchlist,
  removeRightWatchlist,
  getRightDaysMap,
  checkRightSide,
  syncRightSideWatchlist,
  isEvalWindowOpen,
  getEvalInfo,
  checkLateStage,
  detectFakeBreakout,
  verifyRightEntries,
  getRightFailHistory,
  setMarketContext,
  getMarketInfo,
  getMarketGate,
  getMarketSummary,
  getNewsFor,
  getNewsSummary
};
