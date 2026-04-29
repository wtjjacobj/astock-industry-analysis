---
name: astock-industry-analysis
description: >
  A股行业多维分析系统v2——申万三级分类(一级31/二级131/三级336)市值加权综合评分 + THS 90行业热力图 + 行业龙头识别 + 技术信号预警。
  覆盖7个评分子维度(动量3项/龙虎榜/技术信号/成交额/换手率/上涨家数比/量价趋势)，权重合计1.00。
  支持多级下钻(drill.py --level 2/3 --parent 行业名)。
  触发：行业分析、行业排名、板块轮动、行业龙头、热力图、industry analysis、sector ranking。
version: 3.1.0
triggers: [行业分析, 行业排名, 板块轮动, 行业龙头, 热力图, industry, sector, 行业多维, 板块分析]
---

# A股行业多维分析系统

## 数据库
- **主库**: `~/Projects/stock/data/stock_enhanced.db` (DuckDB)
- 所有连接必须 `read_only=True`，避免锁冲突
- 后台写入进程会持写锁，read_only查询也会被拦，需等进程结束

## 输出目录
- **图表/报告**: `~/Projects/stock/output/industry/`

## 行业分类双体系

### 申万31行业（主分析体系）
- **映射表**: `stock_industry_map` (code, industry_name, industry_code, weight)
- **数据来源**: `ak.index_component_sw(symbol='801010')` 逐行业获取成分股
- **31个行业**: 农林牧渔/基础化工/钢铁/有色金属/电子/家用电器/食品饮料/纺织服饰/轻工制造/医药生物/公用事业/交通运输/房地产/商贸零售/社会服务/银行/非银金融/建筑材料/建筑装饰/电力设备/机械设备/国防军工/计算机/传媒/通信/汽车/煤炭/石油石化/环保/美容护理/综合
- **用途**: 龙虎榜行业聚合、个股级行业归属、综合评分

### THS 90行业（辅助体系）
- **数据表**: `ths_industry_daily` (industry_code, industry_name, date, open/high/low/close/volume/amount)
- **90个行业**: 比申万更细的粒度（如申万"电子"=THS的"半导体+消费电子+元件+光学光电子+其他电子+电子化学品"）
- **用途**: 行业热力图、细粒度行业轮动、指数级技术分析
- **⚠️ 不能直接与申万行业JOIN**——两套体系名称和粒度完全不同

### 关键教训：行业映射统一
- 龙虎榜(lhb)和个股分析必须用`stock_industry_map`（申万）做JOIN键
- THS行业日线只做行业指数级分析，不JOIN个股数据
- `stock_industry_unified`是空表，已废弃，所有引用必须改为`stock_industry_map`

## 7维综合评分体系

### 权重分配（2026-04-22升级，合计1.00）
| 维度 | 子项 | 权重 | 聚合方式 | 数据来源 |
|------|------|------|----------|----------|
| D1 行业动量 | 1日涨跌 | 0.10 | 市值加权 | stock_daily JOIN stock_industry_map |
| | 5日涨跌 | 0.15 | 市值加权 | |
| | 20日涨跌 | 0.05 | 市值加权 | |
| D2 成交 | 成交额百分位 | 0.08 | **直接SUM（不加权）** | stock_daily |
| | 换手率百分位 | 0.07 | 市值加权 `SUM(w×turnover)/SUM(w)` | stock_daily.turnover |
| | 上涨家数比 | 0.05 | 等权 | COUNT涨/COUNT(*) |
| D3 龙虎榜 | 净买入百分位 | 0.15 | SUM | lhb JOIN stock_industry_map |
| D4 技术信号 | RSI/MACD/BOLL/KDJ聚合 | 0.20 | 市值加权 | stock_technical |
| D5 量价趋势 | 成交额5日变化率 | 0.15 | **直接SUM（不加权）** | stock_daily |

### 评分流程
1. **各维度独立打分** → 百分位排名 `rank(pct=True)*100`（0-100分）
2. **加权求和** `总分 = Σ(score_i × weight_i)`
3. **评级映射** >75强势 / 60-75偏多 / 45-60中性 / 30-45偏空 / <30回避

