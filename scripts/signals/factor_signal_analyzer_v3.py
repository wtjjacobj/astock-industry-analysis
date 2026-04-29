#!/usr/bin/env python3
"""
因子信号分析引擎 v3 — numpy数组版，修复所有NaN问题
8大方法全部用numpy操作，确保不丢数据
"""
import sys, os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
from scipy import stats
import duckdb

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/rotation")
os.makedirs(OUTDIR, exist_ok=True)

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
daily_ret = close_pv.pct_change()

T, N = close_pv.shape
dates = close_pv.index
industries = close_pv.columns
print(f"  {T}天 × {N}行业 = {T*N:,}条")

# ═══ 全部转numpy数组 ═══
print("🔧 计算7因子(numpy)...")
close = close_pv.values  # (T, N)
opens = open_pv.values
amounts = amt_pv.values
turnovers = turn_pv.values

log_ret = np.log(close / np.roll(close, 1, axis=0)); log_ret[0] = np.nan
ma20 = np.zeros_like(close); ma60 = np.zeros_like(close)
for j in range(N):
    ma20[:, j] = pd.Series(close[:, j]).rolling(20).mean().values
    ma60[:, j] = pd.Series(close[:, j]).rolling(60).mean().values

# 因子原始值
f_bias = (close - ma20) / np.where(ma20 == 0, np.nan, ma20) * 100
down_vol = np.where(log_ret < 0, log_ret, 0)
up_vol = np.where(log_ret > 0, log_ret, 0)
down_vol_std = np.zeros_like(close); up_vol_std = np.zeros_like(close)
for j in range(N):
    down_vol_std[:, j] = pd.Series(down_vol[:, j]).rolling(20).std().values
    up_vol_std[:, j] = pd.Series(up_vol[:, j]).rolling(20).std().values
f_skew = down_vol_std / np.where(up_vol_std == 0, np.nan, up_vol_std)
f_bull = np.zeros_like(close)
for j in range(N):
    f_bull[:, j] = (pd.Series(close[:, j]) - pd.Series(opens[:, j])).rolling(20).sum().values
f_ret20 = np.zeros_like(close)
for j in range(N):
    f_ret20[:, j] = pd.Series(close[:, j]).pct_change(20).values
f_bias60 = (close - ma60) / np.where(ma60 == 0, np.nan, ma60) * 100
amt_ma5 = np.zeros_like(close); amt_ma20 = np.zeros_like(close)
for j in range(N):
    amt_ma5[:, j] = pd.Series(amounts[:, j]).rolling(5).mean().values
    amt_ma20[:, j] = pd.Series(amounts[:, j]).rolling(20).mean().values
f_decay = (amt_ma5 - amt_ma20) / np.where(amt_ma20 == 0, np.nan, amt_ma20) * 100

# 转percentile排名(按行)
def rank_pct(arr):
    """每行做percentile排名"""
    result = np.full_like(arr, np.nan)
    for i in range(arr.shape[0]):
        row = arr[i]
        valid = ~np.isnan(row)
        if valid.sum() < 10:
            continue
        rank = pd.Series(row[valid]).rank(pct=True).values
        result[i, valid] = rank
    return result

factors = {
    'MA20偏离': rank_pct(f_bias),
    '波动率偏斜': rank_pct(f_skew),
    '多空力量': rank_pct(f_bull),
    '换手率': rank_pct(turnovers),
    '20日跌幅': rank_pct(f_ret20),
    'MA60偏离': rank_pct(f_bias60),
    '额衰减率': rank_pct(f_decay),
}

# 预计算前看收益
def fwd_ret(close_arr, h):
    """h天前看收益率"""
    result = np.full_like(close_arr, np.nan)
    for i in range(T - h):
        valid = ~np.isnan(close_arr[i]) & ~np.isnan(close_arr[i + h])
        result[i, valid] = (close_arr[i + h, valid] / close_arr[i, valid] - 1) * 100
    return result

fwd_cache = {}
for h in [3, 5, 10, 20]:
    fwd_cache[h] = fwd_ret(close, h)

# 辅助函数
def eval_signal(mask, fwd_arr, label, min_n=300, hold_days=5):
    """评估信号: mask(True=触发信号) × 前看收益"""
    valid = mask & ~np.isnan(fwd_arr)
    rets = fwd_arr[valid]
    if len(rets) < min_n:
        return None
    m = np.nanmean(rets)
    s = np.nanstd(rets)
    sharpe = m / s * np.sqrt(252 / hold_days) if s > 0 else 0
    hr = np.nanmean(rets > 0) * 100
    med = np.nanmedian(rets)
    return {'label': label, 'mean': m, 'std': s, 'sharpe': sharpe, 'hr': hr, 'med': med, 'n': len(rets)}

