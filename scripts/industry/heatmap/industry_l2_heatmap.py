#!/usr/bin/env python3
"""
申万二级行业(131个)多维度评分热力图 — 确认版暗色风格
Reads DuckDB → computes 5 scoring dimensions → percentile ranks → TOP40 heatmap.
Style: BG=#2b2b2b, PANEL=#333333, GRID=#444444, TEXT=#e0e0e0, SPINE=#666666, STHeiti Medium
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

from chart_style import STYLE, get_font, adaptive_text_color, save_fig

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

# ── Confirmed dark style overrides ──
BG       = '#2b2b2b'
PANEL    = '#333333'
GRID     = '#444444'
TEXT     = '#e0e0e0'
TEXT_DIM = '#888888'
SPINE    = '#666666'
TOP_N    = 40  # Only show top 40 by composite score

# ── 1. Data ──────────────────────────────────────────────────────────────────
DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
con = duckdb.connect(DB, read_only=True)

latest_date = con.execute("""
    SELECT MAX(date) FROM stock_daily
    WHERE amount > 0
""").fetchone()[0]

# 5-day window for momentum
date_5d = con.execute(f"""
    SELECT DISTINCT date FROM stock_daily
    WHERE date <= '{latest_date}'
    ORDER BY date DESC LIMIT 5
""").fetchdf()['date'].tolist()

date_1d = date_5d[:2]  # latest 2 dates for 1-day change

sql = f"""
WITH latest_close AS (
    SELECT code, close AS close_t0
    FROM stock_daily
    WHERE date = '{date_1d[0]}' AND amount > 0
),
prev_1d AS (
    SELECT code, close AS close_t1
    FROM stock_daily
    WHERE date = '{date_1d[1]}' AND amount > 0
),
prev_5d AS (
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
    JOIN stock_industry_l2_map m ON d.code = m.code
    JOIN latest_close lc         ON d.code = lc.code
    LEFT JOIN prev_1d p1         ON d.code = p1.code
    LEFT JOIN prev_5d p5         ON d.code = p5.code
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

print(f"Date: {latest_date}, L2 Industries: {len(df)}")

# ── 2. Percentile rank ──────────────────────────────────────────────────────
def pct_rank(s):
    """Percentile rank 0-100 across industries (higher = better)."""
    return s.rank(pct=True).mul(100).round(1)

metrics = {
    'amount':        '成交额',
    'turnover_wavg': '换手率',
    'momentum_1d':   '1日动量',
    'momentum_5d':   '5日动量',
    'advance_ratio': '涨幅比',
}

for col in metrics:
    df[f'{col}_pct'] = pct_rank(df[col])

# Composite score = average percentile
pct_cols = [f'{c}_pct' for c in metrics]
df['avg_pct'] = df[pct_cols].mean(axis=1)

# Sort ascending for imshow (bottom=worst, top=best)
df = df.sort_values('avg_pct', ascending=True).reset_index(drop=True)

# Keep only TOP40
df_show = df.tail(TOP_N).reset_index(drop=True)

print(f"Total: {len(df)} industries, showing TOP {TOP_N}")
print(f"Score range: {df_show['avg_pct'].min():.1f} ~ {df_show['avg_pct'].max():.1f}")

# ── 3. Heatmap ──────────────────────────────────────────────────────────────
data = df_show[pct_cols].values  # (40, 5)
industries = df_show['industry_name'].values
dim_labels = list(metrics.values())

nrows, ncols = data.shape

fig, ax = plt.subplots(figsize=(10, 18), facecolor=BG)
ax.set_facecolor(PANEL)

cmap = matplotlib.colormaps.get_cmap('RdYlBu_r')
norm = mcolors.Normalize(vmin=0, vmax=100)

im = ax.imshow(data, cmap=cmap, norm=norm, aspect='auto', interpolation='nearest')

# Cell annotations
fp_cell = get_font(size=11, bold=True)
for i in range(nrows):
    for j in range(ncols):
        val = data[i, j]
        rgba = cmap(norm(val))
        color = adaptive_text_color(rgba)
        ax.text(j, i, f'{val:.0f}', ha='center', va='center',
                fontproperties=fp_cell, color=color, fontsize=11, fontweight='bold')

# Y-axis: industry names (bottom→top = ascending score)
fp_y = get_font(size=10, bold=False)
ax.set_yticks(range(nrows))
ax.set_yticklabels(industries)
for lbl in ax.get_yticklabels():
    lbl.set_fontproperties(fp_y)
    lbl.set_color(TEXT)
    lbl.set_fontsize(10)

# X-axis: dimension names
fp_x = get_font(size=13, bold=True)
ax.set_xticks(range(ncols))
ax.set_xticklabels(dim_labels)
for lbl in ax.get_xticklabels():
    lbl.set_fontproperties(fp_x)
    lbl.set_color(TEXT)
    lbl.set_fontsize(13)

# Grid lines for cell borders
ax.set_xticks(np.arange(-0.5, ncols, 1), minor=True)
ax.set_yticks(np.arange(-0.5, nrows, 1), minor=True)
ax.grid(which='minor', color=GRID, linewidth=0.5)
ax.tick_params(which='minor', size=0)

# Spines
for spine in ax.spines.values():
    spine.set_color(SPINE)
    spine.set_linewidth(1.8)

ax.tick_params(axis='both', colors=TEXT, length=0)

# Title
fp_title = get_font(size=20, bold=True)
ax.set_title(f'申万二级行业多维度评分热力图 TOP{TOP_N}', fontproperties=fp_title,
             color=TEXT, pad=20)

# Subtitle
fp_sub = get_font(size=12, bold=False)
ax.text(0.5, 1.015,
        f'数据日期: {latest_date}  |  共{len(df)}个行业  |  按综合评分升序（顶部=最强）',
        transform=ax.transAxes, ha='center', va='bottom',
        fontproperties=fp_sub, color=TEXT_DIM)

# Colorbar
cbar = fig.colorbar(im, ax=ax, shrink=0.4, pad=0.03, aspect=25)
cbar.set_label('百分位排名', fontproperties=get_font(12), color=TEXT)
cbar.ax.tick_params(colors=TEXT, labelsize=10)
cbar.outline.set_edgecolor(SPINE)
for lbl in cbar.ax.get_yticklabels():
    lbl.set_fontproperties(get_font(10, bold=False))
    lbl.set_color(TEXT)

plt.tight_layout(rect=[0, 0, 1, 0.97])
save_fig(fig, 'industry_l2_heatmap.png')

print(f"\n✅ Done. TOP{TOP_N} by composite score (top=best):")
for i, row in df_show.iterrows():
    print(f"  {row['industry_name']:12s}  avg={row['avg_pct']:.1f}  "
          f"成交额={row['amount_pct']:.0f}  换手率={row['turnover_wavg_pct']:.0f}  "
          f"1日={row['momentum_1d_pct']:.0f}  5日={row['momentum_5d_pct']:.0f}  "
          f"涨幅比={row['advance_ratio_pct']:.0f}")
