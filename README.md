# Folio · 本地持仓与判断复核

这个版本在本机运行。使用合成价格估值、在同一组假设下比较两个方案，或用独立的虚构企业练习复核投资判断。页面不会连接券商、下载市场报价、发送模型请求或生成交易指令。五个代码只用于测试。**请勿用合成价格判断真实账户盈亏。**

## 启动

在本仓库的功能分支 `feat/folio-local-v1` 下，使用 Python 3.11 或 3.12。下面以 Windows PowerShell 为例。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m streamlit run app.py
```

macOS 和 Linux 使用 `.venv/bin/python` 替换上面的解释器路径。浏览器访问 http://127.0.0.1:8501 。在仓库根目录启动以加载本地绑定与关闭使用统计的配置。数据处于当前浏览器会话中。刷新或断开连接可能丢失输入，请及时下载。下载到本地的文件包含原始数量和成本，应按私人记录保管。

## 三分钟点验

1. 选择「使用示例持仓」，核对数量和合成单价，再「确认并计算」。总市值 100,000 美元，持仓成本 95,000，浮盈 5,000，按成本计约 5.26%。前三大权重合计 75%。从「导出 JSON」下载，可展开行核对数量与单位成本。
2. 进入「情景试算」并「加载示例假设」。B 将 NVDA 的 6,000 美元市值转至 QQQ。在同一组假设下，期末值从 89,800 变成 90,400。少损失 600，源自 NVDA 贡献 +1,500、QQQ 贡献 −900。把转移金额改成 0，再比较应当相同。两种方案都是静态假设，不含费用、交易执行和预测概率。
3. 在「我的持仓」点「更换价格快照」，选「缺 BND 价格」，确认后 85,000 只是已定价的四项小计。没有完整市值、权重和完整盈亏。导入 `fixtures/positions_missing_bnd_cost.csv` 并使用完整价格，则总市值可计算，已知成本仅 79,700。未填写与真实零成本不同。
4. 在空白首页点「切换至虚构企业演示」，或从已估值页面进入「投资日志」。用默认规则在 2026-10-20 12:03 UTC 保存判断，推进到 12:05，虚构企业毛利率由上期 42% 变为初稿 38%。次日 09:10 更正为 41%。检查原文、判断触发记录与只读回看，尝试下载并重新导入日志。演示时钟仅前进，回看不允许写入。系统重算导入事件及版本，不证明文件真实性。DEMO-A 与前面的五项持仓无关联。

## 数据与边界

CSV 为 UTF-8，字段见 `fixtures/positions_demo.csv`，US / USD，每项一行，仅覆盖 SPY、QQQ、GLD、BND 和 NVDA。数量必须为正，单位成本可空。所有价格来自 `fixtures/` 的合成快照。界面按分和两位百分比展示，权威计算在 `folio/valuation.py` 和 `folio/scenario.py` 中使用 Decimal。JSON 金额和比率是十进制字符串，未知为 null。没有交易流水，因此浮盈率无法代表实际历史收益。ETF 穿透、实时数据及自动提醒尚未接入。

场景与事件各自按需导入。启动前设环境变量 `FOLIO_SCENARIOS=0` 可关闭试算，`FOLIO_EVENTS=0` 可关闭虚构企业演示，`FOLIO_JOURNAL=0` 则只展示事件事实。任一模块关闭均可独立使用估值。日志回放及校验在 `folio/journal.py`，可见事实在 `folio/events.py`。

## 开发验收

在隔离环境安装 `python -m pip install -r requirements-dev.txt` 和 `python -m playwright install chromium`。用 `python -m pytest -q` 跑核心与日志测试。全流程在以下环境中打开浏览器测试。

```powershell
$env:FOLIO_E2E="1"
$env:FOLIO_EVENT_E2E="1"
python -m pytest -q
```

已安装的 Chromium 可通过 `FOLIO_CHROMIUM` 指定。可选 `FOLIO_OUTPUT` 指向仓库外的空目录，用于保存合成场景截图及真实下载文件。浏览器测试使用临时服务、桌面和手机宽度。统计与复用仍需人工试用。
