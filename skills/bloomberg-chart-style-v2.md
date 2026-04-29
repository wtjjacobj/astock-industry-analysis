---
name: bloomberg-chart-style-v2
description: "Bloomberg Terminal风格matplotlib图表配色与渲染配置。暗色主题、中文支持、气泡图/排名图/热力图模板。适用于行业分析、金融数据可视化。"
triggers:
  - 画图
  - 图表
  - 可视化
  - chart
  - plot
  - matplotlib
  - 行业排名图
  - 散点图
  - 四象限
  - bloomberg
---

# Bloomberg风格图表配置

## 已验证环境
- Mac M5 Pro, macOS
- Python: `/opt/homebrew/Caskroom/miniforge/base/bin/python3` (conda)
- 已装: matplotlib, plotly, pyecharts, mplfinance, seaborn, kaleido
- DPI: 180, 尺寸: 16x11

## 配色方案（TradingView四色体系，直接复制使用）

```python
C = {
    # ---- Neutral dark palette（纯中性灰，不偏蓝不偏绿） ----
    'bg':       '#1c1c1c',      # 主背景（中性深灰，比#131722不偏蓝更干净）
    'panel':    '#252525',      # 图表区域内背景/卡片底色
    'grid':     '#3a3a3a',      # 网格线
    'text':     '#e0e0e0',      # 主文字（高对比度亮灰）
    'dim':      '#888888',      # 副文字
    'axis':     '#666666',      # 坐标轴spine（必须和bg有足够对比！）
    'divider':  '#aaaaaa',      # 四象限分割虚线（必须比spine更亮，#787b86太暗看不见）
    'accent':   '#2962ff',      # 蓝色强调
    'up':       '#26a69a',      # 涨色（绿）
    'down':     '#ef5350',      # 跌色（红）
    'bubble_text': '#2a2a2a',   # 气泡内文字（灰黑，不要用白色——和浅色气泡撞色！）
    # ---- 渐变色 ----
    'hot':      '#ff4757',
    'warm':     '#ff6348',
    'cool':     '#2ed573',
    'cold':     '#3742fa',
    'white':    '#ffffff',
}
```

## 字体（Mac）——STHeiti Medium是最终方案

```python
# ---- 字体选择结论 ----
# ❌ Hiragino Sans GB：日文字体，中文覆盖不全，行业名会缺字（用户反馈"字体缺失"）
# ❌ ヒラギノ角ゴシック W9：同样缺中文字符
# ❌ STHeiti Light：笔画太细太粗糙，用户说丑
# ❌ PingFang SC：conda matplotlib找不到实体文件
# ✅ STHeiti Medium：55MB完整字库，笔画比Light粗，中文字符全覆盖

font_path = "/System/Library/Fonts/STHeiti Medium.ttc"

# ① 全局rcParams（必须设！否则colorbar/legend中文fallback到DejaVu Sans方块）
plt.rcParams.update({
    'font.family': ['Heiti TC', 'STHeiti', 'sans-serif'],
    'font.size': 12,
    'axes.unicode_minus': False,
    'figure.facecolor': C['bg'],
    'axes.facecolor': C['panel'],
    'text.color': C['text'],
    'axes.labelcolor': C['text'],
    'xtick.color': C['text'],
    'ytick.color': C['text'],
})

# ② 显式FontProperties用于ax.text/ax.set_title
from matplotlib.font_manager import FontProperties
fp_title  = FontProperties(fname=font_path, size=22, weight='bold')
fp_label  = FontProperties(fname=font_path, size=18, weight='bold')
fp_tick   = FontProperties(fname=font_path, size=14)
fp_bubble = FontProperties(fname=font_path, size=14, weight='bold')  # 气泡标签统一加粗
# 注意：TTC文件用fname=加载时weight='bold'可能不生效，但STHeiti Medium本身已是Medium粗细
```

## 气泡图公式

```python
# stock_count范围约80-530只
size = (row['stock_count'] ** 0.7) * 100  # 效果：小行业~2150，大行业~10200
```

## 四象限图要点

