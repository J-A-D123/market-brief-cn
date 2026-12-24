"""Offline checks for scripts/history.py."""

import contextlib
import io
import json
import sys
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills" / "market-brief-cn" / "scripts"))
import history as h

NOW = datetime(2024, 3, 8, 15, 10, tzinfo=h.CN)
STOCK = "sh600519"


def payload(symbol, prices, field=None):
    field = field or ("day" if symbol == h.INDEX else "qfqday")
    rows = [
        [f"2024-03-{day:02}", "9", str(price), "150", "1", "10"]
        for day, price in enumerate(prices, 4)
        if price is not None
    ]
    return {"code": 0, "data": {symbol: {field: rows}}}


class TestHistory(unittest.TestCase):
    def setUp(self):
        self.stock = payload(STOCK, [1, 10, 15, 9, 12])
        self.index = payload(h.INDEX, [1, 100, 99, 110, 105])

    def lookup(self, now=NOW, end=NOW.date(), sessions=3):
        with patch.object(h, "fetch", side_effect=[self.stock, self.index]) as fetch:
            result = h.lookup(STOCK, end, sessions, now)
        self.assertEqual(
            [call.args[0] for call in fetch.call_args_list],
            list(result["urls"].values())[: fetch.call_count],
        )
        return result

    def test_same_dates_and_peak_before_trough(self):
        result = self.lookup()
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["start_date"], "2024-03-05")
        self.assertEqual(result["end_date"], "2024-03-08")
        self.assertEqual(result["stock_return_pct"], 20)
        self.assertEqual(result["benchmark_return_pct"], 5)
        self.assertEqual(result["excess_return_pp"], 15)
        self.assertEqual(result["max_drawdown_pct"], -40)
        self.assertEqual(h.metrics([1, 2, 3]), (200, 0))
        self.assertIn("sh000300,day,", result["urls"][h.INDEX])

    def test_cutoff_and_unfinished_day(self):
        for result in (self.lookup(now=NOW.replace(minute=9)), self.lookup(end=date(2024, 3, 7))):
            self.assertEqual(result["end_date"], "2024-03-07")
            self.assertEqual(result["stock_return_pct"], 800)
            self.assertIn(",2024-03-07,", result["urls"][STOCK])

    def test_staleness(self):
        weekend = datetime(2024, 3, 10, 16, tzinfo=h.CN)
        result = self.lookup(weekend, weekend.date())
        self.assertEqual(result["status"], "ok")
        self.assertTrue(result["warnings"])
        late = weekend.replace(day=18)
        self.assertEqual(self.lookup(late, late.date())["status"], "insufficient")

    def test_gap_cannot_be_replaced_by_earlier_close(self):
        self.stock = payload(STOCK, [1, 10, None, 9, 12])
        result = self.lookup()
        self.assertEqual(result["missing_dates"], ["2024-03-06"])
        self.assertNotIn("stock_return_pct", result)
        self.stock = payload(STOCK, [1, 10, 15, 9, 12])
        self.index = payload(h.INDEX, [1, 100, None, 110, 105])
        self.assertEqual(self.lookup()["status"], "insufficient")
        self.assertEqual(self.lookup(sessions=4)["status"], "insufficient")

    def test_adjustment_fields_required(self):
        self.stock = payload(STOCK, [1] * 5, "day")
        self.assertIn("qfqday", self.lookup()["error"])
        self.stock = payload(STOCK, [1] * 5)
        self.index = payload(h.INDEX, [1] * 5, "qfqday")
        self.assertIn("day", self.lookup()["error"])

    def test_bad_rows(self):
        rows = self.stock["data"][STOCK]["qfqday"]
        for column, value in [
            (0, rows[-2][0]),
            (2, None),
            (2, True),
            (2, "NaN"),
            (2, 0),
            (2, "-1"),
            (5, 0),
            (5, "Infinity"),
        ]:
            with self.subTest(value=value):
                original = rows[-1][column]
                rows[-1][column] = value
                self.assertEqual(self.lookup()["status"], "insufficient")
                rows[-1][column] = original

    def test_codes_and_cli_validation(self):
        self.assertEqual(h.ticker("000001"), "sz000001")
        self.assertEqual(h.ticker("688001"), "sh688001")
        for argv in (
            ["920001"],
            ["sh600519"],
            ["600519", "--sessions", "0"],
            ["600519", "--end", "9999-12-31"],
            ["600519", "--end", "20240304"],
        ):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                h.main(argv)

    def test_cli_failure(self):
        output = io.StringIO()
        with patch.object(h, "fetch", side_effect=TimeoutError), contextlib.redirect_stdout(output):
            self.assertEqual(h.main(["600519"]), 1)
        result = json.loads(output.getvalue())
        self.assertEqual(result["sessions"], 20)
        self.assertEqual(result["status"], "insufficient")
        self.assertIn("TimeoutError", result["error"])


if __name__ == "__main__":
    unittest.main()
