#!/usr/bin/env python3
"""
策略回测引擎 — Walk-Forward，日频，336行业
测试所有高Sharpe信号的历史表现
"""
import os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
from scipy import stats
import duckdb
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/rotation/backtest")
os.makedirs(OUTDIR, exist_ok=True)

# ═══ Bloomberg暗色风格 ═══
BG = '#2b2b2b'; PANEL = '#333333'; GRID = '#444444'
GOLD = '#FFD700'; CYAN = '#00BCD4'; PURPLE = '#AA00FF'
GREEN = '#00E676'; RED = '#FF5252'; ORANGE = '#FF8C00'
WHITE = '#FFFFFF'; GRAY = '#888888'

plt.rcParams.update({
    'figure.facecolor': BG, 'axes.facecolor': PANEL,
    'axes.edgecolor': GRAY, 'axes.labelcolor': WHITE,
    'xtick.color': GRAY, 'ytick.color': GRAY,
    'text.color': WHITE, 'grid.color': GRID, 'grid.alpha': 0.3,
    'font.family': 'Arial', 'font.size': 10,
    'axes.grid': True, 'legend.facecolor': PANEL,
    'legend.edgecolor': GRAY, 'legend.labelcolor': WHITE,
})

con = duckdb.connect(DB, read_only=True)
print("📦 加载L3日频数据...")
raw = con.execute("""
    SELECT d.date, m.industry_name,
           SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
           SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover
    FROM stock_daily d JOIN stock_industry_l3_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    GROUP BY d.date, m.industry_name
""").fetchdf()
raw['date'] = pd.to_datetime(raw['date'])
con.close()

close_pv = raw.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
open_pv = raw.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
amt_pv = raw.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
turn_pv = raw.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()

T, N = close_pv.shape
dates = close_pv.index
industries = close_pv.columns
close = close_pv.values; opens = open_pv.values; amounts = amt_pv.values; turnovers = turn_pv.values
daily_ret = close_pv.pct_change().values  # (T, N)
daily_ret[0] = 0

print(f"  {T}天 × {N}行业")

# ═══ 计算因子 ═══
print("🔧 计算7因子...")
log_ret = np.log(close / np.roll(close, 1, axis=0)); log_ret[0] = np.nan
ma20 = np.zeros_like(close); ma60 = np.zeros_like(close)
for j in range(N):
    ma20[:, j] = pd.Series(close[:, j]).rolling(20).mean().values
    ma60[:, j] = pd.Series(close[:, j]).rolling(60).mean().values

f_bias60 = (close - ma60) / np.where(ma60 == 0, np.nan, ma60) * 100
f_ret20 = np.zeros_like(close)
f_bull = np.zeros_like(close)
for j in range(N):
    f_ret20[:, j] = pd.Series(close[:, j]).pct_change(20).values * 100
    f_bull[:, j] = (pd.Series(close[:, j]) - pd.Series(opens[:, j])).rolling(20).sum().values

high_20d = np.zeros_like(close)
for j in range(N):
    high_20d[:, j] = pd.Series(close[:, j]).rolling(20).max().values
dd_20d = (close - high_20d) / np.where(high_20d == 0, np.nan, high_20d) * 100

amt_ma5 = np.zeros_like(close); amt_ma20_arr = np.zeros_like(close)
for j in range(N):
    amt_ma5[:, j] = pd.Series(amounts[:, j]).rolling(5).mean().values
    amt_ma20_arr[:, j] = pd.Series(amounts[:, j]).rolling(20).mean().values
amt_ratio = np.where(amt_ma20_arr == 0, np.nan, amt_ma5 / amt_ma20_arr)

def rank_pct(arr):
    result = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        row = arr[i]; valid = ~np.isnan(row)
        if valid.sum() < 10: continue
        result[i, valid] = pd.Series(row[valid]).rank(pct=True).values
    return result

factors_arr = {
    'MA20偏离': rank_pct((close - ma20) / np.where(ma20 == 0, np.nan, ma20) * 100),
    '波动率偏斜': rank_pct(
        np.where(np.roll(log_ret < 0, 1, axis=0), log_ret, 0).reshape(log_ret.shape) / 
        np.where(np.roll(log_ret > 0, 1, axis=0), log_ret, 1).reshape(log_ret.shape)),
    '多空力量': rank_pct(f_bull),
    '换手率': rank_pct(turnovers),
    '20日跌幅': rank_pct(f_ret20),
    'MA60偏离': rank_pct(f_bias60),
    '额衰减率': rank_pct((amt_ma5 - amt_ma20_arr) / np.where(amt_ma20_arr == 0, np.nan, amt_ma20_arr) * 100),
}

# IC加权评分
ic_raw = {'MA20偏离': 0.037, '波动率偏斜': 0.029, '多空力量': 0.034,
          '换手率': 0.053, '20日跌幅': 0.036, 'MA60偏离': 0.050, '额衰减率': 0.024}