1. **气泡内文字**：直接用ax.text在气泡坐标处，ha='center', va='center'，不要引导线不要框
2. **不要path_effects描边**：会让小字发糊（用户明确说"虚边很丑"）
3. **热力渐变**：用`plt.cm.RdYlBu_r`按换手率percentile着色，Normalize取5%-95%分位避免极端值压缩
4. **气泡不要白色边框**：`edgecolors='none'`，纯色气泡最干净
5. **气泡大小公式**：`(stock_count ** 0.7) * 100`，指数0.7比0.55差异更明显
6. **分割虚线必须亮+粗**：颜色用`#aaaaaa`（divider色），linewidth=2.2，alpha=0.85。`#787b86`太暗在深灰背景上几乎不可见！
7. **象限标注**：emoji 26px + 文字 20px bold + alpha 0.9+。颜色按象限含义分配：
   - 右上（高资金高活跃）：`#ef5350`红 — 热门主线
   - 左上（低资金高活跃）：`#ff9800`橙 — 题材活跃
   - 左下（低资金低活跃）：`#90a4ae`灰蓝 — 冷门低仓
   - 右下（高资金低活跃）：`#42a5f5`蓝 — 大盘沉淀
8. **自适应字体颜色**（关键！）：RdYlBu_r色带中间黄/绿色气泡和浅色字体撞色，单一颜色不可能兼顾所有气泡。必须按气泡颜色亮度自适应：
   ```python
   def text_color_for_bg(rgba):
       r, g, b = rgba[0], rgba[1], rgba[2]
       luminance = 0.299 * r + 0.587 * g + 0.114 * b
       return '#1a1a2e' if luminance > 0.55 else '#f0f0f0'
   # 深色气泡(蓝/红)→浅白字，浅色气泡(黄/绿)→深藏蓝字
   ```
9. **导出**：`fig.savefig(path, dpi=180, facecolor=fig.get_facecolor(), edgecolor='none', bbox_inches='tight')`

## 坐标轴样式（暗色主题必须显式设置）

```python
# Spines：必须设颜色+线宽，否则暗色背景下看不见
for spine in ax.spines.values():
    spine.set_color(C['axis'])      # #4a4e59 和 #131722 背景有清晰对比
    spine.set_linewidth(1.8)

# Tick参数
ax.tick_params(
    axis='both',
    colors=C['text'],    # #e0e0e0 亮灰
    labelsize=14,        # 坐标轴刻度数字
    length=6,            # tick mark长度
    width=1.5,           # tick mark宽度
    direction='in',      # 朝内（用户偏好，比朝外更整洁）
)

# Tick label字体也要显式设（覆盖rcParams）
for label in ax.get_xticklabels():
    label.set_fontproperties(fp_tick)
    label.set_color(C['text'])
for label in ax.get_yticklabels():
    label.set_fontproperties(fp_tick)
    label.set_color(C['text'])
```

## 标签字号（全面加大版）

```python
# 气泡内文字——用自适应颜色（见上方text_color_for_bg函数）
# 字体用Hiragino Sans W9（极粗），字号14px
# 不要用固定颜色！白色撞黄气泡，黑色用户说丑，米白色撞浅色气泡
# 必须按亮度自适应切换深/浅字体

fontsize_bubble = 14      # W9粗体14px

# 坐标轴刻度: 14px
# 坐标轴标签(X轴/Y轴名): 18px
# 图表标题: 22px W9
# 象限标注: emoji 26px + 文字 20px bold（alpha必须0.9+否则暗色背景看不见）
```

## Plotly vs Matplotlib

- **Plotly导出PNG质量差**：暗色背景糊、文字位置跑偏、依赖kaleido
- **Matplotlib原生渲染质量更稳**：推荐用matplotlib
- Plotly适合生成交互HTML，不适合导出PNG发飞书
- kaleido安装：conda env需要单独pip install kaleido，hermes venv的kaleido不通用

## 已验证可用的图表脚本（统一暗色主题 v4）

