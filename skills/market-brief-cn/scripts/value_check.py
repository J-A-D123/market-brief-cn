#!/usr/bin/env python3
"""离线复算 A 股财务指标。运行 python3 scripts/value_check.py < input.json

最小估值示例（以下数据纯属虚构）
{"as_of":"2025-05-15","currency":"CNY","amount_unit":"yuan","price":12,
 "shares":1000000,"ttm":{"start":"2024-04-01","end":"2025-03-31",
 "published":"2025-04-25","complete":true,"eps":0.8,"revenue":5000000},
 "balance":{"end":"2025-03-31","published":"2025-04-25","equity_parent":6000000},
 "dividends":{"covered_from":"2024-05-16","covered_to":"2025-05-15","payments":[
 {"date":"2024-06-10","status":"paid","basis":"per_10_shares","amount":3}]}}

必填 as_of、currency、amount_unit。日期为北京时间 YYYY-MM-DD，区间含首尾。
价格和 EPS 为元/股。shares 为截至当日总股本（股），各总额用人民币元。
报表 published 为该组数据最后公开日。TTM 必须覆盖连续四个完整自然季度。
ttm 可另填 net_profit（合并净利润）、cash_from_customers（销售商品、提供劳务
收到的现金）、operating_cash_flow（经营现金净额）、capex（购建长期资产支付
的现金，正向填列）、rd_expensed 和 rd_capitalized（当期费用化和资本化研发）。
均使用披露值，不另加减股份支付。市值按同股同价计算，只适用于单一股价口径。
分红须提供完整覆盖区间和已去重清单。date 为实际派息日，amount 为税前现金，
按当前股本口径调整，basis 选 per_share 或 per_10_shares。仅计 paid，
跳过 proposed 和 declared。已核实无派息可传空数组。缺失项留空或填 null。
同日每股金额相同的多笔派息须核实去重后按当日合计填列，否则分红指标返回 null。
periods 列出通过校验的报表日期。期末距截止日超过 220 天时保留结果并在 warnings 提示。
输出百分数以 100 表示 100%。无法计算时返回 null 和原因。格式错误退出码为 2。
"""

import argparse
import json
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, DecimalException

CN = timezone(timedelta(hours=8))


def check(condition, message):
    if not condition:
        raise ValueError(message)


def fields(obj, allowed, name):
    check(isinstance(obj, dict), f"{name} 须为对象")
    extra = obj.keys() - set(allowed.split())
    check(not extra, f"{name} 未知字段 {sorted(extra)}")
    return obj


def unique_object(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "JSON 键重复")
    return obj


def number(value):
    n = Decimal(value)
    check(n.is_finite() and (not n or -100 <= n.adjusted() <= 100), "数值非有限或超出范围")
    return n


def amount(obj, key):
    n = obj.get(key)
    check(n is None or isinstance(n, Decimal), f"{key} 须为数字")
    return n


def day(obj, key):
    s = obj.get(key)
    if s is None:
        return None
    check(isinstance(s, str), f"{key} 日期无效")
    d = date.fromisoformat(s)
    check(s == d.isoformat() and d.year > 1, f"{key} 日期无效")
    return d


def first_day(end):
    # 2 月 29 日向前推一年以 2 月 28 日为界。
    previous = end.replace(year=end.year - 1, day=28 if (end.month, end.day) == (2, 29) else end.day)
    return previous + timedelta(days=1)


def period_issue(obj, as_of, trailing=False):
    end, pub = day(obj, "end"), day(obj, "published")
    if end is None or pub is None:
        return "缺少期末日或公开日"
    if not end <= pub <= as_of:
        return "报表日期倒置或截至当日尚未公开"
    if trailing:
        complete = obj.get("complete")
        check(complete is None or type(complete) is bool, "complete 须为布尔值")
        if (
            complete is not True
            or day(obj, "start") != first_day(end)
            or (end.month, end.day) not in {(3, 31), (6, 30), (9, 30), (12, 31)}
        ):
            return "未确认连续四个完整季度"
    return None


def dividend_sum(obj, as_of):
    fields(obj, "covered_from covered_to payments", "dividends")
    start, stop = day(obj, "covered_from"), day(obj, "covered_to")
    payments = obj.get("payments")
    if payments is not None:
        check(isinstance(payments, list), "payments 须为数组")
        for p in payments:
            fields(p, "date status amount basis", "payment")
    if start is None or stop is None or payments is None or start > first_day(as_of) or stop != as_of:
        return None, "派息清单须完整覆盖截至当日的近十二个月"
    total = Decimal(0)
    seen = set()
    for p in payments:
        if p.get("status") in ("declared", "proposed"):
            continue
        if p.get("status") != "paid":
            return None, "派息状态不明"
        paid = day(p, "date")
        if paid is None or paid > as_of:
            return None, "实际派息日未知或晚于截至日"
        if paid < first_day(as_of):
            continue
        cash, basis = amount(p, "amount"), p.get("basis")
        if cash is None or cash < 0 or basis not in ("per_share", "per_10_shares"):
            return None, "派息金额或单位不明"
        per_share = cash / (10 if basis == "per_10_shares" else 1)
        if (paid, per_share) in seen:
            return None, f"{paid} 存在疑似重复派息，请核实后按当日每股合计金额填列"
        seen.add((paid, per_share))
        total += per_share
    return total, None


