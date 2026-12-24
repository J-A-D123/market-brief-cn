![Market Brief CN · China A-shares, Hong Kong and US markets](docs/cover.svg)

[简体中文](README.md) · English · [Example](examples/brief.md) · [Sources and limits](docs/data.md) · [MIT](LICENSE)

# Market Brief CN

A Chinese-first Codex skill for equity research. Compare mainland China, Hong Kong and US market sessions, verify company disclosures, and check whether earnings translate into cash. Each price carries its source time. Financial reports carry separate period and disclosure dates.

**Python 3.10+ · Standard library · No data API key · Read-only**

## Install

Ask Codex to install the skill from this repository.

```text
Install skills/market-brief-cn from https://github.com/J-A-D123/market-brief-cn in Codex.
```

Or copy the skill into your Codex skills directory on macOS or Linux. The command stops if the target already exists.

```sh
git clone https://github.com/J-A-D123/market-brief-cn.git
cd market-brief-cn
dest="${CODEX_HOME:-$HOME/.codex}/skills/market-brief-cn"
mkdir -p "$(dirname "$dest")" && mkdir "$dest" && cp -R skills/market-brief-cn/. "$dest/"
```

Start a new conversation. If the skill is missing, restart Codex. Live quotes need the system IANA time zone database. Web research and the four online commands require network access.

## Try it in Codex

> $market-brief-cn Write today's market brief in English. Focus on A-share breadth, turnover and sector leadership. Include the latest confirmed Hong Kong and US sessions. Link primary sources and separate evidence from hypotheses.

> $market-brief-cn Check the latest order announcement for this company. Did the news become public before the price move? What do we know about delivery, revenue recognition and cash collection?

## Reproduce the examples offline

From the repository root, use the synthetic fixtures to verify the calculator and filter.

```sh
python3 skills/market-brief-cn/scripts/value_check.py < examples/valuation.json
python3 skills/market-brief-cn/scripts/screen.py --max-pe 30 --min-revenue-growth 10 < examples/screen.json
python3 -B -m unittest discover -s tests -v
```

The first example yields a trailing P/E of 15×, a paid dividend yield of 2.5% and simplified free cash flow of −CNY 50,000. A proposed dividend is excluded. The second example produces `pass`, `fail` and `insufficient` in that order.

## Coverage

| Command | Scope |
|---|---|
| `quotes.py` | 13 cash indices across the three markets, plus optional mainland stocks |
| `notices.py` | A-share announcements matched to issuer IDs and original CNINFO PDFs |
| `fundamentals.py` | Daily valuation multiples and up to five A-share reporting periods |
| `history.py` | Shanghai and Shenzhen adjusted closes against the CSI 300 price index |
| `screen.py` | Offline, user-defined filters with an explicit insufficient-data outcome |
| `value_check.py` | Offline valuation, cash conversion, R&D capitalization and dividends |

Scripts return JSON. Codex uses web research to verify news, policy releases, filings and trading calendars. Chinese company-level data tools cover A-shares. Scripts do not place trades, access brokerage accounts or create scheduled jobs. Data may be delayed or revised. Historical cutoffs cannot fully reconstruct what was visible at a past instant.

The [MIT license](LICENSE) applies to this repository. Third-party data remains subject to its providers’ terms. For research use only.