### 技术信号评分逻辑（基准50，范围0-100）
**RSI:**
- 50-70: 偏多，+10~+20（线性）
- >70: 超买，-10
- 30-50: 弱势但有空间，+5
- <30: 超卖反弹潜力，+15

**MACD (hist):**
- hist>0且扩大: +15
- hist>0但缩小: -5
- hist<0但收窄: +5
- hist<0且加深: -10

**布林带位置 (close在band中的位置):**
- 50-80: 多头区域，+10
- >80: 超买，-10
- <20: 超卖，+5

### BOLL位置计算
```sql
-- stock_technical只有boll_upper/boll_middle/boll_lower，没有boll_pos
-- 需要实时计算：
(d.close - t.boll_lower) / NULLIF(t.boll_upper - t.boll_lower, 0) * 100
```

### 量价趋势计算（市值加权版）
```sql
-- 市值加权成交额 = SUM(weight * amount) / SUM(weight)
-- 对比当日加权均值 vs 5日前加权均值的变化率
```

## 多级行业分类（一级31/二级131/三级336）
- `stock_industry_map` — 一级31行业(无parent_industry列)
- `stock_industry_l2_map` — 二级131行业(parent_industry=一级名)
- `stock_industry_l3_map` — 三级336行业(parent_industry=二级名)
- 拉取脚本: `v2/fetch_sw_levels.py`（akshare index_component_sw逐行业）
- **下钻入口**: `python3 drill.py --level 2 --parent 电子`
- **注意**: 二级不直接关联一级代码，只有parent_industry名称字段

## 脚本位置
- **v2系统**: `~/Projects/stock/scripts/analysis/v2/`（7模块包+多级下钻）
  - `main.py` 一级全分析入口，`python3 -m v2.main`
  - `multi_level.py` 多级下钻数据层（通用SQL，按level/parent过滤）
  - `drill.py` 多级下钻CLI入口（--level 2/3 --parent 行业名）
  - `config.py` / `data_fetcher.py` / `scorer.py` / `leaders.py` / `signals.py` / `visualizer.py` / `report.py`
- **v1旧版**: `~/Projects/stock/scripts/analysis/industry_analysis.py`（单文件版，已淘汰）
- **输出目录**: `~/Projects/stock/output/industry/`

## 常见陷阱

### Python后台进程无输出
```bash
# Python 3.9 print会被完全缓冲，background process看不到任何输出
# 必须加 PYTHONUNBUFFERED=1
PYTHONUNBUFFERED=1 python3 script.py
# 或脚本内加 functools.partial(print, flush=True) 但不够可靠
```

### DuckDB写锁冲突
```bash
# 后台拉取进程持有写锁期间，其他进程无法open DB（连read_only=True都不行）
# 必须等写入完成后再查
```

### pandas groupby.apply列丢失
```python
# pandas 3.9: include_groups=False 会让groupby列丢失
# include_groups=True 会报FutureWarning但保留列
# group_keys=False 是正确写法（但仍有warning）
df.groupby('industry', group_keys=False).apply(lambda g: g.nlargest(3, 'score'))
```

### scorer多级兼容
```python
# 多级下钻SQL不一定返回所有列（如二级无chg_20d）
# scorer必须对缺失列容错：if col in df.columns → pct_score, else → 50.0
```

### DuckDB锁冲突
```bash
# 运行前先清理
kill -9 $(lsof -t ~/Projects/stock/data/stock_enhanced.db 2>/dev/null) 2>/dev/null
rm -f ~/Projects/stock/data/stock_enhanced.db.wal
```
多个Python进程（尤其是miniforge的python3.13残留）会持有写锁。每次运行分析脚本前必须清理。

### akshare列名随时变
- `index_component_sw`: 当前返回 `['序号','证券代码','证券名称','最新权重','计入日期']`
- 部分行业返回不同列名导致INSERT失败（之前6个行业因此缺失）
- **必须先 `print(df.columns.tolist())` 确认再写逻辑**

