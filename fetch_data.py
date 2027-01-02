#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
fetch_data.py —— 自动补全左侧信号「真实数据」的工具

三个“要补的数据”分别这样解决：
  ① 日K线          → 腾讯行情免费接口（web.ifzq.gtimg.cn），无需 token，默认 240 根前复权
  ② 主力资金净流入  → 新浪个股资金流接口（MoneyFlow.ssl_qsfx_zjlrqs，r0_net 为当日主力净额）
  ③ 板块强度/人气   → 自选池内相对强度（近 20 日涨幅百分位）+ 成交额关注度，
                      属于免费数据可得的代理值，字段名仍为 sector_strength / popularity

生成的 data/result.json 会被自动同步到 miniprogram/utils/result.js，小程序重启即可看到。

用法：
    # 1. 只用一只股票快速验证
    python3 fetch_data.py --codes 603138

    # 2. 两只票（默认已知名称与板块）
    python3 fetch_data.py --codes 603138,002935

    # 3. 用你自己的观察池文件（[{code,name,sector?}, ...]）
    python3 fetch_data.py --watchlist my_watchlist.json

可选参数：
    --bars 240           取多少根日K
    --min-score 45       结果最低分
    --flow-days 6        资金流统计窗口（默认6日）
    --out data/result.json
    --no-miniprogram     只写 json，不覆盖小程序 result.js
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

sys.path.insert(0, str(Path(__file__).resolve().parent))
from screener import build_result  # noqa: E402

BASE_DIR = Path(__file__).resolve().parent
UA = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/120.0 Safari/537.36",
    "Referer": "https://finance.sina.com.cn",
}

# 已知代码的默认名称/板块（你也可以用 --name-map 覆盖）
KNOWN = {
    "603138": {"name": "海量数据", "sector": "数据要素"},
    "002935": {"name": "天奥电子", "sector": "卫星互联网"},
}


# ---------------------------------------------------------------------------
# 代码工具
# ---------------------------------------------------------------------------

def to_secid(code: str) -> str:
    """统一成腾讯/新浪需要的 sh603138 / sz002935。"""
    c = code.strip().upper().replace(".", "")
    if c.startswith(("SH", "SZ", "BJ")):
        return c.lower()
    digits = "".join(ch for ch in c if ch.isdigit())
    if digits.startswith(("6", "9")):
        return "sh" + digits
    if digits.startswith(("4", "8")):
        return "bj" + digits
    return "sz" + digits


def normalize_code(code: str) -> str:
    s = to_secid(code)
    return f"{s[2:]}.{s[:2].upper()}"


# ---------------------------------------------------------------------------
# ① 日K线（腾讯）
# ---------------------------------------------------------------------------

def fetch_kline(code: str, count: int = 240) -> List[Dict[str, Any]]:
    sec = to_secid(code)
    # 主接口偶发 501（WAF 限流），备用接口同样是腾讯行情，字段结构一致
    urls = [
        "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
        "https://ifzq.gtimg.cn/appstock/app/fqkline/get",
        "https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get",
    ]

    def _get(url: str, n: int) -> Optional[List[Any]]:
        """单次请求；失败/空返回 None。"""
        try:
            r = requests.get(url, params={"param": f"{sec},day,,,{n},qfq"},
                             headers={"User-Agent": UA["User-Agent"]}, timeout=15)
            if r.status_code != 200:
                return None
            data = r.json().get("data", {}).get(sec, {})
            rows = data.get("qfqday") or data.get("day") or []
            if rows:
                return rows
        except Exception:
            return None
        return None

    rows: Optional[List[Any]] = None
    for attempt in range(2):
        for url in urls:
            rows = _get(url, count)
            if rows:
                break
        if rows:
            break
        time.sleep(0.7 * (attempt + 1))

    if not rows:
        # 再回落：缩短取数长度（部分时段长区间会被限流）
        for alt in (200, 100, 60):
            if alt >= count:
                continue
            for url in urls:
                rows = _get(url, alt)
                if rows:
                    break
            if rows:
                break

    bars = []
    for row in rows or []:
        if len(row) < 6:
            continue
        bars.append({
            "date": row[0],
            "open": float(row[1]),
            "close": float(row[2]),
            "high": float(row[3]),
            "low": float(row[4]),
            "volume": float(row[5]),  # 手
        })
    return bars


