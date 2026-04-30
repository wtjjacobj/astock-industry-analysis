# astock-industry-analysis v2

行业发现 → 个股选择 → 组合配置 — 三层结构的 A 股量化策略框架。

## 1. 与 v1 的核心差异

| 模块 | v1 | v2 |
|------|----|----|
| 信号 | C5 (S2→S0 离散桶) + A2 (回撤>15% & ≥5因子<10%) | 连续 z-score / 横截面 rank 综合分 |
| 选股 | M2：行业内挑 20 日跌幅最深 (单因子) | 60% 反转 + 40% 质量，外加 6 类风险负面过滤 |
| 配置 | 信号触发即开仓，等权 | softmax 行业权重 + 行业内分数加权 + L1 限额 + 单股 capping |
| 回测 | 日均化伪净值 (`daily_pooled / daily_count`) | 真实"现金 + 持仓股票"账户模拟 |
| 入场价 | 信号日 close（look-ahead 隐患） | 次日 open |
| 成本 | 0 | 双边 0.13%（佣金 + 印花税 + 过户 + 滑点） |
| 退出 | 固定持仓 10 天 | 止损 -8% / 持仓到期 / 信号衰退 三选一 |
| 大盘环境 | 无 | regime filter (HS300 vs MA250 + 斜率) → 缩放仓位 |
| Out-of-sample | 无 | 默认留最后 2 年 (2024-04-30 起) 不参与调参 |

## 2. 目录结构

```
astock_v2/
├── config.py                # 全局参数（路径/阈值/权重）
├── data/
│   └── loader.py            # PIT 安全数据加载
├── signals/
│   ├── industry_scorer.py   # 行业连续打分（A 反转 + C 动量）
│   └── regime_filter.py     # 大盘环境
├── selection/
│   └── stock_selector.py    # 60/40 多因子选股 + 风险过滤
├── portfolio/
│   ├── allocator.py         # 目标仓位生成
│   └── risk_manager.py      # 个股风控（止损/到期）
├── backtest/
│   ├── engine.py            # 现金账户级回测引擎
│   └── analytics.py         # 业绩指标 + 画图
├── live/
│   └── daily_signal.py      # 每日实盘信号生成
├── run_backtest.py          # 回测主入口
└── README.md
```

## 3. 三层架构

```
┌────────────────────────────────────────────────┐
│ 第 1 层  行业发现                              │
│  - A 反转分: dd_strength (40%) + cold (40%)    │
│              + skew (20%)                      │
│  - C 动量分: 冷区单日 z-score 上跳 (50%)       │
│              + 5日反弹分位 (30%) + 量能 (20%)  │
│  - blend = 0.7*A + 0.3*C  ∈ [0,1]              │
│  - 加 regime + L1 限额 → Top K 行业            │
└────────────────────────────────────────────────┘
                  ↓
┌────────────────────────────────────────────────┐
│ 第 2 层  个股选择 (反转主导)                   │
│  反转因子组 (60%):                             │
│    - 20日反转 (30%) + 5日反弹 (15%)            │
│      + 离60日高距离 (15%)                      │
│  质量因子组 (40%):                             │
│    - ROE / 负债率 / 商誉率 / 净利率 各 10%     │
│  风险负面过滤 (硬剔除):                        │
│    ST / 停牌 / 业绩预亏 / 质押>30% /           │
│    商誉率>50% / 20日跌>40% / 解禁压力          │
│  → 行业内 Top 3                                │
└────────────────────────────────────────────────┘
                  ↓
┌────────────────────────────────────────────────┐
│ 第 3 层  组合配置                              │
│  - softmax 行业权重 (温度 5)                   │
│  - 行业内 softmax 个股权重                     │
│  - 总仓位 = MAX_POSITIONS × regime_scale       │
│  - 单股 capping ≤ 12%                          │
│  - L1 限额 ≤ 3 个/L1                           │
│  - 单股止损 -8% / 持仓到期 10 天               │
└────────────────────────────────────────────────┘
```

## 4. 默认参数（在 config.py 调）

