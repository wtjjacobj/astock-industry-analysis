"""
Cross-Sectional Momentum Chart
- Heatmap: lookback x forward, showing Q5-Q1 spread
- Reversal quintile bar chart (best pair)
"""
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.colors as mcolors
import warnings
warnings.filterwarnings('ignore')

# Chart style
BG = '#2b2b2b'
PANEL = '#333333'
TEXT = '#e0e0e0'
GRID = '#444444'
ACCENT = '#E86C00'
BLUE = '#2E75B6'
RED = '#C0392B'
GREEN = '#27AE60'

plt.rcParams.update({
    'figure.facecolor': BG,
    'axes.facecolor': PANEL,
    'text.color': TEXT,
    'axes.labelcolor': TEXT,
    'xtick.color': TEXT,
    'ytick.color': TEXT,
    'axes.edgecolor': GRID,
    'grid.color': GRID,
    'grid.alpha': 0.3,
    'font.family': 'Arial',
    'font.size': 11,
})

con = duckdb.connect('data/stock_enhanced.db', read_only=True)
df = con.execute("""
    SELECT industry_code, industry_name, date, close, volume, amount
    FROM ths_industry_daily ORDER BY industry_code, date
""").fetchdf()
con.close()

pivot_close = df.pivot_table(index='date', columns='industry_code', values='close')

lookback_periods = [20, 40, 60, 120]
fwd_periods = [5, 10, 20, 40, 60]

# Compute all results
results = []
for lookback in lookback_periods:
    past_ret = pivot_close.pct_change(lookback)
    for fwd in fwd_periods:
        fwd_ret = pivot_close.pct_change(fwd).shift(-fwd)
        valid = past_ret.dropna(how='all').index.intersection(fwd_ret.dropna(how='all').index)
        all_past, all_fwd = [], []
        for date in valid:
            pv = past_ret.loc[date].dropna()
            fv = fwd_ret.loc[date].dropna()
            common = pv.index.intersection(fv.index)
            if len(common) < 10: continue
            all_past.extend(pv[common].values)
            all_fwd.extend(fv[common].values)
        all_past, all_fwd = np.array(all_past), np.array(all_fwd)
        mask = (np.isfinite(all_past) & np.isfinite(all_fwd) & (np.abs(all_past)<2) & (np.abs(all_fwd)<2))
        all_past, all_fwd = all_past[mask], all_fwd[mask]
        if len(all_past) < 100: continue
        
        rho, pval = stats.spearmanr(all_past, all_fwd)
        df_temp = pd.DataFrame({'past': all_past, 'fwd': all_fwd})
        df_temp['quintile'] = pd.qcut(df_temp['past'], 5, labels=['Q1','Q2','Q3','Q4','Q5'], duplicates='drop')
        q_stats = df_temp.groupby('quintile')['fwd'].agg(['mean', 'median', lambda x: (x>0).mean()])
        q_stats.columns = ['mean_ret', 'med_ret', 'win_rate']
        
        results.append({
            'lookback': lookback, 'forward': fwd, 'rho': rho, 'pval': pval,
            'ls_spread': q_stats.loc['Q5','mean_ret'] - q_stats.loc['Q1','mean_ret'],
            'q1_mean': q_stats.loc['Q1','mean_ret'], 'q5_mean': q_stats.loc['Q5','mean_ret'],
            'q1_win': q_stats.loc['Q1','win_rate'], 'q5_win': q_stats.loc['Q5','win_rate'],
            'q_mean': [q_stats.loc[q,'mean_ret'] for q in ['Q1','Q2','Q3','Q4','Q5']],
            'q_win': [q_stats.loc[q,'win_rate'] for q in ['Q1','Q2','Q3','Q4','Q5']],
        })

res_df = pd.DataFrame(results)

# ============================================================
# Figure: 2x2 layout
# ============================================================
fig = plt.figure(figsize=(18, 14), facecolor=BG)
fig.suptitle('A股行业截面动量分析\nCross-Sectional Momentum (90个THS二级行业, 2021-2026)',
             fontsize=16, fontweight='bold', color=TEXT, y=0.97)

# --- Panel 1: Heatmap of Q5-Q1 spread ---
ax1 = fig.add_subplot(2, 2, 1)
heatmap_data = res_df.pivot(index='lookback', columns='forward', values='ls_spread')
rho_data = res_df.pivot(index='lookback', columns='forward', values='rho')

im = ax1.imshow(heatmap_data.values, cmap='RdYlGn', aspect='auto', 
                vmin=-0.08, vmax=0.02)
ax1.set_xticks(range(len(fwd_periods)))
ax1.set_xticklabels([f'{f}d' for f in fwd_periods])
ax1.set_yticks(range(len(lookback_periods)))
ax1.set_yticklabels([f'{l}d' for l in lookback_periods])
ax1.set_xlabel('Holding Period (Forward)')
ax1.set_ylabel('Formation Period (Lookback)')
ax1.set_title('Q5-Q1 Spread (赢家-输家)', fontsize=13, pad=10)

