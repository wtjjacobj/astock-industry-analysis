"""
行业板块轮动 Bump Chart — TOP 10 industry rank changes over 3 periods.
Dark themed, using chart_style template.
"""

import sys, os
sys.path.insert(0, os.path.expanduser('~/Projects/stock/scripts'))

import duckdb
import numpy as np
import pandas as pd

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

from chart_style import STYLE, get_font, setup_axes, adaptive_text_color, save_fig

DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')

# ── 1. Get 3 target dates ──────────────────────────────────────────
con = duckdb.connect(DB, read_only=True)
dates_row = con.execute(
    "SELECT DISTINCT date FROM stock_daily ORDER BY date DESC LIMIT 10"
).fetchall()
all_dates = [r[0] for r in dates_row]

today = all_dates[0]           # latest
yesterday = all_dates[1]       # 1 day before
five_days_ago = all_dates[4] if len(all_dates) > 4 else all_dates[-1]  # ~5 trading days before
target_dates = [five_days_ago, yesterday, today]
print(f"Target dates: {target_dates}")

# For each date, need previous-day close to compute momentum
# So also fetch the day before each target date for close change
all_dates_set = set(all_dates)

def prev_date(d):
    """Get the trading day before d from our date list."""
    idx = all_dates.index(d)
    return all_dates[idx + 1] if idx + 1 < len(all_dates) else None

prev_dates = {}
for d in target_dates:
    pd_ = prev_date(d)
    if pd_:
        prev_dates[d] = pd_
    else:
        print(f"Warning: no previous date for {d}")

print(f"Previous dates map: {prev_dates}")

# ── 2. Compute composite score per industry per date ────────────────
all_scores = []

for d in target_dates:
    pd_ = prev_dates.get(d)
    
    # Today's data
    q = f"""
    SELECT s.code, s.amount, s.turnover, s.close,
           m.industry_name
    FROM stock_daily s
    JOIN stock_industry_map m ON s.code = m.code
    WHERE s.date = '{d}'
    """
    df = con.execute(q).fetchdf()
    
    if pd_:
        q_prev = f"""
        SELECT s.code, s.close AS prev_close
        FROM stock_daily s
        WHERE s.date = '{pd_}'
        """
        df_prev = con.execute(q_prev).fetchdf()
        df = df.merge(df_prev, on='code', how='left')
        df['chg_pct'] = (df['close'] - df['prev_close']) / df['prev_close'] * 100
        df['chg_pct'] = df['chg_pct'].fillna(0)
    else:
        df['chg_pct'] = 0.0
    
    # Per-industry aggregation
    grp = df.groupby('industry_name')
    
    # amount_pct = percentile of SUM(amount)
    ind_amount = grp['amount'].sum().reset_index()
    ind_amount.columns = ['industry_name', 'total_amount']
    ind_amount['amount_pct'] = ind_amount['total_amount'].rank(pct=True) * 100
    
    # turnover_pct = percentile of weighted avg turnover
    df['amt_turnover'] = df['amount'] * df['turnover']
    wt = df.groupby('industry_name').apply(
        lambda g: g['amt_turnover'].sum() / g['amount'].sum() * 100 if g['amount'].sum() > 0 else 0,
        include_groups=False
    ).reset_index()
    wt.columns = ['industry_name', 'weighted_turnover']
    wt['turnover_pct'] = wt['weighted_turnover'].rank(pct=True) * 100
    
    # momentum_pct = percentile of avg close change %
    ind_momentum = grp['chg_pct'].mean().reset_index()
    ind_momentum.columns = ['industry_name', 'avg_chg']
    ind_momentum['momentum_pct'] = ind_momentum['avg_chg'].rank(pct=True) * 100
    
    # Merge
    merged = ind_amount[['industry_name', 'amount_pct']].merge(
        wt[['industry_name', 'turnover_pct']], on='industry_name'
    ).merge(
        ind_momentum[['industry_name', 'momentum_pct']], on='industry_name'
    )
    
    # Composite score
    merged['score'] = merged['amount_pct'] * 0.3 + merged['turnover_pct'] * 0.3 + merged['momentum_pct'] * 0.4
    merged['date'] = d
    
    all_scores.append(merged)