### L3映射表重复code导致pivot失败
`stock_industry_l3_map`中同一code可属于多个L3行业（如一只股票同时属"半导体"和"集成电路"），导致 `sr.pivot(index='date', columns='code')` 报 `ValueError: Index contains duplicate entries, cannot reshape`。
**修复**：pivot前dedup：
```python
sr_dedup = sr.drop_duplicates(subset=['date','code'], keep='first')
sc = sr_dedup.pivot(index='date', columns='code', values='close')
imap = sr.drop_duplicates(subset=['code'], keep='first').set_index('code')['industry_name'].to_dict()
```
注意：L1 `stock_industry_map` 无此问题（每只股票只属一个一级行业），仅L2/L3映射有重复。

### stock_daily列结构
- 基础7列: date, code, open, close, high, low, amount
- **2026-04-22新增2列**: turnover（换手率，Sina原始值如0.002911=0.29%）, outstanding_share（流通股本）
- **没有volume/pct_change**
- amount是成交额（元），单只股票平均约5亿
- **turnover覆盖率: 100.0%（2026-04-23补全）**，334.6万行，覆盖2020-01-02~2026-04-20全部1321个交易日
- outstanding_share同样100.0%覆盖

### turnover数据迁移坑点
1. **akshare symbol前缀**：Sina日K线需要sh/sz/bj前缀——6开头→sh, 0/3开头→sz, 8/4开头→bj。不加前缀会KeyError('date')或超时
2. **DuckDB并发写入**：多线程同时写DB会锁冲突。正确模式=fetch并发+攒batch+串行flush
3. **第一次迁移只成功954只**：全是深市(0/3开头)，因为不带前缀akshare对深市恰好能工作，沪市(6开头)全部静默失败
4. **add_turnover_to_daily.py（串行版）太慢**：0.3秒/只×5198=26分钟，网络超时会无限hang。用add_turnover_fast.py（4线程并发+batch写入）约5分钟
5. **历史数据补全(backfill_turnover.py)**：2026-04-23用Sina API补全全部5186只×1286天=703万行，耗时33分钟。>2线程会crash(libmini_racer)，必须降到2线程

### 行业映射覆盖率
- 申万31行业映射5194条，但stock_info有5508只
- 北交所(92开头)、部分新股/ST股未映射
- 分析时用 `HAVING COUNT(*)>=3` 过滤成分股太少的行业

## 已完成模块
1. ✅ 5维综合评分（动量/龙虎榜/技术信号/成交活跃/量价趋势）
2. ✅ 行业龙头识别（成交额+动量+RSI+MACD四维排名）
3. ✅ 全市场技术信号预警（RSI/MACD/KDJ/BOLL交叉扫描）
4. ✅ 申万31行业热力图（20日涨跌矩阵）
5. ✅ THS 90行业热力图（细粒度）
6. ✅ TOP5行业雷达图（5维对比）
7. ✅ Markdown报告生成（强势/弱势/预警/全排名）
8. ✅ 评级系统（强势/偏多/中性/偏空/回避）

## 多级下钻系统

### 数据表（2026-04-23审核确认：与akshare实时数据100%匹配）
| 级别 | 表名 | 实际行业数 | 成分股 |
|------|------|--------|--------|
| 一级 | stock_industry_map | 31 | 5194 |
| 二级 | stock_industry_l2_map | 131 | 5194 |
| 三级 | stock_industry_l3_map | 336 | 5182 |

注：旧版"理论134/346"是过时数字。akshare实际二级行业=131，三级=336。审核方法：随机抽样35个行业（一级10+二级10+三级15），逐条比对成分股代码和权重，匹配率100%。

### 用法
```bash
cd ~/Projects/stock/scripts/analysis
python3 drill.py                       # 一级31行业
python3 drill.py --level 2             # 二级131行业全量
python3 drill.py --level 2 --parent 电子  # 电子下的二级
python3 drill.py --level 3 --parent 半导体 # 半导体下的三级
```