# ---------------------------------------------------------------------------
# ② 主力资金流（新浪）
# ---------------------------------------------------------------------------

def fetch_fund_flow(code: str, days: int = 12) -> List[Dict[str, Any]]:
    """
    返回近 days 日主力资金记录（按日期倒序）：
      [{"date": "2026-12-31", "r0_net": 51319901.0, "netamount": ...}, ...]
    优先新浪主力资金流；若失败（限流 / 云端网络受限）自动回落到东方财富日线资金流。
    两个接口都失败时返回空列表（screener 里资金项会自动计 0 分）。
    """
    sec = to_secid(code)
    url = ("https://vip.stock.finance.sina.com.cn/quotes_service/api/"
           "json_v2.php/MoneyFlow.ssl_qsfx_zjlrqs")
    try:
        r = requests.get(url, params={"page": 1, "num": days,
                                      "sort": "opendate", "asc": 0, "daima": sec},
                         headers=UA, timeout=12)
        r.raise_for_status()
        rows = r.json() or []
        if isinstance(rows, list) and rows:
            out = []
            for x in rows:
                out.append({
                    "date": str(x.get("opendate", "")),
                    "r0_net": float(x.get("r0_net", 0) or 0),
                    "netamount": float(x.get("netamount", 0) or 0),
                })
            return out
    except Exception:
        pass

    # 备用：东方财富资金流日线（f52 = 主力净流入净额，单位元）
    try:
        digits = "".join(ch for ch in str(code).upper() if ch.isdigit())
        market = "1" if digits.startswith(("6", "9")) else "0"
        r = requests.get(
            "https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get",
            params={"lmt": days, "klt": 101, "secid": f"{market}.{digits}",
                    "fields1": "f1,f2,f3,f7",
                    "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63,f64,f65"},
            headers={"User-Agent": UA["User-Agent"]}, timeout=12)
        r.raise_for_status()
        klines = (r.json().get("data") or {}).get("klines") or []
        out = []
        for line in reversed(klines):
            p = line.split(",")
            if len(p) >= 2 and p[0]:
                net = float(p[1] or 0)
                out.append({"date": p[0], "r0_net": net, "netamount": net})
        return out[:days]
    except Exception:
        return []


def count_inflow_days(flow_rows: List[Dict[str, Any]], days: int = 6) -> int:
    """近 days 日中主力净额（r0_net）> 0 的天数。"""
    return sum(1 for x in flow_rows[:days] if x["r0_net"] > 0)


# ---------------------------------------------------------------------------
# ③ 板块强度 / 人气（自选池内代理）
# ---------------------------------------------------------------------------

def calc_strength(bars: List[Dict[str, Any]], lookback: int = 20) -> float:
    if len(bars) < lookback + 1:
        return 0.0
    return (bars[-1]["close"] / bars[-lookback - 1]["close"] - 1) * 100


def calc_popularity(bars: List[Dict[str, Any]], lookback: int = 20) -> int:
    if len(bars) < lookback + 5:
        return 0
    recent = bars[-lookback:]
    base = bars[-min(len(bars), 90):-lookback] or recent
    amt_r = sum(b["close"] * b["volume"] for b in recent) / len(recent)
    amt_b = sum(b["close"] * b["volume"] for b in base) / len(base) or 1.0
    ratio = amt_r / amt_b
    val = 50 + 50 * math.tanh(math.log(max(ratio, 1e-6)) * 1.5)
    return int(val * 100)


# ---------------------------------------------------------------------------
# 组装 stocks.json
# ---------------------------------------------------------------------------

