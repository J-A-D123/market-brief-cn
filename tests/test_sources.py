"""Synthetic quotes and notices. These tests never call a data vendor."""

import argparse
from datetime import datetime, date, timedelta, timezone
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "market-brief-cn" / "scripts"))
import quotes as q
import notices as n

NOW = datetime(2025, 5, 19, 15, 5, tzinfo=timezone(timedelta(hours=8)))


def quote(symbol="sh000001", stamp="20250519150000", price="104", pct="4.00"):
    fields = [""] * 38
    fields[1:5] = ["样例", symbol[2:], price, "100"]
    fields[30], fields[32] = stamp, pct
    fields[35], fields[37] = "104/654/101234567", "10123"
    return fields


def encode(key, fields):
    return ("v_" + key + '="' + "~".join(fields) + '";').encode("gb18030")


class Quotes(unittest.TestCase):
    def test_venue_times_and_dst(self):
        for at, expected in [
            ("2025-05-16 16:00:00", "2025-05-17T04:00"),
            ("2025-01-02 16:00:00", "2025-01-03T05:00"),
        ]:
            fields = quote("usINX", at)
            fields[2] = ".INX"
            data = q.parse_quote("usINX", fields, NOW)
            self.assertTrue(data["time_beijing"].startswith(expected))
            self.assertTrue(data["warnings"])
        fields = quote("hkHSI", "2025/05/19 14:45:00")
        hk = q.parse_quote("hkHSI", fields, NOW)
        self.assertEqual(hk["age_minutes"], 20)
        self.assertTrue(hk["warnings"])

    def test_preserve_valid_and_missing(self):
        data = q.decode(encode("sh000001", quote()), ["sh000001", "sz399001"], NOW)
        self.assertEqual(data["quotes"][0]["turnover_cny"], 101234567)
        self.assertEqual(data["quotes"][0]["name"], "样例")
        self.assertIn("sz399001", data["errors"])

    def test_do_not_guess_turnover_units(self):
        fields = quote()
        fields[37] = "101"
        self.assertNotIn("turnover_cny", q.parse_quote("sh000001", fields, NOW))

    def test_delayed_conflicts_and_sanity(self):
        for fields in [
            quote(pct="3.5"),
            quote(price="NaN"),
            quote(price="0"),
            quote(stamp="20250520150000"),
            quote("sz399001"),
            [],
        ]:
            with self.assertRaises(ValueError):
                q.parse_quote("sh000001", fields, NOW)
        data = q.decode(
            encode("sh000001", quote()) + encode("sh000001", quote(price="102", pct="2")),
            ["sh000001"],
            NOW,
        )
        self.assertFalse(data["quotes"])
        self.assertTrue(data["errors"])

    def test_timezone_unavailable(self):
        with patch.object(q, "ZoneInfo", side_effect=q.ZoneInfoNotFoundError("tz missing")):
            data = q.decode(encode("sh000001", quote()), ["sh000001"], NOW)
        self.assertIn("IANA", data["errors"]["sh000001"])

    def test_codes(self):
        for code in ["000001", "300750", "688001", "920001"]:
            self.assertEqual(
                q.ticker(code), {"0": "sz", "3": "sz", "6": "sh", "9": "bj"}[code[0]] + code
            )
        for code in ["1", "sh600000", "６０００００", "600000&", "999999"]:
            with self.assertRaises(argparse.ArgumentTypeError):
                q.ticker(code)


class Notices(unittest.TestCase):
    def setUp(self):
        self.day = date(2025, 5, 19)
        self.item = dict(
            secCode="609991",
            orgId="sample1",
            announcementId="1234",
            announcementTitle="<em>示例</em> &amp; 说明",
            announcementTime=int(NOW.timestamp() * 1000),
            adjunctUrl="finalpage/2025-05-19/1234.PDF",
        )

    def query(self, pages=1):
        return n.lookup("609991", self.day, self.day, pages)

    def test_dedup_and_paging(self):
        packet = dict(totalAnnouncement=33, announcements=[self.item], hasMore=True)
        with (
            patch.object(n, "company_id", return_value="sample1"),
            patch.object(n, "request", return_value=packet) as req,
        ):
            result = self.query(2)
        self.assertEqual(req.call_count, 2)
        self.assertEqual(req.call_args.args[1]["stock"], "609991,sample1")
        self.assertEqual(len(result["notices"]), 1)
        self.assertTrue(result["warnings"])
        self.assertEqual(result["notices"][0]["title"], "示例 & 说明")
        self.assertEqual(
            result["notices"][0]["url"], "https://static.cninfo.com.cn/finalpage/2025-05-19/1234.PDF"
        )

    def test_date_format(self):
        self.assertEqual(n.iso_day("2025-05-19"), self.day)
        for value in ("20250519", "2025-W21-1", "2025-02-29"):
            with self.assertRaises(ValueError):
                n.iso_day(value)

    def test_reject_unverified_sources(self):
        for change in [
            dict(secCode="609992"),
            dict(orgId="other"),
            dict(announcementTime=1),
            dict(adjunctUrl="https://example.org/x"),
            dict(announcementId=1),
            dict(adjunctUrl="finalpage/2025-05-19/1234.pdf/../x"),
        ]:
            with self.assertRaises(ValueError):
                n.parse({**self.item, **change}, "609991", "sample1", self.day, self.day)

    def test_empty_and_malformed_are_distinct(self):
        with patch.object(n, "company_id", return_value="sample1"), patch.object(n, "request") as req:
            req.return_value = dict(totalAnnouncement=0, announcements=None)
            self.assertTrue(self.query()["warnings"])
            req.return_value = {}
            with self.assertRaises(ValueError):
                self.query()

    def test_reject_ambiguous_security(self):
        cat = [dict(code="609991", orgId=org, category="A股") for org in ("org1", "org2")]
        with patch.object(n, "request", return_value={"stockList": cat}):
            with self.assertRaises(ValueError):
                n.company_id("609991")


if __name__ == "__main__":
    unittest.main()
