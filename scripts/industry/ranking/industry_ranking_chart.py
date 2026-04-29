#!/usr/bin/env python3
"""
申万一级行业综合评分排名 — Horizontal Bar Chart
Composite score = weighted percentile ranking across multiple dimensions.
"""

import sys, os
sys.path.insert(0, os.path.dirname(__file__))

import duckdb
import numpy as np
import pandas as pd

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.cm as cm
from matplotlib.colors import Normalize

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

from chart_style import STYLE, get_font, setup_axes, adaptive_text_color, save_fig

# ─── 1. Load data ───────────────────────────────────────────────
DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
con = duckdb.connect(DB, read_only=True)

# Get the latest date and 5 trading days before
dates_df = con.execute("""
    SELECT DISTINCT date FROM stock_daily ORDER BY date DESC LIMIT 10
""").fetchdf()
latest_date = dates_df['date'].iloc[0]
# 5th most recent date for 5d momentum
date_5d = dates_df['date'].iloc[4] if len(dates_df) >= 5 else dates_df['date'].iloc[-1]
date_1d_prev = dates_df['date'].iloc[1] if len(dates_df) >= 2 else dates_df['date'].iloc[-1]

print(f"Latest date: {latest_date}, 1d prev: {date_1d_prev}, 5d prev: {date_5d}")

# ─── 2. Compute metrics per industry ────────────────────────────

# A) Total amount (SUM of amount) — use recent 5 days for better signal
df_amount = con.execute(f"""
    SELECT m.industry_name,
           SUM(d.amount) AS total_amount
    FROM stock_daily d
    JOIN stock_industry_map m ON d.code = m.code
    WHERE d.date >= '{date_5d}'
    GROUP BY m.industry_name
""").fetchdf()

# B) Turnover weighted average (recent 5 days)
df_turnover = con.execute(f"""
    SELECT m.industry_name,
           SUM(d.amount * d.turnover) / SUM(d.amount) * 100 AS turnover_wavg
    FROM stock_daily d
    JOIN stock_industry_map m ON d.code = m.code
    WHERE d.date >= '{date_5d}' AND d.amount > 0
    GROUP BY m.industry_name
""").fetchdf()

# C) Momentum 1d: average close change % from prev day to latest
df_mom1d = con.execute(f"""
    WITH latest AS (
        SELECT d.code, d.close AS close_latest
        FROM stock_daily d
        WHERE d.date = '{latest_date}'
    ),
    prev AS (
        SELECT d.code, d.close AS close_prev
        FROM stock_daily d
        WHERE d.date = '{date_1d_prev}'
    )
    SELECT m.industry_name,
           AVG((l.close_latest - p.close_prev) / NULLIF(p.close_prev, 0) * 100) AS momentum_1d
    FROM latest l
    JOIN prev p ON l.code = p.code
    JOIN stock_industry_map m ON l.code = m.code
    GROUP BY m.industry_name
""").fetchdf()

# D) Momentum 5d: average close change % from 5 days ago to latest
df_mom5d = con.execute(f"""
    WITH latest AS (
        SELECT d.code, d.close AS close_latest
        FROM stock_daily d
        WHERE d.date = '{latest_date}'
    ),
    prev5 AS (
        SELECT d.code, d.close AS close_5d
        FROM stock_daily d
        WHERE d.date = '{date_5d}'
    )
    SELECT m.industry_name,
           AVG((l.close_latest - p.close_5d) / NULLIF(p.close_5d, 0) * 100) AS momentum_5d
    FROM latest l
    JOIN prev5 p ON l.code = p.code
    JOIN stock_industry_map m ON l.code = m.code
    GROUP BY m.industry_name
""").fetchdf()

# E) Advance ratio: % of stocks with positive 1d change
df_advance = con.execute(f"""
    WITH latest AS (
        SELECT d.code, d.close AS close_latest
        FROM stock_daily d
        WHERE d.date = '{latest_date}'
    ),
    prev AS (
        SELECT d.code, d.close AS close_prev
        FROM stock_daily d
        WHERE d.date = '{date_1d_prev}'
    )
    SELECT m.industry_name,
           COUNT(*) AS total_stocks,
           SUM(CASE WHEN l.close_latest > p.close_prev THEN 1 ELSE 0 END) AS advancing
    FROM latest l
    JOIN prev p ON l.code = p.code
    JOIN stock_industry_map m ON l.code = m.code
    GROUP BY m.industry_name
""").fetchdf()

