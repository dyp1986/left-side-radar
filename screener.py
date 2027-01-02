#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
A股左侧信号筛选器（Left-Side Signal Radar）

设计目标：
    在“垂直拉升”发生前 3~4 个交易日，识别具备以下左侧特征的股票：
      1) 缩量整理 / 地量横盘
      2) 均线粘合 / 25日均线走平转强
      3) 重心缓慢上移并贴近短均线
      4) 创阶段新高或接近前高
      5) 主力资金持续净流入（或人气/资金关注度提升）
      6) 板块题材处于风口（可通过板块强弱手工打分）

用法：
    python screener.py --input data/stocks.json
    python screener.py --input data/stocks.json --output data/result.json
    python screener.py --demo --output data/result.json

输入 JSON 结构：
[
  {
    "code": "603138.SH",
    "name": "海量数据",
    "sector": "数据要素",
    "sector_strength": 65,            # 0-100，板块/题材强度（可选，默认50）
    "capital_net_inflow_days": 6,     # 近6日资金净流入天数（可选，默认0）
    "popularity": 7375,               # 人气值（可选，默认0）
    "bars": [                         # 至少 60 根日K，按时间升序
      {"date": "2026-10-09", "open": 13.0, "high": 13.4, "low": 12.8,
       "close": 13.1, "volume": 96000},
      ...
    ]
  }
]

输出：
    screens 数组，每只股票给出 total_score、grade、signals（左侧信号明细）、
    trigger_window（"拉升前3~4天"命中标记），可直接被小程序读取。