| 类型 | 脚本 | 说明 |
|------|------|------|
| **风格模板** | `~/Projects/stock/scripts/chart_style.py` | import复用：STYLE字典、get_font()、setup_axes()、adaptive_text_color()、save_fig() |
| 四象限散点图 | `/tmp/quadrant_v4.py` | 资金规模vs活跃度，自适应字体颜色，最终版 |
| 行业综合排名 | `~/Projects/stock/scripts/industry_ranking_chart.py` | 水平条形图，31行业加权百分位评分 |
| 多维热力图 | `~/Projects/stock/scripts/industry_heatmap.py` | 31行业×5维度热力图 |
| TOP5雷达图 | `~/Projects/stock/scripts/industry_radar.py` | 五边形雷达图，TOP5行业对比 |
| 板块轮动 | `~/Projects/stock/scripts/industry_sector_rotation_bump.py` | Bump chart，TOP10行业排名变化 |
| **行业时序+排名** | `~/Projects/stock/scripts/industry_ts_rank.py` | 双Y轴：左=行业指数走势，右=综合排名变化(反转)，TOP10/弱势区色带 |
| 四象限(L2) | `/tmp/quadrant_v4.py`改l2_map | 二级131行业版，气泡更小(11px) |

## 行业时序排名叠加图（industry_ts_rank.py）

**设计**：单行业指数走势 + 综合排名变化，双Y轴叠加。
- **数据源**：THS 90行业日线（312个交易日），`ths_industry_daily`表
- **左轴(蓝)**：行业指数收盘价折线，带浅蓝填充
- **右轴(红，反转)**：综合排名（1=最强，越低越强），带浅红填充
- **色带**：TOP10强势区（绿色带，排名1-10）、弱势区（红色带，排名60+）
- **排名算法**：每日对90行业算 `amount_pctile * 0.4 + momentum_pctile * 0.6`
  - momentum = 5日涨幅百分位
  - amount = 成交额百分位
- **用法**：改`target`变量即可出任何THS行业（半导体/消费电子/化学制品等）
- **输出**：`industry_ts_{行业名}.png`

```python
# 关键：排名轴反转 + 色带标注
ax2.invert_yaxis()
ax2.set_ylim(90, 1)  # 1在顶部=最强
ax2.axhspan(1, 10, alpha=0.06, color='#26a69a')   # TOP10强势区
ax2.axhspan(60, 90, alpha=0.06, color='#ef5350')   # 弱势区
```

## 螃蟹投研风格（用户历史调好的最终版）

从`~/Downloads/技能备份_20260403.zip` → `行业热度多维分析/industry_multidim_美颜版_正确样式.py`恢复。
用户说"螃蟹投研的绘图我已经调好了，你这个太丑了"，直接复刻此风格。

### 配色（与暗色中性灰风格不同！偏蓝灰底色）

```python
BG = "#1a1d27"; PN = "#1f2433"; UP = "#FF4455"; DN = "#00C97A"
AC = "#F5C518"; GR = "#2a2f3d"; TX = "#E6EDF3"; T2 = "#9AABB8"
M20 = "#74B9FF"; PU = "#BF7FFF"; ORANGE = "#E67E22"
```

### 布局：上下双栏（3.2:1.2）

- **上栏**：K线蜡烛图 + MA20蓝线 + 排名线（缩放到左轴范围叠加）
- **下栏**：成交量柱状图（红涨绿跌）
- gridspec: `height_ratios=[3.2, 1.2], hspace=0.22`

### 关键视觉特征

1. **自绘K线蜡烛图**（不用mplfinance）：
   - 红涨`#FF4455`绿跌`#00C97A`，alpha 0.92
   - 上影线下影线用`ax.plot`画1px线，实体用`plt.Rectangle`
   - 宽度0.76

2. **排名线不是独立右轴**——缩放到指数Y轴范围内叠加：
   ```python
   ryy = (rank_max - rank) / (rank_max - rank_min + 1) * irng * 0.82 + ilo
   ```
   - 金色线`#F5C518`，linewidth 2.5，capstyle round
   - scatter散点用plasma色带，白边0.7px

3. **排名标注**：
   - 最佳排名：红色箭头+框（`#FF4455`边框，2.5px）
   - 最差排名：绿色箭头+框（`#00C97A`边框，2.5px）
   - 均排名虚线：`#00FFFF`青色，lw 1.2，alpha 0.6

