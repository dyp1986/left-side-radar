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
