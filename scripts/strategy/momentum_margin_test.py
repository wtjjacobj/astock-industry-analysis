"""
Test 1: Cross-Sectional Momentum
Test 2: Amount Change Rate -> Future Returns
Test 3: Lead-Lag CCF
"""
import duckdb
import numpy as np
import pandas as pd
from scipy import stats
import warnings
warnings.filterwarnings('ignore')

con = duckdb.connect('data/stock_enhanced.db', read_only=True)

df = con.execute("""
    SELECT industry_code, industry_name, date, close, volume, amount
    FROM ths_industry_daily
    ORDER BY industry_code, date
""").fetchdf()

print(f"Loaded: {len(df)} rows, {df['industry_code'].nunique()} industries")
print(f"Date range: {df['date'].min()} ~ {df['date'].max()}")

pivot_close = df.pivot_table(index='date', columns='industry_code', values='close')
pivot_amount = df.pivot_table(index='date', columns='industry_code', values='amount')

# ============================================================
# TEST 1: CROSS-SECTIONAL MOMENTUM
# ============================================================
print("\n" + "="*60)
print("TEST 1: CROSS-SECTIONAL MOMENTUM")
print("="*60)

fwd_periods = [5, 10, 20, 40, 60]
lookback_periods = [20, 40, 60, 120]
results_momentum = []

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
        mask = (np.isfinite(all_past) & np.isfinite(all_fwd) & (np.abs(all_past) < 2) & (np.abs(all_fwd) < 2))
        all_past, all_fwd = all_past[mask], all_fwd[mask]
        if len(all_past) < 100: continue
        
        rho, pval = stats.spearmanr(all_past, all_fwd)
        df_temp = pd.DataFrame({'past': all_past, 'fwd': all_fwd})
        df_temp['quintile'] = pd.qcut(df_temp['past'], 5, labels=['Q1', 'Q2', 'Q3', 'Q4', 'Q5'], duplicates='drop')
        q_stats = df_temp.groupby('quintile')['fwd'].agg(['mean', 'median', lambda x: (x>0).mean()])
        q_stats.columns = ['mean_ret', 'med_ret', 'win_rate']
        ls_spread = q_stats.loc['Q5', 'mean_ret'] - q_stats.loc['Q1', 'mean_ret']
        
        results_momentum.append({
            'lookback': lookback, 'forward': fwd, 'rho': rho, 'pval': pval,
            'n': len(all_past), 'ls_spread': ls_spread,
            'q1_mean': q_stats.loc['Q1', 'mean_ret'], 'q5_mean': q_stats.loc['Q5', 'mean_ret'],
            'q1_win': q_stats.loc['Q1', 'win_rate'], 'q5_win': q_stats.loc['Q5', 'win_rate'],
        })

res_df = pd.DataFrame(results_momentum)
print("\n--- Spearman: Past Return -> Future Return ---")
print(f"{'Lookback':>10} {'Forward':>8} {'rho':>8} {'p-value':>12} {'N':>8} {'Q5-Q1':>8} {'Sig':>4}")
print("-" * 64)
for _, r in res_df.iterrows():
    sig = '***' if r['pval'] < 0.001 else '**' if r['pval'] < 0.01 else '*' if r['pval'] < 0.05 else ''
    print(f"{int(r['lookback']):>10} {int(r['forward']):>8} {r['rho']:>8.4f} {r['pval']:>12.2e} {r['n']:>8} {r['ls_spread']:>8.4f} {sig}")

# Best quintile detail
if len(res_df) > 0:
    best_pos = res_df.loc[res_df['ls_spread'].idxmax()]
    best_neg = res_df.loc[res_df['ls_spread'].idxmin()]
    
    for label, best in [("Best Momentum", best_pos), ("Best Reversal", best_neg)]:
        lb, fw = int(best['lookback']), int(best['forward'])
        past_r = pivot_close.pct_change(lb)
        fwd_r = pivot_close.pct_change(fw).shift(-fw)
        valid_b = past_r.dropna(how='all').index.intersection(fwd_r.dropna(how='all').index)
        all_p, all_f = [], []
        for date in valid_b:
            pv = past_r.loc[date].dropna()
            fv = fwd_r.loc[date].dropna()
            common = pv.index.intersection(fv.index)
            if len(common) < 10: continue
            all_p.extend(pv[common].values)
            all_f.extend(fv[common].values)
        all_p, all_f = np.array(all_p), np.array(all_f)
        mask = (np.isfinite(all_p) & np.isfinite(all_f) & (np.abs(all_p)<2) & (np.abs(all_f)<2))
        df_q = pd.DataFrame({'past': all_p[mask], 'fwd': all_f[mask]})
        df_q['quintile'] = pd.qcut(df_q['past'], 5, labels=['Q1(loser)', 'Q2', 'Q3', 'Q4', 'Q5(winner)'], duplicates='drop')
        q_detail = df_q.groupby('quintile')['fwd'].agg(['mean', 'median', 'std', lambda x: (x>0).mean(), 'count'])
        q_detail.columns = ['mean_ret', 'med_ret', 'std_ret', 'win_rate', 'count']
        print(f"\n{label}: {lb}d lookback -> {fw}d hold (Q5-Q1={best['ls_spread']:.4f})")
        print(f"{'':>12} {'Mean':>8} {'Median':>8} {'Std':>8} {'Win%':>8} {'N':>8}")
        for q in q_detail.index:
            r = q_detail.loc[q]
            print(f"{q:>12} {r['mean_ret']:>8.4f} {r['med_ret']:>8.4f} {r['std_ret']:>8.4f} {r['win_rate']:>8.2%} {int(r['count']):>8}")