4. **成交量柱**：红涨绿跌，width 0.76，alpha 0.85
   - 每隔st根柱子标注数值（T2色）

5. **标题模式**：
   ```python
   fig.text(0.5, 0.97, f"{NAME} | 市值加权指数与排名", ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
   fig.text(0.5, 0.945, f"副标题统计信息", ha="center", fontsize=13, color=T2)
   ```

### 排名算法

```python
# 每日对90行业算综合分
composite = amount_percentile * 0.4 + momentum_5d_percentile * 0.6
# 排名：score.rank(ascending=False) — 1=最强
```

### 多窗口输出（1y/2y/5y）

脚本自动输出3个时间窗口：`{行业名}_1y.png`、`{行业名}_2y.png`、`{行业名}_5y.png`

| 窗口 | 数据源 | 图表类型 | 说明 |
|------|--------|---------|------|
| 近1年(244天) | THS日线(OHLC) | K线蜡烛图+MA20 | 有完整开高低收 |
| 近2年(488天) | stock_daily聚合 | 折线图(红涨绿跌段) | 只有close，无OHLC |
| 近5年(1220天) | stock_daily聚合 | 折线图 | 同上 |

**关键：THS和申万是两套不同行业体系！**
- THS 90行业（ths_industry_daily）：半导体、白酒、白色家电...
- 申万31一级（stock_industry_map）：电子、食品饮料、家用电器...
- 只有7个名字重叠！脚本自动检测TARGET在哪个体系

```python
# THS行业 → 用THS日线画K线(1y)
# THS行业 → stock_daily JOIN l2/l3_map拿成分股聚合(2y/5y)
# L1行业 → stock_daily JOIN stock_industry_map聚合(全部窗口)
```

### 排名上下文处理

THS行业（如"半导体"）不在申万31一级里，排名需要映射：
- 找到l3/l2_map中的parent_industry（半导体→电子）
- 用父级L1行业在31行业中的排名作为2y/5y窗口的排名代理

### 可用脚本

| 脚本 | 说明 |
|------|------|
| `~/Projects/stock/scripts/industry_ts_crab.py` | 螃蟹投研风格K线+排名+成交量图，自动输出1y/2y/5y三窗口 |
| 用法：`python3 industry_ts_crab.py 半导体` | 参数=行业名（THS或申万一级均可） |
| `~/Projects/stock/scripts/backfill_ths_daily.py` | 补全THS行业日线历史数据(2021~2026) |
| `~/Projects/stock/scripts/backfill_turnover.py` | 补全stock_daily换手率数据 |

## 二级行业数据

- **映射表**：`stock_industry_l2_map`（5194行，131个L2行业）
- 结构：code, level(=2), industry_code, industry_name, parent_industry(=L1名), weight
- **注意**：131个行业气泡图拥挤，气泡缩小到`(count**0.6)*80`，字号降到11px
- 同样风格可复用`chart_style.py`，只需改数据源和映射表

## 数据补全踩坑记录

1. **akshare libmini_racer crash**：多线程并发调Sina API，>2线程必crash（FATAL:address_pool_manager），降到2线程才稳定
2. **THS日线表9列不是8列**：第一列是`industry_code`，INSERT 8个值会报Binder Error。必须先DESCRIBE确认列数
3. **THS API返回中文列名**：`ak.stock_board_industry_index_ths`返回['日期','开盘价','最高价','最低价','收盘价','成交量','成交额']，不是英文
4. **THS行业列表有code**：`ak.stock_board_industry_name_ths()`返回['name','code']，code是行业代码如881121
5. **DuckDB批量UPDATE**：逐行UPDATE极慢（3M行），用临时表+JOIN批量UPDATE快100倍：
   ```python
   con.execute("CREATE TEMP TABLE _patch (code, date, turnover, os)")
   con.executemany("INSERT INTO _patch VALUES (?,?,?,?)", rows)
   con.execute("UPDATE stock_daily s SET turnover=p.turnover FROM _patch p WHERE s.code=p.code AND s.date=p.date")
   ```
6. **DuckDB写锁排他**：同时只一个writer。turnover补全跑时technical补全会IOException。必须串行
7. **WAL文件是进度指标**：后台跑数据补全时，WAL文件持续增长说明在写入，缩小在做checkpoint

