---
name: bloomberg-chart-style
description: >
  专业暗色主题matplotlib金融图表风格系统。包含两套确认风格：
  ①螃蟹投研(K线+排名叠加，用户确认OK)
  ②四象限气泡图(自适应字体色+无边框+朝内刻度，用户确认OK)
  触发：画金融/股票图表、可视化、chart、plot、行业图、K线图。
version: 6.0.0
triggers: [画图, 图表, chart, plot, 可视化, 散点图, 热力图, 柱状图, K线, 行业图, financial chart]
---

# 专业暗色主题 matplotlib 图表风格

## 2026-04-23 统一确认配色（全系列通用）

用户明确说纯黑太黑，要求提亮。所有图统一：
```python
BG = '#2b2b2b'    # 背景（原#1c1c1c/#1a1d27太黑）
PN = '#333333'    # 面板（原#252525/#1f2433）
GR = '#444444'    # 网格（原#3a3a3a/#2a2f3d）
TX = '#e0e0e0'    # 主文字
T2 = '#9AABB8'    # 副文字
SP = '#666666'    # 坐标轴
UP = '#FF4455'    # 涨/红
DN = '#00C97A'    # 跌/绿
AC = '#F5C518'    # 强调/金色
M20 = '#74B9FF'   # MA20蓝
```

---

## 风格A：螃蟹投研（K线+排名叠加）

### 排名线优化（04-23用户确认）
用户说"排名线过于突出了"，后说"稍微不透明一点"：
```python
# 排名线：辅助角色，不抢K线主角
ax.plot(x, ryy, color=AC, lw=1.4, alpha=0.60, zorder=5, label="综合排名",
        solid_capstyle="round")
# 散点：小而低调
ax.scatter(x, ryy, c=amt_yi, cmap="plasma", s=16,
           edgecolors="none", zorder=6, alpha=0.7)
```

### 周K蜡烛图（2年/5年窗口）
用户要求2年5年也用蜡烛图，不用折线：
```python
# 从stock_daily聚合行业OHLC，按周resample
# ⚠️ OHLC必须用市值加权均价，不能用MAX/MIN个股极值！
# MAX(d.high)会取到个股最高价(如1460)，而加权均价只有110，引线长到离谱
# 正确做法：
weekly['open'] = sd_ohlc['avg_open'].resample('W').first()
weekly['close'] = sd_ohlc['avg_close'].resample('W').last()
weekly['high'] = sd_ohlc['avg_high'].resample('W').max()   # 加权均价的周内最大
weekly['low'] = sd_ohlc['avg_low'].resample('W').min()     # 加权均价的周内最小
weekly['amount'] = sd_ohlc['total_amount'].resample('W').sum()
# 2年=104周, 5年=260周

# 聚合SQL（市值加权OHLC）:
"""
SELECT d.date,
    SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
    SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
    SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
    SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
    SUM(d.amount) as total_amount
FROM stock_daily d
JOIN stock_industry_l2_map m ON d.code = m.code
WHERE m.industry_name = '{TARGET}'
GROUP BY d.date
"""
```

### 双栏布局：必须用subplots
```python
# ✅ 正确：不会重叠
fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
                                gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
                                facecolor=BG, sharex=True)
# ❌ 错误：gridspec + set_position会导致上下subplot重叠
fig = plt.figure(...)
gs = fig.add_gridspec(...)
ax0 = fig.add_subplot(gs[0])
ax1 = fig.add_subplot(gs[1])
for ax in [ax0, ax1]:
    pp = ax.get_position(); ax.set_position([...])  # 这行会搞乱布局！
```

### K线蜡烛图（自画）
```python
for i in range(n):
    c = UP if pct[i] >= 0 else DN
    op, cl, hi, lo = open_arr[i], close_arr[i], high_arr[i], low_arr[i]
    ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
    bb = min(op, cl); bh = max(abs(cl - op), 0.02)
    ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                 facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
```

### 标题
```python
fig.text(0.5, 0.97, f"{TARGET} | 市值加权指数与排名",
         ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
fig.text(0.5, 0.945, f"均额{round(avg_amt)}亿/天 | 均排名#{round(avg_rank)} | 日期范围",
         ha="center", fontsize=13, color=T2)
```

---

## 风格B：四象限气泡图（确认版）

**确认来源**: session `20260422_214655_b5833c.jsonl`, L107输出, L108用户确认

