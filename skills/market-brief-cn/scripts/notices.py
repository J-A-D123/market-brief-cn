"""按六位 A 股代码查询巨潮资讯公开公告目录。仅返回标题和原文链接。"""

import argparse
import html
import json
import re
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException, HTTPSConnection
from urllib.parse import urlencode

CN = timezone(timedelta(hours=8))
HOST = "www.cninfo.com.cn"
SEARCH = "https://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/search"
PDF = re.compile(r"finalpage/([0-9]{4}-[0-9]{2}-[0-9]{2})/([0-9]+)\.pdf", re.I)


def request(path, params=None):
    conn = HTTPSConnection(HOST, timeout=10)
    data = urlencode(params).encode() if params is not None else None
    headers = {"Referer": SEARCH, "User-Agent": "Mozilla/5.0 (compatible; Codex-market-brief/1.0)"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    try:
        conn.request("POST" if data else "GET", path, body=data, headers=headers)
        resp = conn.getresponse()
        if resp.status != 200:
            raise ValueError(f"巨潮返回 HTTP {resp.status}")
        raw = resp.read(4_000_001)
        if len(raw) > 4_000_000:
            raise ValueError("响应过大")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise ValueError("响应结构异常")
        return obj
    finally:
        conn.close()


def company_id(code):
    catalog = request("/new/data/szse_stock.json").get("stockList")
    if not isinstance(catalog, list):
        raise ValueError("无法验证证券代码")
    ids = {
        i["orgId"]
        for i in catalog
        if isinstance(i, dict)
        and i.get("code") == code
        and i.get("category") == "A股"
        and isinstance(i.get("orgId"), str)
        and re.fullmatch(r"[a-zA-Z0-9]+", i["orgId"])
    }
    if len(ids) != 1:
        raise ValueError("未匹配唯一 A 股机构，请查交易所")
    return str(ids.pop())


def parse(row, code, org, start, end):
    if not isinstance(row, dict) or row.get("secCode") != code or str(row.get("orgId")) != org:
        raise ValueError("证券身份不符")
    link = row.get("adjunctUrl")
    match = PDF.fullmatch(link) if isinstance(link, str) else None
    if not match or str(row.get("announcementId")) != match[2]:
        raise ValueError("非标准附件或编号不符")
    day = date.fromisoformat(match[1])
    timestamp = row.get("announcementTime")
    if not isinstance(timestamp, int) or datetime.fromtimestamp(timestamp / 1000, CN).date() != day:
        raise ValueError("日期不符")
    if not start <= day <= end:
        raise ValueError("超出日期范围")
    title = row.get("announcementTitle")
    if not isinstance(title, str) or not title.strip():
        raise ValueError("标题为空")
    return dict(
        id=match[2],
        date=day.isoformat(),
        title=" ".join(html.unescape(re.sub(r"<[^>]*>", "", title)).split())[:400],
        url="https://static.cninfo.com.cn/" + link,
    )


def lookup(code, start, end, pages):
    org = company_id(code)
    rows, warnings = {}, []
    more = True
    for page in range(1, pages + 1):
        params = dict(
            pageNum=page,
            pageSize=30,
            column="szse",
            tabName="fulltext",
            plate="",
            stock=code + "," + org,
            searchkey="",
            secid="",
            category="",
            trade="",
            seDate=f"{start}~{end}",
            sortName="time",
            sortType="desc",
            isHLtitle="false",
        )
        packet = request("/new/hisAnnouncement/query", params)
        items = packet.get("announcements")
        count = packet.get("totalAnnouncement")
        if items is None and count == 0:
            items = []
        if not isinstance(items, list) or type(count) is not int or count < 0:
            raise ValueError("目录字段缺失，不能推断无公告")
        for row in items:
            try:
                record = parse(row, code, org, start, end)
                rows[record["id"]] = record
            except (TypeError, ValueError, OverflowError, OSError):
                warnings.append("跳过日期、身份或附件无法核实的记录")
        more = bool(packet.get("hasMore")) or page * 30 < count
        if not more or not items:
            break
    if more or len(rows) < count:
        warnings.append("仅部分结果，缩小日期范围或查看巨潮原站")
    if not rows:
        warnings.append("未检索到可核实条目，需复核交易所")
    return {
        "code": code,
        "from": str(start),
        "to": str(end),
        "search": SEARCH,
        "fetched_at": datetime.now(CN).isoformat(timespec="seconds"),
        "warnings": sorted(set(warnings)),
        "total_reported": count,
        "notices": sorted(rows.values(), key=lambda x: (x["date"], x["id"]), reverse=True),
    }


def iso_day(raw):
    day = date.fromisoformat(raw)
    if str(day) != raw:
        raise ValueError("日期须为 YYYY-MM-DD")
    return day


def main():
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    p.add_argument("code", help="六位 A 股代码")
    today = datetime.now(CN).date()
    p.add_argument(
        "--end", type=iso_day, metavar="YYYY-MM-DD", default=today, help="含当天，默认北京时间今天"
    )
    p.add_argument("--days", type=int, default=14, help="1–370 个自然日")
    p.add_argument("--pages", type=int, choices=(1, 2, 3), default=1, help="每页最多 30 条")
    args = p.parse_args()
    if (
        not re.fullmatch(r"[0-9]{6}", args.code)
        or not 1 <= args.days <= 370
        or not date(1990, 1, 1) <= args.end <= today
    ):
        p.error("核对六位代码、回看区间和截止日期")
    try:
        result = lookup(args.code, args.end - timedelta(days=args.days - 1), args.end, args.pages)
    except (OSError, ValueError, HTTPException, RecursionError) as exc:
        print(
            json.dumps(
                {
                    "error": str(exc) if type(exc) is ValueError else type(exc).__name__,
                    "fallback": SEARCH,
                },
                ensure_ascii=False,
            )
        )
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
