---
name: industry-rank-explorer
description: 行业排名指标探索+量化评估体系。两个脚本：(1)rank_explorer_v2.py批量生成16指标K线实验图；(2)indicator_evaluator.py量化评估各指标的同步性/领先性/趋势预测力/综合得分。触发：排名探索、指标评估、indicator eval、实验图。
triggers: [排名探索, 指标对比, 指标评估, rank explorer, indicator evaluator, 实验图]
tags: [industry, rank, explorer, evaluator, chart, duckdb]
---

# 行业排名指标探索与量化评估

## 两个核心脚本

| 脚本 | 路径 | 用途 |
|------|------|------|
| rank_explorer_v2.py | `~/Projects/stock/scripts/rank_explorer_v2.py` | 生成16张K线+单指标排名实验图 |
| indicator_evaluator.py | `~/Projects/stock/scripts/indicator_evaluator.py` | 量化评估各指标的预测力并排名 |

## 用法

```bash
cd ~/Projects/stock

# 生成实验图（可视化）
python3 scripts/rank_explorer_v2.py <行业名> [1y/2y/5y]
python3 scripts/rank_explorer_v2.py 电力 1y      # 16张实验图

# 量化评估（数值）
python3 scripts/indicator_evaluator.py <行业名>
python3 scripts/indicator_evaluator.py 电力       # 输出综合评分表
```

## 16个指标清单

| # | 指标 | 颜色 | 计算方法 |
|---|------|------|----------|
| 1 | 成交额 | #F5C518金 | amt_pv.rank |
| 2 | 换手率 | #FF8C00橙 | turn_pv.rank |
| 3 | 波动率 | #E040FB紫 | 20日log return std × √252 |
| 4 | MA20偏离 | #76FF03亮绿 | (close-MA20)/MA20 × 100 |
| 5 | 量价背离 | #FF4081粉 | close 20日涨幅 - amount 20日涨幅 |
| 6 | 下行波动率 | #FF1744红 | 仅log_ret<0的20日std × √252 |
| 7 | 换手率变化 | #FFEB3B黄 | turn 5日pct_change |
| 8 | 自相关 | #00BCD4青 | 20日窗口5阶自相关 |
| 9 | 日内反转 | #AA00FF深紫 | (close-open)/(high-low) |
| 10 | ZScore | #00E676绿 | (close-60日mean)/60日std |
| 11 | 振幅 | #FF5722深橙 | (high-low)/close × 100 |
| 12 | 成交额变化 | #FFC107琥珀 | amount 5日pct_change |
| 13 | 连涨天数 | ⚠️已排除 | 离散值，排名跳变剧烈 |
| 14 | 波动率偏斜 | #F50057深粉 | down_vol / up_vol |
| 15 | 多空力量 | #00C853绿 | (close-open) 20日累计和 |
| 16 | 个股均额 | #18FFFF青 | amount / stock_count |

## 量化评估维度（indicator_evaluator.py）

4个维度加权评分：

| 维度 | 权重 | 计算方法 | 含义 |
|------|------|----------|------|
| 趋势预测 | 40% | 排名5日变化 vs 未来20日收益的Spearman相关 | 指标能否预测中期趋势 |
| 领先优势 | 30% | 领先区间最大\|corr\| - 滞后区间最大\|corr\| | 指标是否领先于指数 |
| 信噪比 | 20% | \|趋势预测力\| / 排名波动std | 信号干净程度 |
| 同步相关 | 10% | 排名变化 vs 当日收益的Spearman相关 | 短期同步程度 |

## 最终确认的5个有效指标（量化验证+用户确认）

**第一梯队（综合评分>60，正式纳入螃蟹图趋势指标图）**：
1. **MA20偏离** — 综合评分68.7，跨行业最稳定，超买超卖信号
2. **波动率偏斜** — 综合评分67.4，反共识指标，恐慌温度计
3. **多空力量** — 综合评分64.9，跨行业波动最小(σ=4.5)

**第二梯队（综合评分>55，保留在主螃蟹图）**：
4. **换手率** — 综合评分56.6，筹码活跃度
5. **成交额** — 综合评分56.3，市场关注度

**已排除的指标及原因**：
- 涨跌幅：用户明确排除"几乎没有用"
- 连涨天数：离散值，排名全是台阶
- ZScore：跟MA20偏离重复(IC评分68.8 vs 68.7)，只保留MA20偏离
- 波动率(原始)：趋势预测力仅0.016
- 量价背离：跨行业波动太大(σ=14.7)
- 成交额(评分系统)：IC不显著(t=0.97)
- 自相关/振幅/成交额变化/换手率变化/下行波动率/日内反转/个股均额：全部垫底

**反转类因子（IC引擎新增，显著增强策略）**：
- MA60偏离：IC=-0.050, t=-2.86** — 最强反转信号
- 20日跌幅：IC=-0.036, t=-2.30* — 短期反转
- 额衰减率：IC=-0.024, t=-2.24* — 冷门信号

## 关键设计决策

1. **独立图而非叠加**：用户明确说"不要五线并列，分开画"。每个指标单独一张K线+排名线图
2. **L2 > L1 > THS优先级**：L2有完整个股数据可算全部16个指标，THS只能算3个
3. **排名轴顶部余量**：rk_lo = max(0, rk_min-2)，防止#1排名线超出顶部
4. **正式螃蟹图结构**：主图保持2线（成交额+换手率），独立指标图（波动率/MA20偏离/量价背离）单独输出

## 数据源

DuckDB: `~/Projects/stock/data/stock_enhanced.db`

L2路径JOIN `stock_industry_l2_map`，L1路径JOIN `stock_industry_map`。全行业聚合需要pivot+rank，是最耗时部分。

## 自相关计算注意事项

自相关用rolling窗口逐列计算，O(n×m)复杂度（m=行业数~130）。每列独立调用`.rolling().apply(lambda x: x.autocorr(lag=5))`，整个自相关计算约需30-60秒。是indicator_evaluator.py的瓶颈。