### cmap（确认版！RdYlBu_r，不要自定义渐变！）
```python
from matplotlib.colors import Normalize
norm = Normalize(vmin=df['turnover_rate'].quantile(0.05), vmax=df['turnover_rate'].quantile(0.95))
cmap = plt.cm.RdYlBu_r
```

### 字体（确认版）
```python
font_path = "/System/Library/Fonts/STHeiti Medium.ttc"  # 55MB完整字库
font_prop = FontProperties(fname=font_path, size=13)
```

### 自适应字体色（L65确认）
```python
def adaptive_text_color(rgba):
    r, g, b = rgba[0], rgba[1], rgba[2]
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return '#1a1a2e' if luminance > 0.55 else '#f0f0f0'
```

### 密集问题解决方案（04-23用户确认）
三个截断策略组合使用：
```python
# 1. 坐标截断到P90边界（释放中间空间）
q90_amt = df['amount_yi'].quantile(0.90)
x_max = q90_amt * 1.15
plot_amt = df['amount_yi'].clip(upper=x_max)

# 2. 气泡大小截断到P90
q90_count = df['stock_count'].quantile(0.90)
plot_count = df['stock_count'].clip(upper=q90_count)
sizes = (plot_count ** 0.7) * 250  # 乘数从100提到250

# 3. 力导向排斥200轮防标签重叠
```
**关键洞察**：用户说"极端值移到边端，中间空白区域可以用上"——不是对数刻度，是截断。
**标签不加数字**：用户明确说不要标签后的括号数字（如"半导体(1850亿)"），纯行业名。

### 象限标注必须跟随分割线
```python
# ✅ 正确：取每个象限实际范围的中心
def quad_center(x_lo, x_hi, y_lo, y_hi, x_frac=0.5, y_frac=0.65):
    return x_lo + (x_hi - x_lo) * x_frac, y_lo + (y_hi - y_lo) * y_frac
# 热门主线: quad_center(median_amt, xlim[1], median_turn, ylim[1])
# 题材活跃: quad_center(xlim[0], median_amt, median_turn, ylim[1])
# 冷门低仓: quad_center(xlim[0], median_amt, ylim[0], median_turn)
# 大盘沉淀: quad_center(median_amt, xlim[1], ylim[0], median_turn)

# ❌ 错误：固定百分比（分割线偏离50%时标注跑到错误象限）
quad_labels = [(0.82, 0.90, ...), (0.18, 0.90, ...)]
```

### 关键参数（全部用户逐项确认）

| 参数 | 确认值 | 说明 |
|------|--------|------|
| 气泡边框 | `edgecolors='none'` | 用户不要白边框 |
| 气泡大小 | `(count**0.7)*250` | 04-23从100提到250 |
| 气泡alpha | 0.85 | — |
| 分割线 | `#aaaaaa`, 虚线`--`, 2.2px, alpha 0.85 | — |
| 刻度方向 | `direction='in'` | 用户要求 |
| path_effects | **永远不用** | 用户说"虚边很丑" |
| 象限标注 | emoji 26px + 中文 20px bold | — |

---

## 字体

### macOS最佳选择
```python
font_path = "/System/Library/Fonts/STHeiti Medium.ttc"  # 55MB完整中文字库
```

### ⚠️ 字体陷阱
1. **Hiragino Sans GB缺字**: 日文字体，中文字符覆盖不全（L94确认）
2. **Hiragino Sans W9**: 更粗但同样缺字
3. **STHeiti Light**: 笔画太细，用Medium版

---

## 导出设置
```python
fig.savefig(path, dpi=180, facecolor=fig.get_facecolor(), bbox_inches='tight')
# 螃蟹风格用 dpi=150
```

## 脚本位置
- 时序排名图(螃蟹): `~/Projects/stock/scripts/industry_ts_crab.py`
- 四象限图(二级131行业): `~/Projects/stock/scripts/industry_l2_quadrant.py`
- 四象限备份: `~/Projects/stock/scripts/industry_l2_quadrant_confirmed.py`
- 综合排名(二级): `~/Projects/stock/scripts/industry_l2_ranking.py`
- 热力图(二级): `~/Projects/stock/scripts/industry_l2_heatmap.py`
- 雷达图(二级): `~/Projects/stock/scripts/industry_l2_radar.py`
- Treemap(二级): `~/Projects/stock/scripts/industry_l2_treemap.py`
- 风格模板模块: `~/Projects/stock/scripts/chart_style.py`