```python
INITIAL_CAPITAL  = 400_000      # 40 万
TARGET_POSITIONS = 10           # 8-12 仓
MAX_PER_L1       = 3            # 单一级行业最多 3 个
MAX_WEIGHT       = 0.12         # 单股 12% 上限
HOLD_DAYS        = 10
STOPLOSS_PCT     = -0.08
COMMISSION       = 0.00025
STAMP_TAX        = 0.0005
SLIPPAGE         = 0.001
BACKTEST_START   = "2017-01-01"
OOS_START        = "2024-04-30" # 留最后 2 年样本外
```

## 5. 跑回测

```bash
# 默认参数（30-50万 / 反转主导 / 2017-2024 调参 / 2024-now 验证）
python -m astock_v2.run_backtest

# 指定参数
python -m astock_v2.run_backtest \
    --start 2017-01-01 \
    --oos   2024-04-30 \
    --capital 400000 \
    --rebalance 5
```

输出（写入 `~/Projects/stock/output/v2/`）：

```
nav.csv         — 每日净值
trades.csv      — 交易明细 (含费用)
equity.png      — 净值/回撤/持仓数 三图
```

业绩报告示例（控制台输出）：

```
              年化%  波动%  Sharpe  Sortino  回撤%  Calmar  日胜率%  最长水下  天数
period
全程           xx.x   xx.x    x.xx     x.xx  -xx.x    x.xx    xx.x       xxx  xxxx
样本内 (~..)   xx.x   xx.x    x.xx     x.xx  -xx.x    x.xx    xx.x       xxx  xxxx
样本外 (..~)   xx.x   xx.x    x.xx     x.xx  -xx.x    x.xx    xx.x       xxx  xxxx
```

## 6. 跑实盘日线信号

```bash
python -m astock_v2.live.daily_signal --capital 400000
```

会打印：
- 当日 Top 行业（带 A 反转分 / C 动量分 / 综合分 / L1）
- 每行业 Top 3 候选股（带反转分 / 质量分 / 20 日跌幅）
- 推荐目标仓位（金额 / 股数）
- 当前 regime 系数（决定整体激进度）

## 7. 数据需求

最低需要的表（DuckDB）：

```sql
stock_daily(date, code, open, close, high, low, amount, turnover, outstanding_share)
stock_industry_l3_map(code, industry_name)
stock_info(code, name)
```

可选（缺则自动降级，仅反转因子参与打分）：

```sql
stock_industry_l1_map(code, industry_name)        — L1 去相关
stock_index_daily(date, code, close)              — regime filter
stock_financial_quarterly(code, report_date,
    roe_ttm, debt_ratio, op_margin, goodwill_ratio) — 质量因子
stock_profit_forecast(code, announce_date,
    forecast_type)                                — 业绩预亏过滤
```

`holder.db (sqlite)`：

```sql
stock_top5_holder(code, report_date, top5_ratio)  — 大股东集中度
```

## 8. 已知限制 & 后续改进方向

- **行业映射 PIT 缺失**：`stock_industry_l3_map` 当前是快照表，建议加 `valid_from/valid_to` 列；
  否则早年的行业归属会与当时实际不符。`loader.py` 会发警告。
- **质押 / 商誉 PIT**：当前用最新快照；如有历史季度面板，请改写 `_build_exclusion_set()`。
- **退市股**：`stock_daily` 通常不含已退市，存在轻微生存者偏差。
  对 30 跌停股的过滤已经把"地雷股"绝大部分清掉，但仍要警惕。
- **rebalance 频率**：当前 5 个交易日，可调 1（日频，换手高）或 10（双周，换手低）。
- **加仓/减仓**：v2 只做"开新+清旧"，未来可加"目标持仓 → 实际持仓"的精细 rebalance。

## 9. 与 v1 的迁移建议

v1 的可视化模块（crab/ranking/quadrant/heatmap/radar/treemap）保持不变，
v2 只替换了 `signals/` 和 `strategy/` 两个核心目录的逻辑。

直接把 `astock_v2/` 拷到你原仓库的根目录即可。原 v1 不动。
