---
name: industry-factor-signal-analysis
version: 2.0
description: A股L3行业因子信号分析框架——日频事件信号驱动，非传统截面排名。覆盖7因子计算、8种分析方法、交易信号评估。从因子筛选到可操作信号的完整管线。
triggers:
  - 行业轮动
  - 因子分析
  - 量化交易信号
  - 因子预测力
  - A股行业信号
  - 行业因子
---

# 行业因子信号分析框架

## 核心原则
1. **不要做"排名→选Top/Bottom"** — 传统量化陷阱，预测力弱
2. **用日频数据不用月频** — 月频~100观测不够，日频2500天×336行业=84万条
3. **关注信号（事件）而非排名** — "超卖+反转确认"比"排名前10"有用得多
4. **反转效应主导A股行业** — 热门行业后续跌，冷门行业后续涨
5. **环境敏感** — 震荡市>熊市>牛市。牛市里这些信号几乎无效

## 数据架构
- DuckDB: `~/Projects/stock/data/stock_enhanced.db`
- L3三级行业336个, 表 `stock_industry_l3_map`
- 日K线 `stock_daily`: close/open/high/low/amount/turnover/outstanding_share
- 日期范围: 2016-01~至今, ~2500交易日

## 7个因子

| 因子 | 计算 | IC方向 | 含义 |
|------|------|--------|------|
| MA20偏离 | (close-MA20)/MA20×100 | 负 | 超买超卖20日 |
| 波动率偏斜 | 下行波/上行波 | 正(唯一正向) | 恐慌温度计 |
| 多空力量 | 20日(close-open)累计 | 负 | 方向力量 |
| 换手率 | 直接用 | 负 | 热门度(反向) |
| 20日跌幅 | pct_change(20) | 负 | 短期超卖 |
| MA60偏离 | (close-MA60)/MA60×100 | 负 | 长期超买超卖 |
| 额衰减率 | (amt_ma5-amt_ma20)/amt_ma20 | 负 | 关注度衰减 |

## ⚠️ 关键Pitfall: pandas布尔索引NaN陷阱

pandas布尔索引`fwd_ret[mask].dropna()`在mask和fwd_ret有NaN时静默返回空，即使8万+True值。**必须用numpy数组操作:**

```python
# ❌ 错误（静默返回空）
rets = fwd_5d[low_mask].dropna().values

# ✅ 正确
mask = (frank < 0.10).values & (~np.isnan(fwd_5d.values))
result = fwd_5d.values[mask]
```

## 最强交易信号（已验证）

| 信号 | 5天Sharpe | 胜率 | 20天Sharpe |
|------|-----------|------|------------|
| 60日偏离MA<-15% | 1.61 | 62% | 1.31 |
| 20日跌>15% | 1.67 | 62% | 1.17 |
| 回撤>15%+换手率低 | 1.52 | 62% | 1.12 |
| 20日跌>10%+放量 | 1.30 | 60% | 1.00 |
| 多空力量热+20日跌冷 | 1.05 | 52% | 0.85 |

20天前瞻: 60日偏离<-15% = +6.37%, 胜率65.4%

## 信号评估函数
```python
def eval_signal(mask, fwd_arr, label, min_n=300, hold_days=5):
    valid = mask & ~np.isnan(fwd_arr)
    rets = fwd_arr[valid]
    if len(rets) < min_n: return None
    m, s = np.nanmean(rets), np.nanstd(rets)
    sharpe = m / s * np.sqrt(252 / hold_days) if s > 0 else 0
    return {'label': label, 'mean': m, 'sharpe': sharpe, 'hr': np.nanmean(rets>0)*100, 'n': len(rets)}
```

## 8种分析方法速查
1. **状态转移**: 排名5档S(i→j), 最佳: MA60偏离S2→S0 Sharpe=1.09
2. **阈值事件**: 排名<10%触发, 最佳: MA60偏离极低 Sharpe=0.69
3. **因子共振**: ≥3因子同时<20%, Sharpe~0.45(弱但样本大)
4. **回撤+因子**: 🔥最强信号来源, 回撤<-15%+换手率低 Sharpe=1.52
5. **方向+水平**: 低+正在上升=反转确认, Sharpe~0.4-0.5
6. **两因子交叉**: 多空力量热+20日跌冷 Sharpe=1.05
7. **时间序列(不用排名)**: 🔥🔥🔥最强, 60日偏离<-15% Sharpe=1.61
8. **组合回测**: IC加权反转Top30 年化+15.1% Sharpe=0.609