## 用户审美偏好（踩坑记录）
1. ❌ 白色字体撞黄色气泡 → 用自适应亮度切换
2. ❌ 纯黑字体不好看 → 用#f0f0f0浅色或#1a1a2e深藏蓝
3. ❌ path_effects描边虚边 → 用户说"很丑"，永远不要用
4. ❌ 白色气泡边框 → 去掉，用edgecolors='none'
5. ❌ 蓝灰背景#0f1923 → 太脏
6. ❌ TradingView #131722 → 用户说"背景配色很丑"
7. ❌ 纯黑#1c1c1c → 用户说"太黑了"，提亮到#2b2b2b
8. ❌ 标签后加数字(如"半导体(1850亿)") → 用户说不要
9. ❌ 排名线lw=2.5 alpha=0.9 → 太突出，降到lw=1.4 alpha=0.60
10. ❌ gridspec+set_position → 会导致上下subplot重叠
11. ✅ 螃蟹投研风格K线+排名叠加 → 用户确认"对的就是这个"
12. ✅ 刻度朝内direction='in'
13. ✅ STHeiti Medium加粗字体
14. ✅ 截断极端值释放中间空间 → 用户认可"好多了"
15. ✅ 2年5年用周K蜡烛图 → 用户要求
16. ✅ 双排名线（成交额排名金色+换手率排名橙色）→ 替代5维综合排名
17. ✅ 右侧排名Y轴（twinx，排名#1在顶部，反转）→ 用户要求
18. ✅ 所有刻度direction='in' → 用户要求

## 右侧排名Y轴实现（twinx独立坐标系 v2）

**⚠️ 关键修复（04-24）**：旧版把排名线映射到价格空间（rank_to_price），导致右侧刻度与排名线位置对不上、混乱。正确做法是排名线直接画在twinx上，twinx有自己的排名坐标系。

```python
# ❌ 旧版错误：排名线映射到价格空间，右侧轴刻度混乱
def rank_to_price(ranks):
    return (rk_max - ranks) / (rk_max - rk_min + 1) * irng * 0.82 + ilo
ax.plot(x, rank_to_price(amt_ranks), ...)  # 画在价格轴上
ax2 = ax.twinx()
ax2.set_ylim(chi, clo)  # 试图映射价格范围到排名范围 → 刻度对不上！

# ✅ 正确：排名线画在twinx上，独立坐标系，右侧刻度完美对齐
ax2 = ax.twinx()
ax2.set_facecolor('none')
# 排名线直接画在ax2上，值就是排名数字（1, 2, 3...）
ax2.plot(x, amt_ranks, color=AC, lw=1.6, alpha=0.70, zorder=5,
         label=f"成交额排名(均#{round(avg_amt_rank)})", solid_capstyle="round")
ax2.plot(x, turn_ranks, color=ORANGE, lw=1.6, alpha=0.70, zorder=5,
         label=f"换手率排名(均#{round(avg_turn_rank)})", solid_capstyle="round")

rk_lo = max(1, int(rk_min) - 1)
rk_hi = int(rk_max) + 2
ax2.set_ylim(rk_hi, rk_lo)  # 反转：排名1在顶部
rank_ticks = list(range(rk_lo, rk_hi, max(1, (rk_hi - rk_lo) // 8)))
if rk_lo not in rank_ticks:
    rank_ticks.insert(0, rk_lo)
ax2.set_yticks(rank_ticks)
ax2.set_yticklabels([f"#{r}" for r in rank_ticks], fontsize=10, color=T2)
ax2.tick_params(direction='in', axis='y', length=5, labelcolor=T2)
ax2.set_ylabel("行业排名", fontsize=13, labelpad=10, color=T2, rotation=270)
for spine in ax2.spines.values():
    spine.set_visible(False)
ax2.legend(loc="upper left", fontsize=13, framealpha=0.40, facecolor="#2a2f3d",
           edgecolor="#4a5060", ncol=2, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))
```

⚠️ matplotlib 3.x不支持`labelposition='center'`参数，用`labelpad`调整位置。
⚠️ `rk_min`/`rk_max`必须在函数开头计算：`rk_min = min(np.nanmin(amt_ranks), np.nanmin(turn_ranks))`

