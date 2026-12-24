#!/usr/bin/env python3
"""离线筛选 fundamentals.py 的 JSON。仅从标准输入读取，至少指定一项条件。

仅筛 PE 的最小输入示例（数据虚构）
{"as_of":"2025-05-15","results":[{"code":"609991",
 "valuation":{"trade_date":"2025-05-15","pe_ttm_x":15}}]}

所有条件须同时满足，边界值计入。估值倍数须为正，百分数填 10 表示 10%。
只用最新一期累计财报，不年化、不回填。估值或报告期距截止日分别超过
7 或 220 个自然日、所需信息不全时标记 insufficient（资料不足）。
pass 表示符合条件，fail 表示未达标。结果按输入顺序返回，不排名。
"""

import argparse
import json
import math
import sys
from datetime import datetime
from pathlib import Path

# Python 的隔离模式 (-I) 不会自动加入脚本所在目录。
if sys.flags.isolated:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from fundamentals import CN, PERIODS, VALUATION, day, security

FILTERS = {
    "max_pe": ("pe_ttm_x", "PE（TTM，倍）"),
    "max_pb": ("pb_mrq_x", "PB（MRQ，倍）"),
    "max_ps": ("ps_ttm_x", "PS（TTM，倍）"),
    "min_revenue_growth": ("revenue_yoy_pct", "营业总收入同比（%）"),
    "min_profit_growth": ("parent_profit_yoy_pct", "归母净利润同比（%）"),
    "min_roe": ("weighted_roe_pct", "加权平均净资产收益率（%）"),
}


def unique_keys(pairs):
    obj = dict(pairs)
    if len(pairs) != len(obj):
        raise ValueError("JSON 字段重复")
    return obj


def finite(value):
    n = float(value)
    if not math.isfinite(n):
        raise ValueError("数值须为有限数")
    return n


def exact_day(value):
    d = day(value)
    return d if d and str(d) == value else None


def latest_report(reports, cutoff, issues):
    if not isinstance(reports, list) or not reports or not all(isinstance(r, dict) for r in reports):
        issues.append("缺少有效财报")
        return {}
    dates = [exact_day(r.get("report_date")) for r in reports]
    if not all(dates) or dates != sorted(set(dates), reverse=True):
        issues.append("报告期须有效、唯一且由近到远排列")
        return {}
    report, end = reports[0], dates[0]
    period = PERIODS.get(str(end)[5:])
    notice = exact_day(report.get("notice_date"))
    update = exact_day(report.get("update_date"))
    if not period or report.get("period") != period:
        issues.append("报告期与累计口径不符")
    if not notice or not update or not end <= notice <= update <= cutoff:
        issues.append("报告期、公告日或更新日缺失、倒置或晚于截止日")
    if (cutoff - end).days > 220:
        issues.append("报告期距截止日超过 220 天")
    return report


