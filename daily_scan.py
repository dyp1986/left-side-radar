#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily_scan.py —— 每日全市场左侧信号扫描

流程（对应你的需求，分两个阶段）：
  【第一阶段 · 15:35 之前】只更新"已加入观察"的股票
    - 读取 data/watchlist.json（你手动加进观察池的票）
    - 只对这些票拉日K + 资金流，刷新评分与价格
    - 不做全市场筛选（省时省请求）
    - 结果写入 data/result.json 的 watch 字段，today 保持为空

  【第二阶段 · 15:35】全市场 5000 只一次性筛选
    - 拉全 A 股列表 → 快筛约 3900 只（零额外请求）→ 取前 --prefilter 只精细评分
    - 从中选出「当天最有价值、可加入观察」的 --top 只（默认 3 只）
    - 已经加入观察的股票直接略过（不重复上榜）
    - 结果写入 data/result.json 的 today 字段
    - 每天 24 小时内只做这一次全市场筛选：完成后写入 data/scan_state.json
      当天再次运行（无论 --stage auto/scan）都只更新观察池，不会重复筛 5000 只

产出文件：
  data/candidates.json   当天扫描结果（today + watch）
  data/watchlist.json    你的观察池（由页面写入 / 手动维护）
  data/result.json       页面用聚合结果 = 今日候选 + 观察池最新数据

页面数据约定（web/index.html 读取 data/result.json）：
  { "generated_at", "as_of", "today": [items], "today_empty": bool,
    "watch": [items], "count": n, "stage": "watch"|"scan" }

用法：
  python3 daily_scan.py                 # 默认：第二阶段全市场筛选（含刷新观察池）
  python3 daily_scan.py --stage watch   # 只更新已加入观察的股票（15:35 前用）
  python3 daily_scan.py --stage scan    # 全市场筛选 TOP3（15:35 用，默认）
  python3 daily_scan.py --auto          # 按当前时间自动选阶段（<15:35 走 watch）
  python3 daily_scan.py --demo          # 演示数据（不联网）
  python3 daily_scan.py --prefilter 80  # 快筛后进入精细评分的前 N 只
  python3 daily_scan.py --top 3         # 取前几名作为候选
  python3 daily_scan.py --watchlist data/watchlist.json
  python3 daily_scan.py --no-miniprogram