"""

import argparse
import json
import math
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def ema(arr: List[float], period: int) -> List[float]:
    if not arr:
        return []
    k = 2.0 / (period + 1)
    out = [arr[0]]
    for x in arr[1:]:
        out.append(x * k + out[-1] * (1 - k))
    return out


def sma(arr: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    s = 0.0
    for i, x in enumerate(arr):
        s += x
        if i >= period:
            s -= arr[i - period]
        out.append(s / period if i >= period - 1 else None)
    return out


def stddev(arr: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for i in range(len(arr)):
        if i < period - 1:
            out.append(None)
            continue
        seg = arr[i - period + 1: i + 1]
        m = sum(seg) / period
        v = sum((x - m) ** 2 for x in seg) / period
        out.append(math.sqrt(v))
    return out


def slope(arr: List[float], lookback: int) -> float:
    """简单线性回归斜率，归一化到每日涨跌幅。"""
    n = min(lookback, len(arr))
    if n < 2:
        return 0.0
    seg = arr[-n:]
    x_mean = (n - 1) / 2.0
    y_mean = sum(seg) / n
    num = sum((i - x_mean) * (seg[i] - y_mean) for i in range(n))
    den = sum((i - x_mean) ** 2 for i in range(n))
    if den == 0 or y_mean == 0:
        return 0.0
    return (num / den) / y_mean * 100  # 每日百分比


# ---------------------------------------------------------------------------
# 指标计算
# ---------------------------------------------------------------------------

@dataclass
class Indicators:
    code: str
    name: str
    date: str = ""
    close: float = 0.0
    ma5: float = 0.0
    ma10: float = 0.0
    ma20: float = 0.0
    ma25: float = 0.0
    ma60: float = 0.0
    vol_ratio_5_20: float = 0.0
    vol_shrink_ratio: float = 0.0
    amplitude_5: float = 0.0
    distance_to_high60: float = 0.0
    distance_to_ma5: float = 0.0
    ma25_slope_5: float = 0.0
    ma25_slope_10: float = 0.0
    breakout_20: bool = False
    breakout_30: bool = False
    platform_days: int = 0
    up_days_streak: int = 0
    # 右侧假突破识别：当日 K 线质量
    upper_shadow_pct: float = 0.0
    close_from_high_pct: float = 0.0
    close_pos_in_bar: float = 100.0
    high60: float = 0.0


def compute_indicators(s: Dict[str, Any], as_of_idx: Optional[int] = None) -> Optional[Indicators]:
    bars = s.get("bars", [])
    if not bars:
        return None
    if as_of_idx is not None:
        bars = bars[: as_of_idx + 1]
    # 需要 60 日窗口用于阶段高点与 MA60
    if len(bars) < 40:
        return None

    closes = [float(b["close"]) for b in bars]
    opens = [float(b.get("open", b["close"])) for b in bars]
    highs = [float(b["high"]) for b in bars]
    lows = [float(b["low"]) for b in bars]
    vols = [float(b.get("volume", b.get("vol", 0))) for b in bars]

    ma5 = sma(closes, 5)[-1] or closes[-1]
    ma10 = sma(closes, 10)[-1] or closes[-1]
    ma20 = sma(closes, 20)[-1] or closes[-1]
    ma25 = sma(closes, 25)[-1] or closes[-1]
    ma60 = sma(closes, 60)[-1] or ma20

    # 量能：5日均量 / 20日均量，以及相对前高量能
    vol5 = sma(vols, 5)[-1] or 1.0
    vol20 = sma(vols, 20)[-1] or 1.0
    vol_ratio = min(vol5 / vol20, 3.0) if vol20 else 1.0

    # 相对近 40 日最大量能（观察缩量程度；优先用 3~4 天前区间）
    start_v = max(0, len(vols) - 20)
    peak_vol = max(vols[start_v:]) or 1.0
    vol_shrink_ratio = vol5 / peak_vol

    # 近 5 日平均振幅
    amps = []
    for i in range(max(0, len(bars) - 5), len(bars)):
        c = closes[i]
        if c:
            amps.append((highs[i] - lows[i]) / c * 100)
    amplitude_5 = sum(amps) / len(amps) if amps else 0.0

    # 60 日最高价
    lookback = min(len(bars), 60)
    high60 = max(highs[-lookback:]) or closes[-1]
    distance_to_high60 = (high60 - closes[-1]) / high60 * 100

    # 当日 K 线质量（用于识别冲高回落 / 假突破）
    last_open, last_high, last_low, last_close = opens[-1], highs[-1], lows[-1], closes[-1]
    upper_shadow_pct = max(0.0, last_high - max(last_open, last_close)) / max(last_close, 1e-9) * 100
    close_from_high_pct = max(0.0, last_high - last_close) / max(last_high, 1e-9) * 100
    bar_range = max(last_high - last_low, 1e-9)
    close_pos_in_bar = (last_close - last_low) / bar_range * 100

    distance_to_ma5 = (closes[-1] - ma5) / ma5 * 100

    ma25_series = [x for x in sma(closes, 25) if x is not None]
    ma25_slope_5 = slope(ma25_series, 5)
    ma25_slope_10 = slope(ma25_series, 10)

    # 突破 20/30 日高点（不含当日）
    prev20 = max(highs[-(lookback - 1):-1]) if lookback > 20 else high60
    prev30 = max(highs[-(lookback - 1):-1]) if lookback > 30 else high60
    breakout_20 = closes[-1] >= prev20 * 0.995
    breakout_30 = closes[-1] >= prev30 * 0.995

    # 平台天数：近 20 日里收盘振幅<8% 的连续窗口
    platform_days = 0
    for n in range(min(20, len(closes)), 4, -1):
        seg = closes[-n:]
        if (max(seg) - min(seg)) / max(seg) * 100 <= 8.0:
            platform_days = n
            break

    # 连涨天数
    up_days_streak = 0
    for i in range(len(closes) - 1, 0, -1):
        if closes[i] > closes[i - 1]:
            up_days_streak += 1
        else:
            break

    return Indicators(
        code=s["code"], name=s["name"], date=bars[-1].get("date", ""),
        close=closes[-1], ma5=ma5, ma10=ma10, ma20=ma20, ma25=ma25, ma60=ma60,
        vol_ratio_5_20=vol_ratio, vol_shrink_ratio=vol_shrink_ratio,
        amplitude_5=amplitude_5, distance_to_high60=distance_to_high60,
        distance_to_ma5=distance_to_ma5, ma25_slope_5=ma25_slope_5,
        ma25_slope_10=ma25_slope_10, breakout_20=breakout_20,
        breakout_30=breakout_30, platform_days=platform_days,
        up_days_streak=up_days_streak,
        upper_shadow_pct=upper_shadow_pct,
        close_from_high_pct=close_from_high_pct,
        close_pos_in_bar=close_pos_in_bar,
        high60=high60,
    )


# ---------------------------------------------------------------------------
# 左侧信号评分（满分 100）
# ---------------------------------------------------------------------------

def evaluate_signal(s: Dict[str, Any], ind: Indicators, date_label: str = "") -> Dict[str, Any]:
    signals: List[Dict[str, Any]] = []
    score = 0.0

    # 1. 缩量整理（20 分）
    # 条件：5日均量比20日均量 < 0.9，或相对20日峰量 < 0.65，且近5日振幅收窄
    vol_score = 0.0
    vol_detail: List[str] = []
    if ind.vol_ratio_5_20 <= 0.85:
        vol_score += 12
        vol_detail.append(f"5日均量/20日均量={ind.vol_ratio_5_20:.2f}（缩量）")
    elif ind.vol_ratio_5_20 <= 1.0:
        vol_score += 7
        vol_detail.append(f"5日均量/20日均量={ind.vol_ratio_5_20:.2f}（温和缩量）")
    if ind.vol_shrink_ratio <= 0.7:
        vol_score += 8
        vol_detail.append(f"5日均量/20日峰量={ind.vol_shrink_ratio:.2f}")
    if ind.amplitude_5 <= 4.5:
        vol_score += 4
        vol_detail.append(f"近5日平均振幅={ind.amplitude_5:.2f}%")
    vol_score = min(vol_score, 20)
    score += vol_score
    signals.append({
        "key": "shrink_volume",
        "name": "缩量整理 / 地量横盘",
        "passed": vol_score >= 10,
        "score": vol_score,
        "max_score": 20,
        "detail": "；".join(vol_detail) if vol_detail else "量能未明显收缩",
    })

    # 2. 均线粘合 / 均价走平（15 分）
    ma_spread = (max(ind.ma5, ind.ma10, ind.ma20) - min(ind.ma5, ind.ma10, ind.ma20)) / ind.ma20 * 100
    ma_score = 0.0
    ma_detail = [f"MA5/10/20离散度={ma_spread:.2f}%"]
    if ma_spread <= 1.5:
        ma_score += 8
        ma_detail.append("均线粘合")
    elif ma_spread <= 2.5:
        ma_score += 4
    if abs(ind.ma25_slope_5) <= 0.15 or (ind.ma25_slope_10 <= 0.1 and ind.ma25_slope_5 >= -0.05):
        ma_score += 7
        ma_detail.append(f"25日线走平（5日斜率{ind.ma25_slope_5:+.2f}%/日）")
    score += ma_score
    signals.append({
        "key": "ma_flat",
        "name": "均线粘合 / 均价线走平",
        "passed": ma_score >= 8,
        "score": ma_score,
        "max_score": 15,
        "detail": "；".join(ma_detail),
    })

    # 3. 重心缓慢上移 + 贴合短均线（15 分）
    pos_score = 0.0
    pos_detail = [f"偏离MA5={ind.distance_to_ma5:+.2f}%"]
    if -2.0 <= ind.distance_to_ma5 <= 3.0:
        pos_score += 8
        pos_detail.append("股价贴近MA5运行")
    elif -4.0 <= ind.distance_to_ma5 <= 5.0:
        pos_score += 4
    if ind.ma5 >= ind.ma20 and ind.ma25_slope_5 > -0.05:
        pos_score += 7
        pos_detail.append(f"MA5≥MA20，重心上移（25日线5日斜率{ind.ma25_slope_5:+.2f}%/日）")
    score += pos_score
    signals.append({
        "key": "price_position",
        "name": "股价贴近均价线 / 重心上移",
        "passed": pos_score >= 8,
        "score": pos_score,
        "max_score": 15,
        "detail": "；".join(pos_detail),
    })

    # 4. 平台整理 / 阶段新高附近（15 分）
    lead_score = 0.0
    lead_detail = [
        f"距60日高点={ind.distance_to_high60:.2f}%",
        f"平台天数={ind.platform_days}天",
        f"连涨={ind.up_days_streak}天",
    ]
    if ind.platform_days >= 5:
        lead_score += 6
    if ind.breakout_20:
        lead_score += 5
        lead_detail.append("接近/突破20日高点")
    if ind.distance_to_high60 <= 5.0:
        lead_score += 4
    if 1 <= ind.up_days_streak <= 4:
        lead_score += 2
    lead_score = min(lead_score, 15)
    score += lead_score
    signals.append({
        "key": "platform_high",
        "name": "平台整理 / 接近阶段新高",
        "passed": lead_score >= 8,
        "score": lead_score,
        "max_score": 15,
        "detail": "；".join(lead_detail),
    })

    # 5. 技术趋势（10 分）—— MA 多头排列
    trend_score = 0.0
    if ind.ma5 >= ind.ma10 >= ind.ma20:
        trend_score += 6
    if ind.close >= ind.ma20:
        trend_score += 4
    score += trend_score
    signals.append({
        "key": "trend_alignment",
        "name": "短中期均线多头排列",
        "passed": trend_score >= 6,
        "score": trend_score,
        "max_score": 10,
        "detail": f"MA5={ind.ma5:.2f} MA10={ind.ma10:.2f} MA20={ind.ma20:.2f}",
    })

    # 6. 主力资金净流入（10 分）
    inflow_days = int(s.get("capital_net_inflow_days", 0) or 0)
    flow_score = min(10, max(0, inflow_days) * 2)
    score += flow_score
    signals.append({
        "key": "capital_inflow",
        "name": "主力资金持续净流入",
        "passed": flow_score >= 4,
        "score": flow_score,
        "max_score": 10,
        "detail": f"近6日净流入天数={inflow_days}",
    })

    # 7. 题材/板块强度 + 人气（15 分）
    sector_strength = int(s.get("sector_strength", 50) or 50)
    popularity = int(s.get("popularity", 0) or 0)
    theme_score = 0.0
    if sector_strength >= 65:
        theme_score += 8
    elif sector_strength >= 50:
        theme_score += 4
    if popularity >= 3000:
        theme_score += 4
    elif popularity >= 500:
        theme_score += 2
    theme_score = min(theme_score, 15)
    score += theme_score
    signals.append({
        "key": "theme_strength",
        "name": "板块题材处于风口",
        "passed": theme_score >= 5,
        "score": theme_score,
        "max_score": 15,
        "detail": f"板块强度={sector_strength}；人气值={popularity}",
    })

    score = round(min(score, 100), 1)
    passed_count = sum(1 for x in signals if x["passed"])
    if score >= 75 and passed_count >= 4:
        grade = "A"
    elif score >= 60 and passed_count >= 3:
        grade = "B"
    elif score >= 45:
        grade = "C"
    else:
        grade = "D"

    return {
        "code": s["code"],
        "name": s["name"],
        "sector": s.get("sector", ""),
        "date": date_label or ind.date,
        "close": round(ind.close, 2),
        "change_pct": round(
            (ind.close / float(s["bars"][-2]["close"]) - 1) * 100, 2
        ) if len(s["bars"]) >= 2 else 0.0,
        "score": score,
        "grade": grade,
        "passed_count": passed_count,
        "signals": signals,
        "indicators": {
            "ma5": round(ind.ma5, 2),
            "ma10": round(ind.ma10, 2),
            "ma20": round(ind.ma20, 2),
            "ma25": round(ind.ma25, 2),
            "vol_ratio_5_20": round(ind.vol_ratio_5_20, 2),
            "amplitude_5": round(ind.amplitude_5, 2),
            "distance_to_high60": round(ind.distance_to_high60, 2),
            "ma25_slope_5": round(ind.ma25_slope_5, 3),
            "platform_days": ind.platform_days,
            "up_days_streak": ind.up_days_streak,
            "upper_shadow_pct": round(ind.upper_shadow_pct, 2),
            "close_from_high_pct": round(ind.close_from_high_pct, 2),
            "close_pos_in_bar": round(ind.close_pos_in_bar, 1),
            "high60": round(ind.high60, 2),
        },
        "capital_net_inflow_days": inflow_days,
        "sector_strength": sector_strength,
        "popularity": popularity,
    }


# ---------------------------------------------------------------------------
# 拉升前 3~4 天回溯标记
# ---------------------------------------------------------------------------

def detect_breakout_window(s: Dict[str, Any], lookback: int = 10, threshold: float = 5.0) -> Optional[int]:
    """
    在最近 lookback 个交易日里寻找单日涨幅 >= threshold% 的“拉升日”。
    返回：距离最新日期之前多少个交易日（1=昨天，3~4=拉升前3~4天）。
    """
    bars = s.get("bars", [])
    if len(bars) < 3:
        return None
    n = len(bars)
    for offset in range(1, min(lookback, n - 1) + 1):
        idx = n - 1 - offset
        c = float(bars[idx]["close"])
        prev = float(bars[idx - 1]["close"])
        if prev and (c / prev - 1) * 100 >= threshold:
            return offset
    return None


def backtest_trigger(s: Dict[str, Any], trigger_offset: int, target_window=(3, 4)) -> Optional[Dict[str, Any]]:
    """
    回溯：取拉升日前 3~4 天作为“观察日”，计算当时的左侧评分。
    trigger_offset 表示拉升日距最新日期多少个交易日。
    """
    bars = s.get("bars", [])
    n = len(bars)
    results = []
    for offset in target_window:  # offset = 拉升前多少天
        idx = n - 1 - trigger_offset - offset
        if idx < 40:
            continue
        sub = dict(s)
        sub["bars"] = bars[: idx + 1]
        ind = compute_indicators(sub)
        if not ind:
            continue
        res = evaluate_signal(sub, ind, date_label=bars[idx].get("date", ""))
        res["days_before_breakout"] = offset
        results.append(res)
    if not results:
        return None
    # 选择分数最高的一天作为“拉升前3~4天最佳观察点”
    best = max(results, key=lambda x: x["score"])
    best["days_before_breakout_window"] = list(target_window)
    return best


# ---------------------------------------------------------------------------
# 批量筛选
# ---------------------------------------------------------------------------

def screen_stock(s: Dict[str, Any], as_of: Optional[str] = None,
                 target_window=(3, 4), min_score: float = 0.0) -> List[Dict[str, Any]]:
    bars = s.get("bars", [])
    if not bars:
        return []

    # 如果指定 as_of，则截断到该日期
    if as_of:
        bars = [b for b in bars if str(b.get("date", "")) <= as_of]
        if not bars:
            return []
        s = dict(s)
        s["bars"] = bars

    latest = compute_indicators(s)
    if not latest:
        return []

    out: List[Dict[str, Any]] = []

    # 1) 最新日期的左侧信号
    latest_res = evaluate_signal(s, latest)
    latest_res["type"] = "latest"
    out.append(latest_res)

    # 2) 如果最近 10 日存在拉升，回溯拉升前 3~4 天的左侧信号
    offset = detect_breakout_window(s, lookback=10, threshold=5.0)
    if offset is not None:
        bt = backtest_trigger(s, offset, target_window=target_window)
        if bt and bt["score"] >= min_score:
            bt["type"] = "pre_breakout"
            bt["breakout_offset"] = offset
            bt["breakout_date"] = bars[-offset].get("date", "")
            out.append(bt)

    return out


def build_result(stocks: List[Dict[str, Any]], as_of: Optional[str] = None,
                 target_window=(3, 4), min_score: float = 45.0) -> Dict[str, Any]:
    items: List[Dict[str, Any]] = []
    for s in stocks:
        for res in screen_stock(s, as_of, target_window, min_score):
            items.append(res)
    items.sort(key=lambda x: (-x["score"], x["code"]))
    return {
        "generated_at": __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "as_of": as_of or "",
        "count": len(items),
        "items": items,
    }


# ---------------------------------------------------------------------------
# 演示数据（模拟海量数据 / 天奥电子的结构）
# ---------------------------------------------------------------------------

def _make_demo_bars(base: float, seed: int, days: int = 90,
                    breakout_offset: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    生成演示日K：
      - 前段：缓慢上行 + 常规量能
      - 中段（最后 breakout_offset 天之前 3~4 天）：缩量横盘平台
      - 若指定 breakout_offset，则在对应位置安排一根放量垂直拉升阳线
      - 后段：拉升后高位震荡
    日期使用统一交易日序列，便于“拉升前3~4天”回溯。
    """
    import random
    from datetime import date, timedelta

    rng = random.Random(seed)
    # 交易日序列：跳过周末，从 2026-09-01 起
    trading_days: List[str] = []
    d = date(2026, 9, 1)
    while len(trading_days) < days:
        if d.weekday() < 5:
            trading_days.append(d.isoformat())
        d += timedelta(days=1)

    pl_start = days - (breakout_offset + 5) if breakout_offset else days - 10
    pl_end = days - breakout_offset if breakout_offset else days - 1
    breakout_idx = (days - breakout_offset) if breakout_offset else None

    bars = []
    price = base
    for i in range(days):
        if i < pl_start:
            drift = 0.002 * rng.uniform(-1, 1)
            vol = rng.uniform(0.8, 1.4)
        elif i < pl_end:
            drift = 0.0004 * rng.uniform(-1, 1)
            vol = rng.uniform(0.38, 0.6)
        elif breakout_idx is not None and i == breakout_idx:
            drift = 0.10  # 放量涨停阳线
            vol = rng.uniform(2.5, 3.2)
        elif breakout_idx is not None and i > breakout_idx:
            drift = 0.002 * rng.uniform(-1, 1)
            vol = rng.uniform(1.0, 1.6)
        else:
            drift = 0.004 * rng.uniform(0, 1)
            vol = rng.uniform(0.5, 0.9)

        price = price * (1 + drift)
        o = price * (1 + rng.uniform(-0.005, 0.005))
        h = max(o, price) * (1 + rng.uniform(0.002, 0.012))
        l = min(o, price) * (1 - rng.uniform(0.002, 0.012))
        bars.append({
            "date": trading_days[i],
            "open": round(o, 2), "high": round(h, 2), "low": round(l, 2),
            "close": round(price, 2), "volume": int(80000 * vol),
        })
    return bars