### 多级分析模块
- `v2/multi_level.py` — 通用多级SQL查询+终端输出，自动根据level选择正确的映射表
- `v2/fetch_sw_levels.py` — 批量拉取二级三级行业成分股(0失败)

### 多级行业分类（一级31/二级131/三级336）
- `stock_industry_map` — 一级31行业(无parent_industry列，有weight)
- `stock_industry_l2_map` — 二级131行业(parent_industry=一级名，有weight)
- `stock_industry_l3_map` — 三级336行业(parent_industry=二级名，有weight)
- 拉取脚本: `v2/fetch_sw_levels.py`（akshare index_component_sw逐行业）
- weight补全脚本: `/tmp/add_weights_l2l3.py`（重新拉取带weight的成分股）
- **下钻入口**: `python3 drill.py --level 2 --parent 电子`
- **注意**: 二级不直接关联一级代码，只有parent_industry名称字段

### 拉取行业数据注意
- akshare的`sw_index_second_info`/`sw_index_third_info`获取行业列表
- `index_component_sw(symbol=行业代码)`拉成分股，代码要去掉.SI后缀
- 成分股列名不稳定，必须先print(df.columns.tolist())确认
- 0.5秒间隔控制频率，467个行业约需8分钟
- 后台跑PYTHONUNBUFFERED=1否则stdout被缓冲看不到进度

## 聚合方式：市值加权（2026-04-22升级）
所有聚合从等权AVG改为市值加权 `SUM(weight × value) / SUM(weight)`:
- **weight来源**: 申万官方指数权重，一级/二级/三级全部100%覆盖
- 一级: stock_industry_map.weight (每行业总和=100)
- 二级: stock_industry_l2_map.weight (通过fetch_sw_levels.py补全)
- 三级: stock_industry_l3_map.weight (同上)

### 加权SQL模板
```sql
-- 市值加权涨跌幅（技术指标类用加权）
SUM(m.weight * (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100)
    / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL AND p.c_prev != 0 THEN m.weight ELSE 0 END), 0) as chg_5d
-- 市值加权技术指标
SUM(m.weight * t.rsi14) / NULLIF(SUM(CASE WHEN t.rsi14 IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_rsi
-- 行业总成交额（不加权，直接SUM）
SUM(d.amount) as amount_now
```

### 加权 vs 不加权的边界
- **加权**：涨跌幅、RSI、MACD、BOLL等技术指标 → 大票影响大才反映行业真实走势
- **不加权**：成交额、成交额变化率 → 反映行业总资金规模，加权无意义
- 等权涨跌幅被小盘股噪音污染（通信等权+3.83% vs 加权+7.90%差4%）

## 已知问题
- THS和申万热力图路径冲突(同名覆盖industry_heatmap.png)
- stock_info表部分股票name为NULL导致龙头显示code
- pandas 3.9 FutureWarning on groupby.apply(include_groups) — 不影响功能
- Python 3.9限制: 无match/case语法

## 新增功能（2026-04-22）

### 持仓行业健康度分析 (`portfolio_health.py`)
- 从transactions表推算当前持仓(买入-卖出)
- JOIN stock_industry_map拿行业归属
- 用5维评分体系给每个持仓行业打健康度分
- 输出：行业评分排名 + 风险提示(低分行业) + 集中度警告(>30%)
- 保存Markdown报告到 `output/industry/portfolio_health_YYYY-MM-DD.md`
- 调用: `python3 -m v2.main portfolio`

### TOP3行业轮动回测 (`backtest_rotation.py`)
- 每N个交易日按简化5维评分(动量50%+成交额变化30%+RSI 20%)选TOP3行业
- 等权持有一期，对比全市场等权基准
- 输出：累计收益/超额收益/胜率/Sharpe/最大回撤/每期详情
- 回测结果(2025-06~2026-04): TOP3累计50.2% vs 基准27.9%，Sharpe 2.11
- 调用: `python3 -m v2.main backtest [start_date] [end_date]`