con.close()

df_scores = pd.concat(all_scores, ignore_index=True)

# ── 3. Rank per date ────────────────────────────────────────────────
df_scores['rank'] = df_scores.groupby('date')['score'].rank(ascending=False, method='first').astype(int)

# ── 4. Select TOP 10 by today's score ───────────────────────────────
today_top10 = df_scores[df_scores['date'] == today].nlargest(10, 'score')['industry_name'].tolist()
print(f"Today's TOP 10: {today_top10}")

# Filter to only top10 industries across all dates
df_plot = df_scores[df_scores['industry_name'].isin(today_top10)].copy()

# ── 5. Draw bump chart ──────────────────────────────────────────────
colors = ['#ef5350','#ff9800','#26a69a','#42a5f5','#ab47bc',
          '#66bb6a','#ec407a','#ffa726','#5c6bc0','#78909c']

# Map industry to color by today's rank
today_ranks = df_plot[df_plot['date'] == today].set_index('industry_name')['rank'].to_dict()
sorted_industries = sorted(today_ranks, key=today_ranks.get)
color_map = {ind: colors[i] for i, ind in enumerate(sorted_industries)}

fig, ax = plt.subplots(figsize=(14, 10), facecolor=STYLE['bg'])
ax.set_facecolor(STYLE['panel'])

# X positions
x_labels = ['5日前', '昨日', '今日']
x_pos = [0, 1, 2]

for ind in sorted_industries:
    ind_data = df_plot[df_plot['industry_name'] == ind].sort_values('date')
    ranks = ind_data['rank'].tolist()
    c = color_map[ind]
    
    ax.plot(x_pos, ranks, color=c, linewidth=2.5, alpha=0.85, zorder=2)
    ax.scatter(x_pos, ranks, color=c, s=120, edgecolors='none', zorder=3)
    
    # Label at rightmost point
    today_rank = today_ranks.get(ind, 99)
    ax.text(2.08, today_rank, ind, fontproperties=get_font(13, bold=True),
            color=c, va='center', ha='left', zorder=4)

# Grid: horizontal only
ax.yaxis.grid(True, color=STYLE['grid'], alpha=STYLE['grid_alpha'], linewidth=STYLE['grid_lw'])
ax.xaxis.grid(False)
ax.set_axisbelow(True)

# X-axis
ax.set_xticks(x_pos)
ax.set_xticklabels(x_labels)
ax.set_xlim(-0.3, 2.85)

# Y-axis: inverted, 1 at top
ax.set_ylim(10.5, 0.5)
ax.set_yticks(range(1, 11))
ax.set_yticklabels([str(i) for i in range(1, 11)])

# Tick styling
ax.tick_params(axis='both', colors=STYLE['text'], labelsize=STYLE['tick_size'],
               length=6, width=1.5, direction='in')

# Tick label fonts
fp_tick = get_font(STYLE['tick_size'], bold=False)
for label in ax.get_xticklabels():
    label.set_fontproperties(fp_tick)
    label.set_color(STYLE['text'])
for label in ax.get_yticklabels():
    label.set_fontproperties(fp_tick)
    label.set_color(STYLE['text'])

# Spines
for spine in ax.spines.values():
    spine.set_color(STYLE['spine'])
    spine.set_linewidth(STYLE['spine_lw'])

# Title
ax.set_title('行业板块轮动', fontproperties=get_font(STYLE['title_size']),
             color=STYLE['text'], pad=20)

# Date subtitle
date_str = f"{five_days_ago} → {yesterday} → {today}"
ax.text(0.5, 1.02, date_str, transform=ax.transAxes, ha='center',
        fontproperties=get_font(12, bold=False), color=STYLE['text_dim'])

out = save_fig(fig, 'sector_rotation.png')
print(f"\nDone! Chart saved to: {out}")
