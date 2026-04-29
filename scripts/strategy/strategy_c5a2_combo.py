#!/usr/bin/env python3
"""
C5+A2组合策略回测 — 每日信号+资金分配+分年表现
"""
import os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
import duckdb

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/rotation/backtest")
os.makedirs(OUTDIR, exist_ok=True)

con = duckdb.connect(DB, read_only=True)
print("📦 加载数据...")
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

print(f"  {T}天 × {N}行业, {dates[WARMUP].date()}~{dates[-1].date()}" if (WARMUP:=120) else "")

# ═══ 因子计算 ═══
print("🔧 计算因子...")
log_ret = np.log(close / np.roll(close, 1, axis=0)); log_ret[0] = np.nan
ma20 = np.zeros_like(close); ma60 = np.zeros_like(close)
for j in range(N):
    ma20[:, j] = pd.Series(close[:, j]).rolling(20).mean().values
    ma60[:, j] = pd.Series(close[:, j]).rolling(60).mean().values

f_bias20 = (close - ma20) / np.where(ma20 == 0, np.nan, ma20) * 100
f_bias60 = (close - ma60) / np.where(ma60 == 0, np.nan, ma60) * 100
f_ret20 = np.zeros_like(close); f_bull = np.zeros_like(close)
for j in range(N):
    f_ret20[:, j] = pd.Series(close[:, j]).pct_change(20).values * 100
    f_bull[:, j] = (pd.Series(close[:, j]) - pd.Series(opens[:, j])).rolling(20).sum().values

dv = np.where(log_ret < 0, log_ret, 0); uv = np.where(log_ret > 0, log_ret, 0)
dv_std = np.zeros_like(close); uv_std = np.zeros_like(close)
for j in range(N):
    dv_std[:, j] = pd.Series(dv[:, j]).rolling(20).std().values
    uv_std[:, j] = pd.Series(uv[:, j]).rolling(20).std().values

amt_ma5 = np.zeros_like(close); amt_ma20 = np.zeros_like(close)
for j in range(N):
    amt_ma5[:, j] = pd.Series(amounts[:, j]).rolling(5).mean().values
    amt_ma20[:, j] = pd.Series(amounts[:, j]).rolling(20).mean().values

def rank_pct(arr):
    r = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        row = arr[i]; v = ~np.isnan(row)
        if v.sum() < 10: continue
        r[i, v] = pd.Series(row[v]).rank(pct=True).values
    return r

factors = {
    'MA20偏离': rank_pct(f_bias20),
    '波动率偏斜': rank_pct(dv_std / np.where(uv_std == 0, np.nan, uv_std)),
    '多空力量': rank_pct(f_bull),
    '换手率': rank_pct(turnovers),
    '20日跌幅': rank_pct(f_ret20),
    'MA60偏离': rank_pct(f_bias60),
    '额衰减率': rank_pct((amt_ma5 - amt_ma20) / np.where(amt_ma20 == 0, np.nan, amt_ma20) * 100),
}
f_arr = list(factors.values())
cold_10 = sum((f < 0.10).astype(int) for f in f_arr)

high_20d = np.zeros_like(close)
for j in range(N):
    high_20d[:, j] = pd.Series(close[:, j]).rolling(20).max().values
dd_20d = (close - high_20d) / np.where(high_20d == 0, np.nan, high_20d) * 100

# ═══ 信号定义 ═══
WARMUP = 120
HOLD = 10

# C5: MA60偏离从S2跳到S0
bias60_state = np.floor(factors['MA60偏离'] * 5).clip(0, 4).astype(int)
prev_state = np.roll(bias60_state, 1, axis=0); prev_state[0] = -1
sig_c5 = (prev_state == 2) & (bias60_state == 0)

# A2: 回撤>15% + ≥5因子<10%
sig_a2 = (dd_20d < -15) & (cold_10 >= 5)

# ═══ 组合回测 ═══
print("\n🔄 回测C5+A2组合...")

