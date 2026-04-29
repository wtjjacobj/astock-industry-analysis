"""
单行业指数走势 + 排名变化叠加图
数据源：THS 90行业日线 (312个交易日)
左轴：行业指数收盘价
右轴(反转)：综合排名(1=最强, 90=最弱)
"""
import os
import duckdb
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

# ---- Font ----
font_path = "/System/Library/Fonts/STHeiti Medium.ttc"
fp_title = FontProperties(fname=font_path, size=20, weight='bold')
fp_label = FontProperties(fname=font_path, size=15, weight='bold')
fp_tick = FontProperties(fname=font_path, size=12)
fp_legend = FontProperties(fname=font_path, size=12)
fp_subtitle = FontProperties(fname=font_path, size=13)

# ---- Color Palette ----
BG = '#1c1c1c'
PANEL = '#252525'
GRID = '#3a3a3a'
TEXT = '#e0e0e0'
TEXT_DIM = '#888888'
SPINE = '#666666'
PRICE_COLOR = '#58a6ff'
RANK_COLOR = '#ef5350'

# ---- Data ----
con = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)

# Get all THS daily data
df = con.execute("""
    SELECT industry_name, date, open, high, low, close, amount
    FROM ths_industry_daily
    ORDER BY date, industry_name
""").fetchdf()

con.close()

# ---- Compute daily ranking ----
# Score = amount_pctile * 0.4 + momentum_pctile * 0.6
# momentum = (close - close_5d_ago) / close_5d_ago

# Pivot for easier computation
dates = sorted(df['date'].unique())
industries = sorted(df['industry_name'].unique())

# Build index close pivot and amount pivot
close_pivot = df.pivot(index='date', columns='industry_name', values='close').sort_index()
amount_pivot = df.pivot(index='date', columns='industry_name', values='amount').sort_index()

# Compute 5-day momentum
momentum_pivot = close_pivot.pct_change(5) * 100

# Daily composite score = amount percentile * 0.4 + momentum percentile * 0.6
from scipy.stats import rankdata

scores_df = close_pivot.copy() * 0  # same shape, all zeros

for date in close_pivot.index:
    amt_row = amount_pivot.loc[date].dropna()
    mom_row = momentum_pivot.loc[date].dropna()
    
    # Percentile ranking (0-100)
    common = amt_row.index.intersection(mom_row.index)
    if len(common) < 5:
        continue
    
    amt_pct = amt_row[common].rank(pct=True) * 100
    mom_pct = mom_row[common].rank(pct=True) * 100
    
    composite = amt_pct * 0.4 + mom_pct * 0.6
    scores_df.loc[date, common] = composite

# Rank from score (1 = best/highest score)
ranks_df = scores_df.rank(ascending=False, axis=1)

# ---- Pick a target industry for demo ----
# Let user choose; default to 半导体
target = '半导体'

if target not in close_pivot.columns:
    print(f"Available: {list(close_pivot.columns)[:10]}...")
    target = close_pivot.columns[0]

target_close = close_pivot[target].dropna()
target_rank = ranks_df[target].dropna()

# Align indices
common_idx = target_close.index.intersection(target_rank.index)
target_close = target_close.loc[common_idx]
target_rank = target_rank.loc[common_idx]

# ---- Plot ----
fig, ax1 = plt.subplots(figsize=(16, 9), facecolor=BG)
ax1.set_facecolor(PANEL)

# Grid
ax1.grid(True, color=GRID, alpha=0.5, linewidth=0.6)
ax1.set_axisbelow(True)

# Left axis: Index price
x = np.arange(len(common_idx))
line1 = ax1.plot(x, target_close.values, color=PRICE_COLOR, linewidth=2.2, 
                 label='行业指数', zorder=3)
ax1.fill_between(x, target_close.values, alpha=0.08, color=PRICE_COLOR)

# Fill regions where rank improves (rank decreasing)
rank_vals = target_rank.values
price_vals = target_close.values