ic_total = sum(abs(v) for v in ic_raw.values())
ic_w = {k: abs(v) / ic_total for k, v in ic_raw.items()}
ic_scores = sum(ic_w[k] * (1 - f) for k, f in factors_arr.items())

# ═══ 定义策略 ═══
strategies = {}

# --- 单信号策略 ---
strategies['20日跌>15%'] = f_ret20 < -15
strategies['60日偏离<-15%'] = f_bias60 < -15
strategies['20日跌>10%+放量'] = (f_ret20 < -10) & (amt_ratio > 1.2)
strategies['回撤>15%+换手率低'] = (dd_20d < -15) & (rank_pct(turnovers) < 0.30)
strategies['回撤>12%+换手率低'] = (dd_20d < -12) & (rank_pct(turnovers) < 0.30)
strategies['回撤>15%+冷门共振'] = (dd_20d < -15) & (sum((f < 0.25).astype(int) for f in factors_arr.values()) >= 3)
strategies['60日偏离<-10%+放量'] = (f_bias60 < -10) & (amt_ratio > 1.2)

# --- 多因子交叉策略 ---
strategies['多空热+20日跌冷'] = (factors_arr['多空力量'] > 0.80) & (factors_arr['20日跌幅'] < 0.20)
strategies['多空热+MA60冷'] = (factors_arr['多空力量'] > 0.80) & (factors_arr['MA60偏离'] < 0.20)
strategies['波动率偏斜热+换手率冷'] = (factors_arr['波动率偏斜'] > 0.80) & (factors_arr['换手率'] < 0.20)

# --- 状态转移策略 ---
# MA60偏离 S2→S0 (v3发现Sharpe=1.05)
states_bias60 = np.floor(factors_arr['MA60偏离'] * 5).clip(0, 4).astype(int)
prev_states = np.roll(states_bias60, 1, axis=0); prev_states[0] = -1
strategies['MA60偏离S2→S0'] = (prev_states == 2) & (states_bias60 == 0)

# 波动率偏斜 S0→S4 (v3发现Sharpe=1.18)
states_skew = np.floor(factors_arr['波动率偏斜'] * 5).clip(0, 4).astype(int)
prev_skew = np.roll(states_skew, 1, axis=0); prev_skew[0] = -1
strategies['波动率偏斜S0→S4'] = (prev_skew == 0) & (states_skew == 4)

# --- IC加权评分Top30 ---
strategies['IC加权Top30'] = np.zeros_like(close, dtype=bool)
for i in range(T):
    s = ic_scores[i]
    valid = ~np.isnan(s)
    if valid.sum() < 30: continue
    s_copy = s.copy(); s_copy[~valid] = -999
    top30 = np.argsort(s_copy)[-30:]
    strategies['IC加权Top30'][i, top30] = True

# ═══ 回测引擎 ═══
print(f"\n🔄 回测{len(strategies)}个策略...")

HOLD_DAYS = 10  # 持仓天数
WARMUP = 120    # 前120天用于warm-up

