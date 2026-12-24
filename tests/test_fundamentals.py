"""Offline checks. Run python3 -B -m unittest discover -s tests."""

import contextlib
import io
import json
import sys
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "market-brief-cn" / "scripts"))
import fundamentals as f

CUT = date(2024, 5, 1)
V = dict(
    SECURITY_CODE="000001",
    TRADE_DATE="2024-04-30 00:00:00",
    PE_TTM="6.48",
    PB_MRQ=0.52,
    PS_TTM=1.2,
    PE_DYNAMIC=222,
)
R = dict(
    SECUCODE="000001.SZ",
    REPORT_DATE="2024-03-31",
    NOTICE_DATE="2024-04-20",
    UPDATE_DATE="2024-04-21",
    CURRENCY="CNY",
    TOTALOPERATEREVE=1000000123,
    PARENTNETPROFIT=-321,
    TOTALOPERATEREVETZ="0",
    PARENTNETPROFITTZ=-125,
    ROEJQ=-1.2,
)


class TestFundamentals(unittest.TestCase):
    def run_lookup(self, valuations, reports, cutoff=CUT):
        with patch.object(f, "fetch", side_effect=[valuations, reports]):
            return f.lookup("000001", cutoff)

    def test_public_queries(self):
        urls = f.sources("000001", CUT)
        self.assertIn('SECUCODE="000001.SZ"', unquote(urls["reports"]))
        self.assertIn("TRADE_DATE<='2024-05-01'", unquote(urls["valuation"]))
        self.assertTrue(all(url.startswith("https://") for url in urls.values()))
        self.assertEqual(f.security("600519"), "600519.SH")
        self.assertEqual(f.security("920001"), "920001.BJ")

    def test_as_of_and_periods(self):
        annual = dict(R, REPORT_DATE="2023-12-31", NOTICE_DATE="2024-03-01")
        result = self.run_lookup(
            [dict(V, TRADE_DATE="2024-05-02"), V],
            [
                annual,
                R,
                dict(R, NOTICE_DATE="2024-05-01", UPDATE_DATE="2024-05-01"),
                dict(R, UPDATE_DATE="2024-05-02"),
                dict(R, NOTICE_DATE=None),
                dict(R, NOTICE_DATE="2024-05-02"),
                dict(R, SECUCODE="600519.SH"),
            ],
        )
        self.assertEqual(result["errors"], [])
        q, y = result["reports"]
        self.assertEqual(q["notice_date"], "2024-05-01")
        self.assertIn("累计", q["period"])
        self.assertIn("全年", y["period"])
        self.assertEqual(q["revenue_cny"], 1000000123)
        self.assertEqual(q["revenue_yoy_pct"], 0)
        self.assertEqual(q["parent_profit_cny"], -321)
        self.assertEqual(q["weighted_roe_pct"], -1.2)
        self.assertEqual(result["valuation"]["trade_date"], "2024-04-30")
        self.assertEqual(result["valuation"]["pe_ttm_x"], 6.48)

    def test_no_imputation(self):
        result = self.run_lookup(
            [dict(V, PE_TTM="--", PS_TTM="NaN"), dict(V, TRADE_DATE="2024-04-29")],
            [dict(R, ROEJQ=True, UPDATE_DATE=None)],
        )
        self.assertIsNone(result["valuation"]["pe_ttm_x"])
        self.assertIsNone(result["valuation"]["ps_ttm_x"])
        self.assertIsNone(result["reports"][0]["weighted_roe_pct"])
        self.assertTrue(any("pe_ttm_x" in w for w in result["warnings"]))
        json.dumps(result, allow_nan=False)

    def test_valuation_revisions_by_cutoff(self):
        original = dict(V, UPDATE_DATE="2024-04-30")
        corrected = dict(V, UPDATE_DATE="2024-05-01", PE_TTM=6.51)
        for update in ("2024-05-02", "2024-04-29", "invalid"):
            with self.subTest(update=update):
                invalid = dict(V, UPDATE_DATE=update, PE_TTM=9.9)
                result = self.run_lookup([corrected, original, invalid], [R])
                self.assertEqual(result["valuation"]["pe_ttm_x"], 6.51)
                self.assertEqual(result["valuation"]["update_date"], "2024-05-01")
                self.assertTrue(any("更新日期异常" in w for w in result["warnings"]))
                self.assertIsNone(self.run_lookup([invalid], [R])["valuation"])

    def test_duplicate_conflicts_independent_of_order(self):
        trades = [V, V, dict(V, PE_TTM=7.01)]
        reports = [R, dict(R, TOTALOPERATEREVE=1234567890)]
        result = self.run_lookup(trades, reports)
        self.assertEqual(result, self.run_lookup(trades[::-1], reports[::-1]))
        self.assertIsNone(result["valuation"]["pe_ttm_x"])
        self.assertEqual(result["valuation"]["pb_mrq_x"], 0.52)
        self.assertIsNone(result["reports"][0]["revenue_cny"])
        self.assertEqual(result["reports"][0]["parent_profit_cny"], -321)
        self.assertEqual(sum("冲突" in w for w in result["warnings"]), 2)
        revised = dict(R, UPDATE_DATE="2024-04-23", TOTALOPERATEREVE=1000000000)
        latest = self.run_lookup([V, V], [revised, *reports])
        self.assertEqual(latest["reports"][0]["revenue_cny"], 1000000000)
        self.assertEqual(latest["valuation"]["pe_ttm_x"], 6.48)
        self.assertTrue(any("合并重复" in w for w in latest["warnings"]))

    def test_latest_empty_report_preserves_its_place(self):
        empty = R | dict.fromkeys(f.FINANCIAL.values())
        annual = dict(R, REPORT_DATE="2023-12-31", NOTICE_DATE="2024-03-01")
        result = self.run_lookup([V], [annual, empty])
        latest, previous = result["reports"]
        self.assertEqual(latest["report_date"], "2024-03-31")
        self.assertTrue(all(latest[k] is None for k in f.FINANCIAL))
        self.assertEqual(previous["revenue_cny"], R["TOTALOPERATEREVE"])
        self.assertTrue(any("全部缺失" in w for w in result["warnings"]))
        no_data = self.run_lookup([V], [empty])
        self.assertFalse(no_data["reports"])
        self.assertEqual(no_data["errors"][0]["source"], "reports")

    def test_missing_quarters(self):
        history = [
            dict(R, REPORT_DATE=period, NOTICE_DATE=notice, UPDATE_DATE=notice)
            for period, notice in (
                ("2023-12-31", "2024-03-01"),
                ("2023-09-30", "2023-10-26"),
                ("2023-06-30", "2023-08-15"),
                ("2023-03-31", "2023-04-25"),
            )
        ]
        complete = self.run_lookup([V], [R, *history])
        self.assertFalse(any("季度" in w for w in complete["warnings"]))
        partial = self.run_lookup([V], [R, *history[2:]])
        self.assertTrue(any("缺少 2 个季度" in w for w in partial["warnings"]))
        self.assertTrue(any("仅取得 3 个报告期" in w for w in partial["warnings"]))

    def test_rejections(self):
        for change in (
            dict(NOTICE_DATE=None),
            dict(UPDATE_DATE="2024-05-02"),
            dict(CURRENCY="USD"),
            dict(NOTICE_DATE="2024-05-02"),
        ):
            with self.subTest(change=change):
                result = self.run_lookup([dict(V, SECURITY_CODE="600519")], [dict(R, **change)])
                self.assertEqual(result["reports"], [])
                self.assertIsNone(result["valuation"])
                self.assertEqual(len(result["errors"]), 2)

    def test_stale_and_partial(self):
        result = self.run_lookup([V], [R], date(2025, 5, 1))
        self.assertEqual(sum("过旧" in w for w in result["warnings"]), 2)
        result = self.run_lookup(TimeoutError(), [R])
        self.assertEqual(result["errors"][0]["source"], "valuation")
        self.assertTrue(result["reports"])

    def test_bad_api(self):
        with patch.object(f, "HTTPSConnection") as conn:
            reply = conn.return_value.getresponse.return_value
            reply.status = 200
            for body in (b"not-json", b'{"result":null}', b'{"success":false}', b"[]"):
                reply.read.return_value = body
                self.assertEqual(len(f.lookup("000001", CUT)["errors"]), 2)
            reply.status = 302
            self.assertEqual(f.lookup("000001", CUT)["errors"][0]["message"], "HTTP 302")

    def test_cli(self):
        with (
            patch.object(f, "fetch", return_value=[]) as fetch,
            contextlib.redirect_stderr(io.StringIO()),
        ):
            for args in (
                ["600519"] * 6,
                ["123"],
                ["000001", "--as-of", "9999-01-01"],
                ["000001", "--as-of", "2024-02-30"],
                ["000001", "600519;"],
            ):
                with self.assertRaises(SystemExit) as cm:
                    f.main(args)
                self.assertEqual(cm.exception.code, 2)
            fetch.assert_not_called()
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(f.main(["000001", "--as-of", str(CUT)]), 1)
            self.assertEqual(json.loads(out.getvalue())["as_of"], str(CUT))


if __name__ == "__main__":
    unittest.main()
