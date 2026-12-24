"""获取腾讯财经的指数或 A 股快照。保留当地与北京时间，可能有延迟。"""

import argparse
from datetime import datetime, timedelta
import json
import math
import re
from http.client import HTTPException
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MARKETS = {
    "CN": ("sh000001", "sz399001", "sz399006", "sh000300", "sh000688", "sh000016", "bj899050"),
    "HK": ("hkHSI", "hkHSTECH", "hkHSCEI"),
    "US": ("usDJI", "usINX", "usIXIC"),
}
ZONES = {"CN": "Asia/Shanghai", "HK": "Asia/Hong_Kong", "US": "America/New_York"}
BASE = "https://qt.gtimg.cn/q="


def ticker(code):
    if not re.fullmatch(r"(?:(?:00|30|60|43|83|87|88|92)[0-9]{4}|68[89][0-9]{3})", code):
        raise argparse.ArgumentTypeError("需要六位 A 股代码")
    prefix = "sh" if code[0] == "6" else ("sz" if code[0] in "03" else "bj")
    return prefix + code


def parse_quote(symbol, values, now):
    venue = {"hk": "HK", "us": "US"}.get(symbol[:2], "CN")
    zone = ZoneInfo(ZONES[venue])
    if len(values) < 33 or values[2].lstrip(".") != symbol[2:] or not values[1]:
        raise ValueError("代码不匹配或字段不完整")
    fmt = {"CN": "%Y%m%d%H%M%S", "HK": "%Y/%m/%d %H:%M:%S", "US": "%Y-%m-%d %H:%M:%S"}
    at = datetime.strptime(values[30], fmt[venue]).replace(tzinfo=zone)
    if at > now + timedelta(minutes=2):
        raise ValueError("来源时钟异常")
    price, prev, percent = (float(values[i]) for i in (3, 4, 32))
    if not all(math.isfinite(n) for n in (price, prev, percent)) or min(price, prev) <= 0:
        raise ValueError("没有有效价格")
    if abs((price / prev - 1) * 100 - percent) > 0.05:
        raise ValueError("昨收与涨幅不一致，核实除权或口径")
    row = {
        "market": venue,
        "symbol": symbol,
        "name": values[1][:35],
        "source_time": at.isoformat(),
        "time_beijing": at.astimezone(ZoneInfo(ZONES["CN"])).isoformat(),
        "price": price,
        "prev_close": prev,
        "change_pct": percent,
        "unit": "点" if symbol in MARKETS[venue] else "人民币元/股",
        "url": BASE + symbol,
        "age_minutes": max(0, int((now - at).total_seconds() // 60)),
    }
    warnings = []
    if at.date() < now.astimezone(zone).date():
        warnings.append("来源日期早于当地今天，核对交易日")
    if venue == "HK":
        warnings.append("港股可能延时")
    if row["age_minutes"] > 30:
        warnings.append("快照超过半小时，核对是否休市或已收盘")
    if symbol in ("sh000001", "sz399001") and len(values) > 37:
        # Confirm the amount in yuan against the provider's separate ten-thousand field.
        try:
            yuan = int(values[35].split("/")[2])
            ten_k = float(values[37])
            if yuan > 0 and abs(yuan / 10000 - ten_k) <= 1:
                row["turnover_cny"] = yuan
        except (IndexError, ValueError, OverflowError):
            pass
    row["warnings"] = warnings
    return row


def decode(raw, symbols, now):
    entries = re.findall(r'v_([A-Za-z0-9.]+)="([^"]*)"', raw.decode("gb18030", "replace"))
    data, conflicts = {}, set()
    for symbol, raw_quote in entries:
        if symbol in data and data[symbol] != raw_quote:
            conflicts.add(symbol)
        data[symbol] = raw_quote
    rows, errors = [], {}
    for key in symbols:
        try:
            if key in conflicts:
                raise ValueError("同一代码不同报价")
            rows.append(parse_quote(key, data[key].split("~"), now))
        except ZoneInfoNotFoundError:
            errors[key] = "系统缺少 IANA 时区库，请配置系统时区数据或 tzdata"
        except (KeyError, ValueError, OverflowError) as exc:
            errors[key] = "无可验证快照 " + str(exc)[:80]
    return {
        "fetched_at": now.isoformat(),
        "provider": "腾讯财经，时间为来源更新时间，需另核实交易状态",
        "quotes": rows,
        "errors": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--market", choices=MARKETS, help="单一市场，默认三地")
    parser.add_argument("--stocks", nargs="+", type=ticker, help="另查 A 股，最多十只")
    args = parser.parse_args()
    if args.stocks and (len(args.stocks) > 10 or args.market in ("HK", "US")):
        parser.error("--stocks 仅供 A 股使用，一次至多十只")
    symbols = [s for m, group in MARKETS.items() if args.market in (None, m) for s in group]
    symbols = list(dict.fromkeys(symbols + (args.stocks or [])))
    url = BASE + ",".join(symbols)
    try:
        with urlopen(
            Request(url, headers={"User-Agent": "Codex-market-brief/1.0"}), timeout=10
        ) as response:
            raw = response.read(400001)
            if len(raw) > 400000:
                raise ValueError("响应过大")
        result = decode(raw, symbols, datetime.now(ZoneInfo(ZONES["CN"])))
    except ZoneInfoNotFoundError:
        result = {
            "quotes": [],
            "errors": {"timezone": "系统缺少 IANA 时区库，请配置系统时区数据或 tzdata"},
        }
    except (OSError, ValueError, HTTPException) as exc:
        result = {
            "quotes": [],
            "errors": {"network": type(exc).__name__},
            "fallback": "查交易所或带时点的财经媒体",
        }
    print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if result["quotes"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
