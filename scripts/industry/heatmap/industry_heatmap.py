"""
申万一级行业多维度评分热力图
Reads DuckDB → computes 5 scoring dimensions → percentile ranks → dark-themed heatmap.
"""
import sys, os
sys.path.insert(0, os.path.expanduser('~/Projects/stock/scripts'))

import duckdb
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
from matplotlib.font_manager import FontProperties

from chart_style import STYLE, get_font, setup_axes, adaptive_text_color, save_fig

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

# ── 1. Data ──────────────────────────────────────────────────────────────────
DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
con = duckdb.connect(DB, read_only=True)

# Get the latest date with sufficient coverage
latest_date = con.execute("""
    SELECT MAX(date) FROM stock_daily
    WHERE amount > 0
""").fetchone()[0]

# 1-day & 5-day momentum windows
date_5d = con.execute(f"""
    SELECT DISTINCT date FROM stock_daily
    WHERE date <= '{latest_date}'
    ORDER BY date DESC LIMIT 5
""").fetchdf()['date'].tolist()

date_1d = date_5d[:2]  # latest 2 dates for 1-day change

sql = f"""
WITH latest_close AS (
    -- close on the latest date
    SELECT code, close AS close_t0
    FROM stock_daily
    WHERE date = '{date_1d[0]}' AND amount > 0
),
prev_1d AS (
    -- close 1 day before
    SELECT code, close AS close_t1
    FROM stock_daily
    WHERE date = '{date_1d[1]}' AND amount > 0
),
prev_5d AS (
    -- close 5 days before
    SELECT code, close AS close_t5
    FROM stock_daily
    WHERE date = '{date_5d[-1]}' AND amount > 0
),
base AS (
    SELECT
        d.code,
        d.amount,
        d.turnover,
        m.industry_name,
        lc.close_t0,
        p1.close_t1,
        p5.close_t5
    FROM stock_daily d
    JOIN stock_industry_map m ON d.code = m.code
    JOIN latest_close lc       ON d.code = lc.code
    LEFT JOIN prev_1d p1       ON d.code = p1.code
    LEFT JOIN prev_5d p5       ON d.code = p5.code
    WHERE d.date = '{date_1d[0]}' AND d.amount > 0
)
SELECT
    industry_name,
    SUM(amount)                                         AS amount,
    SUM(amount * turnover) / NULLIF(SUM(amount), 0) * 100  AS turnover_wavg,
    AVG((close_t0 - close_t1) / NULLIF(close_t1, 0) * 100)  AS momentum_1d,
    AVG((close_t0 - close_t5) / NULLIF(close_t5, 0) * 100)  AS momentum_5d,
    SUM(CASE WHEN close_t1 > 0 AND close_t0 > close_t1 THEN 1 ELSE 0 END)::DOUBLE
        / NULLIF(COUNT(CASE WHEN close_t1 > 0 THEN 1 END), 0) * 100 AS advance_ratio
FROM base
GROUP BY industry_name
ORDER BY industry_name
"""
df = con.execute(sql).fetchdf()
con.close()

print(f"Date: {latest_date}, Industries: {len(df)}")
print(df.to_string(index=False))

# ── 2. Percentile rank ──────────────────────────────────────────────────────
def pct_rank(s):
    """Percentile rank 0-100 across industries (higher = better)."""
    return s.rank(pct=True).mul(100).round(1)

metrics = {
    'amount':        '资金规模',
    'turnover_wavg': '换手率',
    'momentum_1d':   '1日动量',
    'momentum_5d':   '5日动量',
    'advance_ratio': '涨幅比',
}

for col in metrics:
    df[f'{col}_pct'] = pct_rank(df[col])

# Sort by average percentile (descending = best on top)
pct_cols = [f'{c}_pct' for c in metrics]
df['avg_pct'] = df[pct_cols].mean(axis=1)
df = df.sort_values('avg_pct', ascending=True).reset_index(drop=True)  # ascending for imshow bottom-up