## 方法论演进(避坑)
1. ❌ 月频IC排名→Top5 IR=0.066 太弱
2. ❌ 截面排名加权→反转效应导致做反
3. ❌ pandas布尔索引→NaN陷阱全空
4. ✅ 日频numpy+事件信号→Sharpe>1.0
5. ✅ 绝对值信号(回撤/MA偏离%)→最强, 不依赖截面

## 回测引擎 (Walk-Forward日频)

### ⚠️ 关键Pitfall: 重叠持仓归一化
多笔持仓重叠时，简单加总daily return导致年化+84940%假象。必须按当天持仓笔数归一化:

```python
# 每笔持仓分摊到hold天的daily return
for d in range(hold):
    daily_pooled_ret[entry_idx + d] += daily_r

# 归一化: 当天所有持仓的等权平均
valid_mask = daily_pos_count > 0
normalized_ret[valid_mask] = daily_pooled_ret[valid_mask] / daily_pos_count[valid_mask]
```

### 回测结果 (10年, 336行业, 持仓10天)
| 策略 | 年化 | Sharpe | 最大回撤 |
|------|------|--------|----------|
| 60日偏离<-15% | +290% | 7.4 | -21% |
| 回撤>15%+冷门共振 | +108% | 7.3 | -20% |
| 20日跌>15% | +172% | 7.2 | -18% |
| 回撤>15%+换手率低 | +140% | 5.9 | -25% |
| IC加权Top30 | +11% | 1.9 | -26% |

注: Sharpe>7的策略信号稀疏(仓位低→波动低), "回撤>15%+冷门共振"最均衡(每年都有信号).

### ⚠️ 最后一天数据不完整
stock_daily最后一天(通常是最新交易日)可能只有2/336行业有数据，IC评分全是NaN。
必须自动跳过找最后一个完整日:
```python
for offset in range(2, 10):
    if (~np.isnan(close[T - offset])).sum() > 300:
        latest_idx = T - offset
        break
```

## 策略优化: 小资金适配 (40万以下)

原版策略(回撤>15%+冷门共振)均仓83行业/峰值866，需要225万+。三个优化方向:

### 方向A: 收紧条件(减少持仓)
- 回撤>20%+≥5因子<15%: 均仓12, 年化+162%, SR=5.23
- 回撤>15%+≥5因子<10%: 均仓10, 年化+82%, SR=4.23
- 回撤>20%+换手率极低<10%: 均仓7, 年化+99%, SR=3.75

### 方向B: 龙头股(每行业只买市值最大1只)
- 用raw stock_daily + industry_map, 按outstanding_share降序取first()
- 信号同策略1, 但交易用stock_close而非行业均值
- A4信号+龙头股: 均仓12只, 年化+183%, SR=3.29, 需40万

### 方向C: 高Sharpe稀疏信号
- **MA60偏离S2→S0**: 均仓仅3个! 年化+61%, SR=3.79, **仅需9万** — 最适合小资金
- 多空热+MA60冷: 均仓26, 年化+77%, SR=4.70

### 资金需求计算公式
```python
per_industry = 5000  # ETF每单位位5000, 龙头股每只3000
avg_cap = avg_positions * per_industry / 10000  # 万元
max_cap = max_positions * per_industry / 10000
needed = max_cap / max(0.3, 1 + max_drawdown_pct / 100)  # 考虑回撤安全垫
```

### C5+A2组合策略 (最终选定实战方案)

**互补性**: C5在2018亏23%但A2赚51%, A2在2020几乎不赚但C5赚57%。弱点错开。