def build_stocks(codes: List[str], name_map: Dict[str, str], sector_map: Dict[str, str],
                 count: int = 240, flow_days: int = 6, verbose: bool = True) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    for code in codes:
        nc = normalize_code(code)
        digits = nc.split(".")[0]
        known = KNOWN.get(digits, {})
        try:
            bars = fetch_kline(code, count)
        except Exception as e:
            print(f"[错误] {nc} 获取K线失败：{e}")
            continue
        if len(bars) < 40:
            print(f"[跳过] {nc} 数据不足 40 根日K（实际 {len(bars)} 根）")
            continue

        flow_rows = fetch_fund_flow(code, days=max(flow_days + 4, 12))
        inflow = count_inflow_days(flow_rows, flow_days)
        if not flow_rows and verbose:
            print(f"[警告] {nc} 资金流接口无返回，资金项按 0 分处理")

        rec = {
            "code": nc,
            "name": name_map.get(digits) or name_map.get(code) or known.get("name") or nc,
            "sector": sector_map.get(digits) or known.get("sector") or "未分类",
            "bars": bars,
            "capital_net_inflow_days": inflow,
            "popularity": calc_popularity(bars),
            "_raw_flow": flow_rows[:flow_days],
            "_strength_raw": calc_strength(bars),
        }
        records.append(rec)
        if verbose:
            print(f"[成功] {nc} {rec['name']}：{len(bars)} 根日K（最新 {bars[-1]['date']}），"
                  f"近{flow_days}日主力净流入{inflow}天")

    if not records:
        return records

    # 池内涨幅百分位 → sector_strength
    # 注意：当自选池里只有 1~2 只票时排名没有统计意义，统一给 60 分，避免 0/100 的误判；
    # 池子 >= 5 只时才按真实百分位打分。
    if len(records) >= 5:
        ranked = sorted(records, key=lambda x: x["_strength_raw"])
        denom = max(len(ranked) - 1, 1)
        for i, rec in enumerate(ranked):
            rec["sector_strength"] = round(i / denom * 100, 1)
    else:
        for rec in records:
            rec["sector_strength"] = 60.0

    return records


# ---------------------------------------------------------------------------
# ④ 大盘环境 + 消息面（指数 / 涨跌家数 / 成交额 / 热门板块 / 个股公告）
# ---------------------------------------------------------------------------

INDEX_CODES = [
    ("sh000001", "上证指数"),
    ("sz399001", "深证成指"),
    ("sz399006", "创业板指"),
]

# 公告标题关键词：用于消息面打分（仅基于公开公告标题，不做语义猜测）
NEWS_POSITIVE_KW = [
    "业绩预增", "业绩大幅增长", "净利润增长", "中标", "重大合同", "订单",
    "增持", "回购", "重组", "并购", "资产注入", "量产", "获批", "专利",
    "战略合作", "增资", "项目投产", "业绩快报",
]
NEWS_MAJOR_NEG_KW = [
    "立案", "退市", "终止上市", "重大违法", "股份被冻结", "破产",
    "实控人被", "涉嫌", "业绩预减", "业绩亏损", "大幅亏损", "行政处罚",
    "被实施退市风险警示", "无法按期披露",
]
NEWS_MINOR_NEG_KW = [
    "减持", "问询函", "监管函", "关注函", "风险提示", "异常波动",
    "质押", "诉讼", "仲裁", "担保", "违规", "处罚", "解禁",
]


def fetch_index_snapshot() -> Dict[str, Any]:
    """腾讯指数快照：涨跌幅、两市成交额（亿元）、数据日期。"""
    out: Dict[str, Any] = {"indices": [], "sh_change_pct": None,
                           "cyb_change_pct": None, "amount_yi": None, "index_date": ""}
    try:
        url = "https://qt.gtimg.cn/q=" + ",".join(c for c, _ in INDEX_CODES)
        r = requests.get(url, headers={"User-Agent": UA["User-Agent"]}, timeout=12)
        r.raise_for_status()
        lines = [ln.strip() for ln in r.text.splitlines() if ln.strip()]
        parsed = {}
        for ln in lines:
            if "=" not in ln or '"' not in ln:
                continue
            key = ln.split("=", 1)[0].replace("v_", "").strip()
            parts = ln.split('"', 1)[1].rstrip('";').split("~")
            if len(parts) > 37:
                parsed[key] = parts
        for sec, nm in INDEX_CODES:
            p = parsed.get(sec)
            if not p:
                continue
            try:
                chg = float(p[32] or 0)
                amt_wan = float(p[37] or 0)  # 单位：万元
                out["indices"].append({
                    "name": nm, "code": sec[2:],
                    "close": float(p[3] or 0),
                    "change_pct": round(chg, 2),
                    "amount_yi": round(amt_wan / 1e4, 1),
                })
                if sec == "sh000001":
                    out["sh_change_pct"] = round(chg, 2)
                    sh_amt = amt_wan / 1e4
                elif sec == "sz399001":
                    sz_amt = amt_wan / 1e4
                elif sec == "sz399006":
                    out["cyb_change_pct"] = round(chg, 2)
                if len(p[30]) >= 8:
                    out["index_date"] = f"{p[30][:4]}-{p[30][4:6]}-{p[30][6:8]}"
            except (ValueError, IndexError):
                continue
        if "sh_amt" in locals() and "sz_amt" in locals():
            out["amount_yi"] = round(sh_amt + sz_amt, 1)  # 沪深两市合计（创业板已含在深市）
    except Exception:
        pass
    return out


