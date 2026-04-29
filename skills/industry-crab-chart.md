---
name: industry-crab-chart
version: 9.0
description: 行业指数K线+双线排名叠加图(螃蟹投研风格)+3张独立指标排名图。主图：成交额(金)+换手率(橙)。独立图：波动率(紫)+MA20偏离(绿)+量价背离(粉)。支持L1/L2/L3/THS。
tags: [stock, chart, industry, crab, ranking, matplotlib]
triggers:
  - 行业指数图
  - 螃蟹图
  - 行业排名图
  - 行业K线
  - industry chart
  - crab chart
---

# 行业螃蟹图 v8 (指数K线 + 双线排名)

## 概述
生成行业指数K线图，叠加2条排名线：成交额排名(金色)、换手率排名(橙色)，右侧独立排名坐标轴。暗色Bloomberg风格。

## 主脚本

### `~/Projects/stock/scripts/industry_crab_universal.py`
- **运行**: `python3 scripts/industry_crab_universal.py <行业名> [--dpi 150]`
- **自动检测行业级别**: L1(31个申万一级)/L2(131个二级)/L3/THS(90个同花顺)
- **模糊匹配**: 输入"白酒"自动匹配"白酒Ⅱ"，输入"电力"匹配L2行业
- **数据源选择**: THS有数据→THS真实指数1Y日K；stock_daily聚合→2Y日K/5Y周K
- **排名范围**: 自动按检测到的级别计算全行业排名

## 两条排名线

### 成交额排名(金色 AC=#F5C518)
- 反映市场资金关注度
- 与股价趋势关系较弱（用户确认），但保留用于观察资金面

### 换手率排名(橙色 ORANGE=#FF8C00)
- 反映交易活跃度
- THS用 amount/close 近似换手率

## draw_crab函数签名
```python
def draw_crab(dates, close, opens, highs, lows, amounts,
              amt_ranks, turn_ranks, title_suffix, has_candle, out_path):
```
**注意**: 2个排名参数（amt_ranks, turn_ranks），不是3个。

## 关键技术点

### 右侧排名轴（独立坐标系）★ 最重要
```python
ax2 = ax.twinx()
ax2.plot(x, amt_ranks, color=AC, lw=1.6, alpha=0.70, ...)
ax2.plot(x, turn_ranks, color=ORANGE, lw=1.6, alpha=0.70, ...)

rk_lo = max(0, int(rk_min) - 2)  # 留2格余量，防止#1排名线超出顶部
rk_hi = int(rk_max) + 2
ax2.set_ylim(rk_hi, rk_lo)  # 反转：#1在顶部
```
**重要**: 
- 排名线必须画在ax2(twinx)上，用独立排名坐标系
- `rk_lo = max(0, rk_min - 2)` 防止#1排名线超出Y轴顶部边界

### Legend 2列布局
```python
ax2.legend(loc="upper left", fontsize=13, framealpha=0.40, facecolor="#2a2f3d",
           edgecolor="#4a5060", ncol=2, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))
```

### OHLC市值加权
```sql
SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high
```
MAX/MIN会产生极端引线，必须加权均价。

### 配色（含独立指标）
```python
BG = "#2b2b2b"     # 背景
PN = "#333333"     # 面板
GR = "#444444"     # 网格
UP = "#FF4455"     # 涨(红)
DN = "#00C97A"     # 跌(绿)
AC = "#F5C518"     # 成交额排名(金)
ORANGE = "#FF8C00" # 换手率排名(橙)
PURPLE = "#E040FB" # 波动率排名(紫)
LGREEN = "#76FF03" # MA20偏离排名(亮绿)
PINK = "#FF4081"   # 量价背离排名(粉)
M20 = "#74B9FF"    # MA20(蓝)
T2 = "#9AABB8"     # 次要文字
```

## 趋势指标三线合一图（draw_triple_rank）

主螃蟹图之外，自动生成1张趋势指标图，3条排名线叠加在K线上。