def demo_stocks() -> List[Dict[str, Any]]:
    return [
        {
            "code": "603138.SH", "name": "海量数据", "sector": "数据要素",
            "sector_strength": 72, "capital_net_inflow_days": 6, "popularity": 7375,
            "bars": _make_demo_bars(11.0, seed=7),
        },
        {
            "code": "002935.SZ", "name": "天奥电子", "sector": "卫星互联网",
            "sector_strength": 68, "capital_net_inflow_days": 4, "popularity": 4200,
            "bars": _make_demo_bars(13.5, seed=11, breakout_offset=4),
        },
        {
            "code": "000001.SZ", "name": "示例银行", "sector": "金融",
            "sector_strength": 40, "capital_net_inflow_days": 1, "popularity": 100,
            "bars": _make_demo_bars(10.0, seed=3),
        },
    ]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main() -> None:
    p = argparse.ArgumentParser(description="A股左侧信号筛选器")
    p.add_argument("--input", "-i", help="输入 JSON 文件")
    p.add_argument("--output", "-o", default="data/result.json", help="输出 JSON")
    p.add_argument("--as-of", help="截至日期 YYYY-MM-DD（默认最新）")
    p.add_argument("--min-score", type=float, default=45.0, help="最低分数")
    p.add_argument("--demo", action="store_true", help="使用内置演示数据")
    args = p.parse_args()

    if args.demo:
        stocks = demo_stocks()
    elif args.input:
        with open(args.input, "r", encoding="utf-8") as f:
            stocks = json.load(f)
    else:
        raise SystemExit("请提供 --input 或 --demo")

    result = build_result(stocks, as_of=args.as_of, min_score=args.min_score)
    out_path = Path(args.output)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    print(f"筛选完成：{result['count']} 条记录，已写入 {out_path}")
    for item in result["items"][:20]:
        tag = "拉升前" if item.get("type") == "pre_breakout" else "最新"
        db = f"（拉升前{item.get('days_before_breakout','')}天）" if item.get("type") == "pre_breakout" else ""
        print(f"  [{tag}] {item['code']} {item['name']} 日期={item['date']} "
              f"评分={item['score']} 等级={item['grade']} {db}")


if __name__ == "__main__":
    main()