def fetch_sector_rank() -> Dict[str, Any]:
    """腾讯行业/概念板块榜：热门主线 + 全市场涨跌家数（行业榜 zgb 汇总）。"""
    out: Dict[str, Any] = {"hot_sectors": [], "up_count": None,
                           "total_count": None, "up_ratio": None, "top_sector": ""}
    url = "https://proxy.finance.qq.com/cgi/cgi-bin/rank/pt/getRank"
    headers = {**UA, "Referer": "https://gu.qq.com/"}
    all_sectors = []
    up_sum = total_sum = 0
    for board_type in ("hy", "gn"):
        try:
            r = requests.get(
                url, params={"board_type": board_type, "sort_type": "price",
                             "direct": "down", "offset": 0, "count": 100},
                headers=headers, timeout=12)
            r.raise_for_status()
            rows = ((r.json().get("data") or {}).get("rank_list") or [])
            for x in rows:
                try:
                    zdf = float(x.get("zdf") or 0)
                    zljlr = float(x.get("zljlr") or 0)   # 主力净流入（万元）
                except (TypeError, ValueError):
                    continue
                item = {
                    "name": str(x.get("name") or ""),
                    "type": "行业" if board_type == "hy" else "概念",
                    "change_pct": round(zdf, 2),
                    "main_inflow_yi": round(zljlr / 1e4, 2),
                    "leader": (x.get("lzg") or {}).get("name", ""),
                }
                all_sectors.append(item)
                if board_type == "hy" and x.get("zgb"):
                    try:
                        u, t = str(x["zgb"]).split("/", 1)
                        up_sum += int(u)
                        total_sum += int(t)
                    except ValueError:
                        pass
        except Exception:
            continue
    if total_sum > 0:
        out["up_count"] = up_sum
        out["total_count"] = total_sum
        out["up_ratio"] = round(up_sum / total_sum * 100, 1)
    # 热点：涨幅 > 1% 且主力净流入 > 0，按涨幅排序
    hot = [x for x in all_sectors
           if x["change_pct"] >= 1.0 and x["main_inflow_yi"] > 0 and x["name"]]
    hot.sort(key=lambda x: (-x["change_pct"], -x["main_inflow_yi"]))
    out["hot_sectors"] = hot[:10]
    if hot:
        out["top_sector"] = hot[0]["name"]
    return out


def score_news_titles(titles: List[str], max_days: int = 45) -> Dict[str, Any]:
    """按近 max_days 天公告标题做利好/利空关键词识别。"""
    import datetime as _dt
    cutoff = (_dt.datetime.now().date() - _dt.timedelta(days=max_days)).isoformat()
    recent = []
    for t in titles or []:
        s = str(t or "")
        if not s:
            continue
        # 公告标题常见格式 "2026-12-22 00:00:00 标题" 或 "名称:标题"
        m = _dt.datetime.strptime(s[:10], "%Y-%m-%d").date().isoformat() if len(s) >= 10 and s[4:5] == "-" else ""
        if m and m < cutoff:
            continue
        recent.append(s)
    pos_hits = []
    major_hits = []
    minor_hits = []
    for title in recent[:20]:
        for kw in NEWS_POSITIVE_KW:
            if kw in title and kw not in pos_hits:
                pos_hits.append(kw)
        for kw in NEWS_MAJOR_NEG_KW:
            if kw in title and kw not in major_hits:
                major_hits.append(kw)
        for kw in NEWS_MINOR_NEG_KW:
            if kw in title and kw not in minor_hits:
                minor_hits.append(kw)
    if major_hits:
        level = "major_negative"
    elif minor_hits and len(minor_hits) > len(pos_hits):
        level = "negative"
    elif pos_hits and not minor_hits:
        level = "positive"
    elif pos_hits and len(pos_hits) > len(minor_hits):
        level = "positive"
    elif minor_hits:
        level = "negative"
    else:
        level = "neutral"
    return {
        "level": level,
        "positive": pos_hits[:4],
        "negative": (major_hits + minor_hits)[:4],
        "headline": (recent[0][:80] if recent else ""),
        "checked": len(recent),
    }