def calculate(data):
    fields(data, "as_of currency amount_unit price shares ttm balance dividends", "input")
    check(data.get("currency") == "CNY" and data.get("amount_unit") == "yuan", "仅接受 CNY 和 yuan")
    as_of = day(data, "as_of")
    check(as_of is not None and as_of <= datetime.now(CN).date(), "as_of 必填且不能晚于北京时间今天")
    price, shares = amount(data, "price"), amount(data, "shares")
    check(price is None or price > 0, "price 必须为正")
    check(shares is None or shares > 0 and shares == int(shares), "shares 必须为正整数")

    def section(key):
        return data[key] if data.get(key) is not None else {}

    keys = "eps revenue net_profit operating_cash_flow cash_from_customers capex rd_expensed rd_capitalized"
    t = fields(section("ttm"), "start end published complete " + keys, "ttm")
    b = fields(section("balance"), "end published equity_parent", "balance")
    t_issue, b_issue = period_issue(t, as_of, True), period_issue(b, as_of)
    periods = {"ttm": None, "balance": None}
    warnings = []
    for name, obj, issue in (("ttm", t, t_issue), ("balance", b, b_issue)):
        if issue:
            continue
        periods[name] = {k: obj[k] for k in ("start", "end", "published") if k in obj}
        lag = (as_of - day(obj, "end")).days
        if lag > 220:
            warnings.append(f"{name} 期末 {obj['end']} 距截止日 {lag} 天，数据可能过旧")
    eps, sales, profit, cfo, collected, capex, exp, cap = (amount(t, k) for k in keys.split())
    equity = amount(b, "equity_parent")
    dps, div_issue = dividend_sum(section("dividends"), as_of)
    if div_issue and data.get("dividends") is not None:
        warnings.append(div_issue)
    metrics = {}

    def record(key, unit, formula, value, issue=None):
        if value is None and not issue:
            issue = "缺少计算所需数据"
        metrics[key] = {"value": None if issue else float(value), "unit": unit, "formula": formula}
        if issue:
            metrics[key]["reason"] = issue

    def ratio(key, formula, a, b, issue, pct=False):
        if b is not None and b <= 0:
            issue = issue or "分母为零或负数，指标不适用"
        value = None if issue or a is None or b is None else a / b * (100 if pct else 1)
        record(key, "%" if pct else "倍", formula + (" × 100" if pct else ""), value, issue)

    market = None if price is None or shares is None else price * shares
    record("market_cap", "元", "price × shares", market)
    ratio("pe_ttm", "price / eps", price, eps, t_issue)
    ratio("ps_ttm", "market_cap / revenue", market, sales, t_issue)
    ratio("pb", "market_cap / equity_parent", market, equity, b_issue)
    record("dividend_per_share", "元/股", "近十二个月实际派息折合每股之和", dps, div_issue)
    ratio("dividend_yield", "dividend_per_share / price", dps, price, div_issue, True)
    ratio("cash_conversion", "operating_cash_flow / net_profit", cfo, profit, t_issue, True)
    ratio("sales_collection", "cash_from_customers / revenue", collected, sales, t_issue, True)
    fcf = None if cfo is None or capex is None else cfo - capex
    record(
        "fcf",
        "元",
        "operating_cash_flow − capex",
        fcf,
        t_issue or ("capex 应按正向支出填列" if capex is not None and capex < 0 else None),
    )
    total = None if exp is None or cap is None else exp + cap
    issue = "研发投入不能为负" if total is not None and min(exp, cap) < 0 else None
    ratio(
        "rd_capitalization",
        "rd_capitalized / (rd_expensed + rd_capitalized)",
        cap,
        total,
        t_issue or issue,
        True,
    )
    return {
        "as_of": as_of.isoformat(),
        "currency": "CNY",
        "dividends_from": first_day(as_of).isoformat(),
        "metrics": metrics,
        "periods": periods,
        "warnings": warnings,
    }


def main():
    argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    ).parse_args()
    try:
        data = json.load(
            sys.stdin,
            parse_int=number,
            parse_float=number,
            parse_constant=number,
            object_pairs_hook=unique_object,
        )
        print(json.dumps(calculate(data), ensure_ascii=False, allow_nan=False, indent=2))
        return 0
    except (ValueError, DecimalException, RecursionError, OverflowError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