"""

import argparse
import json
import math
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))
from screener import build_result  # noqa: E402

DATA_DIR = BASE_DIR / "data"
CACHE_DIR = DATA_DIR / "_cache"
CANDIDATE_FILE = DATA_DIR / "candidates.json"
WATCHLIST_FILE = DATA_DIR / "watchlist.json"
RESULT_FILE = DATA_DIR / "result.json"
# 记录“当天是否已经做过全市场筛选”，保证 24 小时内只筛选 5000 只一次
SCAN_STATE_FILE = DATA_DIR / "scan_state.json"
# 7 天滚动等级历史：{"code": [{"date": "2026-12-31", "grade": "B", "score": 71.0}, ...]}
HISTORY_FILE = DATA_DIR / "grade_history.json"
HISTORY_DAYS = 7

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"}


# ---------------------------------------------------------------------------
# 1) 全市场列表（新浪，约 5600 只，100 只/页，共 60 页）
# ---------------------------------------------------------------------------

def fetch_market_list() -> List[Dict[str, Any]]:
    """并发拉取新浪全 A 股列表（100 只/页）。"""
    url = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
    headers = {**UA, "Referer": "https://finance.sina.com.cn"}

    def get_page(page: int) -> List[Dict[str, Any]]:
        for attempt in range(2):
            try:
                r = requests.get(url, params={"page": page, "num": 100, "sort": "symbol",
                                              "asc": 1, "node": "hs_a"},
                                 headers=headers, timeout=15)
                rows = r.json()
                if isinstance(rows, list):
                    return rows
            except Exception:
                time.sleep(0.5)
        return []

    per_page = 100
    pages = 70
    out: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=12) as ex:
        for rows in ex.map(get_page, range(1, pages + 1)):
            if not rows:
                continue
            for x in rows:
                try:
                    out.append({
                        "code": str(x.get("code", "")).strip(),
                        "symbol": str(x.get("symbol", "")).strip(),
                        "name": str(x.get("name", "")).strip(),
                        "price": float(x.get("trade") or 0),
                        "change_pct": float(x.get("changepercent") or 0),
                        "amount": float(x.get("amount") or 0),
                        "volume": float(x.get("volume") or 0),
                        "pe": float(x.get("per") or 0),
                        "turnover": float(x.get("turnoverratio") or 0),
                        "mktcap": float(x.get("mktcap") or 0),
                        "nmc": float(x.get("nmc") or 0),
                    })
                except (TypeError, ValueError):
                    continue
    return out


# ---------------------------------------------------------------------------
# 2) 全市场快筛（零额外请求）
# ---------------------------------------------------------------------------

def quick_screen(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    只用当日快照给每只票一个 0~100 的粗分，用来把 5000 只收敛到几十只。
    逻辑（与左侧信号方向一致，但只用当日可得数据）：
      - 过滤 ST / 退市 / 停牌（price<=0）
      - 过滤涨跌停（|change| >= 9.8%，已封板不参与“左侧”）
      - 涨幅温和但为正（0~6%）：左侧阶段通常还没爆发
      - 成交额要活跃但不极端（越大越容易有资金关注）
      - 市值适中（流通市值 30 亿~500 亿，太小的僵尸票、太大的权重票都不合适）
    """
    scored: List[Dict[str, Any]] = []
    for x in rows:
        name = x["name"] or ""
        if "ST" in name.upper() or "退" in name or x["price"] <= 0:
            continue
        pct = x["change_pct"]
        if pct >= 9.8 or pct <= -9.8:
            continue
        if abs(pct) > 8:
            continue
        # 成交额（元）→ 对数正态映射
        amt = x["amount"]
        if amt < 3e7:            # 日成交额 < 3000 万，流动性差
            continue
        amt_score = min(20.0, math.log10(amt / 3e7 + 1) * 9.0)
        # 涨幅分：温和上涨最好
        if 0 <= pct <= 5:
            pct_score = 25.0 * (1 - abs(pct - 2.5) / 2.5) * 0.8 + 5
        elif 5 < pct <= 8:
            pct_score = 12.0 * (1 - (pct - 5) / 3)
        else:
            pct_score = max(0.0, 6 - abs(pct) * 1.5)   # 下跌的少给分
        # 市值分：流通市值 30~500 亿最优
        nmc = x["nmc"] or 0   # 单位：万元
        nmc_yi = nmc / 1e4
        if nmc_yi <= 0:
            size_score = 0.0
        elif nmc_yi < 30:
            size_score = 8.0
        elif nmc_yi <= 500:
            size_score = 15.0 + 5.0 * (1 - abs(math.log10(nmc_yi / 120)))
        else:
            size_score = max(3.0, 15.0 - (nmc_yi - 500) / 200)
        # 换手率：1%~12% 活跃但不疯狂
        tr = x["turnover"] or 0
        if 1 <= tr <= 12:
            tr_score = 15.0
        elif tr < 1:
            tr_score = 5.0
        else:
            tr_score = max(3.0, 15 - (tr - 12) * 0.6)
        total = amt_score + pct_score + size_score + tr_score
        scored.append({**x, "quick_score": round(min(100.0, total), 1)})
    scored.sort(key=lambda z: -z["quick_score"])
    return scored


# ---------------------------------------------------------------------------
# 3) 精细数据（腾讯日K + 新浪资金流）—— 复用 fetch_data 的实现
# ---------------------------------------------------------------------------

def _detail_cache_path(ncode: str) -> Path:
    return CACHE_DIR / (ncode.replace(".", "_") + ".json")


def _load_detail_cache(ncode: str, bars: int, flow_days: int = 6) -> Optional[Dict[str, Any]]:
    """读磁盘缓存。只在“非交易时段”命中，盘中一律走网络，避免拿到半天的旧快照。"""
    try:
        if _market_stage() == "trading":
            return None
        p = _detail_cache_path(ncode)
        if not p.is_file():
            return None
        d = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(d, dict):
            return None
        if d.get("bars") != bars or d.get("flow_days", 6) != flow_days:
            return None
        if d.get("stage") not in ("closed", "idle"):
            return None
        return d.get("payload")
    except Exception:
        return None