def fetch_stock_news(code: str) -> Dict[str, Any]:
    """东财个股公告（近 12 条）→ 消息面标签。网络失败时返回 neutral。"""
    empty = {"level": "neutral", "positive": [], "negative": [], "headline": "", "checked": 0}
    try:
        digits = "".join(ch for ch in str(code).upper() if ch.isdigit())
        if not digits:
            return empty
        r = requests.get(
            "https://np-anotice-stock.eastmoney.com/api/security/ann",
            params={"sr": -1, "page_size": 12, "page_index": 1,
                    "ann_type": "A", "client_source": "web", "stock_list": digits},
            headers={"User-Agent": UA["User-Agent"]}, timeout=10)
        r.raise_for_status()
        rows = ((r.json().get("data") or {}).get("list") or [])
        titles = [
            str((x.get("notice_date") or "")[:10] + " " + str(x.get("title") or "")).strip()
            for x in rows
        ]
        return score_news_titles(titles)
    except Exception:
        return empty


def judge_market_level(sh_chg: Optional[float], cyb_chg: Optional[float],
                       up_ratio: Optional[float], amount_yi: Optional[float]) -> Dict[str, Any]:
    """把大盘指标映射成 0~100 环境分、档位与右侧转入门槛策略。"""
    vals = [v for v in (sh_chg, cyb_chg) if v is not None]
    avg_chg = sum(vals) / len(vals) if vals else 0.0
    idx_score = max(0.0, min(40.0, 20.0 + avg_chg * 20.0))
    breadth_score = max(0.0, min(35.0, (up_ratio if up_ratio is not None else 50.0) / 100.0 * 35.0))
    amt_score = 0.0 if amount_yi is None else max(0.0, min(25.0, (amount_yi - 5000.0) / 10000.0 * 25.0))
    score = round(idx_score + breadth_score + amt_score, 1)

    # 硬规则：明显普跌 / 大幅缩量优先降级
    if ((sh_chg is not None and sh_chg <= -1.5)
            or (cyb_chg is not None and cyb_chg <= -2.5)
            or (up_ratio is not None and up_ratio < 25.0)):
        level, level_text, policy = "risk_off", "弱势", "暂停右侧转入"
    elif score >= 70:
        level, level_text, policy = "strong", "强势", "正常转入"
    elif score >= 45:
        level, level_text, policy = "neutral", "中性", "提高到2项确认"
    else:
        level, level_text, policy = "weak", "偏弱", "提高到2项确认且≥75分"

    return {
        "score": score,
        "level": level,
        "level_text": level_text,
        "policy": policy,
        "avg_change_pct": round(avg_chg, 2),
    }


def build_market_environment(market_rows: Optional[List[Dict[str, Any]]] = None,
                             news_codes: Optional[List[str]] = None,
                             news_workers: int = 8) -> Dict[str, Any]:
    """汇总当日大盘环境 + 题材热度 + 个股消息面，写入 result.json['market']。"""
    idx = fetch_index_snapshot()
    sec = fetch_sector_rank()
    up_ratio = sec.get("up_ratio")
    if up_ratio is None and market_rows:
        up = sum(1 for x in market_rows if x.get("change_pct", 0) > 0)
        dn = sum(1 for x in market_rows if x.get("change_pct", 0) < 0)
        up_ratio = round(up / max(up + dn, 1) * 100, 1)
        sec["up_count"] = up
        sec["total_count"] = up + dn
        sec["up_ratio"] = up_ratio
    verdict = judge_market_level(idx.get("sh_change_pct"), idx.get("cyb_change_pct"),
                                 up_ratio, idx.get("amount_yi"))
    news: Dict[str, Any] = {}
    codes = list(dict.fromkeys(news_codes or []))[:40]
    if codes:
        with ThreadPoolExecutor(max_workers=news_workers) as ex:
            futs = {ex.submit(fetch_stock_news, c): c for c in codes}
            for fut in as_completed(futs):
                try:
                    news[futs[fut]] = fut.result()
                except Exception:
                    pass
    return {
        "date": idx.get("index_date") or "",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "indices": idx.get("indices") or [],
        "sh_change_pct": idx.get("sh_change_pct"),
        "cyb_change_pct": idx.get("cyb_change_pct"),
        "amount_yi": idx.get("amount_yi"),
        "up_count": sec.get("up_count"),
        "total_count": sec.get("total_count"),
        "up_ratio": up_ratio,
        "hot_sectors": sec.get("hot_sectors") or [],
        "top_sector": sec.get("top_sector", ""),
        "stock_news": news,
        **verdict,
    }


