"""Run the same files and commands used by the README."""

import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "skills" / "market-brief-cn" / "scripts"


def run(script, payload, *args):
    proc = subprocess.run(
        [sys.executable, "-IB", str(SCRIPTS / script), *args],
        input=json.dumps(payload).encode(),
        capture_output=True,
        timeout=10,
        check=True,
    )
    return json.loads(proc.stdout)


def example(name):
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


class Examples(unittest.TestCase):
    def test_valuation(self):
        output = run("value_check.py", example("valuation.json"))
        self.assertEqual(
            {name: m["value"] for name, m in output["metrics"].items()},
            dict(
                market_cap=12000000,
                pe_ttm=15,
                ps_ttm=2.4,
                pb=2,
                dividend_per_share=0.3,
                dividend_yield=2.5,
                cash_conversion=75,
                sales_collection=110,
                fcf=-50000,
                rd_capitalization=25,
            ),
        )

    def test_screen(self):
        args = ("--max-pe", "30", "--min-revenue-growth", "10")
        data = example("screen.json")
        self.assertEqual(
            [x["status"] for x in run("screen.py", data, *args)["results"]],
            ["pass", "fail", "insufficient"],
        )
        data["results"][0]["valuation"]["update_date"] = "2025-06-01"
        self.assertEqual(run("screen.py", data, *args)["results"][0]["status"], "insufficient")

    def test_command_discovery(self):
        for script in SCRIPTS.glob("*.py"):
            with self.subTest(script=script.name):
                proc = subprocess.run(
                    [sys.executable, "-IB", str(script), "--help"], capture_output=True, timeout=10
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)
