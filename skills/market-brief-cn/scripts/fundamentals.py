#!/usr/bin/env python3
"""按北京时间自然日查询东方财富 A 股日估值和财务指标。仅使用公开 HTTPS GET。"""

import argparse
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode, urlsplit

CN = timezone(timedelta(hours=8))
VALUATION = {"pe_ttm_x": "PE_TTM", "pb_mrq_x": "PB_MRQ", "ps_ttm_x": "PS_TTM"}
FINANCIAL = {
    "revenue_cny": "TOTALOPERATEREVE",
    "revenue_yoy_pct": "TOTALOPERATEREVETZ",
    "parent_profit_cny": "PARENTNETPROFIT",
    "parent_profit_yoy_pct": "PARENTNETPROFITTZ",
    "weighted_roe_pct": "ROEJQ",
}
PERIODS = {
    "03-31": "一季报（1–3月累计）",
    "06-30": "半年报（1–6月累计）",
    "09-30": "三季报（1–9月累计）",
    "12-31": "年报（全年）",
}


def security(code):
    for market, prefix in (
        ("SH", ("60", "688", "689")),
        ("SZ", ("00", "30")),
        ("BJ", ("43", "83", "87", "88", "92")),
    ):
        if re.fullmatch("[0-9]{6}", code) and code.startswith(prefix):
            return f"{code}.{market}"
    raise ValueError("请输入六位沪深京 A 股代码")


def sources(code, cutoff):
    symbol = security(code)
    valuation = urlencode(
        dict(
            reportName="RPT_VALUEANALYSIS_DET",
            columns="ALL",
            source="WEB",
            client="WEB",
            sortColumns="TRADE_DATE",
            sortTypes=-1,
            pageSize=5,
            pageNumber=1,
            filter=f"""(SECURITY_CODE="{code}")(TRADE_DATE<='{cutoff}')""",
        )
    )
    reports = urlencode(
        dict(
            type="RPT_F10_FINANCE_MAINFINADATA",
            sty="APP_F10_MAINFINADATA",
            source="HSF10",
            client="PC",
            st="REPORT_DATE",
            sr=-1,
            p=1,
            ps=16,
            filter=f"""(SECUCODE="{symbol}")(REPORT_DATE<='{cutoff}')""",
        )
    )
    return {
        "valuation": "https://datacenter-web.eastmoney.com/api/data/v1/get?" + valuation,
        "reports": "https://datacenter.eastmoney.com/securities/api/data/get?" + reports,
    }


def fetch(url):
    target = urlsplit(url)
    conn = HTTPSConnection(target.hostname, timeout=7)
    try:
        conn.request(
            "GET",
            target.path + "?" + target.query,
            headers={
                "User-Agent": "Mozilla/5.0 (market-brief-cn)",
                "Referer": (
                    "https://data.eastmoney.com/"
                    if "datacenter-web" in target.hostname
                    else "https://emweb.securities.eastmoney.com/"
                ),
            },
        )
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError(f"HTTP {reply.status}")
        body = reply.read(1_048_577)
        if len(body) > 1_048_576:
            raise ValueError("响应过大")
        payload = json.loads(body)
    finally:
        conn.close()
    if not isinstance(payload, dict) or payload.get("success") is False:
        raise ValueError("接口未返回成功结果")
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise ValueError("无数据或接口结构已变化")
    return result["data"]


def day(value):
    try:
        if isinstance(value, str) and re.match(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}([ T]|$)", value):
            return date.fromisoformat(value[:10])
    except ValueError:
        pass
    return None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        x = float(value)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError, OverflowError):
        return None