def print_signal(result):
    if result is None:
        return False
    r = result
    mark = "🔥" if abs(r['sharpe']) > 1.0 else "⭐" if abs(r['sharpe']) > 0.5 else "✓" if abs(r['sharpe']) > 0.3 else " "
    print(f"  {mark} {r['label']:<28} | {r['mean']:>+6.2f}% Sharpe={r['sharpe']:>6.2f} 胜率{r['hr']:>5.1f}% n={r['n']:>6}")
    return True

# ════════════════════════════════════════════════════════
# 方法1: 状态转移 (numpy版)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法1: 状态转移矩阵")
print("="*70)

for fwd_days in [5, 10]:
    fwd = fwd_cache[fwd_days]
    print(f"\n  --- 前看{fwd_days}天 (仅Sharpe>0.3) ---")
    
    for fname, frank in factors.items():
        states = np.floor(frank * 5).clip(0, 4).astype(int)  # 0-4档
        prev_states = np.roll(states, 1, axis=0); prev_states[0] = -1
        
        best = None
        for i in range(5):
            for j in range(5):
                if i == j:
                    continue
                mask = (prev_states == i) & (states == j)
                result = eval_signal(mask, fwd, f"{fname} S{i}→S{j}", min_n=500, hold_days=fwd_days)
                if result and (best is None or result['sharpe'] > best['sharpe']):
                    best = result
        
        if best and abs(best['sharpe']) > 0.3:
            print_signal(best)

# ════════════════════════════════════════════════════════
# 方法2: 阈值事件 (numpy版)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法2: 阈值事件 (极值+反转)")
print("="*70)

for fwd_days in [5, 10, 20]:
    fwd = fwd_cache[fwd_days]
    print(f"\n  --- 前看{fwd_days}天 (仅Sharpe>0.3) ---")
    
    for fname, frank in factors.items():
        prev = np.roll(frank, 1, axis=0); prev[0] = np.nan
        rising = frank > prev
        
        # 极低(<10%), 极高(>90%), 反转(极低+上升)
        for label, mask in [
            (f"{fname}极低<10%", frank < 0.10),
            (f"{fname}极高>90%", frank > 0.90),
            (f"{fname}极低反弹", (prev < 0.15) & rising & ~np.isnan(prev)),
            (f"{fname}极高回落", (prev > 0.85) & ~rising & ~np.isnan(prev)),
        ]:
            result = eval_signal(mask, fwd, label, min_n=500, hold_days=fwd_days)
            if result and abs(result['sharpe']) > 0.3:
                print_signal(result)

# ════════════════════════════════════════════════════════
# 方法3: 因子共振 (多因子同时极端)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法3: 因子共振 (N个因子同时冷门/热门)")
print("="*70)

for fwd_days in [5, 10]:
    fwd = fwd_cache[fwd_days]
    for thresh in [0.20, 0.25, 0.30]:
        cold_count = sum((f < thresh).astype(int) for f in factors.values())
        hot_count = sum((f > (1-thresh)).astype(int) for f in factors.values())
        
        for n_agree in [3, 4, 5]:
            cold_mask = cold_count >= n_agree
            hot_mask = hot_count >= n_agree
            
            result_c = eval_signal(cold_mask, fwd, f"冷门共振(>={n_agree}因子<{thresh:.0%})", min_n=300, hold_days=fwd_days)
            result_h = eval_signal(hot_mask, fwd, f"热门共振(>={n_agree}因子>{1-thresh:.0%})", min_n=300, hold_days=fwd_days)
            
            if result_c and abs(result_c['sharpe']) > 0.3:
                print_signal(result_c)
            if result_h and abs(result_h['sharpe']) > 0.3:
                print_signal(result_h)

# ════════════════════════════════════════════════════════
# 方法4: 条件均值回归 (回撤+因子)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法4: 从高点回撤+因子信号")
print("="*70)

high_20d = np.zeros_like(close)
high_60d = np.zeros_like(close)
for j in range(N):
    high_20d[:, j] = pd.Series(close[:, j]).rolling(20).max().values
    high_60d[:, j] = pd.Series(close[:, j]).rolling(60).max().values
dd_20d = (close - high_20d) / np.where(high_20d == 0, np.nan, high_20d) * 100
dd_60d = (close - high_60d) / np.where(high_60d == 0, np.nan, high_60d) * 100