for i in range(len(lookback_periods)):
    for j in range(len(fwd_periods)):
        val = heatmap_data.values[i, j]
        rho_val = rho_data.values[i, j]
        color = 'white' if abs(val) > 0.04 else TEXT
        ax1.text(j, i, f'{val:.3f}\nρ={rho_val:.3f}', ha='center', va='center',
                fontsize=9, color=color, fontweight='bold')

cbar = plt.colorbar(im, ax=ax1, shrink=0.8, pad=0.02)
cbar.ax.tick_params(colors=TEXT)
cbar.set_label('Q5-Q1 Spread', color=TEXT)

# --- Panel 2: Best reversal quintile bar chart (60d->60d) ---
ax2 = fig.add_subplot(2, 2, 2)
best_idx = res_df['ls_spread'].idxmin()
best = res_df.loc[best_idx]
lb, fw = int(best['lookback']), int(best['forward'])
quintiles = ['Q1(输家)', 'Q2', 'Q3', 'Q4', 'Q5(赢家)']
means = best['q_mean']
wins = best['q_win']

colors = [GREEN if m > 0 else RED for m in means]
bars = ax2.bar(range(5), [m*100 for m in means], color=colors, alpha=0.85, 
               edgecolor='none', width=0.7)

for i, (bar, w) in enumerate(zip(bars, wins)):
    ax2.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.3,
            f'{means[i]*100:.1f}%\n胜率{w*100:.1f}%', ha='center', va='bottom',
            fontsize=10, color=TEXT, fontweight='bold')

ax2.set_xticks(range(5))
ax2.set_xticklabels(quintiles)
ax2.set_ylabel('Mean Forward Return (%)')
ax2.set_title(f'最强反转: {lb}日形成→{fw}日持有\nQ5-Q1={best["ls_spread"]*100:.1f}%',
             fontsize=13, pad=10)
ax2.axhline(y=0, color=GRID, linewidth=1)
ax2.grid(axis='y', alpha=0.3)

# --- Panel 3: Rho heatmap (significance) ---
ax3 = fig.add_subplot(2, 2, 3)
pval_data = res_df.pivot(index='lookback', columns='forward', values='pval')

im3 = ax3.imshow(rho_data.values, cmap='RdYlGn', aspect='auto',
                 vmin=-0.16, vmax=0.02)
ax3.set_xticks(range(len(fwd_periods)))
ax3.set_xticklabels([f'{f}d' for f in fwd_periods])
ax3.set_yticks(range(len(lookback_periods)))
ax3.set_yticklabels([f'{l}d' for l in lookback_periods])
ax3.set_xlabel('Holding Period')
ax3.set_ylabel('Formation Period')
ax3.set_title('Spearman ρ (过去收益→未来收益)', fontsize=13, pad=10)

for i in range(len(lookback_periods)):
    for j in range(len(fwd_periods)):
        rho_val = rho_data.values[i, j]
        pval = pval_data.values[i, j]
        sig = '***' if pval < 0.001 else '**' if pval < 0.01 else '*' if pval < 0.05 else ''
        color = 'white' if abs(rho_val) > 0.1 else TEXT
        ax3.text(j, i, f'{rho_val:.3f}{sig}', ha='center', va='center',
                fontsize=9, color=color, fontweight='bold')

cbar3 = plt.colorbar(im3, ax=ax3, shrink=0.8, pad=0.02)
cbar3.ax.tick_params(colors=TEXT)
cbar3.set_label('Spearman ρ', color=TEXT)

# --- Panel 4: Win rate by quintile across best pairs ---
ax4 = fig.add_subplot(2, 2, 4)
# Show win rate curves for several lookback periods at 20d forward
for lb in [20, 40, 60, 120]:
    row = res_df[(res_df['lookback']==lb) & (res_df['forward']==20)]
    if len(row) == 0: continue
    row = row.iloc[0]
    ax4.plot(range(5), [w*100 for w in row['q_win']], 'o-', 
            label=f'{lb}d lookback', linewidth=2, markersize=6)

ax4.axhline(y=50, color=ACCENT, linewidth=1.5, linestyle='--', alpha=0.7, label='50% baseline')
ax4.set_xticks(range(5))
ax4.set_xticklabels(['Q1(输家)', 'Q2', 'Q3', 'Q4', 'Q5(赢家)'])
ax4.set_ylabel('Win Rate (%)')
ax4.set_title('20日持有期胜率: 输家>赢家?', fontsize=13, pad=10)
ax4.legend(fontsize=9, facecolor=PANEL, edgecolor=GRID, labelcolor=TEXT)
ax4.grid(alpha=0.3)
ax4.set_ylim(45, 68)

# Add annotation
fig.text(0.5, 0.01, 
    '数据: 90个THS二级行业指数 | 2021-01~2026-04 | Spearman秩相关 | '
    'ρ<0 = 反转效应(均值回归) | A股行业层面不存在截面动量，只有反转',
    ha='center', fontsize=10, color='#888888', style='italic')

plt.tight_layout(rect=[0, 0.03, 1, 0.94])
outpath = '/Users/wangtangjie/Projects/stock/output/cross_sectional_momentum.png'
plt.savefig(outpath, dpi=150, bbox_inches='tight', facecolor=BG)
print(f'Saved to {outpath}')
plt.close()
