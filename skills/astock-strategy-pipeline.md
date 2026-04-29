---
name: astock-strategy-pipeline
description: >-
  A股策略分析管线——C5+A2信号检测→L1行业评分(独立)→IC轮动引擎(独立)。
  ⚠️ 选股管线请用 ac-industry-analysis-workflow（4步：信号→螃蟹图→M2→对冲基金agent团）。
  本skill覆盖L1行业评分和IC轮动，是独立的大环境分析，不是选股管线。
  当用户问"行业机会"、"本周机会"、"选股"、"信号"时，优先用 ac-industry-analysis-workflow。
  绝不临时拼SQL做野分析。所有策略脚本已建好，直接调用。
version: 1.0.0
triggers: [行业机会, 本周机会, 选股, 信号, 策略, 涨的机会, 行业分析, industry opportunity, sector signal]
---

# A股策略分析管线

## 铁律：先跑已有策略，不自己拼SQL

我们有完整的策略系统。当用户问行业/选股/机会时，**必须按以下管线执行**，绝不能临时写SQL做野分析。

### 根因教训（2026-04-27实战犯错）
用户问"最近一周行业机会"时，我跳过了已有策略，自己写了`/tmp/industry_weekly.py`做野SQL分析。
结果：(1)浪费token (2)结果不可靠 (3)用户直接骂"为什么不用我们的策略"
**犯错原因：session开始时没有先搜gbrain/skills，违反"先回忆再行动"铁律。**

## 执行管线（按顺序）

### Step 1: C5+A2 每日信号检测
```bash
cd ~/Projects/stock && python3 scripts/signal_today_v2.py
```
- 输出：今天有没有C5/A2信号触发 + 近5天信号趋势 + 个股选择(M2选股+四重过滤)
- **如果无信号**：告诉用户"今日无开仓信号"，然后继续Step 2/3看大环境
- **如果有信号**：输出具体行业+个股，这是最高优先级操作建议

### Step 2: 行业多维评分（大环境）
```bash
cd ~/Projects/stock/scripts/analysis && python3 -m v2.main
```
- 输出：31行业7维评分排名 + 评级(强势/偏多/中性/偏空/回避) + 龙头股 + 技术信号预警
- 报告：`output/industry/industry_report_YYYY-MM-DD.md`
- 图表：`output/industry/industry_ranking.png` 等

### Step 3: IC轮动引擎（中期方向）
```bash
cd ~/Projects/stock && python3 scripts/industry_rotation_ic.py
```
- 输出：336行业×4策略评分排名
- **B翻转策略**是我们的最优策略(IR=0.065, 胜率56.2%)
- 评分越低的行业后续收益越高（动量反转效应）
- CSV：`output/rotation/l3_full_scores_latest.csv`

### Step 4: 下钻（可选）
```bash
cd ~/Projects/stock/scripts/analysis && python3 drill.py --level 2 --parent 电子
```
- 对感兴趣的行业做二级/三级下钻

## 我们的策略体系

### C5+A2 组合策略（最终选定，回测10年9盈1微亏）
| 指标 | C5单独 | A2单独 | 组合 |
|------|--------|--------|------|
| 年化 | +61% | +82% | **+78%** |
| Sharpe | 3.79 | 4.23 | **5.04** |
| 回撤 | -28% | -35% | -31% |

- **C5(30%资金)**: MA60偏离排名从S2(40-60%)跳到S0(0-20%) — 早期反转信号
- **A2(70%资金)**: 20日回撤<-15% 且 ≥5个因子排名<10% — 极端超卖确认
- 资金需求：35万（P95: 14万, 峰值: 24万）
- 分配：C5仓12万(4万×3) + A2仓20万(3万×7) + 备用3万

### 全部20策略对比
见gbrain: `strategy-1-optimized-results`
脚本: `~/Projects/stock/scripts/strategy_optimized.py`

### 操作方式
- 每天收盘后跑 `signal_today_v2.py`
- 触发买入 → 次日开盘限价单
- 持仓10天自动到期卖出
- 不盯盘，机械执行