def backtest_multi(signals, weights=None):
    """
    多信号组合回测
    signals: dict {name: signal_mask}
    weights: dict {name: weight} 等权None
    """
    if weights is None:
        weights = {k: 1.0 / len(signals) for k in signals}
    
    total_w = sum(weights.values())
    weights = {k: v / total_w for k, v in weights.items()}
    
    # 每个策略的净值
    strategy_navs = {}
    strategy_details = {}
    
    for name, sig in signals.items():
        dp = np.zeros(T); dc = np.zeros(T)
        for i in range(WARMUP, T - HOLD):
            triggered = np.where(sig[i] & ~np.isnan(close[i]))[0]
            if len(triggered) == 0: continue
            for j in triggered:
                ei = min(i + HOLD, T - 1)
                dc[i:ei] += 1
            for j in triggered:
                ei = min(i + HOLD, T - 1)
                ep = close[i, j]; xp = close[ei, j]
                if np.isnan(ep) or np.isnan(xp): continue
                pr = xp / ep - 1
                dr = (1 + pr) ** (1.0 / HOLD) - 1 if pr > -1 else -1.0 / HOLD
                for d in range(HOLD):
                    if i + d < T: dp[i + d] += dr
        vm = dc > 0
        nr = np.zeros(T)
        nr[vm] = dp[vm] / dc[vm]
        
        vs = WARMUP
        rets = nr[vs:]
        nav = np.cumprod(1 + rets)
        nav = nav / nav[0]
        
        avg_pos = np.nanmean(dc[vs:][dc[vs:] > 0]) if np.any(dc[vs:] > 0) else 0
        max_pos = int(np.max(dc[vs:]))
        p50 = int(np.percentile(dc[vs:], 50))
        p95 = int(np.percentile(dc[vs:], 95))
        
        strategy_navs[name] = nav
        strategy_details[name] = {
            'rets': rets, 'nav': nav, 'avg_pos': avg_pos, 
            'max_pos': max_pos, 'p50': p50, 'p95': p95
        }
    
    # 组合净值: 加权平均
    vs = WARMUP
    combined_nav = np.zeros(T - vs)
    for name, nav in strategy_navs.items():
        combined_nav += weights[name] * nav
    
    # 从组合净值反算收益率
    combined_rets = np.diff(combined_nav) / combined_nav[:-1]
    combined_rets = np.insert(combined_rets, 0, 0)
    
    # 总持仓(两个策略加总)
    total_pos = np.zeros(T - WARMUP)
    for name, sig in signals.items():
        dc = np.zeros(T - WARMUP)
        for i in range(WARMUP, T - HOLD):
            triggered = np.where(sig[i] & ~np.isnan(close[i]))[0]
            for d in range(HOLD):
                if i + d - WARMUP < T - WARMUP and i + d - WARMUP >= 0:
                    dc[i + d - WARMUP] += len(triggered)
        total_pos += dc
    
    return combined_nav, combined_rets, strategy_navs, strategy_details, total_pos

# 权重: C5 30%, A2 70% (按资金量分配)
combined_nav, combined_rets, strat_navs, strat_details, total_pos = backtest_multi(
    {'C5': sig_c5, 'A2': sig_a2},
    {'C5': 0.3, 'A2': 0.7}
)

dts = dates[WARMUP:]

# ═══ 统计 ═══
def calc_stats(nav, rets):
    ann = (nav[-1] ** (252 / len(rets)) - 1) * 100
    vol = np.std(rets) * np.sqrt(252) * 100
    sharpe = np.mean(rets) / np.std(rets) * np.sqrt(252) if np.std(rets) > 0 else 0
    peak = np.maximum.accumulate(nav)
    mdd = np.min((nav - peak) / peak) * 100
    wr = np.sum(rets > 0) / len(rets) * 100
    # Calmar
    calmar = ann / abs(mdd) if mdd != 0 else 999
    # 最长亏损期(天)
    underwater = nav < peak
    max_streak = 0; streak = 0
    for u in underwater:
        if u: streak += 1; max_streak = max(max_streak, streak)
        else: streak = 0
    return {'ann': ann, 'vol': vol, 'sharpe': sharpe, 'mdd': mdd, 
            'wr': wr, 'calmar': calmar, 'max_loss_streak': max_streak}

print(f"\n{'═' * 70}")
print(f"  C5(30%) + A2(70%) 组合策略")
print(f"{'═' * 70}")

# 单策略
for name in ['C5', 'A2']:
    s = calc_stats(strat_navs[name], strat_details[name]['rets'])
    d = strat_details[name]
    print(f"\n  ┌─ {name} 单独 ────────────────────────")
    print(f"  │ 年化: {s['ann']:>+7.1f}%  Sharpe: {s['sharpe']:.2f}  回撤: {s['mdd']:>5.1f}%  Calmar: {s['calmar']:.2f}")
    print(f"  │ 波动: {s['vol']:>6.1f}%  胜率: {s['wr']:>3.0f}%  最长亏损期: {s['max_loss_streak']}天")
    print(f"  │ 中位持仓: {d['p50']}个  P95: {d['p95']}个  峰值: {d['max_pos']}个")