def backtest_strategy(signal_mask, hold=HOLD_DAYS):
    """
    Walk-Forward回测:
    每天检查信号，如果某行业触发信号则买入，持仓hold天
    等权分配给当天所有触发信号的行业
    """
    # 记录每天的持仓收益
    # 方法: 每天统计当天所有"活跃持仓"的等权收益
    # 活跃持仓 = 过去hold天内触发信号的所有行业的等权组合
    daily_pooled_ret = np.zeros(T)
    daily_pos_count = np.zeros(T)  # 当天有多少笔活跃持仓
    
    for entry_idx in range(WARMUP, T - hold):
        mask = signal_mask[entry_idx]
        triggered = np.where(mask & ~np.isnan(close[entry_idx]))[0]
        if len(triggered) == 0:
            continue
        
        for j in triggered:
            exit_idx = entry_idx + hold
            if exit_idx >= T: continue
            entry_price = close[entry_idx, j]
            exit_idx_safe = min(exit_idx, T - 1)
            # 记录这笔持仓对每天的贡献
            daily_pos_count[entry_idx:exit_idx_safe] += 1
        
        # 整个持仓期的收益
        for j in triggered:
            exit_idx = min(entry_idx + hold, T - 1)
            entry_price = close[entry_idx, j]
            exit_price = close[exit_idx, j]
            if np.isnan(entry_price) or np.isnan(exit_price): continue
            period_ret = exit_price / entry_price - 1
            # 均匀分摊到hold天
            daily_r = (1 + period_ret) ** (1.0 / hold) - 1 if period_ret > -1 else -1.0 / hold
            for d in range(hold):
                if entry_idx + d < T:
                    daily_pooled_ret[entry_idx + d] += daily_r
    
    # 归一化: 每天的收益 = 总收益 / 持仓笔数
    valid_mask = daily_pos_count > 0
    normalized_ret = np.zeros(T)
    normalized_ret[valid_mask] = daily_pooled_ret[valid_mask] / daily_pos_count[valid_mask]
    
    valid_start = WARMUP
    rets = normalized_ret[valid_start:]
    counts = daily_pos_count[valid_start:]
    dts = dates[valid_start:]
    
    # 净值曲线
    nav = np.cumprod(1 + rets)
    nav = nav / nav[0]  # 归一化到1
    
    # 统计
    total_return = nav[-1] - 1
    n_years = len(rets) / 252
    ann_return = (nav[-1] ** (252 / len(rets)) - 1) if nav[-1] > 0 else -1
    ann_vol = np.std(rets) * np.sqrt(252) * 100
    sharpe = np.mean(rets) / np.std(rets) * np.sqrt(252) if np.std(rets) > 0 else 0
    
    # 最大回撤
    peak = np.maximum.accumulate(nav)
    drawdown = (nav - peak) / peak
    max_dd = np.min(drawdown) * 100
    
    # 胜率(按持仓周期)
    win = np.sum(rets > 0) / len(rets) * 100
    
    # 分年统计
    yearly = {}
    for yr in sorted(set(d.year for d in dts)):
        mask_yr = np.array([d.year == yr for d in dts])
        yr_rets = rets[mask_yr]
        if len(yr_rets) < 20: continue
        yr_nav = np.cumprod(1 + yr_rets)
        yr_ret = yr_nav[-1] / yr_nav[0] - 1
        yr_vol = np.std(yr_rets) * np.sqrt(252) * 100
        yr_sharpe = np.mean(yr_rets) / np.std(yr_rets) * np.sqrt(252) if np.std(yr_rets) > 0 else 0
        yr_peak = np.maximum.accumulate(yr_nav)
        yr_dd = np.min((yr_nav - yr_peak) / yr_peak) * 100
        yr_win = np.sum(yr_rets > 0) / len(yr_rets) * 100
        yr_avg_pos = np.mean(counts[mask_yr]) * 100
        yearly[yr] = {
            'return': yr_ret * 100, 'vol': yr_vol, 'sharpe': yr_sharpe,
            'max_dd': yr_dd, 'win_rate': yr_win, 'avg_pos': yr_avg_pos,
        }
    
    return {
        'nav': nav, 'dates': dts, 'rets': rets,
        'total_return': total_return * 100,
        'ann_return': ann_return * 100,
        'ann_vol': ann_vol,
        'sharpe': sharpe,
        'max_dd': max_dd,
        'win_rate': win,
        'yearly': yearly,
        'avg_positions': np.mean(counts) * 100,
    }

# ═══ 跑所有策略 ═══
results = {}
for name, mask in strategies.items():
    print(f"  {name}...", end=" ", flush=True)
    r = backtest_strategy(mask)
    results[name] = r
    print(f"年化{r['ann_return']:>+6.1f}% Sharpe={r['sharpe']:.2f} DD={r['max_dd']:>5.1f}%")

# ═══ 输出对比表 ═══
print(f"\n{'='*100}")
print(f"  策略回测对比 | 持仓{HOLD_DAYS}天 | Walk-Forward | {T-WARMUP}天数据")
print(f"{'='*100}")
print(f"  {'策略':<22} {'年化':>7} {'Sharpe':>7} {'波动':>6} {'回撤':>6} {'胜率':>5} {'均仓':>6}")
print("  " + "-" * 70)

sorted_strats = sorted(results.items(), key=lambda x: -x[1]['sharpe'])
for name, r in sorted_strats:
    mark = "🔥" if r['sharpe'] > 1.0 else "⭐" if r['sharpe'] > 0.5 else "✓" if r['sharpe'] > 0.3 else "✗"
    print(f"  {mark} {name:<22} {r['ann_return']:>+6.1f}% {r['sharpe']:>7.3f} "
          f"{r['ann_vol']:>5.1f}% {r['max_dd']:>5.1f}% {r['win_rate']:>4.0f}% {r['avg_positions']:>5.1f}%")

# ═══ 分年表现 (Top5策略) ═══
top5 = [name for name, _ in sorted_strats[:5]]
years = sorted(set(yr for r in [results[n] for n in top5] for yr in r['yearly']))

print(f"\n  Top5策略分年表现:")
print(f"  {'策略':<20} | " + " | ".join(f"{yr:>5}" for yr in years) + " |")
print("  " + "-" * (22 + 8 * len(years)))

for name in top5:
    r = results[name]
    row = f"  {name:<20} |"
    for yr in years:
        y = r['yearly'].get(yr)
        if y:
            row += f" {y['return']:>+5.1f}" if abs(y['return']) < 100 else f" {'N/A':>5}"
        else:
            row += f"     -"
    row += " |"
    print(row)