# ============================================================
# TEST 2: AMOUNT CHANGE RATE -> FUTURE RETURN
# ============================================================
print("\n" + "="*60)
print("TEST 2: AMOUNT CHANGE RATE -> FUTURE RETURN")
print("="*60)

amt_change_periods = [5, 10, 20]
results_amt = []

for amt_ch in amt_change_periods:
    amt_change = pivot_amount.pct_change(amt_ch)
    for fwd in fwd_periods:
        fwd_ret = pivot_close.pct_change(fwd).shift(-fwd)
        valid = amt_change.dropna(how='all').index.intersection(fwd_ret.dropna(how='all').index)
        all_ac, all_fr = [], []
        for date in valid:
            ac = amt_change.loc[date].dropna()
            fr = fwd_ret.loc[date].dropna()
            common = ac.index.intersection(fr.index)
            if len(common) < 10: continue
            all_ac.extend(ac[common].values)
            all_fr.extend(fr[common].values)
        all_ac, all_fr = np.array(all_ac), np.array(all_fr)
        mask = (np.isfinite(all_ac) & np.isfinite(all_fr) & (np.abs(all_ac)<10) & (np.abs(all_fr)<2))
        all_ac, all_fr = all_ac[mask], all_fr[mask]
        if len(all_ac) < 100: continue
        
        rho, pval = stats.spearmanr(all_ac, all_fr)
        df_temp = pd.DataFrame({'ac': all_ac, 'fr': all_fr})
        df_temp['quintile'] = pd.qcut(df_temp['ac'], 5, labels=['Q1', 'Q2', 'Q3', 'Q4', 'Q5'], duplicates='drop')
        q_stats = df_temp.groupby('quintile')['fr'].agg(['mean', 'median', lambda x: (x>0).mean()])
        q_stats.columns = ['mean_ret', 'med_ret', 'win_rate']
        results_amt.append({
            'amt_change_period': amt_ch, 'forward': fwd, 'rho': rho, 'pval': pval,
            'n': len(all_ac), 'q1_mean': q_stats.loc['Q1', 'mean_ret'], 'q5_mean': q_stats.loc['Q5', 'mean_ret'],
            'q1_win': q_stats.loc['Q1', 'win_rate'], 'q5_win': q_stats.loc['Q5', 'win_rate'],
            'ls_spread': q_stats.loc['Q5', 'mean_ret'] - q_stats.loc['Q1', 'mean_ret'],
        })

res_amt_df = pd.DataFrame(results_amt)
print("\n--- Spearman: Amount Change -> Future Return ---")
print(f"{'AmtChg':>8} {'Forward':>8} {'rho':>8} {'p-value':>12} {'N':>8} {'Q5-Q1':>8} {'Sig':>4}")
print("-" * 60)
for _, r in res_amt_df.iterrows():
    sig = '***' if r['pval'] < 0.001 else '**' if r['pval'] < 0.01 else '*' if r['pval'] < 0.05 else ''
    print(f"{int(r['amt_change_period']):>8} {int(r['forward']):>8} {r['rho']:>8.4f} {r['pval']:>12.2e} {r['n']:>8} {r['ls_spread']:>8.4f} {sig}")