con.close()

# ─── 3. Merge & compute composite score ─────────────────────────
from functools import reduce
dfs = [df_amount, df_turnover, df_mom1d, df_mom5d, df_advance]
df = reduce(lambda a, b: a.merge(b, on='industry_name', how='outer'), dfs)

# Fill NaN with median for robustness
for col in ['total_amount', 'turnover_wavg', 'momentum_1d', 'momentum_5d']:
    df[col] = df[col].fillna(df[col].median())

# Advance ratio
df['advance_ratio'] = df['advancing'] / df['total_stocks']
df['advance_ratio'] = df['advance_ratio'].fillna(0.5)

# Percentile ranking (0-100)
def pct_rank(series):
    return series.rank(pct=True) * 100

df['pct_amount']    = pct_rank(df['total_amount'])
df['pct_turnover']  = pct_rank(df['turnover_wavg'])
df['pct_mom1d']     = pct_rank(df['momentum_1d'])
df['pct_mom5d']     = pct_rank(df['momentum_5d'])
df['pct_advance']   = pct_rank(df['advance_ratio'])

# Weights: total = 0.45, normalize to 1.0
weights = {
    'amount':   0.08,
    'turnover': 0.07,
    'mom1d':    0.10,
    'mom5d':    0.15,
    'advance':  0.05,
}
w_sum = sum(weights.values())  # 0.45

df['composite_score'] = (
    df['pct_amount']   * weights['amount']   / w_sum +
    df['pct_turnover'] * weights['turnover'] / w_sum +
    df['pct_mom1d']    * weights['mom1d']    / w_sum +
    df['pct_mom5d']    * weights['mom5d']    / w_sum +
    df['pct_advance']  * weights['advance']  / w_sum
)

# Sort ascending for horizontal bar (bottom=lowest, top=highest)
df = df.sort_values('composite_score', ascending=True).reset_index(drop=True)
print(f"\n{len(df)} industries scored.")
print(df[['industry_name', 'composite_score', 'momentum_1d', 'momentum_5d']].to_string())

# ─── 4. Draw chart ──────────────────────────────────────────────
os.makedirs(os.path.expanduser(STYLE['output_dir']), exist_ok=True)

fig, ax = plt.subplots(figsize=(14, 12), facecolor=STYLE['bg'])
ax.set_facecolor(STYLE['panel'])

n = len(df)
y_pos = np.arange(n)
scores = df['composite_score'].values
names = df['industry_name'].values

# Color mapping
norm = Normalize(vmin=scores.min(), vmax=scores.max())
cmap = cm.get_cmap(STYLE['cmap'])
colors = [cmap(norm(s)) for s in scores]

# Draw bars
bars = ax.barh(y_pos, scores, height=0.72, color=colors, edgecolor='none', zorder=3)

# Labels: industry name on left (y-axis)
ax.set_yticks(y_pos)
ax.set_yticklabels(names, fontproperties=get_font(13, bold=False), color=STYLE['text'])

# Score label on the right end of each bar
for i, (bar, score) in enumerate(zip(bars, scores)):
    # Score text to the right of bar
    txt_color = adaptive_text_color(cmap(norm(score)))
    ax.text(score + 0.8, y_pos[i], f'{score:.1f}',
            va='center', ha='left', fontsize=12, fontweight='bold',
            fontproperties=get_font(12, bold=True),
            color=STYLE['text'])

# Setup axes
setup_axes(ax, title='申万一级行业综合评分排名')
ax.set_xlabel('综合评分', fontproperties=get_font(STYLE['label_size']),
              color=STYLE['text'], labelpad=12)

# Limit x-axis to give room for score labels
ax.set_xlim(0, scores.max() + 8)

# Subtle grid only on x
ax.xaxis.grid(True, color=STYLE['grid'], alpha=STYLE['grid_alpha'],
              linewidth=STYLE['grid_lw'], linestyle='--')
ax.yaxis.grid(False)

# Add date annotation
ax.annotate(f'数据日期: {latest_date}', xy=(0.98, 0.01),
            xycoords='axes fraction', ha='right', va='bottom',
            fontsize=10, color=STYLE['text_dim'],
            fontproperties=get_font(10, bold=False))

# Save
out = save_fig(fig, 'industry_ranking.png')
print(f"\nDone! Chart saved to: {out}")
