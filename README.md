![Market Brief CN · A 股、港股与美股研究工具](docs/cover.svg)

简体中文 · [English](README.en.md) · [示例报告](examples/brief.md) · [数据与限制](docs/data.md) · [MIT](LICENSE)

# 三地股市复盘与估值

一个以 **A 股** 为主的 Codex Skill。把行情、公告原文和财报数字放到同一条时间线上，帮你看清今天谁在涨、消息何时公开、利润有没有变成现金。

**Python 3.10+　·　仅用标准库　·　无需行情 API Key　·　只读查询**

## 在 Codex 里使用

把下面这句话发给 Codex。安装时只需要 [技能目录](skills/market-brief-cn)，仓库里的测试和示例可以留在仓库。

```text
请从 https://github.com/J-A-D123/market-brief-cn 安装 skills/market-brief-cn 到我的 Codex。
```

也可在 macOS 或 Linux 上手动安装。目标已有同名目录时命令会保留原目录。

```sh
git clone https://github.com/J-A-D123/market-brief-cn.git
cd market-brief-cn
dest="${CODEX_HOME:-$HOME/.codex}/skills/market-brief-cn"
mkdir -p "$(dirname "$dest")" && mkdir "$dest" && cp -R skills/market-brief-cn/. "$dest/"
```

在新对话中输入 `$market-brief-cn`。如果没有显示，重新打开 Codex。系统需要 IANA 时区数据。联网查询和新闻核验需要相应的网络权限。

## 可以直接问

**收盘复盘**

> $market-brief-cn 今天三地市场怎么走？A 股详细一点。比较涨跌家数、成交额和板块轮动，列出两条可能影响行情的新闻，附上原文和发布时点。

**公告核验**

> $market-brief-cn 帮我核实这笔订单。区分框架协议和生效订单，查交付周期、含税口径、最新更正和回款风险。能否解释今天盘中的异动？

**科技股研究**

> $market-brief-cn 对比我给的两家芯片公司的收入增速、研发资本化、现金转化和滚动估值。找出一个能推翻当前判断的财报指标。

**条件筛选**

> $market-brief-cn 在我这组 A 股代码中筛选滚动市盈率不超过 30 倍、最新报告期营收同比至少 10% 的公司。列出不满足条件的原因和缺失数据。

## 不联网也能试

以下命令均从仓库根目录运行。两个输入文件都是虚构样本。

```sh
python3 skills/market-brief-cn/scripts/value_check.py < examples/valuation.json
python3 skills/market-brief-cn/scripts/screen.py --max-pe 30 --min-revenue-growth 10 < examples/screen.json
```

| 你要核实的事 | 样本中的证据 | 结果 |
|---|---|---:|
| 每 10 股派 3 元，股价 12 元，另有每 10 股派 9 元的预案 | 只计已支付的 0.30 元/股 | **股息率 2.50%** |
| 利润 80 万元，经营现金净额 60 万元 | 经营现金净额 ÷ 合并净利润 | **净现比 75%** |
| 资本开支 65 万元 | 60 万元 − 65 万元 | **简化自由现金流 −5 万元** |
| 只有收入增长数据，缺少滚动市盈率 | 缺少必要条件 | **资料不足** |

[查看完整推导和下一步核验问题](examples/brief.md)

## 六个可独立运行的工具

| 脚本 | 作用 | 请求来源 |
|---|---|---|
| [quotes.py](skills/market-brief-cn/scripts/quotes.py) | 三地 13 个指数快照，可加查沪深京个股 | 腾讯财经 |
| [notices.py](skills/market-brief-cn/scripts/notices.py) | 按代码核对机构编号、公告日期和 PDF 原文地址 | 巨潮资讯 |
| [fundamentals.py](skills/market-brief-cn/scripts/fundamentals.py) | A 股日估值和最近五个可用报告期，支持历史截止日 | 东方财富 |
| [history.py](skills/market-brief-cn/scripts/history.py) | 比较沪深个股与沪深 300 的同期涨跌幅和个股最大回撤 | 腾讯财经 |
| [screen.py](skills/market-brief-cn/scripts/screen.py) | 对用户给定的样本做多条件筛选 | 离线 |
| [value_check.py](skills/market-brief-cn/scripts/value_check.py) | 复算估值、现金转化、研发资本化和股息率 | 离线 |

脚本输出 JSON。Codex 负责结合[市场核验流程](skills/market-brief-cn/references/markets.md)和[公司研究方法](skills/market-brief-cn/references/research.md)查阅新闻、政策与报告正文。港美股支持指数对照与联网研究，结构化公司数据工具聚焦 A 股。

## 参与改进

```sh
python3 -B -m unittest discover -s tests -v
```

测试使用模拟响应，可以离线运行。欢迎提交能复现日期错位、单位误读或来源变化的最小样本。请移除账户信息、持仓和凭据，避免上传未获授权的行情原文。

公开接口可能延迟、限流或变更。研究结论应结合原始披露核对。工具不连接券商、不下单、不默认推送。MIT 许可覆盖本仓库代码和文档，第三方数据受各自条款约束。