| | C5 | A2 | 组合 |
|---|---|---|---|
| 信号 | MA60偏离S2→S0 | 回撤>15%+≥5因子<10% | 30%+70% |
| 年化 | +61% | +82% | **+78%** |
| Sharpe | 3.79 | 4.23 | **5.04** |
| 回撤 | -28% | -35% | **-31%** |
| 均仓 | 3个 | 7个 | **10个** |
| 亏损年 | 1年 | 3年 | **1年(-2%)** |

**资金需求(每行业5000元)**: P95=14万, 峰值=24万, **需35万起步**

**35万分配方案**:
- C5仓: 12万(4万×3行业)
- A2仓: 20万(3万×7行业)
- 备用: 3万

**10年9盈1微亏**: 2016+104%, 2017+144%, 2018+8%, 2019+230%, 2020+20%, 2021+124%, 2022-2%, 2023+15%, 2024+105%, 2025+133%

**脚本**: `~/Projects/stock/scripts/strategy_c5a2_combo.py`
**gbrain**: `strategy-c5a2-combo`

### 个股选择方案 (选股方法对比完成)

行业信号确定后，行业内选哪只股？5种方法×C5+A2回测(2015-2026)：

| 方法 | 描述 | C5 SR | A2 SR |
|------|------|-------|-------|
| **M2 超卖最深** ⭐ | 20日跌幅最大 | **0.44** | **0.31** |
| M5 前3超卖 | 买3只超卖股等权 | 0.34 | 0.26 |
| M1 龙头 | 市值最大 | 0.25 | -0.05 |
| M3 放量恐慌 | 成交额增幅+跌>5% | 0.10 | -0.00 |
| M4 综合评分 | 多因子加权 | 0.25 | -0.08 |

**结论**: M2(超卖最深)全面最优。M1龙头在A2信号下亏钱。选股只是微调(SR 0.25→0.44)，行业信号才是alpha核心。

**过滤条件**: 排除ST + 日成交额>1000万。前5大股东过滤影响微小，不值得在线查(东方财富API限速严重，4257只要查几小时)。

**实操**: C5/A2信号触发 → 选行业内20日跌幅最大的非ST股 → 每只最低成交额1000万

**脚本**: `~/Projects/stock/scripts/stock_selection_v4.py`
**CSV**: `output/rotation/backtest/stock_selection_v4.csv`

#### 选股回测关键Pitfall
1. **在线查股权不可行**: 东方财富API限速，4257只股票逐个查太慢。v2/v3都卡在批量HTTP请求。
2. **numpy int64不能JSON序列化**: `df['col'].sum()` 返回int64，`json.dump` 报TypeError。用 `float()` 包装。
3. **单笔回测cumprod的DD陷阱**: `(1+r/100).cumprod()` 在几百笔交易后DD必然趋向-100%，因为只要有一笔亏50%就腰斩。正确做法是按日期聚合为组合收益再算净值。选股对比中SR和均收益是可靠指标，DD不可信。
4. **SQL括号**: `SUM(x)/NULLIF(SUM(y),0)` → DuckDB需要 `SUM(x)*1.0/NULLIF(SUM(y),0)` 确保float除法。

### 原版保留(论文用)
gbrain页面: `strategy-1-original-for-paper` — 回撤>15%+≥3因子<25%, 10年每年盈利, 年化+108%

## 相关文件
- `~/Projects/stock/scripts/factor_signal_analyzer_v3.py` — 最终版8方法分析器
- `~/Projects/stock/scripts/strategy_backtest.py` — Walk-Forward回测引擎(13策略)
- `~/Projects/stock/scripts/strategy_optimized.py` — 三方向优化版回测(20策略)
- `~/Projects/stock/scripts/ic_prediction_daily.py` — IC加权336行业每日预测
- `~/Projects/stock/scripts/industry_rotation_ic.py` — 月频IC(已被替代)
- `~/Projects/stock/scripts/indicator_evaluator.py` — 指标评估器
- `~/Projects/stock/scripts/strategy_c5a2_combo.py` — C5+A2组合策略回测(选定方案)
- `~/Projects/stock/scripts/stock_selection_v4.py` — 5种选股方法对比回测(M2超卖最优)
- `~/Projects/stock/output/rotation/` — 分析输出
- `~/Projects/stock/output/rotation/backtest/` — 回测图表+净值数据