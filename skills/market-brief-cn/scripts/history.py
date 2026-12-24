#!/usr/bin/env python3
"""沪深 A 股前复权收盘表现与同期沪深 300 价格指数。仅供历史描述。"""

import argparse
import json
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from http.client import HTTPException
from urllib.request import Request, urlopen

CN = timezone(timedelta(hours=8))
INDEX = "sh000300"
BASE = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param="


def ticker(code):
    if not re.fullmatch(r"(?:(?:60|00|30)[0-9]{4}|68[89][0-9]{3})", code):
        raise argparse.ArgumentTypeError("仅支持六位沪深 A 股代码，不支持北交所")
    return ("sh" if code[0] == "6" else "sz") + code


def iso_day(value):
    day = date.fromisoformat(value)
    if str(day) != value:
        raise ValueError("日期须为 YYYY-MM-DD")
    return day


def fetch(url):
    with urlopen(
        Request(url, headers={"User-Agent": "Mozilla/5.0 (market-brief-cn)"}), timeout=10
    ) as response:
        body = response.read(1_048_577)
    if len(body) > 1_048_576:
        raise ValueError("响应过大")
    return json.loads(body)


def closes(payload, symbol, start, end):
    field = "day" if symbol == INDEX else "qfqday"
    if not isinstance(payload, dict) or payload.get("code") not in (0, "0"):
        raise ValueError(f"{symbol} 行情接口未返回成功结果")
    try:
        rows = payload["data"][symbol][field]
    except (KeyError, TypeError):
        rows = None
    if not isinstance(rows, list) or not rows:
        raise ValueError(f"{symbol} 缺少 {field} 日线")
    prices = {}
    for row in rows:
        if not isinstance(row, list) or not row:
            raise ValueError(f"{symbol} 日线结构异常")
        day = iso_day(row[0])
        if not start <= day <= end:
            continue
        if day in prices or day.weekday() >= 5:
            raise ValueError(f"{symbol} {day} 日期重复或为周末")
        if len(row) < 6 or any(type(row[i]) not in (str, int, float) for i in (2, 5)):
            raise ValueError(f"{symbol} {day} 缺少收盘价或成交量")
        close, volume = float(row[2]), float(row[5])
        if not all(math.isfinite(x) and x > 0 for x in (close, volume)):
            raise ValueError(f"{symbol} {day} 收盘价或成交量无效，需核实停牌")
        prices[day] = close
    return prices


def metrics(prices):
    peak = prices[0]
    drawdown = 0.0
    for close in prices:
        peak = max(peak, close)
        drawdown = min(drawdown, close / peak - 1)
    change = (prices[-1] / prices[0] - 1) * 100
    if not math.isfinite(change):
        raise ValueError("收益率异常")
    return change, drawdown * 100


def lookup(symbol, requested, sessions, now):
    # Reserve ten minutes after the regular close for the provider to update.
    end = min(requested, now.date() - timedelta(days=int(now.time() < time(15, 10))))
    start = end - timedelta(days=2 * sessions + 20)
    count = max(60, sessions + 20)
    urls = {key: f"{BASE}{key},day,{start},{end},{count},qfq" for key in (symbol, INDEX)}
    warnings = []
    result = dict(
        status="insufficient",
        symbol=symbol,
        benchmark=INDEX,
        sessions=sessions,
        requested_end=str(requested),
        cutoff=str(end),
        fetched_at=now.isoformat(),
        provider="腾讯财经",
        urls=urls,
        warnings=warnings,
        method="个股前复权收盘价与沪深300价格指数，同期涨跌幅之差以百分点计。"
        "最大回撤按收盘价计算，取非正值。前复权历史可能随权益事件重算。",
    )
    if requested > end:
        warnings.append("北京时间 15:10 前排除当日日线")
    try:
        stock, index = (closes(fetch(url), key, start, end) for key, url in urls.items())
        dates = sorted(index)[-sessions - 1 :]
        if len(dates) < sessions + 1:
            raise ValueError(f"沪深300收盘点数不足，需要 {sessions + 1} 个")
        first, last = dates[0], dates[-1]
        result.update(start_date=str(first), end_date=str(last))
        if last < end:
            warnings.append(f"基准末日为 {last}，早于截止日，请核实休市或延迟")
        if (end - last).days > 7:
            raise ValueError("基准末日距截止日超过 7 个自然日")
        missing = [str(d) for d in dates if d not in stock]
        if missing:
            result["missing_dates"] = missing
            raise ValueError("个股交易日缺失，需核实停牌、上市日或数据延迟")
        if any(d >= first and d not in index for d in stock):
            raise ValueError("沪深300缺少个股交易日，无法对齐")
        change, drawdown = metrics([stock[d] for d in dates])
        benchmark, _ = metrics([index[d] for d in dates])
        result.update(
            status="ok",
            stock_return_pct=round(change, 4),
            benchmark_return_pct=round(benchmark, 4),
            excess_return_pp=round(change - benchmark, 4),
            max_drawdown_pct=round(drawdown, 4),
        )
    except (OSError, HTTPException) as exc:
        result["error"] = "行情请求失败 " + type(exc).__name__
    except (TypeError, ValueError, OverflowError, RecursionError) as exc:
        result["error"] = str(exc)[:140]
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("code", type=ticker, help="六位沪深 A 股代码")
    parser.add_argument("--end", type=iso_day, metavar="YYYY-MM-DD", help="截止日，默认北京时间今天")
    parser.add_argument(
        "--sessions", type=int, default=20, help="交易日间隔数，默认 20，使用 21 个收盘点"
    )
    args = parser.parse_args(argv)
    now = datetime.now(CN)
    requested = args.end or now.date()
    if requested > now.date() or requested.year < 1990:
        parser.error("--end 必须在 1990 年至北京时间今天之间")
    if not 1 <= args.sessions <= 500:
        parser.error("--sessions 需在 1 至 500 之间（单次请求）")
    result = lookup(args.code, requested, args.sessions, now)
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if result["status"] == "ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
