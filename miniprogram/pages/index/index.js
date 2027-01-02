const {
  loadResult,
  getWatchlist,
  toggleWatchlist,
  getWatchDaysMap,
  getRightWatchlist,
  isInRightWatchlist,
  removeRightWatchlist,
  getRightDaysMap,
  syncRightSideWatchlist,
  getEvalInfo,
  checkLateStage,
  getRightFailHistory,
  getMarketSummary,
  getNewsSummary,
  getMarketGate
} = require('../../utils/dataService.js');

Page({
  data: {
    loading: true,
    refreshing: false,
    screen: 0,                  // 0 = 左侧观察屏，1 = 右侧观察屏（往左滑出现）
    generatedAt: '',
    asOf: '',
    activeFilter: 'all',        // 仅左侧屏内：all | a | watch
    filters: [
      { key: 'all', label: '全部信号' },
      { key: 'a', label: 'A/B 级' },
      { key: 'watch', label: '左侧观察' }
    ],
    allItems: [],
    displayItems: [],
    rightItems: [],
    watchCount: 0,
    rightCount: 0,
    evalTip: '',
    evalSchedule: '',
    fakeTip: '',
    failTip: '',
    lateTip: '',
    newsTip: '',
    marketTip: '',
    marketSummary: null,
    failHistory: [],
    rightVerifySummary: '',
    counts: { total: 0, aGrade: 0, preBreakout: 0 }
  },

  onLoad() {
    this.refresh();
  },

  onShow() {
    // 返回页面（或跨天打开）时同步观察状态与天数
    this.syncDays();
    this.applyFilter(this.data.activeFilter);
    this.buildRightItems();
  },

  syncDays() {
    const watchlist = getWatchlist();
    const daysMap = getWatchDaysMap();
    const watchCodes = watchlist.map((x) => x.code);
    const allItems = this.data.allItems.map((it) => ({
      ...it,
      watched: watchCodes.indexOf(it.code) >= 0,
      watchDays: daysMap[it.code] || 0
    }));
    this.setData({
      allItems,
      watchCount: watchlist.length,
      rightCount: getRightWatchlist().length
    });
  },

  onPullDownRefresh() {
    this.refresh(() => wx.stopPullDownRefresh());
  },

  onScrollRefresh() {
    this.setData({ refreshing: true });
    this.refresh(() => this.setData({ refreshing: false }));
  },

  refresh(cb) {
    this.setData({ loading: true });
    loadResult((result) => {
      // 每个交易日 16:00 起评估一次左侧观察池：先突破、再评估，并排除右侧末期高位
      const { moved, skippedLate, skippedFake, skippedNews, skippedMarket,
        failedNow, evaluated, skipped } = syncRightSideWatchlist(result);
      const evalInfo = getEvalInfo();
      let evalTip = '';
      if (skipped === 'before_1600') {
        evalTip = '右侧观察将于交易日 16:00 收盘数据定格后自动评估，16:00 前不会提前转入';
      } else if (evaluated) {
        evalTip = moved.length
          ? '本次评估转入右侧观察（待确认）：' + moved.map((x) => x.name).join('、')
          : '本次评估完成，暂无处于右侧初期/中期且满足转入条件的股票';
        if (skippedFake && skippedFake.length) {
          evalTip += '；疑似假突破已拦截：' + skippedFake.map((x) => x.name).join('、');
        }
        if (skippedLate && skippedLate.length) {
          evalTip += '；已处右侧末期、跳过评估：' + skippedLate.map((x) => x.name).join('、');
        }
        if (skippedNews && skippedNews.length) {
          evalTip += '；重大利空公告已拦截：' + skippedNews.map((x) => x.name).join('、');
        }
        if (skippedMarket && skippedMarket.length) {
          evalTip += '；大盘环境/门槛拦截：' + skippedMarket.map((x) => x.name).join('、');
        }
        if (failedNow && failedNow.length) {
          evalTip += '；突破失败已自动移出：' + failedNow.map((x) => x.name).join('、');
        }
      }
      const fakeTip = (skippedFake && skippedFake.length)
        ? '疑似假突破（已拦截，不转入）：' + skippedFake.map((x) => x.name + '（' + x.reasons[0] + '）').join('；')
        : '';
      const failTip = (failedNow && failedNow.length)
        ? '突破失败已自动移出：' + failedNow.map((x) => x.name + '（' + x.reasons[0] + '）').join('；')
        : '';
      const lateTip = (skippedLate && skippedLate.length)
        ? '已跳过末期高位：' + skippedLate.map((x) => x.name + '（' + x.reasons[0] + '）').join('；')
        : '';
      const newsTip = (skippedNews && skippedNews.length)
        ? '消息面拦截（重大利空）：' + skippedNews.map((x) => x.name + '（' + x.reasons[0] + '）').join('；')
        : '';
      const marketTip = (skippedMarket && skippedMarket.length)
        ? '大盘环境/门槛拦截：' + skippedMarket.map((x) => x.name + '（' + x.reasons[0] + '）').join('；')
        : '';
      const evalSchedule = '评估时间：交易日 16:00' +
        (evalInfo.lastEvalText ? ' · 上次评估 ' + evalInfo.lastEvalText : ' · 尚未评估');
      const watchlist = getWatchlist();
      const watchCodes = watchlist.map((x) => x.code);
      const rightList = getRightWatchlist();
      const rightCodes = rightList.map((x) => x.code);
      const daysMap = getWatchDaysMap();
      const items = (result.items || []).map((it) => ({
        ...it,
        watched: watchCodes.indexOf(it.code) >= 0,
        inRight: rightCodes.indexOf(it.code) >= 0,
        watchDays: daysMap[it.code] || 0,
        tag: it.type === 'pre_breakout'
          ? `拉升前${it.days_before_breakout || '3~4'}天信号`
          : '最新左侧信号',
        barWidth: Math.max(4, Math.min(100, Number(it.score) || 0))
      }));
      const counts = {
        total: items.length,
        aGrade: items.filter((x) => x.grade === 'A').length,
        preBreakout: items.filter((x) => x.type === 'pre_breakout').length
      };
      this.setData({
        loading: false,
        generatedAt: result.generated_at || '',
        asOf: result.as_of || '',
        allItems: items,
        counts,
        watchCount: watchlist.length,
        rightCount: rightList.length,
        evalTip,
        evalSchedule,
        fakeTip,
        failTip,
        lateTip,
        newsTip,
        marketTip,
        marketSummary: getMarketSummary()
      }, () => {
        this.applyFilter(this.data.activeFilter);
        this.buildRightItems();
        if (failedNow && failedNow.length) {
          wx.showToast({
            title: `突破失败已移出：${failedNow.map((x) => x.name).join('、')}`,
            icon: 'none',
            duration: 3000
          });
        } else if (moved.length) {
          wx.showToast({
            title: `${moved.map((x) => x.name).join('、')} 已转入右侧观察（待确认）`,
            icon: 'none',
            duration: 3000
          });
        }
        if (typeof cb === 'function') cb();
      });
    });
  },

  /* ---------- 左右滑动切屏 ---------- */
  onSwiperChange(e) {
    this.setData({ screen: Number(e.detail.current) || 0 });
  },

  onScreenTap(e) {
    this.setData({ screen: Number(e.currentTarget.dataset.screen) || 0 });
  },

  /* ---------- 左侧观察屏 ---------- */
  applyFilter(key) {
    const { allItems } = this.data;
    const daysMap = getWatchDaysMap();
    const withDays = allItems.map((it) => ({
      ...it,
      watchDays: daysMap[it.code] || 0
    }));
    let list = withDays.slice();
    if (key === 'a') {
      list = list.filter((x) => x.grade === 'A' || x.grade === 'B');
    } else if (key === 'watch') {
      const watchlist = getWatchlist();
      const map = {};
      watchlist.forEach((x) => { map[x.code] = x; });
      list = withDays
        .filter((x) => map[x.code])
        .map((x) => ({ ...x, watched: true }));
      // 若观察名单里的股票不在本次结果中，也补充展示
      const inResult = {};
      list.forEach((x) => { inResult[x.code] = true; });
      watchlist.forEach((x) => {
        if (!inResult[x.code]) {
          list.push({
            ...x,
            tag: x.type === 'pre_breakout' ? `拉升前${x.days_before_breakout || '3~4'}天信号` : '最新左侧信号',
            barWidth: Math.max(4, Math.min(100, Number(x.score) || 0)),
            signals: x.signals || [],
            watched: true,
            watchDays: daysMap[x.code] || 1
          });
        }
      });
    }
    this.setData({ activeFilter: key, displayItems: list });
  },

  onFilterTap(e) {
    this.applyFilter(e.currentTarget.dataset.key);
  },

  onWatchTap(e) {
    const code = e.currentTarget.dataset.code;
    if (isInRightWatchlist(code)) {
      wx.showToast({ title: '该股已在右侧观察屏', icon: 'none' });
      return;
    }
    const item = this.data.allItems.find((x) => x.code === code);
    if (!item) return;
    const list = toggleWatchlist(item);
    const watched = list.some((x) => x.code === code);
    const daysMap = getWatchDaysMap();
    const allItems = this.data.allItems.map((x) =>
      x.code === code ? { ...x, watched, watchDays: watched ? (daysMap[code] || 1) : 0 } : x
    );
    this.setData({ allItems, watchCount: list.length }, () => {
      this.applyFilter(this.data.activeFilter);
    });
    wx.showToast({
      title: watched ? '已加入左侧观察' : '已移出左侧观察',
      icon: 'none'
    });
  },

  /* ---------- 右侧观察屏（独立数据与列表） ---------- */
  buildRightItems() {
    const rightList = getRightWatchlist();
    const rightDaysMap = getRightDaysMap();
    const latestMap = {};
    this.data.allItems.forEach((x) => { latestMap[x.code] = x; });
    const rightItems = rightList.map((r) => {
      const latest = latestMap[r.code] || {};
      const merged = {
        ...r,
        score: latest.score !== undefined ? latest.score : r.score,
        grade: latest.grade || r.grade,
        close: latest.close !== undefined ? latest.close : r.close,
        change_pct: latest.change_pct !== undefined ? latest.change_pct : r.change_pct,
        signals: (latest.signals && latest.signals.length) ? latest.signals : (r.signals || []),
        indicators: latest.indicators || r.indicators || {}
      };
      const stage = checkLateStage(merged, r.breakout_base_close || r.close);
      const confirmed = (r.verify_state || 'pending') === 'confirmed';
      const needDays = getMarketGate().blocked ? 3 : 2;
      const ns = getNewsSummary(r.code);
      return {
        ...merged,
        isRight: true,
        tag: '右侧观察',
        barWidth: Math.max(4, Math.min(100, Number(merged.score) || 0)),
        rightDays: rightDaysMap[r.code] || 1,
        reasonText: (r.reasons || []).join(' · '),
        lateText: stage.late ? ('已进入右侧末期 · ' + stage.flags[0].label) : '',
        verifyTag: confirmed ? '✓ 有效突破' : '⏳ 待确认',
        verifyOk: confirmed,
        verifyText: (r.confirm_note ||
          (confirmed ? '有效突破：已站稳突破位' : `待确认：需连续 ${needDays} 个交易日站稳突破位`)) +
          (r.verify_days ? `（第 ${r.verify_days} 个交易日 · 确认价 ${r.trigger_close || '-'}）` : ''),
        newsText: ns ? (ns.text + (ns.headline ? `（${ns.headline}）` : '')) : ''
      };
    });
    const failHistory = getRightFailHistory();
    const pendingN = rightItems.filter((x) => !x.verifyOk).length;
    this.setData({
      rightItems,
      rightCount: rightList.length,
      failHistory,
      rightVerifySummary: rightList.length
        ? `右侧池 ${rightList.length} 只：待确认 ${pendingN} 只 · 有效突破 ${rightItems.length - pendingN} 只`
        : ''
    });
  },

  onRightRemoveTap(e) {
    const code = e.currentTarget.dataset.code;
    const list = removeRightWatchlist(code);
    const allItems = this.data.allItems.map((x) =>
      x.code === code ? { ...x, inRight: false } : x
    );
    this.setData({ allItems, rightCount: list.length }, () => {
      this.buildRightItems();
    });
    wx.showToast({ title: '已移出右侧观察', icon: 'none' });
  },

  onRefreshTap() {
    this.refresh();
  }
});