if len(res_amt_df) > 0:
    best_amt = res_amt_df.loc[res_amt_df['ls_spread'].abs().idxmax()]
    ac_p, fw = int(best_amt['amt_change_period']), int(best_amt['forward'])
    ac_best = pivot_amount.pct_change(ac_p)
    fr_best = pivot_close.pct_change(fw).shift(-fw)
    valid_b = ac_best.dropna(how='all').index.intersection(fr_best.dropna(how='all').index)
    all_a, all_f = [], []
    for date in valid_b:
        a = ac_best.loc[date].dropna()
        f = fr_best.loc[date].dropna()
        common = a.index.intersection(f.index)
        if len(common) < 10: continue
        all_a.extend(a[common].values)
        all_f.extend(f[common].values)
    all_a, all_f = np.array(all_a), np.array(all_f)
    mask = (np.isfinite(all_a) & np.isfinite(all_f) & (np.abs(all_a)<10) & (np.abs(all_f)<2))
    df_q2 = pd.DataFrame({'ac': all_a[mask], 'fr': all_f[mask]})
    df_q2['quintile'] = pd.qcut(df_q2['ac'], 5, labels=['Q1(shrink)', 'Q2', 'Q3', 'Q4', 'Q5(expand)'], duplicates='drop')
    q2_detail = df_q2.groupby('quintile')['fr'].agg(['mean', 'median', 'std', lambda x: (x>0).mean(), 'count'])
    q2_detail.columns = ['mean_ret', 'med_ret', 'std_ret', 'win_rate', 'count']
    print(f"\nBest: {ac_p}d amt change -> {fw}d hold (Q5-Q1={best_amt['ls_spread']:.4f})")
    print(f"{'':>12} {'Mean':>8} {'Median':>8} {'Std':>8} {'Win%':>8} {'N':>8}")
    for q in q2_detail.index:
        r = q2_detail.loc[q]
        print(f"{q:>12} {r['mean_ret']:>8.4f} {r['med_ret']:>8.4f} {r['std_ret']:>8.4f} {r['win_rate']:>8.2%} {int(r['count']):>8}")

# ============================================================
# TEST 3: LEAD-LAG CCF (semiconductor)
# ============================================================
print("\n" + "="*60)
print("TEST 3: LEAD-LAG CCF (semiconductor)")
print("="*60)

semi = df[df['industry_code'] == '881121'].copy().sort_values('date')
semi_ret = semi.set_index('date')['close'].pct_change()
semi_amt = semi.set_index('date')['amount'].pct_change()
lags = list(range(-60, 61, 5))

print("\n--- Return autocorrelation ---")
print(f"{'Lag':>6} {'rho':>8} {'p-value':>12} {'Sig':>4}")
print("-" * 34)
for lag in lags:
    if lag == 0: continue
    r = semi_ret.shift(lag)
    valid = pd.DataFrame({'lead': semi_ret, 'lag': r}).dropna()
    if len(valid) < 50: continue
    rho, pval = stats.spearmanr(valid['lead'], valid['lag'])
    sig = '***' if pval < 0.001 else '**' if pval < 0.01 else '*' if pval < 0.05 else ''
    print(f"{lag:>6} {rho:>8.4f} {pval:>12.2e} {sig}")

print("\n--- Amount Change -> Return ---")
print(f"{'Lag':>6} {'rho':>8} {'p-value':>12} {'Sig':>4}  Note")
print("-" * 60)
for lag in lags:
    if lag == 0: continue
    a = semi_amt.shift(lag)
    valid = pd.DataFrame({'ret': semi_ret, 'amt': a}).dropna()
    if len(valid) < 50: continue
    rho, pval = stats.spearmanr(valid['ret'], valid['amt'])
    sig = '***' if pval < 0.001 else '**' if pval < 0.01 else '*' if pval < 0.05 else ''
    note = f"amt {abs(lag)}d ago -> ret" if lag > 0 else f"ret -> amt {abs(lag)}d later"
    print(f"{lag:>6} {rho:>8.4f} {pval:>12.2e} {sig}  {note}")

# ============================================================
# SUMMARY
# ============================================================
print("\n" + "="*60)
print("SUMMARY")
print("="*60)

print("\n1. Cross-Sectional Momentum:")
if len(res_df) > 0:
    best_pos = res_df.loc[res_df['ls_spread'].idxmax()]
    best_neg = res_df.loc[res_df['ls_spread'].idxmin()]
    print(f"   Best momentum: {int(best_pos['lookback'])}d->{int(best_pos['forward'])}d, Q5-Q1={best_pos['ls_spread']:.4f}")
    print(f"   Best reversal: {int(best_neg['lookback'])}d->{int(best_neg['forward'])}d, Q5-Q1={best_neg['ls_spread']:.4f}")
    pos_sig = len(res_df[(res_df['ls_spread'] > 0) & (res_df['pval'] < 0.05)])
    neg_sig = len(res_df[(res_df['ls_spread'] < 0) & (res_df['pval'] < 0.05)])
    print(f"   Positive sig: {pos_sig}/{len(res_df)}, Negative sig: {neg_sig}/{len(res_df)}")

print("\n2. Amount Change Rate:")
if len(res_amt_df) > 0:
    best_a = res_amt_df.loc[res_amt_df['ls_spread'].abs().idxmax()]
    print(f"   Best: {int(best_a['amt_change_period'])}d->{int(best_a['forward'])}d, Q5-Q1={best_a['ls_spread']:.4f}")

print("\n3. Margin data: not in DB, needs download.")
con.close()
print("\nDone.")
