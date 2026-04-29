#!/usr/bin/env python3
"""
因子信号分析引擎 — 日频，336行业
6大分析模块：信息衰减曲线、状态转移、因子动量、环境条件IC、阈值事件、自适应权重
"""
import sys, os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
from scipy import stats
import duckdb
from datetime import datetime

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/rotation")
os.makedirs(OUTDIR, exist_ok=True)

con = duckdb.connect(DB, read_only=True)

# ════════════════════════════════════════════════
# 1. 数据加载 — L3日频
# ════════════════════════════════════════════════
print("📦 加载L3日频数据...")
raw = con.execute("""
    SELECT d.date, m.industry_name,
           SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
           SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
           SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
           SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover
    FROM stock_daily d
    JOIN stock_industry_l3_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    GROUP BY d.date, m.industry_name
""").fetchdf()
raw['date'] = pd.to_datetime(raw['date'])
con.close()

close_pv = raw.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
open_pv = raw.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
high_pv = raw.pivot(index='date', columns='industry_name', values='avg_high').sort_index()
low_pv = raw.pivot(index='date', columns='industry_name', values='avg_low').sort_index()
amt_pv = raw.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
turn_pv = raw.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()

daily_ret = close_pv.pct_change()
n_industries = close_pv.shape[1]
print(f"  交易日: {close_pv.shape[0]}, 行业数: {n_industries}")
print(f"  日期: {close_pv.index[0].date()} ~ {close_pv.index[-1].date()}")

# ════════════════════════════════════════════════
# 2. 计算7个日频因子排名 (percentile 0-1)
# ════════════════════════════════════════════════
print("\n🔧 计算7因子日频排名...")

# F1: MA20偏离 → 超买超卖
ma20 = close_pv.rolling(20).mean()
f_bias = ((close_pv - ma20) / ma20.replace(0, np.nan) * 100)
f_bias_rank = f_bias.rank(axis=1, pct=True)

# F2: 波动率偏斜 → 下行波/上行波
log_ret = np.log(close_pv / close_pv.shift(1))
down_vol = log_ret.where(log_ret < 0, 0).rolling(20).std() * np.sqrt(252) * 100
up_vol = log_ret.where(log_ret > 0, 0).rolling(20).std() * np.sqrt(252) * 100
f_skew = down_vol / up_vol.replace(0, np.nan)
f_skew_rank = f_skew.rank(axis=1, pct=True)

# F3: 多空力量 → 20日(C-O)累计
f_bull = (close_pv - open_pv).rolling(20).sum()
f_bull_rank = f_bull.rank(axis=1, pct=True)

# F4: 换手率
f_turn_rank = turn_pv.rank(axis=1, pct=True)

# F5: 20日跌幅 (反转因子)
f_ret20 = close_pv.pct_change(20)
f_ret20_rank = f_ret20.rank(axis=1, pct=True)

# F6: MA60偏离 (长周期超买超卖)
ma60 = close_pv.rolling(60).mean()
f_bias60 = (close_pv - ma60) / ma60.replace(0, np.nan) * 100
f_bias60_rank = f_bias60.rank(axis=1, pct=True)

# F7: 额衰减率
amt_ma5 = amt_pv.rolling(5).mean()
amt_ma20 = amt_pv.rolling(20).mean()
f_decay = (amt_ma5 - amt_ma20) / amt_ma20.replace(0, np.nan) * 100
f_decay_rank = f_decay.rank(axis=1, pct=True)

factor_ranks = {
    'MA20偏离': f_bias_rank,
    '波动率偏斜': f_skew_rank,
    '多空力量': f_bull_rank,
    '换手率': f_turn_rank,
    '20日跌幅': f_ret20_rank,
    'MA60偏离': f_bias60_rank,
    '额衰减率': f_decay_rank,
}

# ════════════════════════════════════════════════
# 模块1: 信息衰减曲线 — IC vs 前看天数(1-60)
# ════════════════════════════════════════════════
print("\n📊 模块1: 信息衰减曲线 (IC vs 1-60天)...")
HORIZONS = list(range(1, 61))

# 预计算前看收益
fwd_rets = {}
for h in HORIZONS:
    fwd_rets[h] = close_pv.pct_change(h).shift(-h) * 100