def classify(row, cutoff, filters):
    row = row if isinstance(row, dict) else {}
    code = row.get("code")
    issues, failed, values = [], [], {}
    warnings = row.get("warnings", [])
    if not isinstance(warnings, list) or not all(isinstance(w, str) for w in warnings):
        issues.append("上游提示格式无效")
        warnings = []
    result = dict(code=code, values=values, warnings=warnings)
    try:
        security(code if isinstance(code, str) else "")
    except ValueError as exc:
        issues.append(str(exc))

    required = {"valuation" if key in VALUATION else "reports" for key in filters}
    errors = row.get("errors", [])
    if not isinstance(errors, list) or any(
        not isinstance(e, dict)
        or e.get("source") not in ("reports", "valuation")
        or e["source"] in required
        for e in errors
    ):
        issues.append("所需数据源报错或错误记录无效")
    valuation, report = {}, {}
    if "valuation" in required:
        if isinstance(row.get("valuation"), dict):
            valuation = row["valuation"]
        result["trade_date"] = valuation.get("trade_date")
        trade = exact_day(result["trade_date"])
        if not trade or trade > cutoff:
            issues.append("估值日缺失、无效或晚于截止日")
        elif (cutoff - trade).days > 7:
            issues.append("估值距截止日超过 7 天")
        if valuation.get("update_date") is not None:
            updated = exact_day(valuation["update_date"])
            if not updated or not trade or not trade <= updated <= cutoff:
                issues.append("估值更新日期异常或晚于截止日")
    if "reports" in required:
        report = latest_report(row.get("reports"), cutoff, issues)
        for key in ("report_date", "period", "notice_date", "update_date"):
            result[key] = report.get(key)

    for key, rule in filters.items():
        multiple = key in VALUATION
        value = (valuation if multiple else report).get(key)
        label, limit = rule["label"], rule["threshold"]
        if type(value) not in (int, float) or not math.isfinite(value):
            values[key] = None
            issues.append(f"{label} 缺失或无效")
            continue
        values[key] = value
        if multiple and value <= 0:
            issues.append(f"{label} 非正，不适用")
        elif multiple and value > limit:
            failed.append(f"{label} {value} 高于上限 {limit}")
        elif not multiple and value < limit:
            failed.append(f"{label} {value} 低于下限 {limit}")
    result["status"] = "insufficient" if issues else "fail" if failed else "pass"
    result["reasons"] = issues + failed or ["满足全部条件"]
    return result


def screen(data, filters):
    if not filters:
        raise ValueError("请至少指定一项筛选条件")
    if not isinstance(data, dict) or not isinstance(data.get("results"), list) or not data["results"]:
        raise ValueError("请传入含非空 results 数组的 fundamentals.py 输出")
    cutoff = exact_day(data.get("as_of"))
    now = datetime.now(CN)
    if not cutoff or cutoff > now.date():
        raise ValueError("as_of 须为 YYYY-MM-DD，且不能晚于北京时间今天")
    if "fetched_at" in data:
        try:
            fetched = datetime.fromisoformat(data["fetched_at"])
        except (TypeError, ValueError) as exc:
            raise ValueError("fetched_at 须为含时区的 ISO 时间") from exc
        if fetched.tzinfo is None or fetched.astimezone(CN).date() < cutoff or fetched > now:
            raise ValueError("抓取时间缺少时区、早于截止日或晚于当前时间")
    results = [classify(row, cutoff, filters) for row in data["results"]]
    warnings = []
    for field, label in (("trade_date", "估值日"), ("report_date", "报告期")):
        dates = {r.get(field) for r in results if r["status"] != "insufficient"}
        if len(dates) > 1:
            warnings.append(f"{label}不一致，请按相同{label}分组比较")
    return dict(
        as_of=str(cutoff),
        fetched_at=data.get("fetched_at"),
        filters=filters,
        warnings=warnings,
        results=results,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    for option, (_, label) in FILTERS.items():
        bound = "上限" if option.startswith("max_") else "下限"
        parser.add_argument(
            "--" + option.replace("_", "-"),
            type=finite,
            metavar="N",
            action="append",
            help=label.replace("%", "%%") + bound,
        )
    args = parser.parse_args(argv)
    filters = {}
    for option, (key, label) in FILTERS.items():
        limits = getattr(args, option)
        if limits is None:
            continue
        if len(limits) != 1:
            parser.error(f"{label} 只能指定一次")
        upper = option.startswith("max_")
        if upper and limits[0] <= 0:
            parser.error(f"{label} 上限须为正")
        filters[key] = dict(label=label, operator="<=" if upper else ">=", threshold=limits[0])
    if not filters:
        parser.error("请至少指定一项筛选条件")
    try:
        data = json.load(
            sys.stdin, object_pairs_hook=unique_keys, parse_float=finite, parse_constant=finite
        )
        print(json.dumps(screen(data, filters), ensure_ascii=False, allow_nan=False, indent=2))
    except (ValueError, OverflowError, RecursionError) as exc:
        parser.error(f"输入无效，{exc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
