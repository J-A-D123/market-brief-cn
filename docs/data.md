# 数据来源、复现与限制

仓库根目录下运行下列命令。Python 3.10 及以上，使用标准库。行情脚本需要 IANA 时区数据，部分 Windows 或精简系统可单独安装 `tzdata`。网络查询不依赖 AKShare、付费密钥或券商账户。

## 哪些内容来自哪里

| 功能 | 访问的服务 | 边界 |
|---|---|---|
| 行情 | `qt.gtimg.cn` | 可能延迟。保留报价来源更新时间和北京时间。复核证券代码、昨收与涨幅，冲突时跳过 |
| 历史走势 | `web.ifzq.gtimg.cn` | 沪深个股前复权日线，基准为沪深 300 价格指数。停牌或数据断档时不填补 |
| 估值与财报 | `datacenter-web.eastmoney.com`、`datacenter.eastmoney.com` | 不同数据表的更新日可能不同。按披露日与可得的修订日过滤 |
| 公告 | `www.cninfo.com.cn` | 查询证券目录和公告列表。根据一致的机构、证券、日期与公告 ID 生成 `static.cninfo.com.cn` 链接，不自动执行或下载附件 |
| 板块、资金、宏观、行业政策、港美股公司 | Codex 联网核验 | [原始信源与处理方法](../skills/market-brief-cn/references/markets.md)。单独运行脚本不会撰写新闻或解析 PDF |
| 复算、条件筛选 | 本机标准输入 | 不联网。请勿把密码、券商凭据或账户资料写入输入文件 |

## 实时与历史查询

```sh
D=skills/market-brief-cn/scripts
python3 "$D/quotes.py"
python3 "$D/quotes.py" --market CN --stocks 600519 000001
python3 "$D/quotes.py" --market HK
python3 "$D/quotes.py" --market US
python3 "$D/history.py" 600519 --sessions 20
python3 "$D/fundamentals.py" 600519 000858
python3 "$D/notices.py" 600519 --days 30 --pages 2
```

- 快照来源的更新时间可能与官方收盘时刻不同。盘前、午休、假期和早收市均需核对交易日历。港股有延迟。指数的单位是点。成交金额字段经两种金额单位交叉核对后才返回，不能直接当作全市场成交额。
- 历史表现可加 `--end YYYY-MM-DD`。默认北京时间 15:10 前不纳入当日日线。以基准最近 N+1 个有效收盘点计算 N 个区间，比较两个端点涨跌幅的差，单位为百分点。个股最大回撤为每日收盘除以截至当日窗口内最高收盘再减 1 的最小值，输出百分数，非正。前复权会随权益事件变化。
- 财报与估值可加 `--as-of YYYY-MM-DD`。日估值与财报各有时间字段。`_pct` 表示百分数，`_cny` 表示人民币元，`_x` 表示倍数。来源可能事后修订，日级过滤不能还原盘中信息集。只有最新值可核验时才将其视作当前数据。
- 公告可加 `--end YYYY-MM-DD`，日期范围含首尾。最多回看 370 个自然日，每次至多 3 页、每页 30 条。只提供可核验的标准 PDF 入口，需另读原文并查更正。只读查询会用 HTTP POST 提交搜索条件。查询无结果、缺页或服务报错时不要推断无公告。

## 组合使用

```sh
python3 skills/market-brief-cn/scripts/fundamentals.py 600519 000858 |
  python3 skills/market-brief-cn/scripts/screen.py --max-pe 30 --min-revenue-growth 10
```

筛选结果按输入顺序列出。`pass` 代表符合全部给定条件，`fail` 表示有条件未满足，`insufficient` 表示必要数据缺失、过旧或不适用。比较日期不一致时会提示。只检查用户要求的条件。阈值为示例，详见 [公司研究说明](../skills/market-brief-cn/references/research.md)。

离线估值的输入格式与财务查询结果不同。对照 [示例](../examples/valuation.json) 从原始报表提取完整滚动数据和分红记录，再运行 `value_check.py`。不完整的 12 个月派息记录应保留未知状态。仅当已经核对完整时间段且明确无派息时才传空数组。

## 出错时

每个脚本都支持 `--help`。先检查 JSON 中的 `errors`、`warnings`、`status` 和指标的 `reason`。退出码 0 仍可能是部分结果或空公告列表。请求无可用响应通常返回 1，输入不合法通常返回 2。不要把缺数转换成零。可在 Codex 中改查交易所与公司披露。

行情接口没有可用性承诺。只提交研究所需的代码、日期、页码等公开查询条件，服务提供方可以看到这些条件和网络地址。请遵守数据提供方的访问、许可和再分发要求。此工具用于研究，交易前应以交易所及正式披露为准。