def _save_detail_cache(ncode: str, bars: int, payload: Dict[str, Any], stage: str,
                       flow_days: int = 6) -> None:
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        _detail_cache_path(ncode).write_text(
            json.dumps({"bars": bars, "flow_days": flow_days, "stage": stage,
                        "cached_at": _now(), "payload": payload},
                       ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _market_stage() -> str:
    """交易时段判断（北京时间）：9:15-15:05 为盘中，其余为 closed/idle。"""
    import datetime
    now = datetime.datetime.now()
    hm = now.hour * 60 + now.minute
    if now.weekday() < 5 and 9 * 60 + 15 <= hm <= 15 * 60 + 5:
        return "trading"
    return "closed"


def fetch_detail(code: str, name: str, bars: int = 240, flow_days: int = 6,
                 force: bool = False) -> Optional[Dict[str, Any]]:
    """拉单只股票的日K + 资金流并组装成 screener 可用的 stock 字典。

    带磁盘缓存：非交易时段拉到的数据当天不再变（收盘后），直接复用；
    盘中（9:15-15:05）不写缓存，避免把半天的快照当成全天。
    force=True 时强制绕过缓存重新拉取。
    """
    from fetch_data import (fetch_kline, fetch_fund_flow, count_inflow_days,
                            calc_strength, calc_popularity, normalize_code)
    try:
        ncode = normalize_code(code)
        if not force:
            cached = _load_detail_cache(ncode, bars, flow_days)
            if cached is not None:
                # 缓存里的 name 可能是占位名，统一用这次传入的真实名称
                if name:
                    cached = dict(cached)
                    cached["name"] = name
                return cached
        k = fetch_kline(ncode, bars)
        if not k or len(k) < 60:
            return None
        flow = fetch_fund_flow(ncode, days=12)
        inflow = count_inflow_days(flow, flow_days)
        stock = {
            "code": ncode if "." in ncode else to_ts_code(ncode),
            "name": name,
            "sector": "全市场",
            "sector_strength": 60.0,
            "capital_net_inflow_days": inflow,
            "popularity": calc_popularity(k),
            "bars": k,
        }
        # 用近 20 日涨幅做强度的相对值（这里先给中性分，后面统一按池内百分位校准）
        stock["_strength_raw"] = calc_strength(k)
        stage = _market_stage()
        if stage != "trading":
            _save_detail_cache(ncode, bars, stock, stage, flow_days)
        return stock
    except Exception:
        return None



def dedup_latest(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """同一只票只保留一条（优先 type=latest），并按代码去重。"""
    best: Dict[str, Dict[str, Any]] = {}
    for it in items:
        code = str(it.get("code", ""))
        if not code:
            continue
        cur = best.get(code)
        if cur is None:
            best[code] = it
            continue
        cur_latest = cur.get("type") == "latest"
        it_latest = it.get("type") == "latest"
        # 优先保留 latest（同一只票的最新左侧评分），否则保留评分更高的
        if it_latest and not cur_latest:
            best[code] = it
        elif it_latest == cur_latest and float(it.get("score", 0)) > float(cur.get("score", 0)):
            best[code] = it
    return list(best.values())


def to_ts_code(code: str) -> str:
    c = code.split(".")[0]
    if c.startswith(("6", "9")):
        return c + ".SH"
    if c.startswith(("0", "2", "3")):
        return c + ".SZ"
    if c.startswith(("8", "4")):
        return c + ".BJ"
    return c + ".SZ"


# ---------------------------------------------------------------------------
# 4) 组装结果：今日 TOP3 + 观察池最新数据
# ---------------------------------------------------------------------------

def load_watchlist(path: Path) -> List[Dict[str, Any]]:
    if not path.is_file():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_watchlist(path: Path, rows: List[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")


def screen_stocks(stocks: List[Dict[str, Any]], min_score: float = 45.0) -> List[Dict[str, Any]]:
    """对一批股票跑完整左侧评分，返回排序后的 items（含全部信号明细）。"""
    for i, s in enumerate(stocks):
        s.setdefault("sector_strength", 60.0)
    res = build_result(stocks, min_score=min_score)
    items = res["items"]
    items.sort(key=lambda x: (-x.get("score", 0), x.get("code", "")))
    return items


def refresh_watch(codes: List[str], names: Dict[str, str], bars: int, flow_days: int,
                  min_score: float, force: bool = False) -> List[Dict[str, Any]]:
    """刷新观察池：只拉观察池里的票（并发 + 磁盘缓存）。"""
    if not codes:
        return []
    stocks = []
    # 观察池并发拉取：小池子（2~5 只）最明显，避免一只慢请求拖住整批
    workers = min(max(len(codes), 1), 8)
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fetch_detail, c, names.get(c.split(".")[0], ""), bars, flow_days, force)
                for c in codes]
        for fut in futs:
            try:
                s = fut.result()
            except Exception:
                s = None
            if s:
                stocks.append(s)
    if not stocks:
        return []
    # 池内相对强度校准：池子 >= 5 只才按百分位；不足 5 只统一 60（与 fetch_data 一致），
    # 避免"我的观察"里同一只票的分数和"今日候选/全市场扫描"不一致
    if len(stocks) >= 5:
        ranked = sorted(stocks, key=lambda x: x.get("_strength_raw", 0))
        denom = max(len(ranked) - 1, 1)
        for i, rec in enumerate(ranked):
            rec["sector_strength"] = round(i / denom * 100, 1)
    else:
        for rec in stocks:
            rec["sector_strength"] = 60.0
    items = screen_stocks(stocks, min_score=min_score)
    return items


SCAN_CUTOFF = (15, 35)   # 15:35 之后走全市场筛选；之前只更新观察池


def auto_stage() -> str:
    """按当前北京时间决定阶段：15:35 前 = watch，之后 = scan。"""
    import datetime
    now = datetime.datetime.now()
    return "scan" if (now.hour, now.minute) >= SCAN_CUTOFF else "watch"


def _today_key() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d")


def load_scan_state() -> Dict[str, Any]:
    """读取“今天是否已做过全市场筛选”的记录。"""
    try:
        if SCAN_STATE_FILE.is_file():
            return json.loads(SCAN_STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        pass
    return {}


def save_scan_state(state: Dict[str, Any]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SCAN_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def load_today_scan() -> Optional[Dict[str, Any]]:
    """读取当天已完成的筛选结果（今天筛出的 TOP 候选）。
    来源：data/scan_state.json 里保存的快照；没有则回落到 candidates.json。"""
    def _pick(d: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if d.get("scan_date") == _today_key() and d.get("today"):
            return d
        return None

    st = load_scan_state()
    if st.get("scan_date") == _today_key() and st.get("today"):
        return st
    try:
        if CANDIDATE_FILE.is_file():
            return _pick(json.loads(CANDIDATE_FILE.read_text(encoding="utf-8")))
    except Exception:
        pass
    return None


def already_scanned_today() -> bool:
    """今天（按北京时间）是否已经做过全市场 5000 只筛选。"""
    st = load_scan_state()
    return st.get("scanned_date") == _today_key()


def stage_watch_only(watch_rows, watch_codes, watch_names, args) -> List[Dict[str, Any]]:
    """第一阶段（15:35 前）：只刷新已加入观察的股票，不做全市场筛选。"""
    if not watch_codes:
        print("      观察池为空，第一阶段无事可做")
        return []
    print(f"[watch] 只更新观察池 {len(watch_codes)} 只（不做全市场筛选）...")
    items = refresh_watch(watch_codes, watch_names, args.bars, args.flow_days, args.min_score,
                          force=getattr(args, "force_fetch", False))
    latest_items = dedup_latest([it for it in items if it.get("type") == "latest"])
    return latest_items


def stage_full_scan(watch_rows, watch_codes, watch_names, args) -> tuple:
    """第二阶段（15:35）：全市场 5000 只筛选一次，产出 TOP N 候选 + 刷新观察池。"""
    print("[1/4] 拉取全 A 股列表 ...")
    market = fetch_market_list()
    print(f"      得到 {len(market)} 只")
    scanned = quick_screen(market)
    print(f"      快筛后剩 {len(scanned)} 只，取前 {args.prefilter} 只进入精细评分")
    pool = scanned[:args.prefilter]
    seen = {x["code"] for x in pool}
    for wr in watch_rows:
        if wr.get("code") and wr["code"] not in seen:
            pool.append({"code": wr["code"], "name": wr.get("name", "")})
    print(f"[2/4] 拉取日K + 资金流（{len(pool)} 只，并发 {args.workers}）...")
    stocks: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(fetch_detail, x["code"], x.get("name", ""), args.bars, args.flow_days,
                          getattr(args, "force_fetch", False)): x
                for x in pool}
        for n, fut in enumerate(as_completed(futs), 1):
            s = fut.result()
            if s:
                stocks.append(s)
            if n % 20 == 0 or n == len(futs):
                print(f"      {n}/{len(futs)} 已拉取")
    print(f"[3/4] 完整左侧评分（{len(stocks)} 只有效）...")
    if len(stocks) >= 5:
        ranked = sorted(stocks, key=lambda x: x.get("_strength_raw", 0))
        denom = max(len(ranked) - 1, 1)
        for i, rec in enumerate(ranked):
            rec["sector_strength"] = round(i / denom * 100, 1)
    else:
        for rec in stocks:
            rec["sector_strength"] = 60.0
    items = screen_stocks(stocks, min_score=args.min_score)
    latest_items = [it for it in items if it.get("type") == "latest"]
    # 今日候选：排除已在观察池的（已加入观察的直接略过）
    today_items = dedup_latest([it for it in latest_items if it["code"] not in watch_codes])[:args.top]
    if not today_items:
        print("      今日无符合条件的候选（候选为空），仅刷新观察池")
    watch_items = dedup_latest([it for it in latest_items if it["code"] in watch_codes])
    have = {it["code"] for it in watch_items}
    missing = [c for c in watch_codes if c not in have]
    if missing:
        print(f"      补拉观察池 {len(missing)} 只（未进入快筛前 {args.prefilter}）")
        extra_items = dedup_latest(
            refresh_watch(missing, watch_names, args.bars, args.flow_days, args.min_score,
                          force=getattr(args, "force_fetch", False)))
        watch_items = dedup_latest(watch_items + extra_items)
    return today_items, watch_items, items


def main() -> None:
    p = argparse.ArgumentParser(description="每日全市场左侧信号扫描")
    p.add_argument("--prefilter", type=int, default=90, help="快筛后进入精细评分的只数")
    p.add_argument("--top", type=int, default=3, help="今日候选数量")
    p.add_argument("--force-scan", action="store_true",
                   help="忽略“今天已筛选过”的记录，强制再做一次全市场筛选（一般不用）")
    p.add_argument("--force-fetch", action="store_true",
                   help="跳过磁盘缓存，强制重新拉取每只票的行情与资金流")
    p.add_argument("--bars", type=int, default=240)
    p.add_argument("--flow-days", type=int, default=6)
    p.add_argument("--min-score", type=float, default=45.0)
    p.add_argument("--watchlist", default=str(WATCHLIST_FILE))
    p.add_argument("--demo", action="store_true")
    p.add_argument("--no-miniprogram", action="store_true")
    p.add_argument("--workers", type=int, default=12)
    p.add_argument("--stage", choices=["auto", "watch", "scan"], default="auto",
                   help="watch=只更新观察池（15:35 前）；scan=全市场筛选（15:35）")

    args = p.parse_args()

    watch_path = Path(args.watchlist)
    watch_rows = load_watchlist(watch_path)
    watch_codes = [str(r.get("code")) for r in watch_rows if r.get("code")]
    watch_names = {str(r.get("code")).split(".")[0]: r.get("name", "") for r in watch_rows}

    stage = args.stage
    if stage == "auto":
        stage = auto_stage()
    print(f"[阶段] {stage}（15:35 前只更新观察池；15:35 后全市场筛选，每天只筛一次）")

    t0 = time.time()
    items: List[Dict[str, Any]] = []
    scored_for_history: List[Dict[str, Any]] = []
    if args.demo:
        from screener import demo_stocks
        print("[演示] 使用演示数据，不做全市场扫描")
        all_stocks = demo_stocks()
        items = [it for it in screen_stocks(all_stocks, min_score=args.min_score)
                 if it.get("type") == "latest"]
        today_items = dedup_latest([it for it in items if it["code"] not in watch_codes])[:args.top]
        watch_items = dedup_latest([it for it in items if it["code"] in watch_codes])
        scored_for_history = list(items)
    elif stage == "watch":
        watch_items = stage_watch_only(watch_rows, watch_codes, watch_names, args)
        # 若当天 15:35 的筛选已经跑过，保留其结果，不要被 watch 阶段清空
        today_items = (load_today_scan() or {}).get("today", [])
        scored_for_history = list(watch_items) + list(today_items)
    elif already_scanned_today() and not args.force_scan:
        # 当天已经做过全市场筛选：不再重复筛 5000 只，只更新观察池，
        # 并保留当天已筛出的 TOP 候选（不会因为再次运行而把候选清空）
        st = load_scan_state()
        print(f"[跳过] {_today_key()} 已做过全市场筛选（{st.get('scanned_at', '')}），"
              f"今天不再重复筛选，仅更新观察池")
        watch_items = stage_watch_only(watch_rows, watch_codes, watch_names, args)
        today_items = (load_today_scan() or {}).get("today", [])
        scored_for_history = list(watch_items) + list(today_items)
        stage = "watch"
    else:
        today_items, watch_items, items = stage_full_scan(watch_rows, watch_codes, watch_names, args)
        # 全量精评结果一起入史：用户即使临时加入非 TOP3 的股票，也有当天等级记录
        scored_for_history = list(items)
        # 记录本次全市场筛选，保证当天 24 小时内只筛一次
        save_scan_state({
            "scanned_date": _today_key(),
            "scan_date": _today_key(),
            "scanned_at": _now(),
            "today_count": len(today_items),
            "watch_count": len(watch_items),
            # 保存当天筛出的 TOP 候选快照：当天后续再运行（只更新观察池）也不会丢失
            "today": today_items,
        })

    today_empty = len(today_items) == 0
    # 15:35 前没有候选是正常策略（还没到筛选时间），不要误报“今日无候选”
    if stage == "watch" and already_scanned_today():
        note = "今天已完成全市场筛选，本次只更新观察池"
    elif stage == "watch" and today_empty:
        note = "15:35 前仅更新观察池，15:35 后做全市场筛选（每天只筛一次）"
    elif today_empty:
        note = "今日候选为空，已仅刷新观察池"
    else:
        note = ""

    as_of = _last_date(items) or _last_date(watch_items) or _last_date(today_items)
    if today_empty:
        as_of = _last_date(watch_items) or as_of
    result = {
        "generated_at": _now(),
        "as_of": as_of,
        "count": len(today_items) + len(watch_items),
        "stage": stage,
        "scan_date": _today_key() if stage == "scan" else load_scan_state().get("scanned_date", ""),
        "today_empty": today_empty,
        "today": today_items,
        "watch": watch_items,
    }
    if note:
        result["note"] = note
    # 当日大盘环境 + 题材热度 + 个股消息面（供右侧 16:00 评估做环境过滤）
    if not args.demo:
        news_codes = [it.get("code") for it in (today_items + watch_items) if it.get("code")]
        if items:
            news_codes += [it.get("code") for it in items[:25] if it.get("code")]
        if not news_codes:
            news_codes = watch_codes
        try:
            from fetch_data import build_market_environment
            menv = build_market_environment(news_codes=news_codes)
            result["market"] = menv
            print(f"[大盘] {menv['level_text']} {menv['score']}分 · {menv['policy']} "
                  f"· 两市成交额 {menv.get('amount_yi')}亿 · 上涨占比 {menv.get('up_ratio')}% "
                  f"· 热点 {menv.get('top_sector') or '-'}")
        except Exception as e:
            print(f"[大盘] 环境数据采集失败（不影响个股评分）：{e}")
    result["grade_history"] = update_grade_history(scored_for_history, as_of)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    CANDIDATE_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[4/4] 今日候选 {len(today_items)} 只 / 观察池 {len(watch_items)} 只 → {CANDIDATE_FILE}")

    for it in today_items:
        print(f"    [候选] {it['code']} {it['name']} 评分={it['score']} 等级={it['grade']} "
              f"({it.get('date','')})")
    for it in watch_items:
        print(f"    [观察] {it['code']} {it['name']} 评分={it['score']} 等级={it['grade']}")
    if today_empty and not watch_items:
        print("    今日既无候选也无观察池数据（观察池为空），页面会提示暂无观察对象")

    if not args.no_miniprogram:
        write_page_result(result)

    print(f"\n耗时 {time.time() - t0:.1f}s")


def update_grade_history(items: List[Dict[str, Any]], fallback_date: str = "") -> Dict[str, Any]:
    """把本次评分结果按数据日期并入 7 天滚动等级历史。

    只保留最近 7 个自然日（按北京时间），超期的自动丢弃。
    写入 data/grade_history.json，并返回裁剪后的历史（供 result.json 内嵌到网页）。
    """
    import datetime as _dt
    try:
        hist = json.loads(HISTORY_FILE.read_text(encoding="utf-8")) if HISTORY_FILE.is_file() else {}
        if not isinstance(hist, dict):
            hist = {}
    except Exception:
        hist = {}

    today = _dt.datetime.now().date()
    cutoff = (today - _dt.timedelta(days=HISTORY_DAYS - 1)).isoformat()
    today_str = today.isoformat()

    for it in items or []:
        code = str(it.get("code", ""))
        grade = str(it.get("grade", ""))
        if not code or grade not in ("A", "B", "C", "D"):
            continue
        date = str(it.get("date", "")) or fallback_date or today_str
        if date < cutoff or date > today_str:
            continue
        row = hist.setdefault(code, [])
        if not isinstance(row, list):
            row = []
            hist[code] = row
        entry = {"date": date, "grade": grade, "score": it.get("score", 0)}
        existing = next((x for x in row if isinstance(x, dict) and x.get("date") == date), None)
        if existing:
            existing.update(entry)
        else:
            row.append(entry)

    # 按日期裁剪 + 排序，保证每个 code 只留 7 天内记录
    clean: Dict[str, Any] = {}
    for code, row in hist.items():
        if not isinstance(row, list):
            continue
        kept = sorted(
            [x for x in row if isinstance(x, dict) and x.get("date")
             and cutoff <= str(x["date"]) <= today_str],
            key=lambda x: str(x["date"]))
        if kept:
            clean[code] = kept
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass
    return clean


def _now() -> str:
    import datetime
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _last_date(items: List[Dict[str, Any]]) -> str:
    dates = [it.get("date") for it in items if it.get("date")]
    return max(dates) if dates else ""


def write_page_result(result: Dict[str, Any]) -> None:
    """把聚合结果写入网页 / 小程序。"""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    RESULT_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    web_dir = BASE_DIR / "web"
    if web_dir.is_dir():
        (web_dir / "result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        html_path = web_dir / "index.html"
        if html_path.is_file():
            html = html_path.read_text(encoding="utf-8")
            import re
            emb = ('<script type="application/json" id="embedded-data">'
                   + json.dumps(result, ensure_ascii=False) + "</script>")
            html = re.sub(
                r'<script type="application/json" id="embedded-data">.*?</script>',
                emb, html, count=1, flags=re.S)
            html_path.write_text(html, encoding="utf-8")
        # 单文件版
        single = BASE_DIR / "web_left_side_single.html"
        if single.is_file():
            html = html_path.read_text(encoding="utf-8") if html_path.is_file() else ""
            single.write_text(html.replace('<link rel="manifest" href="manifest.webmanifest">',
                                           "<!-- single-file build -->"), encoding="utf-8")

    mini = BASE_DIR / "miniprogram" / "utils" / "result.js"
    mini.parent.mkdir(parents=True, exist_ok=True)
    mini.write_text("// 由 daily_scan.py 自动生成\nmodule.exports = "
                    + json.dumps(result, ensure_ascii=False, indent=2) + ";\n",
                    encoding="utf-8")
    print("[同步] 已写入网页 / 小程序数据")
    # 重新打包 zip，方便直接发送到手机
    try:
        import zipfile
        web_dir = BASE_DIR / "web"
        zpath = BASE_DIR / "left_side_web.zip"
        if web_dir.is_dir():
            with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
                for f in sorted(web_dir.rglob("*")):
                    if f.is_file():
                        z.write(f, f.relative_to(BASE_DIR))
            print(f"[同步] 已重新打包 {zpath}")
    except Exception:
        pass


if __name__ == "__main__":
    main()