decay_results = {}
for fname, frank in factor_ranks.items():
    print(f"  {fname}...", end=" ", flush=True)
    ic_curve = []
    for h in HORIZONS:
        fwd = fwd_rets[h]
        # 采样加速: 每10天取一次
        sample_dates = frank.index[60::10]
        daily_ics = []
        for dt in sample_dates:
            if dt not in fwd.index:
                continue
            fv = frank.loc[dt].dropna()
            rv = fwd.loc[dt].dropna()
            common = fv.index.intersection(rv.index)
            if len(common) < 50:
                continue
            ic, _ = stats.spearmanr(fv[common], rv[common])
            daily_ics.append(ic)
        ic_curve.append(np.nanmean(daily_ics) if daily_ics else np.nan)
    
    ic_arr = np.array(ic_curve)
    peak_idx = np.nanargmax(np.abs(ic_arr))
    peak_val = ic_arr[peak_idx]
    # 半衰期: IC衰减到峰值50%的位置
    half_life = None
    if abs(peak_val) > 0:
        for i in range(peak_idx, len(ic_arr)):
            if abs(ic_arr[i]) < 0.5 * abs(peak_val):
                half_life = i + 1
                break
    
    decay_results[fname] = {
        'ic_curve': ic_curve,
        'peak_ic': peak_val,
        'peak_horizon': peak_idx + 1,
        'half_life': half_life,
    }
    hl_str = f"{half_life}天" if half_life else ">60天"
    print(f"峰值IC={peak_val:.4f}@{peak_idx+1}天 半衰期={hl_str}")

print(f"\n{'='*70}")
print("  信息衰减曲线汇总")
print(f"{'='*70}")
print(f"{'因子':<12} {'峰值IC':>8} {'峰值天数':>8} {'半衰期':>8} {'IC@60天':>8} {'信号类型':>10}")
print("-" * 70)
for fname, r in decay_results.items():
    ic_60 = r['ic_curve'][-1]
    hl = f"{r['half_life']}天" if r['half_life'] else ">60天"
    # 信号类型判断
    if r['peak_horizon'] <= 5:
        sig_type = "短线反转"
    elif r['peak_horizon'] <= 15:
        sig_type = "中短趋势"
    elif r['peak_horizon'] <= 30:
        sig_type = "中线趋势"
    else:
        sig_type = "长线配置"
    print(f"{fname:<12} {r['peak_ic']:>8.4f} {r['peak_horizon']:>7}天 {hl:>8} {ic_60:>8.4f} {sig_type:>10}")

# ════════════════════════════════════════════════
# 模块2: 状态转移矩阵 — 5态×5态
# ════════════════════════════════════════════════
print(f"\n📊 模块2: 状态转移矩阵...")
N_STATES = 5
FWD_DAYS_TRANSITION = [3, 5, 10, 20]

def discretize(df, n=5):
    """按行分位数离散化"""
    return df.rank(axis=1, pct=True).apply(
        lambda row: pd.qcut(row.dropna(), n, labels=False, duplicates='drop').reindex(row.index),
        axis=1
    )

transition_results = {}
for fname, frank in factor_ranks.items():
    print(f"  {fname}...", end=" ", flush=True)
    states = discretize(frank, N_STATES)
    
    best_transition = None
    best_sharpe = -999
    
    for fwd in FWD_DAYS_TRANSITION:
        fwd_ret = close_pv.pct_change(fwd).shift(-fwd) * 100
        
        for i in range(N_STATES):
            for j in range(N_STATES):
                if i == j:
                    continue
                # 从状态i转移到状态j
                prev_st = states.shift(1)
                mask = (prev_st == i) & (states == j)
                
                rets = fwd_ret[mask].dropna().values
                if len(rets) < 100:
                    continue
                
                mean_r = np.nanmean(rets)
                std_r = np.nanstd(rets)
                sharpe = mean_r / std_r * np.sqrt(252 / fwd) if std_r > 0 else 0
                
                if sharpe > best_sharpe:
                    best_sharpe = sharpe
                    best_transition = {
                        'from': i, 'to': j, 'fwd': fwd,
                        'mean_ret': mean_r, 'std': std_r,
                        'sharpe': sharpe, 'hit_rate': np.nanmean(rets > 0) * 100,
                        'count': len(rets),
                    }
    
    transition_results[fname] = best_transition
    if best_transition:
        t = best_transition
        print(f"最佳转移: S{t['from']}→S{t['to']} @{t['fwd']}天 "
              f"收益{t['mean_ret']:.2f}% Sharpe={t['sharpe']:.2f} 胜率{t['hit_rate']:.0f}% n={t['count']}")
    else:
        print("无有效转移")