# 组合
cs = calc_stats(combined_nav, combined_rets)
print(f"\n  ┌─ C5+A2 组合 ────────────────────────")
print(f"  │ 年化: {cs['ann']:>+7.1f}%  Sharpe: {cs['sharpe']:.2f}  回撤: {cs['mdd']:>5.1f}%  Calmar: {cs['calmar']:.2f}")
print(f"  │ 波动: {cs['vol']:>6.1f}%  胜率: {cs['wr']:>3.0f}%  最长亏损期: {cs['max_loss_streak']}天")
print(f"  │ 总持仓: 中位{int(np.median(total_pos))}个  P75={int(np.percentile(total_pos,75))}  P95={int(np.percentile(total_pos,95))}  峰值={int(np.max(total_pos))}")

# 资金需求
print(f"\n  ┌─ 资金需求 ──────────────────────────")
for per in [3000, 5000, 10000]:
    p95 = int(np.percentile(total_pos, 95))
    pmax = int(np.max(total_pos))
    cap_p95 = p95 * per / 10000
    cap_max = pmax * per / 10000
    safe = cap_max / max(0.3, 1 + cs['mdd'] / 100)
    print(f"  │ 每行业{per}元: P95={cap_p95:.0f}万({p95}个) 峰值={cap_max:.0f}万({pmax}个) 需{safe:.0f}万")

# 分年
print(f"\n  ┌─ 分年表现 ──────────────────────────")
print(f"  │ {'年份':>4} {'C5收益':>8} {'A2收益':>8} {'组合收益':>8} {'组合SR':>7} {'回撤':>6} {'持仓':>5}")
years = sorted(set(d.year for d in dts))
for yr in years:
    my = np.array([d.year == yr for d in dts])
    # 各策略
    c5_yr_ret = (strat_navs['C5'][my][-1] / strat_navs['C5'][my][0] - 1) * 100 if my.sum() > 20 else 0
    a2_yr_ret = (strat_navs['A2'][my][-1] / strat_navs['A2'][my][0] - 1) * 100 if my.sum() > 20 else 0
    comb_yr_nav = combined_nav[my]
    comb_yr_ret = (comb_yr_nav[-1] / comb_yr_nav[0] - 1) * 100 if my.sum() > 20 else 0
    yr_rets = combined_rets[my]
    yr_sharpe = np.mean(yr_rets) / np.std(yr_rets) * np.sqrt(252) if np.std(yr_rets) > 0 and my.sum() > 20 else 0
    yr_peak = np.maximum.accumulate(comb_yr_nav)
    yr_dd = np.min((comb_yr_nav - yr_peak) / yr_peak) * 100 if my.sum() > 20 else 0
    yr_pos = int(np.mean(total_pos[my]))
    mark = "🔥" if yr_sharpe > 5 else "⭐" if yr_sharpe > 2 else "✓" if yr_sharpe > 0 else "✗"
    print(f"  │ {mark}{yr:>3} {c5_yr_ret:>+7.1f}% {a2_yr_ret:>+7.1f}% {comb_yr_ret:>+7.1f}% {yr_sharpe:>7.2f} {yr_dd:>5.1f}% {yr_pos:>5}")

# ═══ 资金分配方案 ═══
print(f"\n  ┌─ 推荐资金分配 ──────────────────────")
print(f"  │ 方案A: 30万总资金")
print(f"  │   C5仓:  9万 (每行业3万, 3个行业)")
print(f"  │   A2仓: 18万 (每行业2.5万, 7个行业)")
print(f"  │   备用:  3万")
print(f"  │")
print(f"  │ 方案B: 50万总资金")
print(f"  │   C5仓:  15万 (每行业5万, 3个行业)")
print(f"  │   A2仓: 28万 (每行业4万, 7个行业)")
print(f"  │   备用:  7万")
print(f"  │")
print(f"  │ 方案C: 80万总资金")
print(f"  │   C5仓:  15万 (每行业5万, 3个行业)")
print(f"  │   A2仓: 50万 (每行业5万, 10个行业)")
print(f"  │   备用: 15万")

# ═══ 最近10天信号 ═══
print(f"\n  ┌─ 最近信号触发情况(10天) ────────────")
for i in range(max(WARMUP, T - 10), T):
    dt = dates[i]
    c5_ind = np.where(sig_c5[i] & ~np.isnan(close[i]))[0]
    a2_ind = np.where(sig_a2[i] & ~np.isnan(close[i]))[0]
    if len(c5_ind) > 0 or len(a2_ind) > 0:
        print(f"  │ {dt.strftime('%Y-%m-%d')}:")
        if len(c5_ind) > 0:
            print(f"  │   C5: {', '.join(industries[c5_ind[:5]])}")
        if len(a2_ind) > 0:
            print(f"  │   A2: {', '.join(industries[a2_ind[:8]])}")

print(f"\n✅ 组合回测完毕")