# ── 3. Heatmap ──────────────────────────────────────────────────────────────
data = df[pct_cols].values  # (31, 5)
industries = df['industry_name'].values
dim_labels = list(metrics.values())

fig, ax = plt.subplots(figsize=(14, 14), facecolor=STYLE['bg'])
ax.set_facecolor(STYLE['bg'])

cmap = matplotlib.colormaps.get_cmap('RdYlBu_r')
norm = mcolors.Normalize(vmin=0, vmax=100)

im = ax.imshow(data, cmap=cmap, norm=norm, aspect='auto', interpolation='nearest')

# Cell annotations
fp_cell = get_font(size=12, bold=True)
for i in range(data.shape[0]):
    for j in range(data.shape[1]):
        val = data[i, j]
        rgba = cmap(norm(val))
        color = adaptive_text_color(rgba)
        ax.text(j, i, f'{val:.0f}', ha='center', va='center',
                fontproperties=fp_cell, color=color, fontsize=12, fontweight='bold')

# Y-axis: industry names (bottom → top = ascending avg)
fp_y = get_font(size=11, bold=True)
ax.set_yticks(range(len(industries)))
ax.set_yticklabels(industries)
for lbl in ax.get_yticklabels():
    lbl.set_fontproperties(fp_y)
    lbl.set_color(STYLE['text'])
    lbl.set_fontsize(11)

# X-axis: dimension names
fp_x = get_font(size=12, bold=True)
ax.set_xticks(range(len(dim_labels)))
ax.set_xticklabels(dim_labels)
for lbl in ax.get_xticklabels():
    lbl.set_fontproperties(fp_x)
    lbl.set_color(STYLE['text'])
    lbl.set_fontsize(12)

# Grid lines (thin white for cell borders)
ax.set_xticks(np.arange(-0.5, len(dim_labels), 1), minor=True)
ax.set_yticks(np.arange(-0.5, len(industries), 1), minor=True)
ax.grid(which='minor', color='#444444', linewidth=0.5)
ax.tick_params(which='minor', size=0)

# Spines
for spine in ax.spines.values():
    spine.set_color(STYLE['spine'])
    spine.set_linewidth(STYLE['spine_lw'])

ax.tick_params(axis='both', colors=STYLE['text'], length=0)

# Title
fp_title = get_font(size=STYLE['title_size'], bold=True)
ax.set_title('申万一级行业多维度评分热力图', fontproperties=fp_title,
             color=STYLE['text'], pad=20)

# Subtitle with date
fp_sub = get_font(size=13, bold=False)
ax.text(0.5, 1.02, f'数据日期: {latest_date}  |  按综合均分升序排列',
        transform=ax.transAxes, ha='center', va='bottom',
        fontproperties=fp_sub, color=STYLE['text_dim'])

# Colorbar
cbar = fig.colorbar(im, ax=ax, shrink=0.6, pad=0.02)
cbar.set_label('百分位排名', fontproperties=get_font(13), color=STYLE['text'])
cbar.ax.tick_params(colors=STYLE['text'])
cbar.outline.set_edgecolor(STYLE['spine'])
for lbl in cbar.ax.get_yticklabels():
    lbl.set_fontproperties(get_font(10, bold=False))
    lbl.set_color(STYLE['text'])

plt.tight_layout(rect=[0, 0, 1, 0.97])
save_fig(fig, 'industry_heatmap.png')

print("\n✅ Done. Industries sorted by avg percentile (bottom=best):")
for i, row in df.iterrows():
    print(f"  {row['industry_name']:8s}  avg={row['avg_pct']:.1f}  "
          f"资金={row['amount_pct']:.0f}  换手={row['turnover_wavg_pct']:.0f}  "
          f"1日={row['momentum_1d_pct']:.0f}  5日={row['momentum_5d_pct']:.0f}  "
          f"涨幅比={row['advance_ratio_pct']:.0f}")