# ════════════════════════════════════════════════
# 模块3: 因子动量 — 排名变化率的预测力
# ════════════════════════════════════════════════
print(f"\n📊 模块3: 因子动量(排名变化率)...")
DELTA_LOOKBACKS = [1, 3, 5, 10, 20]
FWD_TEST = [1, 3, 5, 10, 20]

momentum_results = {}
for fname, frank in factor_ranks.items():
    print(f"  {fname}:", end=" ", flush=True)
    best_ic = 0
    best_combo = None
    
    for dl in DELTA_LOOKBACKS:
        delta = frank - frank.shift(dl)
        for fw in FWD_TEST:
            fwd = close_pv.pct_change(fw).shift(-fw) * 100
            sample_dates = delta.index[60::10]
            ics = []
            for dt in sample_dates:
                if dt not in fwd.index:
                    continue
                dv = delta.loc[dt].dropna()
                rv = fwd.loc[dt].dropna()
                common = dv.index.intersection(rv.index)
                if len(common) < 50:
                    continue
                ic, _ = stats.spearmanr(dv[common], rv[common])
                ics.append(ic)
            mean_ic = np.nanmean(ics) if ics else 0
            t_stat = mean_ic / (np.nanstd(ics) / np.sqrt(len(ics))) if len(ics) > 10 and np.nanstd(ics) > 0 else 0
            
            if abs(mean_ic) > abs(best_ic):
                best_ic = mean_ic
                best_combo = {'delta': dl, 'fwd': fw, 'ic': mean_ic, 't': t_stat}
    
    momentum_results[fname] = best_combo
    if best_combo:
        print(f"最佳: Δ{best_combo['delta']}天→前看{best_combo['fwd']}天 IC={best_combo['ic']:.4f} t={best_combo['t']:.2f}")
    else:
        print("无显著信号")

# ════════════════════════════════════════════════
# 模块4: 市场环境条件IC
# ════════════════════════════════════════════════
print(f"\n📊 模块4: 市场环境条件IC...")

# 市场指标: 用全行业等权平均收益
market_ret = daily_ret.mean(axis=1)
market_ma60 = market_ret.rolling(60).sum()
market_vol = market_ret.rolling(20).std()
vol_median = market_vol.median()

# 定义环境
bull = (market_ma60 > 0.03) & (market_vol < vol_median)
bear = (market_ma60 < -0.03) & (market_vol > vol_median)
sideways = ~bull & ~bear

regime_labels = {'牛市': bull, '熊市': bear, '震荡': sideways}

print(f"\n{'因子':<12} | {'牛市IC':>8} {'t':>6} | {'熊市IC':>8} {'t':>6} | {'震荡IC':>8} {'t':>6}")
print("-" * 75)

regime_ic_results = {}
FWD_REGIME = 5  # 看5天前瞻
fwd_regime = close_pv.pct_change(FWD_REGIME).shift(-FWD_REGIME) * 100