def select(rows, code, cutoff, source, warnings):
    is_report = source == "reports"
    fields = FINANCIAL if is_report else VALUATION
    key = "REPORT_DATE" if is_report else "TRADE_DATE"
    valid = {}
    for row in rows:
        if not isinstance(row, dict) or (
            row.get("SECURITY_CODE", code) != code
            or row.get("SECUCODE", security(code)) != security(code)
            or not (row.get("SECURITY_CODE") or row.get("SECUCODE"))
        ):
            warnings.append(f"{source} 跳过代码不符或无法核验的记录")
            continue
        d = day(row.get(key))
        if not d or d > cutoff:
            warnings.append(f"{source} 跳过日期异常或晚于截止日的记录")
            continue
        update = day(row.get("UPDATE_DATE"))
        if row.get("UPDATE_DATE") not in (None, "") and (not update or not d <= update <= cutoff):
            warnings.append(f"{source} {d} 更新日期异常或晚于截止日，已排除")
            continue
        item = {"update_date": str(update) if update else None}
        if is_report:
            notice = day(row.get("NOTICE_DATE"))
            period = PERIODS.get(str(d)[5:])
            if not notice or not d <= notice <= cutoff or not period:
                warnings.append(f"{d} 跳过报告期或公告日无效、尚未公告的记录")
                continue
            if row.get("CURRENCY") not in ("CNY", "RMB", "人民币", "人民币元", "元"):
                warnings.append(f"{d} 无法确认人民币单位，已排除")
                continue
            item.update(report_date=str(d), period=period, notice_date=str(notice))
        else:
            item["trade_date"] = str(d)
        item.update({name: number(row.get(field)) for name, field in fields.items()})
        revision = (item.get("notice_date", ""), item["update_date"] or "")
        valid.setdefault(d, {}).setdefault(revision, []).append(item)

    selected = []
    for d in sorted(valid, reverse=True)[: 5 if is_report else 1]:
        versions = valid[d]
        latest = versions[max(versions)]
        item = latest[0].copy()
        if len(latest) > 1:
            # 同一版本出现冲突时只保留一致的指标，避免依赖接口返回顺序。
            conflicts = [name for name in fields if len({r[name] for r in latest}) > 1]
            if conflicts:
                item.update(dict.fromkeys(conflicts))
                warnings.append(f"{source} {d} 重复记录存在冲突，已置空 " + ", ".join(conflicts))
            else:
                warnings.append(f"{source} {d} 已合并重复记录")
        missing = [name for name in fields if item[name] is None]
        if missing:
            warnings.append(f"{d} 缺失或无效 " + ", ".join(missing))
        if is_report and not selected and len(missing) == len(fields):
            warnings.append(f"最近报告期 {d} 指标全部缺失，不以更早报告代替")
        if not item["update_date"]:
            warnings.append(f"{source} {d} 缺少更新日，无法核对后续修订")
        if not is_report and item["pe_ttm_x"] is not None and item["pe_ttm_x"] <= 0:
            warnings.append("PE(TTM) 非正，不宜作常规倍数比较")
        selected.append(item)
    if not any(item[name] is not None for item in selected for name in fields):
        raise ValueError("截至指定日期未找到可核验的有效指标")
    if is_report:
        dates = [day(item["report_date"]) for item in selected]
        if (cutoff - dates[0]).days > 220:
            warnings.append("最近报告期距截止日已超过 220 天，可能过旧")
        if len(dates) < 5:
            warnings.append(f"仅取得 {len(dates)} 个报告期，未覆盖最近五个季度")
        for newer, older in zip(dates, dates[1:]):
            gap = (newer.year - older.year) * 4 + (newer.month - older.month) // 3 - 1
            if gap:
                warnings.append(f"{older} 与 {newer} 之间缺少 {gap} 个季度的财报，不能视为连续季度")
        return selected
    lag = (cutoff - day(selected[0]["trade_date"])).days
    if lag:
        warnings.append(
            f"估值早于截止日 {lag} 个自然日" + ("，可能过旧" if lag > 7 else "，请核对交易日")
        )
    return selected[0]


def lookup(code, cutoff):
    result = dict(
        code=code, sources=sources(code, cutoff), valuation=None, reports=[], warnings=[], errors=[]
    )
    for source, url in result["sources"].items():
        try:
            result[source] = select(fetch(url), code, cutoff, source, result["warnings"])
        except (OSError, HTTPException, ValueError, RecursionError) as exc:
            message = str(exc) if type(exc) is ValueError else type(exc).__name__
            result["errors"].append(dict(source=source, message=message))
    result["warnings"] = list(dict.fromkeys(result["warnings"]))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("codes", nargs="+", help="1–5 个六位 A 股代码")
    today = datetime.now(CN).date()
    parser.add_argument(
        "--as-of", default=str(today), metavar="YYYY-MM-DD", help="截止日，默认北京时间今天"
    )
    args = parser.parse_args(argv)
    cutoff = day(args.as_of)
    if not cutoff or str(cutoff) != args.as_of or cutoff > today:
        parser.error("截止日须为 YYYY-MM-DD，且不能晚于今天")
    if len(args.codes) > 5:
        parser.error("最多 5 个代码")
    try:
        for code in args.codes:
            security(code)
    except ValueError as exc:
        parser.error(str(exc))
    results = [lookup(code, cutoff) for code in dict.fromkeys(args.codes)]
    output = dict(
        as_of=str(cutoff),
        fetched_at=datetime.now(CN).isoformat(timespec="seconds"),
        notes=[
            "东方财富日估值可能延迟。x 为倍数，cny 为人民币元，pct 为百分数，null 表示缺失。",
            "财报按公告日含当日筛选，可能有后续修订。无法还原盘中可见时间或历史原始版本。",
        ],
        results=results,
    )
    print(json.dumps(output, ensure_ascii=False, allow_nan=False, indent=2))
    return 0 if any(r["valuation"] or r["reports"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
