"""Offline regression tests. Run python3 -B test_screen.py."""

import contextlib
import io
import json
import subprocess
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "market-brief-cn" / "scripts"
sys.path.insert(0, str(SCRIPTS))
import screen


class ScreenTests(unittest.TestCase):
    def setUp(self):
        self.v = dict(trade_date="2024-04-30", pe_ttm_x=35, pb_mrq_x=2, ps_ttm_x=4)
        self.r = dict(
            report_date="2024-03-31",
            period="一季报（1–3月累计）",
            notice_date="2024-04-25",
            update_date="2024-04-26",
            revenue_yoy_pct=10,
            parent_profit_yoy_pct=-1.5,
            weighted_roe_pct=0,
        )
        self.old = dict(self.r, report_date="2023-12-31", period="年报（全年）")
        self.row = dict(
            code="000001",
            valuation=self.v,
            reports=[self.r, self.old],
            warnings=["示例提示"],
            errors=[],
        )
        self.data = dict(as_of="2024-05-01", fetched_at="2024-05-01T12:00:00+08:00", results=[self.row])

    def cli(self, args, raw=None, invalid=False):
        text = json.dumps(self.data) if raw is None else raw
        with (
            patch.object(sys, "stdin", io.StringIO(text)),
            contextlib.redirect_stdout(io.StringIO()) as out,
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            if invalid:
                with self.assertRaises(SystemExit) as cm:
                    screen.main(args.split())
                self.assertEqual(cm.exception.code, 2)
                self.assertTrue(err.getvalue())
                self.assertEqual(out.getvalue(), "")
                return
            self.assertEqual(screen.main(args.split()), 0, err.getvalue())
            return json.loads(out.getvalue())

    def test_isolated_cli(self):
        p = subprocess.run(
            [
                sys.executable,
                "-IB",
                str(SCRIPTS / "screen.py"),
                "--max-pe",
                "35",
                "--min-revenue-growth",
                "10",
            ],
            input=json.dumps(self.data),
            text=True,
            capture_output=True,
            timeout=10,
        )
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(json.loads(p.stdout)["results"][0]["status"], "pass")

    def test_inclusive_thresholds_and_basis(self):
        out = self.cli(
            "--max-pe 35 --max-pb 2 --max-ps 4 --min-revenue-growth 10 "
            "--min-profit-growth -1.5 --min-roe 0"
        )
        row = out["results"][0]
        self.assertEqual(row["status"], "pass")
        self.assertEqual(len(row["values"]), 6)
        self.assertEqual(row["trade_date"], self.v["trade_date"])
        self.assertEqual(row["warnings"], self.row["warnings"])
        for key in ("report_date", "notice_date", "update_date", "period"):
            self.assertEqual(row[key], self.r[key])
        for key in ("as_of", "fetched_at"):
            self.assertEqual(out[key], self.data[key])
        self.assertEqual(out["filters"]["parent_profit_yoy_pct"]["threshold"], -1.5)
        row = self.cli("--max-ps 3 --min-profit-growth 0")["results"][0]
        self.assertEqual(row["status"], "fail")
        self.assertEqual(len(row["reasons"]), 2)

    def test_required_sources_only(self):
        self.row.update(reports=[], errors=[dict(source="reports", message="接口异常")])
        self.assertEqual(self.cli("--max-pe 35")["results"][0]["status"], "pass")
        # A missing input takes precedence even if another filter failed.
        self.assertEqual(self.cli("--max-pe 30 --min-roe 0")["results"][0]["status"], "insufficient")
        self.row.update(reports=[self.r])
        self.assertEqual(self.cli("--min-roe 0")["results"][0]["status"], "insufficient")

    def test_nonpositive_or_malformed_multiples(self):
        for key, option in (
            ("pe_ttm_x", "--max-pe"),
            ("pb_mrq_x", "--max-pb"),
            ("ps_ttm_x", "--max-ps"),
        ):
            for value in (0, -2, True, None, "1", {}, []):
                with self.subTest(key=key, value=value):
                    self.v[key] = value
                    self.assertEqual(self.cli(option + " 40")["results"][0]["status"], "insufficient")

    def test_reports_never_backfill(self):
        for change in (
            dict(revenue_yoy_pct=None),
            dict(revenue_yoy_pct=True),
            dict(period="单季"),
            dict(notice_date="2024-05-02"),
            dict(notice_date="2024-03-29"),
            dict(update_date="2024-05-02"),
            dict(update_date=None),
            dict(report_date="2024-02-30"),
            dict(report_date="2024-06-30"),
        ):
            with self.subTest(change=change):
                self.row["reports"] = [self.r | change, self.old]
                row = self.cli("--min-revenue-growth 10")["results"][0]
                self.assertEqual(row["status"], "insufficient")
        for reports in ([], None, [self.old, self.r], [self.r, self.r], [self.r, None]):
            self.row["reports"] = reports
            self.assertEqual(self.cli("--min-roe 0")["results"][0]["status"], "insufficient")

    def test_dates_and_freshness(self):
        for trade in (None, "2024-04-30x", "2024-05-02", "2024-04-23"):
            self.v["trade_date"] = trade
            self.assertEqual(self.cli("--max-pe 35")["results"][0]["status"], "insufficient")
        self.v["trade_date"] = "2024-04-24"
        self.assertEqual(self.cli("--max-pe 35")["results"][0]["status"], "pass")
        for age, expected in ((220, "pass"), (221, "insufficient")):
            cutoff = str(date.fromisoformat(self.r["report_date"]) + timedelta(days=age))
            self.data.update(as_of=cutoff, fetched_at=cutoff + "T12:00:00+08:00")
            self.assertEqual(self.cli("--min-roe 0")["results"][0]["status"], expected)

    def test_mixed_dates_and_malformed_rows(self):
        other = dict(
            self.row, code="600000", valuation=dict(self.v, trade_date="2024-04-29"), reports=[self.old]
        )
        self.data["results"] += [
            other,
            None,
            dict(self.row, code="A"),
            dict(self.row, code="000002", errors={}),
            dict(self.row, code="000003", warnings=[None]),
        ]
        out = self.cli("--max-pe 35 --min-roe 0")
        self.assertEqual([r["status"] for r in out["results"]], ["pass", "pass"] + ["insufficient"] * 4)
        self.assertTrue(all(r["reasons"] for r in out["results"]))
        self.assertEqual(len(out["warnings"]), 2)
        self.assertEqual(len(self.cli("--min-roe 0")["warnings"]), 1)

    def test_fetch_timestamp(self):
        for stamp in (None, "2024-04-30T23:59:59+08:00", "2024-05-01", "9999-01-01T09:00:00+08:00"):
            self.data["fetched_at"] = stamp
            self.cli("--max-pe 35", invalid=True)
        self.data["fetched_at"] = "2024-04-30T16:00:00+00:00"
        self.assertEqual(self.cli("--max-pe 35")["results"][0]["status"], "pass")

    def test_invalid_options_and_input(self):
        for args in (
            "",
            "--max-pe 0",
            "--max-pb -1",
            "--max-ps inf",
            "--min-roe nan",
            "--min-roe 3 --min-roe 4",
            "--min-rev 10",
        ):
            self.cli(args, invalid=True)
        for raw in ("", "[]", "{}", '{"results":[]}'):
            self.cli("--max-pe 35", raw, invalid=True)
        for value in ('10, "pe_ttm_x": 11', "NaN", "1e9999"):
            raw = json.dumps(self.data).replace('"pe_ttm_x": 35', '"pe_ttm_x": ' + value)
            self.cli("--max-pe 35", raw, invalid=True)
        for cutoff in ("9999-01-01", "2024-05-01 10:00", "2024-02-30", None):
            self.data["as_of"] = cutoff
            self.cli("--max-pe 35", invalid=True)


if __name__ == "__main__":
    unittest.main()