for fname, frank in factor_ranks.items():
    regime_ics = {}
    for rname, rmask in regime_labels.items():
        regime_dates = rmask[rmask].index
        sample = regime_dates[60::5]  # 采样
        ics = []
        for dt in sample:
            if dt not in fwd_regime.index:
                continue
            fv = frank.loc[dt].dropna()
            rv = fwd_regime.loc[dt].dropna()
            common = fv.index.intersection(rv.index)
            if len(common) < 50:
                continue
            ic, _ = stats.spearmanr(fv[common], rv[common])
            ics.append(ic)
        
        mean_ic = np.nanmean(ics) if ics else 0
        t_stat = mean_ic / (np.nanstd(ics) / np.sqrt(len(ics))) if len(ics) > 10 and np.nanstd(ics) > 0 else 0
        regime_ics[rname] = {'ic': mean_ic, 't': t_stat, 'n': len(ics)}
    
    regime_ic_results[fname] = regime_ics
    b = regime_ics.get('牛市', {})
    be = regime_ics.get('熊市', {})
    s = regime_ics.get('震荡', {})
    sig_b = "**" if abs(b.get('t', 0)) > 2.5 else "*" if abs(b.get('t', 0)) > 2 else ""
    sig_be = "**" if abs(be.get('t', 0)) > 2.5 else "*" if abs(be.get('t', 0)) > 2 else ""
    sig_s = "**" if abs(s.get('t', 0)) > 2.5 else "*" if abs(s.get('t', 0)) > 2 else ""
    print(f"{fname:<12} | {b.get('ic',0):>8.4f} {b.get('t',0):>5.1f}{sig_b:<2} | "
          f"{be.get('ic',0):>8.4f} {be.get('t',0):>5.1f}{sig_be:<2} | "
          f"{s.get('ic',0):>8.4f} {s.get('t',0):>5.1f}{sig_s:<2}")

# ════════════════════════════════════════════════
# 模块5: 阈值事件分析 — 极端信号后的收益分布
# ════════════════════════════════════════════════
print(f"\n📊 模块5: 阈值事件分析...")
THRESHOLDS = [0.05, 0.10, 0.15, 0.20]
FWD_THRESH = [3, 5, 10, 20]

# 两种事件: (1) 极端值本身 (2) 从极端值反转
print(f"\n{'事件':<20} {'前看':>5} | {'均值':>7} {'标准差':>7} {'Sharpe':>7} {'胜率':>6} | {'样本':>7}")
print("-" * 80)

event_results = {}
for fname, frank in factor_ranks.items():
    for thresh in [0.05, 0.10]:
        # 事件A: 排名跌破thresh(极端低)
        low_mask = frank < thresh
        # 事件B: 排名从极低反转(昨天<thresh, 今天比昨天高)
        rising = frank > frank.shift(1)
        reversal_mask = (frank.shift(1) < thresh) & rising
        
        for event_name, mask in [(f"{fname}极低({thresh})", low_mask), 
                                  (f"{fname}反转({thresh})", reversal_mask)]:
            best = None
            for fwd in FWD_THRESH:
                fwd_ret = close_pv.pct_change(fwd).shift(-fwd) * 100
                rets = fwd_ret[mask].dropna().values
                if len(rets) < 100:
                    continue
                mean_r = np.nanmean(rets)
                std_r = np.nanstd(rets)
                sharpe = mean_r / std_r * np.sqrt(252 / fwd) if std_r > 0 else 0
                hr = np.nanmean(rets > 0) * 100
                
                if best is None or sharpe > best['sharpe']:
                    best = {'fwd': fwd, 'mean': mean_r, 'std': std_r, 
                            'sharpe': sharpe, 'hr': hr, 'n': len(rets)}
            
            if best:
                event_key = f"{event_name}@{best['fwd']}天"
                event_results[event_key] = best
                print(f"{event_name:<20} {best['fwd']:>4}天 | "
                      f"{best['mean']:>6.2f}% {best['std']:>6.2f}% {best['sharpe']:>7.3f} {best['hr']:>5.1f}% | "
                      f"{best['n']:>7}")

# ════════════════════════════════════════════════
# 模块6: 自适应因子权重 — 滚动IC
# ════════════════════════════════════════════════
print(f"\n📊 模块6: 自适应因子权重 (滚动120日IC)...")
IC_LOOKBACK = 120
REBALANCE_FREQ = 20  # 每20天重新计算权重

all_dates = close_pv.index
weight_history = []

for t in range(IC_LOOKBACK + 60, len(all_dates), REBALANCE_FREQ):
    dt = all_dates[t]
    window = all_dates[t - IC_LOOKBACK:t]
    fwd_5d = close_pv.pct_change(5).shift(-5) * 100
    
    factor_ics = {}
    for fname, frank in factor_ranks.items():
        ics = []
        for d in window[::5]:  # 每5天采样一次
            if d not in fwd_5d.index:
                continue
            fv = frank.loc[d].dropna()
            rv = fwd_5d.loc[d].dropna()
            common = fv.index.intersection(rv.index)
            if len(common) < 50:
                continue
            ic, _ = stats.spearmanr(fv[common], rv[common])
            ics.append(ic)
        factor_ics[fname] = np.nanmean(ics) if ics else 0
    
    # 权重: 只保留正向IC，归一化
    pos_ics = {k: max(0, v) for k, v in factor_ics.items()}
    total = sum(pos_ics.values())
    if total > 0:
        weights = {k: v / total for k, v in pos_ics.items()}
    else:
        weights = {k: 1.0 / len(factor_ranks) for k in factor_ranks}
    
    weight_history.append({'date': dt, 'weights': weights, 'ics': factor_ics})