# ---------------------------------------------------------------------------
# 写小程序 result.js
# ---------------------------------------------------------------------------

def write_miniprogram_result(result: Dict[str, Any]) -> None:
    path = BASE_DIR / "miniprogram" / "utils" / "result.js"
    path.parent.mkdir(parents=True, exist_ok=True)
    content = ("// 此文件由 fetch_data.py 自动生成，重新运行即可覆盖。\n"
               "module.exports = " + json.dumps(result, ensure_ascii=False, indent=2) + ";\n")
    path.write_text(content, encoding="utf-8")
    print(f"[同步] 已写入小程序数据文件：{path}")

    # 同时更新网页版（手机浏览器 / 添加到主屏幕用）
    web_dir = BASE_DIR / "web"
    if web_dir.is_dir():
        (web_dir / "result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[同步] 已写入网页版数据文件：{web_dir / 'result.json'}")
        # 刷新 index.html 里内嵌的 embedded-data（单文件 / 添加到主屏幕用）
        html_path = web_dir / "index.html"
        if html_path.is_file():
            import re
            html = html_path.read_text(encoding="utf-8")
            emb = ('<script type="application/json" id="embedded-data">'
                   + json.dumps(result, ensure_ascii=False) + "</script>")
            html = re.sub(
                r'<script type="application/json" id="embedded-data">.*?</script>',
                emb, html, count=1, flags=re.S)
            html_path.write_text(html, encoding="utf-8")
            print(f"[同步] 已刷新网页版内嵌数据：{html_path}")


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def parse_map(text: Optional[str]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    if not text:
        return out
    for part in text.split(","):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def main() -> None:
    p = argparse.ArgumentParser(description="拉取真实数据并生成左侧信号结果")
    p.add_argument("--codes", help="逗号分隔的股票代码，如 603138,002935")
    p.add_argument("--name-map", help='代码=名称，如 "603138=海量数据"')
    p.add_argument("--sector-map", help='代码=板块，如 "603138=数据要素"')
    p.add_argument("--watchlist", help="JSON 文件，内容为 [{code,name,sector?}, ...]")
    p.add_argument("--bars", type=int, default=240)
    p.add_argument("--flow-days", type=int, default=6)
    p.add_argument("--min-score", type=float, default=45.0)
    p.add_argument("--out", default=str(BASE_DIR / "data" / "result.json"))
    p.add_argument("--no-miniprogram", action="store_true")
    p.add_argument("--demo", action="store_true")
    args = p.parse_args()

    name_map = parse_map(args.name_map)
    sector_map = parse_map(args.sector_map)

    if args.demo:
        from screener import demo_stocks
        stocks = demo_stocks()
    else:
        codes: List[str] = []
        if args.watchlist:
            wl = json.loads(Path(args.watchlist).read_text(encoding="utf-8"))
            for row in wl:
                codes.append(row["code"])
                if row.get("name"):
                    name_map[row["code"].split(".")[0]] = row["name"]
                if row.get("sector"):
                    sector_map[row["code"].split(".")[0]] = row["sector"]
        if args.codes:
            codes += [c.strip() for c in args.codes.split(",") if c.strip()]
        if not codes:
            raise SystemExit("请提供 --codes / --watchlist，或使用 --demo")
        codes = list(dict.fromkeys(codes))
        stocks = build_stocks(codes, name_map, sector_map, args.bars, args.flow_days)

    if not stocks:
        raise SystemExit("没有可用的股票数据，请检查代码。")

    result = build_result(stocks, min_score=args.min_score)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n筛选完成：{result['count']} 条记录 → {args.out}")
    for item in result["items"][:30]:
        tag = "拉升前" if item.get("type") == "pre_breakout" else "最新"
        extra = f"（拉升前{item.get('days_before_breakout','')}天）" if item.get("type") == "pre_breakout" else ""
        print(f"  [{tag}] {item['code']} {item['name']} {item['date']} "
              f"评分={item['score']} 等级={item['grade']}{extra}")

    if not args.no_miniprogram:
        write_miniprogram_result(result)


if __name__ == "__main__":
    main()
