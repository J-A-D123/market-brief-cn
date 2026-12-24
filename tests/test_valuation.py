"""Offline CLI regression tests. Run python3 -B test_valuation.py."""

import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "skills/market-brief-cn/scripts/value_check.py"
sys.path.insert(0, str(SCRIPT.parent))
import value_check as v


class CalculatorTests(unittest.TestCase):
    def setUp(self):
        self.t = dict(
            start="2024-04-01",
            end="2025-03-31",
            published="2025-04-22",
            complete=True,
            revenue=5000,
            net_profit=600,
            eps=0.6,
            operating_cash_flow=450,
            capex=500,
            cash_from_customers=5500,
            rd_expensed=300,
            rd_capitalized=100,
        )
        self.b = dict(end="2025-03-31", published="2025-04-22", equity_parent=4000)
        self.d = dict(
            covered_from="2024-01-01",
            covered_to="2025-05-15",
            payments=[
                dict(date="2024-05-15", status="paid", amount=99, basis="per_share"),
                dict(date="2024-05-16", status="paid", amount=4, basis="per_10_shares"),
                dict(date="2025-05-15", status="paid", amount=0.2, basis="per_share"),
                dict(date="2025-05-17", status="declared", amount=88, basis="per_share"),
                dict(status="proposed", amount=1, basis="per_share"),
            ],
        )
        self.data = dict(
            as_of="2025-05-15",
            currency="CNY",
            amount_unit="yuan",
            price=12,
            shares=1000,
            ttm=self.t,
            balance=self.b,
            dividends=self.d,
        )

    def run_cli(self, raw=None, invalid=False, details=False):
        p = subprocess.run(
            [sys.executable, "-B", str(SCRIPT)],
            text=True,
            capture_output=True,
            input=json.dumps(self.data) if raw is None else raw,
            timeout=10,
        )
        self.assertEqual(p.returncode, 2 if invalid else 0, p.stderr)
        if invalid:
            self.assertIn("error", json.loads(p.stderr))
            return
        result = json.loads(p.stdout)
        for m in result["metrics"].values():
            self.assertTrue(m["unit"] and m["formula"])
            self.assertEqual(m["value"] is None, bool(m.get("reason")))
        return result if details else {k: m["value"] for k, m in result["metrics"].items()}

    def test_all(self):
        self.assertEqual(
            self.run_cli(),
            dict(
                market_cap=12000,
                pe_ttm=20,
                ps_ttm=2.4,
                pb=3,
                dividend_per_share=0.6,
                dividend_yield=5,
                cash_conversion=75,
                sales_collection=110,
                fcf=-50,
                rd_capitalization=25,
            ),
        )

    def test_no_data(self):
        self.data = dict(as_of="2025-01-01", currency="CNY", amount_unit="yuan")
        self.assertEqual(set(self.run_cli().values()), {None})

    def test_shanghai_cutoff(self):
        midnight = datetime(2025, 5, 14, 16, tzinfo=timezone.utc)
        data = dict(as_of="2025-05-15", currency="CNY", amount_unit="yuan")
        with patch.object(v, "datetime") as clock:
            clock.now.side_effect = lambda tz: midnight.astimezone(tz)
            self.assertEqual(v.calculate(data)["as_of"], data["as_of"])
            clock.now.assert_called_once_with(timezone(timedelta(hours=8)))
            with self.assertRaisesRegex(ValueError, "北京时间"):
                v.calculate(dict(data, as_of="2025-05-16"))

    def test_report_dates_and_staleness(self):
        current = self.run_cli(details=True)
        self.assertEqual(current["warnings"], [])
        self.assertEqual(current["periods"]["ttm"]["start"], "2024-04-01")
        self.assertEqual(current["periods"]["balance"]["published"], "2025-04-22")
        self.t.update(start="2019-04-01", end="2020-03-31", published="2020-04-22")
        self.b.update(end="2020-03-31", published="2020-04-22")
        stale = self.run_cli(details=True)
        self.assertEqual(stale["metrics"]["pe_ttm"]["value"], 20)
        self.assertEqual(stale["metrics"]["pb"]["value"], 3)
        for name in ("ttm", "balance"):
            self.assertEqual(stale["periods"][name]["end"], "2020-03-31")
            self.assertTrue(any(name in w and "过旧" in w for w in stale["warnings"]))

    def test_losses(self):
        self.t.update(eps=-1, net_profit=-200, revenue=0, capex=-1, rd_expensed=-3)
        self.b.update(equity_parent=-30)
        m = self.run_cli()
        for key in "pe_ttm pb ps_ttm cash_conversion sales_collection fcf rd_capitalization".split():
            self.assertIsNone(m[key])
        self.assertEqual(m["dividend_yield"], 5)

    def test_periods(self):
        for change in (
            dict(complete=False),
            dict(complete=None),
            dict(start="2024-07-01"),
            dict(published="2025-05-16"),
            dict(published="2025-03-30"),
        ):
            self.data["ttm"] = self.t | change
            m = self.run_cli()
            self.assertIsNone(m["pe_ttm"])
            self.assertIsNone(m["fcf"])
            self.assertEqual(m["pb"], 3)
        self.b["published"] = "2025-05-16"
        self.assertIsNone(self.run_cli()["pb"])

    def test_empty_and_incomplete(self):
        self.d.update(payments=[])
        self.assertEqual(self.run_cli()["dividend_yield"], 0)
        self.d.update(covered_from="2024-05-17")
        self.assertIsNone(self.run_cli()["dividend_yield"])

    def test_unknown_dividends_are_not_zero(self):
        for data in (None, {}, self.d | {"payments": None}, self.d | {"covered_to": "2025-05-14"}):
            with self.subTest(data=data):
                self.data["dividends"] = data
                self.assertIsNone(self.run_cli()["dividend_yield"])

    def test_duplicate_dividend_normalizes_units(self):
        paid = dict(date="2024-06-20", status="paid", amount=3, basis="per_10_shares")
        for duplicate in (paid, dict(paid, amount=0.3, basis="per_share")):
            with self.subTest(duplicate=duplicate):
                self.d["payments"] = [paid, duplicate]
                result = self.run_cli(details=True)
                self.assertTrue(any("重复派息" in w for w in result["warnings"]))
                self.assertEqual(result["metrics"]["pe_ttm"]["value"], 20)
                for key in ("dividend_yield", "dividend_per_share"):
                    self.assertIsNone(result["metrics"][key]["value"])
                    self.assertIn("重复派息", result["metrics"][key]["reason"])
        self.d["payments"] = [paid, dict(paid, date="2025-02-20"), dict(paid, status="declared")]
        self.assertEqual(self.run_cli()["dividend_yield"], 5)

    def test_leap_day(self):
        self.data["as_of"] = self.d["covered_to"] = "2024-02-29"
        self.d.update(
            covered_from="2023-03-01",
            payments=[dict(date="2023-03-01", status="paid", amount=1, basis="per_share")],
        )
        self.assertEqual(self.run_cli()["dividend_per_share"], 1)

    def test_invalid_dividend(self):
        for change in (
            dict(basis=None),
            dict(status="unknown"),
            dict(amount=-1),
            dict(date="2025-05-16"),
        ):
            self.data["dividends"] = self.d | dict(payments=[self.d["payments"][1] | change])
            self.assertIsNone(self.run_cli()["dividend_per_share"])

    def test_strict_json(self):
        for raw in ("[]", "{}{}", '{"a":NaN}', '{"x":1,"x":2}', '{"a":1e10000}'):
            self.run_cli(raw, invalid=True)
        for change in (
            dict(currency="USD"),
            dict(amount_unit="万元"),
            dict(price=True),
            dict(as_of="9999-01-01"),
            dict(shares=0.1),
            dict(ttm=self.t | {"sbc": 5}),
            dict(unexpected=True),
            dict(price="9"),
            dict(dividends={"payments": [{"oops": 1}]}),
        ):
            self.run_cli(json.dumps(self.data | change), invalid=True)


if __name__ == "__main__":
    unittest.main()