### CLI入口统一
`python3 -m v2.main` 无参数=全分析，参数支持:
- `portfolio` — 持仓健康度
- `backtest [start] [end]` — 回测
- `drill [level] [parent]` — 多级下钻

### Bug修复
1. THS/申万热力图路径冲突 → `plot_heatmap()` 加 `filename` 参数，THS用 `ths_industry_heatmap.png`
2. stock_info name为NULL → SQL用 `COALESCE(s.name, c.code)` 兜底（实际数据已无NULL）

### 行业时序排名叠加图（2026-04-23新增）
- **脚本**: `~/Projects/stock/scripts/industry_ts_rank.py`
- **数据源**: THS 90行业日线 (`ths_industry_daily`)，312个交易日
- **双Y轴**: 左=行业指数收盘价(蓝)，右=综合排名(红，反转，1=最强)
- **排名算法**: `amount_pctile*0.4 + 5日涨幅_pctile*0.6`，每日对90行业排名
- **色带**: TOP10强势区(绿) + 弱势区(红)
- **用法**: 改`target`变量即可，如`target='半导体'`
- **输出**: `industry_ts_{行业名}.png`

### 风格模板
- **模板文件**: `~/Projects/stock/scripts/chart_style.py`
- import复用：STYLE字典、get_font()、setup_axes()、adaptive_text_color()、save_fig()
- 所有图表统一暗色主题(#1c1c1c)，详见`bloomberg-chart-style-v2` skill

### THS行业日线数据（2026-04-23补齐5年）
- **数据量**: 90行业 × 1281交易日，115,290行
- **时间范围**: 2021-01-04 ~ 2026-04-20（5年+）
- **列**: industry_code, industry_name, date, open, high, low, close, volume, amount（9列）
- **补齐脚本**: `~/Projects/stock/scripts/backfill_ths_daily.py`
- **API**: `ak.stock_board_industry_index_ths(symbol=name, start_date, end_date)`
- **行业列表**: `ak.stock_board_industry_name_ths()` 返回 name, code 两列
- **注意事项**: 表有9列（第一列是industry_code），INSERT必须给9个值；API返回中文列名（'日期','开盘价'等）

### THS vs 申万行业名差异
- 两套体系名称几乎不重叠（只有7个同名）
- THS 90行业：半导体、白酒、化学制品、游戏...（粒度细）
- 申万一级31：电子、食品饮料、基础化工...（粒度粗）
- "半导体"在THS但不在申万一级；"电子"在申万一级但不在THS
- stock_daily聚合只能用申万映射表(stock_industry_map/l2/l3)
- 查找THS行业的申万parent: `SELECT parent_industry FROM stock_industry_l3_map WHERE industry_name='半导体'`

### 多窗口行业时序图（螃蟹投研风格）
- **L1/L2/THS**: `~/Projects/stock/scripts/industry_ts_crab.py [行业名]` 或 `industry_crab_universal.py`
- **L3(336行业)**: `~/Projects/stock/scripts/industry_crab_l3.py [行业名]` — 另存修复版，支持L3截面排名
- **输出**: {行业}_1y.png (K线蜡烛), {行业}_2y.png (折线), {行业}_5y.png (折线)
- 图1螃蟹图：成交额排名+换手率排名（双线）
- 图2趋势指标：MA20偏离+波动率偏斜+多空力量（三线）
- ⚠️ `industry_crab_universal.py`不支持L3排名（画直线），L3必须用`industry_crab_l3.py`

### M2个股选股（指定行业）
- **脚本**: `~/Projects/stock/scripts/m2_stock_pick.py 焦煤 宠物食品 固废治理 焦炭Ⅲ`
- 四重过滤：ST + 成交额>1000万 + 前5大股东≥25% + 质押率<30%
- 排序：20日跌幅(超卖最深) → 成交额 → 换手率
- 每行业TOP3 → 组合汇总
- 详见skill: `ac-industry-analysis-workflow`

### 可视化能力（2026-04-22升级）
已安装专业可视化库（hermes venv内）：
- **Plotly 6.7.0** — 交互图表，`template="plotly_dark"` Bloomberg暗色主题
- **Pyecharts 2.1.0** — ECharts引擎，热力图/K线极美
- **mplfinance** — matplotlib金融扩展，`nightclouds`暗色风格
- **Seaborn 0.13.2** — 热力图/分布图升级
- **Lightweight Charts 2.1** — TradingView级别K线
- **finplot** — GPU加速金融图表（PyQt6依赖，import慢）
- **Kaleido 1.2.0** — Plotly导出PNG引擎

### 可视化工具选型结论（2026-04-22实测）

**matplotlib Bloomberg风格 > Plotly暗色主题 > 基础matplotlib**

| 工具 | 静态PNG质量 | 适合场景 | 不适合 |
|------|------------|---------|--------|
| **matplotlib Bloomberg风格** | ⭐⭐⭐⭐⭐ 最佳 | 所有发给用户的图表 | 交互场景 |
| Plotly plotly_dark | ⭐⭐ 较差（Kaleido导出糊、文字跑偏） | HTML交互、Jupyter | 静态PNG导出 |
| Pyecharts | ⭐⭐⭐ 好看但输出HTML | 网页展示 | PNG导出需screenshot |
| mplfinance | ⭐⭐⭐⭐ | K线图/OHLC | 非金融图表 |
| Seaborn | ⭐⭐⭐⭐ | 热力图/统计图 | 独立使用 |

**Plotly→PNG的致命问题**：Kaleido引擎导出暗色背景时糊化、文字位置跑偏、气泡重叠。实测效果不如matplotlib原生渲染。用户明确反馈"甚至不如上一版本"。

### Bloomberg风格matplotlib模板（推荐用于所有图表）

```python
# 配色（不是纯黑！用深蓝灰）
C = {
    'bg': '#0f1923', 'bg2': '#162331', 'grid': '#1e3048',
    'text': '#d4dce4', 'sub': '#7a8fa0',
    'red': '#f85149', 'orange': '#d29922', 'yellow': '#e3b341',
    'green': '#3fb950', 'blue': '#58a6ff', 'purple': '#bc8cff',
    'line': '#4a6274', 'white': '#ffffff',
}

# rcParams
plt.rcParams.update({
    'font.family': ['Arial Unicode MS', 'PingFang HK', 'sans-serif'],  # macOS中文字体，必须用list不能逗号字符串
    'figure.facecolor': C['bg'], 'axes.facecolor': C['bg'],
    'text.color': C['text'], 'axes.labelcolor': C['text'],
    'xtick.color': C['sub'], 'ytick.color': C['sub'],
})
```

### 关键字体陷阱
- `font.family`必须用**列表** `['Arial Unicode MS', 'PingFang HK']`，不能用逗号字符串（会报not found）
- conda python的matplotlib可用字体：`Arial Unicode MS`, `PingFang HK`, `STHeiti`, `Songti SC`
- 查可用字体：`[f.name for f in fm.fontManager.ttflist if 'PingFang' in f.name]`

### 标题模式
```python
# 大标题 + 副标题（用fig.text不用ax.set_title，更灵活）
fig.text(0.5, 0.96, '标题', fontsize=22, fontweight='bold', color=C['white'], ha='center')
fig.text(0.5, 0.935, '副标题说明', fontsize=12, color=C['sub'], ha='center')
plt.tight_layout(rect=[0.03, 0.03, 0.97, 0.92])  # 留标题空间
```

### 使用注意
- finplot首次import会初始化PyQt6 GUI，可能卡住，非必要不导入
- Plotly导出PNG需要kaleido：`fig.write_image("path.png", engine="kaleido")`（但质量差，不推荐）
- Pyecharts输出HTML：`chart.render("path.html")`，需要浏览器查看
- 当前matplotlib中文显示需配置：`plt.rcParams['font.family'] = ['Arial Unicode MS', 'PingFang HK']`

### 飞书发图片
gateway response handler支持`MEDIA:/path/to/file.png`标签，会自动上传图片到飞书。
但`send_message`工具不支持飞书发图片（只支持Telegram/Discord/Matrix）。
在回复中写MEDIA标签，gateway发回飞书时自动处理。

## 可视化脚本（2026-04-23 统一暗色主题）

所有图表统一两种风格，脚本已保存：

### 风格A：中性暗灰（四象限/排名/热力图/雷达/轮动）
- 脚本：`~/Projects/stock/scripts/chart_style.py`（import复用）
- 配色：BG=#1c1c1c, PANEL=#252525, TEXT=#e0e0e0, SPINE=#666666
- 字体：STHeiti Medium 14px bold
- 气泡自适应字体颜色（按亮度切深/浅）
- 详见skill: `bloomberg-chart-style-v2`

### 风格B：螃蟹投研（单行业K线+排名时序图）
- 脚本：`~/Projects/stock/scripts/industry_ts_crab.py`
- 配色：BG=#1a1d27, PN=#1f2433, UP=#FF4455, DN=#00C97A, AC=#F5C518
- 布局：上栏K线+MA20+排名线，下栏成交量柱
- 排名线缩放到指数Y轴范围（不是独立右轴）
- 用法：`python3 industry_ts_crab.py 半导体 [窗口天数]`

### 图表清单
| 类型 | 脚本路径 | 风格 |
|------|----------|------|
| 风格模板 | `scripts/chart_style.py` | A |
| 四象限 | `/tmp/quadrant_v4.py` | A |
| 综合排名 | `scripts/industry_ranking_chart.py` | A |
| 热力图 | `scripts/industry_heatmap.py` | A |
| 雷达图 | `scripts/industry_radar.py` | A |
| 板块轮动 | `scripts/industry_sector_rotation_bump.py` | A |
| K线+排名 | `scripts/industry_ts_crab.py` | B |
| 二级全景 | `scripts/industry_l2_quadrant.py` | A |
| (旧)双Y轴 | `scripts/industry_ts_rank.py` | A(用户说丑，被B替代) |

## 单独的行业排名脚本
`~/Projects/stock/scripts/industry_amount_ranking.py` — 基础版成交额+换手率双排名（matplotlib）
`~/Projects/stock/scripts/industry_quadrant_pro.py` — **Bloomberg风格四象限散点图（推荐）**
- 深蓝灰背景+换手率热力渐变+引导线标签+四象限半透明色块
- 180DPI导出，matplotlib原生渲染
- 脚本路径：`~/Projects/stock/scripts/industry_ranking_pro.py` — Plotly版（已弃用，质量差）
`~/Projects/stock/scripts/add_turnover_fast.py` — turnover数据并发迁移（4线程fetch+batch串行write）
1. 行业成交额排名：SUM(amount)降序
2. 行业换手率排名：SUM(amount)/SUM(close×outstanding_share)×100%降序
3. 双维度散点图：四象限（大量+活跃=重点关注 / 小量+活跃=题材炒作 / 大量+冷门=大盘蓝筹 / 小量+冷门=无人问津）

## 已知问题
- THS和申万热力图路径冲突已修复
- stock_info name NULL已修复

## 2026-04-22 改版：双维度排名体系

用户弃用7维评分，改为纯两维度：
1. **行业成交额排名** — SUM(amount) 降序
2. **行业换手率排名** — 成交额/流通市值×100% 降序

四象限散点图为核心图表，使用 `bloomberg-chart-style` skill 配色。
旧7维评分已归档 gbrain: `industry-scoring-v2-archived`

### 图表脚本
- `industry_quadrant_pro.py` — Bloomberg风格四象限（主力，matplotlib）
- `industry_ranking_pro.py` — Plotly暗色版全套
- `industry_amount_ranking.py` — 基础matplotlib版

### turnover数据
- Sina日K线 `ak.stock_zh_a_daily`，需要 `sh`/`sz`/`bj` 前缀
- 代码格式：6开头→sh, 0/3开头→sz, 8/4开头→bj
- 覆盖率 5184/5198 (99.7%)