# 打印权重变化趋势
print(f"\n  权重演变 (最近6期):")
for wh in weight_history[-6:]:
    dt_str = wh['date'].strftime('%Y-%m-%d')
    wstr = "  ".join(f"{k[:4]}:{v:.0%}" for k, v in sorted(wh['weights'].items(), key=lambda x: -x[1]))
    print(f"  {dt_str}: {wstr}")

# ════════════════════════════════════════════════
# 汇总输出: 交易信号指南
# ════════════════════════════════════════════════
print(f"\n{'='*80}")
print("  交易信号指南 — 基于日频因子分析")
print(f"{'='*80}")

print(f"\n  ═══ 1. 各因子最佳持仓周期 ═══")
for fname, r in decay_results.items():
    pk = r['peak_horizon']
    hl = f"{r['half_life']}天" if r['half_life'] else ">60天"
    ic = r['peak_ic']
    direction = "正向(排名高→涨)" if ic > 0 else "反向(排名高→跌)"
    print(f"  {fname:<12}: 最佳{pk}天持仓, 峰值IC={ic:.4f}, 半衰期={hl}, {direction}")

print(f"\n  ═══ 2. 最佳状态转移信号 ═══")
for fname, t in transition_results.items():
    if t:
        print(f"  {fname:<12}: S{t['from']}→S{t['to']} @{t['fwd']}天 "
              f"预期{t['mean_ret']:+.2f}% Sharpe={t['sharpe']:.2f}")

print(f"\n  ═══ 3. 因子动量最佳组合 ═══")
for fname, c in momentum_results.items():
    if c:
        print(f"  {fname:<12}: Δ{c['delta']}天变化 → 预测{c['fwd']}天 IC={c['ic']:.4f}")

print(f"\n  ═══ 4. 环境敏感因子 ═══")
for fname, rics in regime_ic_results.items():
    best_regime = max(rics.items(), key=lambda x: abs(x[1].get('ic', 0)))
    worst_regime = min(rics.items(), key=lambda x: abs(x[1].get('ic', 0)))
    print(f"  {fname:<12}: {best_regime[0]}最强(IC={best_regime[1]['ic']:.4f}), "
          f"{worst_regime[0]}最弱(IC={worst_regime[1]['ic']:.4f})")

print(f"\n  ═══ 5. 高Sharpe事件 ═══ (Sharpe>0.5)")
for ename, e in sorted(event_results.items(), key=lambda x: -x[1]['sharpe']):
    if e['sharpe'] > 0.5:
        print(f"  {ename}: {e['mean']:+.2f}% Sharpe={e['sharpe']:.2f} 胜率{e['hr']:.0f}% n={e['n']}")

# ════════════════════════════════════════════════
# 保存结果
# ════════════════════════════════════════════════
# 保存衰减曲线
decay_rows = []
for fname, r in decay_results.items():
    for h, ic in enumerate(r['ic_curve'], 1):
        decay_rows.append({'factor': fname, 'horizon': h, 'ic': ic})
pd.DataFrame(decay_rows).to_csv(os.path.join(OUTDIR, "ic_decay_curves.csv"), index=False)

# 保存权重历史
wh_rows = []
for wh in weight_history:
    for fname, w in wh['weights'].items():
        wh_rows.append({'date': wh['date'], 'factor': fname, 'weight': w, 'ic': wh['ics'].get(fname, 0)})
pd.DataFrame(wh_rows).to_csv(os.path.join(OUTDIR, "adaptive_weights_history.csv"), index=False)

print(f"\n✅ 因子信号分析完毕")
print(f"  IC衰减曲线 → {OUTDIR}/ic_decay_curves.csv")
print(f"  自适应权重 → {OUTDIR}/adaptive_weights_history.csv")