## 补全后数据状态（2026-04-23）

| 数据项 | 行数 | 覆盖天数 | 时间范围 |
|---|---|---|---|
| stock_daily | 334.7万 | 1321天(6.4年) | 2020-01-02~2026-04-20 |
| turnover/outstanding_share | **100.0%** | 1321天 | 2020-01-02~2026-04-20 |
| stock_technical | 89.8万 | 1201天(5.8年) | 2021-05-07~2026-04-20 |
| ths_industry_daily | 11.5万 | 1281天(5.3年) | 2021-01-04~2026-04-20 |
| lhb | 2.5万 | 312天(1.3年) | 2025-01-02~2026-04-20 |

1. **字体fallback**：font.family用列表形式`['Heiti TC', 'STHeiti', ...]`，不要用逗号字符串
2. **rcParams必须设**：只给ax.text传FontProperties不够，colorbar/legend的中文会fallback到DejaVu Sans渲染成方块。必须全局设rcParams['font.family']
13. **emoji在matplotlib中可用**：2026年测试🔥⚡❄️🏦等emoji在STHeiti下能渲染（可能matplotlib版本修复），但如遇方块就改用纯文字+颜色
14. **气泡不要白色边框**：`edgecolors='none'`比白边更干净，白边在小气泡上尤其突兀
15. **暗色背景上的元素透明度铁律**：分割线/标注/辅助文字alpha必须≥0.85。0.5-0.7在深色背景上肉眼几乎不可见，和浅色背景完全相反
16. **气泡内字体统一**：不分TOP5/normal，全用同一字号。视觉一致比强调TOP5更重要
17. **气泡内文字必须自适应颜色**（最终方案！）：固定白色撞黄色气泡，固定黑色用户嫌丑，米白色撞浅色气泡。用luminance判断气泡亮度：亮气泡(>0.55)用`#1a1a2e`深藏蓝、暗气泡用`#f0f0f0`浅白。用户说"这个方案好"
18. **不要给文字加path_effects描边**：用户明确说"虚边很丑"，即使理论上提高可读性
19. **背景色用中性灰(#1c1c1c)不要用偏蓝(#131722)**：偏蓝在深色下显脏，中性灰更专业更干净
20. **字体最终方案=STHeiti Medium**：Hiragino Sans GB是日文字体，中文覆盖不全导致行业名缺字（用户反馈"字体缺失"）。ヒラギノ角ゴシック W9同样缺中文字。STHeiti Medium(55MB完整字库)笔画比Light粗且不缺字
21. **PingFang SC在conda matplotlib中找不到**：fc-list能列出来但FontProperties(family='PingFang SC')报findfont not found
22. **风格模板已封装**：`~/Projects/stock/scripts/chart_style.py`可import复用，包含STYLE字典、get_font()、setup_axes()、adaptive_text_color()、save_fig()。所有新图直接import避免重复配置
4. **气泡大小没变化**：stock_count^0.55x18压缩太厉害，改成stock_count^0.7x100差异才明显
5. **黑框标签丑**：用户明确说不要bbox，不要引导线，文字直接放气泡中间最干净
6. **坐标轴在暗色背景几乎不可见**：必须同时设spine颜色(`#4a4e59`)、线宽(1.8px)、tick颜色(`#d1d4dc`)、tick字号(16px)。缺任何一项都会"看不清"
7. **DuckDB写锁**：多线程并发写会冲突，用攒batch串行写的方式（fetch concurrent, write serial）
8. **akshare股票代码前缀**：6开头需要sh，0/3开头需要sz，8/4开头需要bj，不加会超时
9. **conda vs hermes venv包不通用**：pip install要指定正确的python路径
10. **DuckDB stock_industry_map列名**：是`industry_name`不是`industry_l1`，查表前先DESCRIBE确认
11. **Plotly导出PNG质量差**：暗色背景糊、文字位置跑偏、依赖kaleido。matplotlib原生渲染更稳
12. **Plotly的MEDIA标签发飞书**：gateway response里写`MEDIA:/path/to/file.png`可以自动上传发图