# ═══ 画净值曲线 ═══
print(f"\n📊 生成净值曲线图...")

fig, axes = plt.subplots(2, 1, figsize=(16, 14), gridspec_kw={'height_ratios': [2, 1]})
fig.suptitle('策略回测净值曲线对比', fontsize=16, fontweight='bold', color=WHITE, y=0.98)

colors = [GOLD, CYAN, PURPLE, GREEN, ORANGE, RED, '#FF69B4', '#7B68EE', '#20B2AA', '#FF6347',
          '#ADFF2F', '#FF1493']

# 上图: 净值曲线
ax1 = axes[0]
for i, (name, r) in enumerate(sorted_strats[:8]):
    color = colors[i % len(colors)]
    lw = 2.0 if i < 3 else 1.2
    alpha = 1.0 if i < 3 else 0.6
    ax1.plot(r['dates'], r['nav'], color=color, lw=lw, alpha=alpha,
             label=f"{name} (SR={r['sharpe']:.2f})")

ax1.set_ylabel('净值', fontsize=12)
ax1.legend(fontsize=9, ncol=2, loc='upper left', bbox_to_anchor=(0.0, 1.0))
ax1.set_yscale('log')
ax1.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
ax1.xaxis.set_major_locator(mdates.YearLocator())
ax1.grid(True, alpha=0.2)

# 下图: 回撤
ax2 = axes[1]
best_name = sorted_strats[0][0]
best_r = sorted_strats[0][1]
peak = np.maximum.accumulate(best_r['nav'])
dd = (best_r['nav'] - peak) / peak * 100

ax2.fill_between(best_r['dates'], dd, 0, color=RED, alpha=0.3)
ax2.plot(best_r['dates'], dd, color=RED, lw=0.8, alpha=0.8, label=f'{best_name} 回撤')
ax2.set_ylabel('回撤 (%)', fontsize=12)
ax2.set_xlabel('')
ax2.legend(fontsize=10, loc='lower left')
ax2.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
ax2.xaxis.set_major_locator(mdates.YearLocator())
ax2.grid(True, alpha=0.2)

plt.tight_layout()
fig_path = os.path.join(OUTDIR, 'strategy_backtest_nav.png')
plt.savefig(fig_path, dpi=150, bbox_inches='tight', facecolor=BG)
plt.close()
print(f"  ✅ {fig_path}")

# ═══ 画分年柱状图 ═══
fig2, ax3 = plt.subplots(figsize=(16, 8))
fig2.suptitle('Top5策略分年收益率', fontsize=14, fontweight='bold', color=WHITE, y=0.98)

n_years_plot = len(years)
bar_width = 0.15
x = np.arange(n_years_plot)

for i, name in enumerate(top5):
    r = results[name]
    vals = [r['yearly'].get(yr, {}).get('return', 0) for yr in years]
    ax3.bar(x + i * bar_width, vals, bar_width, 
            color=colors[i], alpha=0.8, label=name)

ax3.set_xticks(x + bar_width * 2)
ax3.set_xticklabels([str(y) for y in years], fontsize=9)
ax3.set_ylabel('年化收益率 (%)', fontsize=12)
ax3.axhline(y=0, color=GRAY, lw=0.5)
ax3.legend(fontsize=9, ncol=3, loc='upper left')
ax3.grid(True, axis='y', alpha=0.2)

plt.tight_layout()
fig2_path = os.path.join(OUTDIR, 'strategy_backtest_yearly.png')
plt.savefig(fig2_path, dpi=150, bbox_inches='tight', facecolor=BG)
plt.close()
print(f"  ✅ {fig2_path}")

# ═══ 保存回测数据 ═══
summary_rows = []
for name, r in results.items():
    row = {'策略': name, '年化%': round(r['ann_return'], 1), 'Sharpe': round(r['sharpe'], 3),
           '波动%': round(r['ann_vol'], 1), '最大回撤%': round(r['max_dd'], 1),
           '胜率%': round(r['win_rate'], 0), '均仓%': round(r['avg_positions'], 1)}
    for yr in years:
        y = r['yearly'].get(yr)
        if y:
            row[f'{yr}年%'] = round(y['return'], 1)
    summary_rows.append(row)

pd.DataFrame(summary_rows).to_csv(os.path.join(OUTDIR, 'backtest_summary.csv'), 
                                    index=False, encoding='utf-8-sig')

# 保存Top策略的净值曲线数据
for name in top5:
    r = results[name]
    pd.DataFrame({'date': r['dates'], 'nav': r['nav']}).to_csv(
        os.path.join(OUTDIR, f'nav_{name}.csv'), index=False)

print(f"\n✅ 回测完毕，图表在 {OUTDIR}/")