for fwd_days in [5, 10, 20]:
    fwd = fwd_cache[fwd_days]
    print(f"\n  --- 前看{fwd_days}天 ---")
    
    for dd_thresh in [-8, -12, -15]:
        dd_mask = dd_20d < dd_thresh
        
        # 纯回撤
        result = eval_signal(dd_mask, fwd, f"20日回撤<{dd_thresh}%", min_n=500, hold_days=fwd_days)
        if result and abs(result['sharpe']) > 0.3:
            print_signal(result)
        
        # 回撤+换手率低
        combined = dd_mask & (factors['换手率'] < 0.30)
        result2 = eval_signal(combined, fwd, f"回撤<{dd_thresh}%+换手率低", min_n=300, hold_days=fwd_days)
        if result2 and abs(result2['sharpe']) > 0.3:
            print_signal(result2)
        
        # 回撤+MA60偏离低
        combined2 = dd_mask & (factors['MA60偏离'] < 0.25)
        result3 = eval_signal(combined2, fwd, f"回撤<{dd_thresh}%+MA60偏离低", min_n=300, hold_days=fwd_days)
        if result3 and abs(result3['sharpe']) > 0.3:
            print_signal(result3)
        
        # 回撤+多空力量低
        combined3 = dd_mask & (factors['多空力量'] < 0.25)
        result4 = eval_signal(combined3, fwd, f"回撤<{dd_thresh}%+多空力量低", min_n=300, hold_days=fwd_days)
        if result4 and abs(result4['sharpe']) > 0.3:
            print_signal(result4)

# ════════════════════════════════════════════════════════
# 方法5: 因子变化方向+水平
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法5: 因子方向+水平组合 (低+正在上升=反转确认)")
print("="*70)

for fname, frank in factors.items():
    for lag in [3, 5, 10]:
        prev = np.roll(frank, lag, axis=0)
        prev[:lag] = np.nan
        rising = frank > prev
        falling = frank < prev
        
        for fwd_days in [5, 10]:
            fwd = fwd_cache[fwd_days]
            
            for label, mask in [
                (f"{fname}低+上升{lag}d(反转确认)", (frank < 0.25) & rising),
                (f"{fname}高+下降{lag}d(趋势恶化)", (frank > 0.75) & falling),
                (f"{fname}极低+急升{lag}d", (frank < 0.10) & ((frank - prev) > 0.1)),
            ]:
                result = eval_signal(mask, fwd, label, min_n=300, hold_days=fwd_days)
                if result and abs(result['sharpe']) > 0.3:
                    print_signal(result)

# ════════════════════════════════════════════════════════
# 方法6: 两因子交叉
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法6: 两因子交叉 (Sharpe>0.5)")
print("="*70)

fnames = list(factors.keys())
for fwd_days in [5, 10]:
    fwd = fwd_cache[fwd_days]
    for i in range(len(fnames)):
        for j in range(i+1, len(fnames)):
            fa = factors[fnames[i]]
            fb = factors[fnames[j]]
            
            for label, mask in [
                (f"{fnames[i][:4]}+{fnames[j][:4]}双冷", (fa < 0.20) & (fb < 0.20)),
                (f"{fnames[i][:4]}+{fnames[j][:4]}双热", (fa > 0.80) & (fb > 0.80)),
                (f"{fnames[i][:4]}冷+{fnames[j][:4]}热", (fa < 0.20) & (fb > 0.80)),
                (f"{fnames[i][:4]}热+{fnames[j][:4]}冷", (fa > 0.80) & (fb < 0.20)),
            ]:
                result = eval_signal(mask, fwd, label, min_n=300, hold_days=fwd_days)
                if result and abs(result['sharpe']) > 0.5:
                    print_signal(result)

# ════════════════════════════════════════════════════════
# 方法7: 时间序列信号(不依赖截面排名)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法7: 行业自身时间序列信号 (Sharpe>0.3)")
print("="*70)

ret_20d = np.zeros_like(close)
ret_60d = np.zeros_like(close)
for j in range(N):
    ret_20d[:, j] = pd.Series(close[:, j]).pct_change(20).values * 100
    ret_60d[:, j] = pd.Series(close[:, j]).pct_change(60).values * 100

amt_ratio_arr = np.where(amt_ma20 == 0, np.nan, amt_ma5 / amt_ma20)