## 行业图脚本（最新版）
- L2螃蟹图: `~/Projects/stock/scripts/semiconductor_crab.py`（通用，支持任意L2行业名+THS模糊匹配）
- L3螃蟹图: `~/Projects/stock/scripts/l3_crab.py`（三级行业，336个排名）
- 行业数据: THS(1Y日K) + stock_daily聚合(2Y日K/5Y周K)
- OHLC: 全部用市值加权均价，不用MAX/MIN个股极值
- 模糊匹配: L2行业名支持"白酒"自动匹配"白酒Ⅱ"，THS支持"白酒"匹配"白酒"

## 行业排名指标体系（2026-04-26量化评估确认）

### 确认的5个有效指标
通过indicator_evaluator.py对5行业(电力/半导体/国防军工/白酒/医药生物)交叉验证：

| 指标 | 综合评分 | 位置 | 含义 |
|------|----------|------|------|
| 成交额排名 | 56.3 | 主图金线 | 日成交额在全L2行业中的排名 |
| 换手率排名 | 56.6 | 主图橙线 | 日均换手率排名 |
| MA20偏离 | 68.7 | 趋势图亮绿线 | (close-MA20)/MA20%排名，超买超卖 |
| 波动率偏斜 | 67.4 | 趋势图粉线 | 下行波动/上行波动比排名，恐慌温度计 |
| 多空力量 | 64.9 | 趋势图绿线 | 20日(close-open)累计和排名 |

### 排除的指标及原因
- 涨跌幅排名：几乎无用，跟K线太同步无预测力
- ZScore：跟MA20偏离重复(评分68.8 vs 68.7)
- 连涨天数：离散值导致排名跳变，不适用
- 量价背离：跨行业差异太大(σ=14.7)
- 波动率：趋势预测力仅0.016
- 自相关：白酒73 vs 半导体23，不可靠
- 振幅/成交额变化/换手率变化/下行波动率/日内反转/个股均额：综合评分<50

### 图表产出结构
每个行业生成6张图：
- `_1y/2y/5y.png` — 主图：K线 + 成交额(金) + 换手率(橙)
- `_趋势指标_1y/2y/5y.png` — 趋势图：K线 + MA20偏离(亮绿) + 波动率偏斜(粉) + 多空力量(绿)

### 指标计算代码模板
```python
# 所有指标从stock_daily聚合计算，需要close_pv, open_pv, amt_pv, turn_pv
log_ret = np.log(close_pv / close_pv.shift(1))

# MA20偏离
ma20 = close_pv.rolling(20).mean()
bias_rank = ((close_pv - ma20) / ma20.replace(0, np.nan) * 100).rank(ascending=False, axis=1)

# 波动率偏斜(下行波/上行波)
up_ret = log_ret.where(log_ret > 0, 0)
down_vol = log_ret.where(log_ret < 0, 0).rolling(20).std() * np.sqrt(252) * 100
up_vol = up_ret.rolling(20).std() * np.sqrt(252) * 100
skew_rank = (down_vol / up_vol.replace(0, np.nan)).rank(ascending=False, axis=1)

# 多空力量(20日实体累计)
bull_rank = (close_pv - open_pv).rolling(20).sum().rank(ascending=False, axis=1)
```

### 排名Y轴顶部余量修复
排名#1在顶部时线会超出范围，rk_lo必须留余量：
```python
rk_lo = max(0, int(rk_min) - 2)  # 留2格余量
```

### 评估脚本
- 量化评估器: `~/Projects/stock/scripts/indicator_evaluator.py`
- 实验图生成: `~/Projects/stock/scripts/rank_explorer_v2.py`
- 正式图生成: `~/Projects/stock/scripts/industry_crab_universal.py`

### 指标筛选方法论
1. 先用rank_explorer批量生成单指标实验图，人眼初筛
2. 用indicator_evaluator量化评估（同步相关+领先性+趋势预测+信噪比）
3. 至少3个行业交叉验证，σ大的排除
4. 重复指标只保留最直观的（如ZScore vs MA20偏离，保留MA20偏离）
5. 最终确认的指标分两层：主图双线（直观）+ 趋势图三线（预测力强）

## 教训：确认版代码必须持久化
`/tmp`下的脚本会被系统清理。确认后必须立即保存到`~/Projects/stock/scripts/`。
session_search搜不到时→直接ls session文件按时间锁定，再grep JSONL。