### 经量化验证确认的3个趋势指标（5行业交叉验证+IC引擎验证）
- **MA20偏离度** (#00BCD4青) — close距MA20百分比。综合评分68.7，跨行业最稳定
- **波动率偏斜** (#AA00FF紫) — 下行波动率/上行波动率。综合评分67.4，IC-IR=0.204
- **多空力量** (#FFD600黄) — 20日(close-open)累计和。综合评分64.9，跨行业波动最小(σ=4.5)

### 颜色选择原则
必须与蜡烛图的红绿色完全不同。之前用亮绿(#76FF03)和粉色(#FF4081)跟蜡烛太近被用户否决。
现用青/紫/黄三色，辨识度高。

### draw_triple_rank签名
```python
def draw_triple_rank(dates, close, opens, highs, lows, amounts,
                     bias_ranks, skew_ranks, bull_ranks,
                     title_suffix, has_candle, out_path):
```

### 排名计算（需在L2/L1分支内新增波动率偏斜和多空力量）
```python
# 波动率偏斜
log_ret = np.log(sd_close_pv / sd_close_pv.shift(1))
down_vol = (log_ret.where(log_ret < 0, 0)).rolling(20).std() * np.sqrt(252) * 100
up_vol = (log_ret.where(log_ret > 0, 0)).rolling(20).std() * np.sqrt(252) * 100
skew = down_vol / up_vol.replace(0, np.nan)
sd_skew_rank = skew.rank(ascending=False, axis=1)

# 多空力量
bull = (sd_close_pv - sd_open_pv).rolling(20).sum()
sd_bull_rank = bull.rank(ascending=False, axis=1)
```

### 已排除的指标及原因
- 涨跌幅：用户明确排除"几乎没有用"
- 连涨天数：离散值，排名全是台阶
- ZScore：跟MA20偏离重复(IC评分68.8 vs 68.7)，用户选保留MA20偏离
- 波动率(原始)：趋势预测力仅0.016，基本无预测力
- 量价背离：跨行业波动太大(σ=14.7)
- 成交额：IC不显著(t=0.97)
- 振幅/自相关/成交额变化/换手率变化/下行波动率/日内反转/个股均额：全部排除

### 排名计算（L2/L1分支内新增）
```python
# 需要额外SQL聚合avg_close
sd_close_pv = close_all.pivot(...)
log_ret = np.log(sd_close_pv / sd_close_pv.shift(1))
sd_vol_rank = (log_ret.rolling(20).std() * np.sqrt(252) * 100).rank(ascending=False, axis=1)
sd_bias_rank = ((sd_close_pv - sd_close_pv.rolling(20).mean()) / ... * 100).rank(ascending=False, axis=1)
vp_div = sd_close_pv.pct_change(20)*100 - sd_amt_pv.pct_change(20)*100
sd_vpdiv_rank = vp_div.rank(ascending=False, axis=1)
```
THS数据源没有这3个排名，会自动跳过。

## L3排名支持（2026-04-28修复）

### Bug：L3行业排名线是水平直线
原`industry_crab_universal.py`排名计算只有L2和L1两个分支，**L3没有分支**。L3行业走到`get_rank_series`时rank_df为空，返回fallback=65的常量 → 两条排名线都是水平直线。

### 修复：另存为`industry_crab_l3.py`
在L1分支后新增`elif MAP_TABLE == 'stock_industry_l3_map'`分支：
- 排名截面：336个L3行业（vs L2的131个、L1的31个）
- 包含全部5个排名指标：成交额、换手率、MA20偏离、波动率偏斜、多空力量
- fallback值：168（336的中位数）
- 原脚本`industry_crab_universal.py`不动

### C5/A2信号行业必须用L3版
C5和A2策略触发的都是L3级行业（焦煤、宠物食品、固废治理、焦炭Ⅲ等），必须用`industry_crab_l3.py`才能看到真实的排名变化。用原版只会出直线。

### 运行
```bash
# L3行业（C5/A2信号目标）
python3 scripts/industry_crab_l3.py 焦煤
python3 scripts/industry_crab_l3.py 宠物食品

# L1/L2/THS行业（仍用原版）
python3 scripts/industry_crab_universal.py 煤炭
python3 scripts/industry_crab_universal.py 半导体
```

## 输出
主螃蟹图：
- `~/Projects/stock/output/industry/<行业>_1y.png` (244 bars)
- `~/Projects/stock/output/industry/<行业>_2y.png` (488 bars)
- `~/Projects/stock/output/industry/<行业>_5y.png` (260 bars)

独立趋势指标图（L2/L1/L3行业均生成）：
- `~/Projects/stock/output/industry/<行业>_趋势指标_1y/2y/5y.png`（3线合一：MA20偏离+波动率偏斜+多空力量）

## 常见问题

### 排名轴顶部线超出
原因：rk_lo设为max(1, rk_min-1)，当排名到#1时ylim只到1，线会顶出去。
修复：`rk_lo = max(0, int(rk_min) - 2)`，留2格余量。

### 用户说"保留XX"时绝对不能替换
教训：用户指出某指标与趋势弱相关，不代表要删掉它。用户明确说保留的必须保留。如果想加新指标，先问再做，不要自作主张替换。

### 新指标必须独立成图，不能叠到主图
教训：用户明确拒绝5线并列。新指标单独一张图（draw_single_rank），跟主螃蟹图分开。主图永远只有2条线（成交额+换手率）。

### 行业解析优先级：L2 > L1 > THS
L2数据最全（有OHLC+可算最多指标），THS数据少只能算基础排名。解析行业时必须先查L2再查L1，THS作最后fallback。rank_explorer.py最初反了这顺序导致L2行业只出3张图。

### 排名坐标轴混乱
排名线必须画在ax2(twinx)上，不能画在ax（价格坐标系）上。

## 飞书发图
用 feishu-file-send skill（上传im/v1/files, file_type=stream → 发送im/v1/messages, msg_type=file）。
chat_id: `oc_c47f83d362d29eff5fc0cce89fb7e76c`