ax1.set_ylabel('行业指数', fontproperties=fp_label, color=PRICE_COLOR, labelpad=12)
ax1.tick_params(axis='y', colors=PRICE_COLOR, labelsize=12, direction='in')
ax1.set_xlim(0, len(x)-1)

# Right axis: Rank (inverted, 1 at top)
ax2 = ax1.twinx()
line2 = ax2.plot(x, rank_vals, color=RANK_COLOR, linewidth=2.0, alpha=0.85,
                 linestyle='-', label='综合排名', zorder=3)
ax2.fill_between(x, rank_vals, 90, alpha=0.06, color=RANK_COLOR)
ax2.invert_yaxis()
ax2.set_ylabel('综合排名', fontproperties=fp_label, color=RANK_COLOR, labelpad=12)
ax2.set_ylim(90, 1)
ax2.tick_params(axis='y', colors=RANK_COLOR, labelsize=12, direction='in')

# X-axis: dates (show every 20th trading day)
tick_step = max(1, len(common_idx) // 15)
tick_positions = list(range(0, len(common_idx), tick_step))
tick_labels = [str(common_idx[i]) for i in tick_positions]
ax1.set_xticks(tick_positions)
ax1.set_xticklabels(tick_labels, rotation=30, ha='right')

for label in ax1.get_xticklabels():
    label.set_fontproperties(fp_tick)
    label.set_color(TEXT_DIM)

# Spines
for spine in ax1.spines.values():
    spine.set_color(SPINE)
    spine.set_linewidth(1.8)
for spine in ax2.spines.values():
    spine.set_color(SPINE)
    spine.set_linewidth(1.8)

# Highlight zones: top-10 rank = green band, bottom-30 = red band
ax2.axhspan(1, 10, alpha=0.06, color='#26a69a', zorder=0)
ax2.axhspan(60, 90, alpha=0.06, color='#ef5350', zorder=0)
ax2.axhline(y=10, color='#26a69a', linestyle=':', linewidth=1.0, alpha=0.5)
ax2.axhline(y=60, color='#ef5350', linestyle=':', linewidth=1.0, alpha=0.5)

# Annotate rank zones
ax2.text(len(x)*0.02, 5, 'TOP10 强势区', fontproperties=fp_subtitle,
         color='#26a69a', alpha=0.7, va='center')
ax2.text(len(x)*0.02, 75, '弱势区', fontproperties=fp_subtitle,
         color='#ef5350', alpha=0.7, va='center')

# Title
fig.text(0.5, 0.96, f'{target} — 行业指数走势与排名变化',
         fontproperties=fp_title, color=TEXT, ha='center')
fig.text(0.5, 0.93, f'蓝色=行业指数(左轴)  红色=综合排名(右轴，越低越强)  数据范围: {common_idx[0]}~{common_idx[-1]}',
         fontproperties=fp_subtitle, color=TEXT_DIM, ha='center')

# Combined legend
lines = line1 + line2
labels = [l.get_label() for l in lines]
leg = ax1.legend(lines, labels, loc='upper left', fontsize=12,
                 facecolor=PANEL, edgecolor=SPINE, labelcolor=TEXT,
                 prop=fp_legend)

plt.tight_layout(rect=[0.02, 0.02, 0.98, 0.91])

out = os.path.expanduser(f"~/Projects/stock/output/industry/industry_ts_{target}.png")
fig.savefig(out, dpi=180, bbox_inches='tight', facecolor=fig.get_facecolor())
plt.close()
print(f"Saved: {out}")
print(f"Industry: {target}, Days: {len(common_idx)}, Date range: {common_idx[0]}~{common_idx[-1]}")
print(f"Latest rank: {int(rank_vals[-1])}, Latest close: {price_vals[-1]:.1f}")
print(f"Best rank: {int(rank_vals.min())} (day {common_idx[rank_vals.argmin()]})")
print(f"Worst rank: {int(rank_vals.max())} (day {common_idx[rank_vals.argmax()]})")