## 脚本文件清单
| 脚本 | 用途 |
|------|------|
| `scripts/signal_today_v2.py` | C5+A2每日信号+M2选股+四重过滤 |
| `scripts/strategy_c5a2_combo.py` | C5+A2组合回测 |
| `scripts/strategy_optimized.py` | 全部20策略对比回测 |
| `scripts/factor_signal_analyzer_v3.py` | 因子信号分析器 |
| `scripts/analysis/v2/main.py` | 行业多维评分(7维) |
| `scripts/analysis/v2/drill.py` | 多级下钻 |
| `scripts/industry_rotation_ic.py` | IC轮动引擎(336行业) |
| `scripts/industry_crab_universal.py` | L1/L2/L3/THS通用螃蟹图(2种图×3窗口) |

## gbrain页面
| 页面 | 内容 |
|------|------|
| `strategy-c5a2-combo` | C5+A2组合策略详细参数+分年表现 |
| `strategy-1-optimized-results` | 全部20策略A/B/C三方向完整清单+7因子+M2选股法 |
| `strategy-1-original-for-paper` | 原版策略1(论文用,年化+108%) |
| `sw-industry-three-level-mapping` | 申万行业分类三级映射数据基础 |

## Pitfalls

### 1. 绝不临时拼SQL
已有策略脚本覆盖了所有分析需求。自己拼SQL = 浪费token + 结果不可靠 + 用户会骂。

### 2. 策略脚本需要最新数据
stock_daily/stock_technical更新到今天才能跑。先确认：
```bash
cd ~/Projects/stock && python3 -c "import duckdb; c=duckdb.connect('data/stock_enhanced.db',read_only=True); print(c.execute('SELECT MAX(date) FROM stock_daily').fetchone()[0])"
```

### 3. IC引擎评分日期滞后
IC引擎用月频数据，评分日期是上月末(如3/31)，不是今天。解读时注意时间差。

### 4. B翻转策略的含义
"低分做多" = 评分越低的行业后续收益越高。Bottom行业是机会，Top行业是风险。
但这是月度信号，短期可能继续跌。需要结合C5/A2日频信号确认入场时机。

### 5. 四重过滤
M2选股时必须过四重过滤：排除ST | 日成交额>1000万 | 前5大股东≥25% | 质押率<30%
`signal_today_v2.py`已内置。

## L3行业可视化（2026-04-28更新）

C5/A2信号输出的行业全是L3三级（如焦煤、焦炭Ⅲ、宠物食品、固废治理）。

### 正确的可视化工具
```bash
# ✅ 用 industry_crab_universal.py（不是 industry_ts_crab.py）
cd ~/Projects/stock && python3 scripts/industry_crab_universal.py 焦煤
```
- 自动检测L1/L2/L3/THS，L3行业用stock_daily聚合
- 输出2种图 × 3个窗口(1y/2y/5y)：

**图1 螃蟹图(draw_crab)**：K线/折线 + MA20 + 综合排名线(成交额40%+动量60%) + 成交额柱
**图2 趋势指标排名图(draw_triple_rank)**：K线 + 3条排名线 — MA20偏离(青)/波动率偏斜(紫)/多空力量(金)

### ⚠️ 图2对L3行业当前跳过
`draw_triple_rank`需要全截面排名（L2的131个或L1的31个），L3行业在代码里走L3路径时没有构建336行业截面排名，输出"无L2/L1排名数据，跳过趋势指标图"。

**需修复**：让L3行业在336个L3截面内计算排名，这样图2也能出。

### 旧脚本不支持L3
- `industry_ts_crab.py 焦煤` → ❌ "not found in any system"
- `industry_crab_universal.py 焦煤` → ✅ 图1正常，图2跳过

## v2日频信号系统（待建）
当前v1 IR=0.065太低。已调研6种改进方向：
1. 信息衰减曲线（最高优先）
2. 状态转移矩阵
3. 因子动量(变化率)
4. 市场环境条件IC
5. 阈值事件分析
6. 自适应权重

建好后IR目标>>0.5，届时本管线Step 3替换为新系统。