ts_signals = {}
for fwd_days in [5, 10, 20]:
    fwd = fwd_cache[fwd_days]
    print(f"\n  --- 前看{fwd_days}天 ---")
    
    signals = [
        ('20日跌>10%', ret_20d < -10),
        ('20日跌>15%', ret_20d < -15),
        ('20日跌>10%+放量', (ret_20d < -10) & (amt_ratio_arr > 1.2)),
        ('20日跌>10%+缩量', (ret_20d < -10) & (amt_ratio_arr < 0.8)),
        ('20日跌>10%+换手率低', (ret_20d < -10) & (factors['换手率'] < 0.30)),
        ('60日偏离<-10%', f_bias60 < -10),
        ('60日偏离<-15%', f_bias60 < -15),
        ('60日偏离<-10%+放量', (f_bias60 < -10) & (amt_ratio_arr > 1.2)),
        ('回撤>15%+冷门共振', (dd_20d < -15) & (sum((f < 0.30).astype(int) for f in factors.values()) >= 3)),
        ('回撤>10%+MA60偏离低', (dd_20d < -10) & (factors['MA60偏离'] < 0.25)),
        ('连续3天阳线+MA20下', sum((close > opens).shift(k, axis=0) if hasattr((close > opens), 'shift') else np.roll(close > opens, k, axis=0) for k in range(3)).astype(int) >= 3 & (close < ma20)),
        ('成交额5日暴增>2倍', amt_ratio_arr > 2.0),
        ('成交额5日暴增>2倍+跌', (amt_ratio_arr > 2.0) & (ret_20d < 0)),
        ('波动率偏斜极高(恐慌)', factors['波动率偏斜'] > 0.85),
        ('波动率偏斜极高+回撤', (factors['波动率偏斜'] > 0.80) & (dd_20d < -8)),
        ('多空力量极低+反弹', (np.roll(factors['多空力量'], 1, axis=0) < 0.10) & (factors['多空力量'] > np.roll(factors['多空力量'], 1, axis=0))),
    ]
    
    for label, mask in signals:
        result = eval_signal(mask, fwd, label, min_n=300, hold_days=fwd_days)
        if result and abs(result['sharpe']) > 0.3:
            print_signal(result)

# ════════════════════════════════════════════════════════
# 方法8: 滚动组合回测 (方法5的升级版)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法8: 多策略滚动回测对比")
print("="*70)

# 构建不同评分方法
score_methods = {
    '等权反转': sum(1 - f for f in factors.values()) / len(factors),
    '冷门共振': sum((f < 0.20).astype(float) for f in factors.values()),
    '回撤加权': (1 - rank_pct(dd_20d)) * 0.5 + sum((f < 0.25).astype(float) for f in factors.values()) * 0.1,
}

# 加入IC权重(用v1的IC结果近似)
ic_weights = {'MA20偏离': 0.037, '波动率偏斜': 0.029, '多空力量': 0.034, '换手率': 0.053, '20日跌幅': 0.036, 'MA60偏离': 0.050, '额衰减率': 0.024}
ic_w_total = sum(abs(v) for v in ic_weights.values())
score_methods['IC加权反转'] = sum(abs(ic_weights.get(k, 0)) / ic_w_total * (1 - f) for k, f in factors.items())

for method_name, scores in score_methods.items():
    for top_n in [20, 30]:
        HOLD = 20
        port_rets = []
        rebal_idx = list(range(120, T - HOLD, HOLD))
        
        for idx in rebal_idx:
            s = scores[idx]
            valid = ~np.isnan(s) & ~np.isnan(close[idx])
            if valid.sum() < top_n:
                continue
            s_valid = s.copy()
            s_valid[~valid] = -999
            top_indices = np.argsort(s_valid)[-top_n:]
            
            r = close[idx + HOLD, top_indices] / close[idx, top_indices] - 1
            r = r[~np.isnan(r)] * 100
            if len(r) > 0:
                port_rets.append(np.nanmean(r))
        
        if len(port_rets) > 20:
            pr = np.array(port_rets)
            ann = np.nanmean(pr) * (252 / HOLD)
            vol = np.nanstd(pr) * np.sqrt(252 / HOLD)
            sharpe = ann / vol if vol > 0 else 0
            hr = np.nanmean(pr > 0) * 100
            mark = "🔥" if sharpe > 0.7 else "⭐" if sharpe > 0.4 else " "
            print(f"  {mark} {method_name:<12} Top{top_n}: 年化{ann:>+6.1f}% Sharpe={sharpe:.3f} 胜率{hr:.0f}% 调仓{len(pr)}次")

print(f"\n✅ 因子信号分析v3完毕")
