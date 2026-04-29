#!/usr/bin/env python3
"""
因子信号分析引擎 v2 — 修复+新方法
修复: 状态转移/阈值事件
新增: 因子共振、条件均值回归、滚动组合回测、多因子交叉验证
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
    FROM stock_daily d
    JOIN stock_industry_l3_map m ON d.code = m.code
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
print(f"  {close_pv.shape[0]}天 × {close_pv.shape[1]}行业")

# ═══ 7因子计算 ═══
print("🔧 计算7因子...")
log_ret = np.log(close_pv / close_pv.shift(1))
ma20 = close_pv.rolling(20).mean()
ma60 = close_pv.rolling(60).mean()

factor_ranks = {
    'MA20偏离': ((close_pv - ma20) / ma20.replace(0, np.nan) * 100).rank(axis=1, pct=True),
    '波动率偏斜': (log_ret.where(log_ret<0,0).rolling(20).std() / 
                  log_ret.where(log_ret>0,0).rolling(20).std().replace(0,np.nan)).rank(axis=1, pct=True),
    '多空力量': (close_pv - open_pv).rolling(20).sum().rank(axis=1, pct=True),
    '换手率': turn_pv.rank(axis=1, pct=True),
    '20日跌幅': close_pv.pct_change(20).rank(axis=1, pct=True),
    'MA60偏离': ((close_pv - ma60) / ma60.replace(0, np.nan) * 100).rank(axis=1, pct=True),
    '额衰减率': ((amt_pv.rolling(5).mean() - amt_pv.rolling(20).mean()) / 
               amt_pv.rolling(20).mean().replace(0,np.nan) * 100).rank(axis=1, pct=True),
}

# 预计算前看收益
fwd = {}
for h in [1, 3, 5, 10, 20, 30, 40, 50, 60]:
    fwd[h] = close_pv.pct_change(h).shift(-h) * 100

def quick_ic(factor_vals, ret_vals, min_n=50):
    """快速截面IC计算"""
    fv = factor_vals.dropna()
    rv = ret_vals.dropna()
    common = fv.index.intersection(rv.index)
    if len(common) < min_n:
        return np.nan
    ic, _ = stats.spearmanr(fv[common], rv[common])
    return ic

def sample_dates(df, step=10, warmup=60):
    """采样日期列表"""
    return df.index[warmup::step]

# ════════════════════════════════════════════════════════
# 方法1: 修复版状态转移 — 直接用pct_rank离散化
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法1: 状态转移矩阵 (修复版)")
print("="*70)

def bin_states(rank_df, n=5):
    """将percentile排名直接切成n档: 0=最低(最差), n-1=最高(最好)"""
    return (rank_df * n).applymap(lambda x: min(int(x), n-1) if pd.notna(x) else np.nan)

for fwd_days in [5, 10, 20]:
    print(f"\n  --- 前看{fwd_days}天收益 ---")
    print(f"  {'因子':<10} {'转移':>6} | {'均值':>7} {'Sharpe':>7} {'胜率':>6} {'样本':>7}")
    print("  " + "-" * 55)
    
    for fname, frank in factor_ranks.items():
        states = bin_states(frank, 5)
        fwd_ret = fwd[fwd_days]
        
        best = None
        best_sharpe = -999
        
        for i in range(5):
            for j in range(5):
                if i == j:
                    continue
                prev = states.shift(1)
                mask = (prev == i) & (states == j)
                rets = fwd_ret[mask].dropna().values
                if len(rets) < 200:
                    continue
                m = np.nanmean(rets)
                s = np.nanstd(rets)
                sharpe = m / s * np.sqrt(252 / fwd_days) if s > 0 else 0
                if sharpe > best_sharpe:
                    best_sharpe = sharpe
                    best = {'f': i, 't': j, 'm': m, 's': s, 'sharpe': sharpe,
                            'hr': np.nanmean(rets>0)*100, 'n': len(rets)}
        
        if best:
            print(f"  {fname:<10} S{best['f']}→S{best['t']} | {best['m']:>+6.2f}% {best['sharpe']:>7.3f} {best['hr']:>5.1f}% {best['n']:>7}")

# ════════════════════════════════════════════════════════
# 方法2: 修复版阈值事件 — 极端百分位+方向
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法2: 阈值事件分析 (修复版)")
print("="*70)

for fwd_days in [5, 10, 20]:
    print(f"\n  --- 前看{fwd_days}天 ---")
    print(f"  {'事件':<22} | {'均值':>7} {'Sharpe':>7} {'胜率':>6} {'中位数':>7} | {'样本':>7}")
    print("  " + "-" * 70)
    
    for fname, frank in factor_ranks.items():
        fwd_ret = fwd[fwd_days]
        
        # 事件1: 极低排名 (<10%) — 超卖/冷门
        low_mask = frank < 0.10
        rets_low = fwd_ret[low_mask].dropna().values
        if len(rets_low) > 200:
            m = np.nanmean(rets_low)
            s = np.nanstd(rets_low)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            med = np.nanmedian(rets_low)
            hr = np.nanmean(rets_low > 0) * 100
            print(f"  {fname+'极低(<10%)':<22} | {m:>+6.2f}% {sharpe:>7.3f} {hr:>5.1f}% {med:>+6.2f}% | {len(rets_low):>7}")
        
        # 事件2: 极高排名 (>90%) — 超买/热门
        high_mask = frank > 0.90
        rets_high = fwd_ret[high_mask].dropna().values
        if len(rets_high) > 200:
            m = np.nanmean(rets_high)
            s = np.nanstd(rets_high)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            med = np.nanmedian(rets_high)
            hr = np.nanmean(rets_high > 0) * 100
            print(f"  {fname+'极高(>90%)':<22} | {m:>+6.2f}% {sharpe:>7.3f} {hr:>5.1f}% {med:>+6.2f}% | {len(rets_high):>7}")
        
        # 事件3: 从极低反弹(昨天<15%, 今天比昨天高)
        rising = frank > frank.shift(1)
        reversal = (frank.shift(1) < 0.15) & rising
        rets_rev = fwd_ret[reversal].dropna().values
        if len(rets_rev) > 200:
            m = np.nanmean(rets_rev)
            s = np.nanstd(rets_rev)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            med = np.nanmedian(rets_rev)
            hr = np.nanmean(rets_rev > 0) * 100
            print(f"  {fname+'极低反弹':<22} | {m:>+6.2f}% {sharpe:>7.3f} {hr:>5.1f}% {med:>+6.2f}% | {len(rets_rev):>7}")

# ════════════════════════════════════════════════════════
# 方法3: 因子共振 — 多因子同时信号
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法3: 因子共振 (多因子同时极端)")
print("="*70)

# 构建共振信号: N个因子同时低于阈值(冷门共振)或高于阈值(热门共振)
for n_agree in [3, 4, 5]:
    for threshold in [0.20, 0.30]:
        for fwd_days in [5, 10]:
            cold_count = sum((f < threshold).astype(int) for f in factor_ranks.values())
            hot_count = sum((f > (1-threshold)).astype(int) for f in factor_ranks.values())
            
            cold_mask = cold_count >= n_agree
            hot_mask = hot_count >= n_agree
            
            fwd_ret = fwd[fwd_days]
            
            cold_rets = fwd_ret[cold_mask].dropna().values
            hot_rets = fwd_ret[hot_mask].dropna().values
            
            if len(cold_rets) > 100:
                m = np.nanmean(cold_rets)
                s = np.nanstd(cold_rets)
                sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
                hr = np.nanmean(cold_rets > 0) * 100
                if abs(sharpe) > 0.3:
                    print(f"  冷门共振(>={n_agree}因子<{threshold:.0%}) @{fwd_days}天: "
                          f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(cold_rets)}")
            
            if len(hot_rets) > 100:
                m = np.nanmean(hot_rets)
                s = np.nanstd(hot_rets)
                sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
                hr = np.nanmean(hot_rets > 0) * 100
                if abs(sharpe) > 0.3:
                    print(f"  热门共振(>={n_agree}因子>{1-threshold:.0%}) @{fwd_days}天: "
                          f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(hot_rets)}")

# ════════════════════════════════════════════════════════
# 方法4: 条件均值回归 — 从高点回落的行业
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法4: 条件均值回归 (从高点回落+因子信号)")
print("="*70)

# 计算20日/60日内回撤
high_20d = close_pv.rolling(20).max()
drawdown_20d = (close_pv - high_20d) / high_20d * 100

high_60d = close_pv.rolling(60).max()
drawdown_60d = (close_pv - high_60d) / high_60d * 100

for dd_thresh in [-5, -10, -15]:
    for fwd_days in [5, 10, 20]:
        dd_mask = drawdown_20d < dd_thresh
        fwd_ret = fwd[fwd_days]
        
        # 纯回撤信号
        rets = fwd_ret[dd_mask].dropna().values
        if len(rets) > 200:
            m = np.nanmean(rets)
            s = np.nanstd(rets)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            hr = np.nanmean(rets > 0) * 100
            if abs(sharpe) > 0.2:
                print(f"  20日回撤<{dd_thresh}% @{fwd_days}天: "
                      f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets)}")
        
        # 回撤 + 换手率排名低(冷门)
        combined = dd_mask & (factor_ranks['换手率'] < 0.30)
        rets2 = fwd_ret[combined].dropna().values
        if len(rets2) > 200:
            m = np.nanmean(rets2)
            s = np.nanstd(rets2)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            hr = np.nanmean(rets2 > 0) * 100
            if abs(sharpe) > 0.2:
                print(f"  回撤<{dd_thresh}% + 换手率<30% @{fwd_days}天: "
                      f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets2)}")
        
        # 回撤 + MA60偏离极低
        combined2 = dd_mask & (factor_ranks['MA60偏离'] < 0.20)
        rets3 = fwd_ret[combined2].dropna().values
        if len(rets3) > 200:
            m = np.nanmean(rets3)
            s = np.nanstd(rets3)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            hr = np.nanmean(rets3 > 0) * 100
            if abs(sharpe) > 0.2:
                print(f"  回撤<{dd_thresh}% + MA60偏离<20% @{fwd_days}天: "
                      f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets3)}")

# ════════════════════════════════════════════════════════
# 方法5: 滚动组合回测 — 日频
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法5: 滚动组合回测 (日频, 20天rebalance)")
print("="*70)

# 综合评分: 7因子加权(等权)，但IC<0的因子反转
# 从信息衰减分析知道大部分因子IC为负，所以反转使用
composite_score = pd.DataFrame(0, index=close_pv.index, columns=close_pv.columns)
for fname, frank in factor_ranks.items():
    # 用前5天的IC方向决定是否反转
    # 简化: 已知大部分IC为负，全部反转(1-rank)
    composite_score += (1 - frank)
composite_score = composite_score / len(factor_ranks)

HOLD_PERIOD = 20
TOP_N = 30  # 买Top30行业

portfolio_rets = []
rebalance_dates = close_pv.index[120::HOLD_PERIOD]

for i, dt in enumerate(rebalance_dates[:-1]):
    if dt not in composite_score.index:
        continue
    
    # 评分最高的TopN行业
    scores = composite_score.loc[dt].dropna()
    if len(scores) < TOP_N:
        continue
    top_industries = scores.nlargest(TOP_N).index
    
    # 持仓期收益
    end_idx = close_pv.index.get_loc(dt) + HOLD_PERIOD
    if end_idx >= len(close_pv.index):
        continue
    end_dt = close_pv.index[end_idx]
    
    hold_ret = (close_pv.loc[end_dt, top_industries] / close_pv.loc[dt, top_industries] - 1).dropna()
    portfolio_rets.append({
        'date': dt,
        'ret': hold_ret.mean() * 100,
        'end_date': end_dt,
    })

if portfolio_rets:
    pr = np.array([p['ret'] for p in portfolio_rets])
    ann_ret = np.nanmean(pr) * (252 / HOLD_PERIOD)
    ann_vol = np.nanstd(pr) * np.sqrt(252 / HOLD_PERIOD)
    sharpe = ann_ret / ann_vol if ann_vol > 0 else 0
    hit_rate = np.nanmean(np.array(pr) > 0) * 100
    
    print(f"  等权反转策略 (买冷门Top30, 持仓{HOLD_PERIOD}天):")
    print(f"    年化收益: {ann_ret:.1f}%")
    print(f"    年化波动: {ann_vol:.1f}%")
    print(f"    Sharpe:   {sharpe:.3f}")
    print(f"    胜率:     {hit_rate:.1f}%")
    print(f"    调仓次数: {len(pr)}")
    
    # 按年分段看稳定性
    years = sorted(set(p['date'].year for p in portfolio_rets))
    print(f"\n  年度表现:")
    print(f"  {'年份':<6} {'平均收益':>8} {'Sharpe':>8} {'胜率':>6} {'调仓':>4}")
    print("  " + "-" * 40)
    for yr in years:
        yr_rets = [p['ret'] for p in portfolio_rets if p['date'].year == yr]
        if len(yr_rets) < 3:
            continue
        yr_arr = np.array(yr_rets)
        yr_ann = np.nanmean(yr_arr) * (252 / HOLD_PERIOD)
        yr_vol = np.nanstd(yr_arr) * np.sqrt(252 / HOLD_PERIOD)
        yr_sharpe = yr_ann / yr_vol if yr_vol > 0 else 0
        yr_hr = np.nanmean(yr_arr > 0) * 100
        print(f"  {yr:<6} {yr_ann:>+7.1f}% {yr_sharpe:>8.3f} {yr_hr:>5.0f}% {len(yr_arr):>4}")

# ════════════════════════════════════════════════════════
# 方法6: 多因子交叉验证 — 两两因子组合
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法6: 两因子交叉信号 (A冷+B冷=最强买入?)")
print("="*70)

fnames = list(factor_ranks.keys())
for i in range(len(fnames)):
    for j in range(i+1, len(fnames)):
        fa = factor_ranks[fnames[i]]
        fb = factor_ranks[fnames[j]]
        
        # 两因子同时低(冷门交叉)
        both_low = (fa < 0.20) & (fb < 0.20)
        # 两因子同时高(热门交叉)
        both_high = (fa > 0.80) & (fb > 0.80)
        
        for label, mask in [(f"{fnames[i]}冷+{fnames[j]}冷", both_low),
                            (f"{fnames[i]}热+{fnames[j]}热", both_high)]:
            for fwd_days in [5, 10]:
                rets = fwd[fwd_days][mask].dropna().values
                if len(rets) < 200:
                    continue
                m = np.nanmean(rets)
                s = np.nanstd(rets)
                sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
                hr = np.nanmean(rets > 0) * 100
                if abs(sharpe) > 0.5:  # 只打印Sharpe>0.5的
                    print(f"  {label} @{fwd_days}天: "
                          f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets)}")

# ════════════════════════════════════════════════════════
# 方法7: 因子变化方向+水平组合
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法7: 因子变化方向+水平组合 (低+正在上升=反转确认)")
print("="*70)

for fname, frank in factor_ranks.items():
    # 排名正在上升(变好)
    rising_5d = frank > frank.shift(5)
    # 但还在低位(<30%)
    low_level = frank < 0.30
    # 高位+正在下降(变差)
    falling_5d = frank < frank.shift(5)
    high_level = frank > 0.70
    
    for label, mask in [(f"{fname}低+上升(反转确认)", low_level & rising_5d),
                        (f"{fname}高+下降(趋势恶化)", high_level & falling_5d)]:
        for fwd_days in [5, 10, 20]:
            rets = fwd[fwd_days][mask].dropna().values
            if len(rets) < 300:
                continue
            m = np.nanmean(rets)
            s = np.nanstd(rets)
            sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
            hr = np.nanmean(rets > 0) * 100
            if abs(sharpe) > 0.4:
                print(f"  {label} @{fwd_days}天: "
                      f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets)}")

# ════════════════════════════════════════════════════════
# 方法8: 行业自身时间序列信号(不用截面排名)
# ════════════════════════════════════════════════════════
print("\n" + "="*70)
print("  方法8: 行业自身时间序列信号 (不用截面排名)")
print("="*70)

# 直接用价格和成交额的时间序列特征，不做截面排名
# 信号: 20日跌幅 < -10% 且 成交额5日均值 > 20日均值(放量下跌=恐慌底)
ret_20d_ts = close_pv.pct_change(20) * 100
amt_ratio = amt_pv.rolling(5).mean() / amt_pv.rolling(20).mean().replace(0, np.nan)

signals_ts = {
    '20日跌>10%+放量': (ret_20d_ts < -10) & (amt_ratio > 1.2),
    '20日跌>10%+缩量': (ret_20d_ts < -10) & (amt_ratio < 0.8),
    '20日跌>15%': ret_20d_ts < -15,
    '60日偏离MA<-10%': ((close_pv - ma60) / ma60 * 100) < -10,
    '60日偏离MA<-15%': ((close_pv - ma60) / ma60 * 100) < -15,
    '20日跌>10%+换手率低': (ret_20d_ts < -10) & (turn_pv.rank(axis=1, pct=True) < 0.30),
    '连续3天阳线+MA20下方': ((close_pv > open_pv) & (close_pv.shift(1) > open_pv.shift(1)) & 
                         (close_pv.shift(2) > open_pv.shift(2))) & (close_pv < ma20),
    '成交额5日暴增>2倍': amt_ratio > 2.0,
    '从高点回撤>15%': drawdown_20d < -15,
    '从高点回撤>10%+放量': (drawdown_20d < -10) & (amt_ratio > 1.3),
}

for sig_name, sig_mask in signals_ts.items():
    for fwd_days in [5, 10, 20]:
        rets = fwd[fwd_days][sig_mask].dropna().values
        if len(rets) < 300:
            continue
        m = np.nanmean(rets)
        s = np.nanstd(rets)
        sharpe = m / s * np.sqrt(252/fwd_days) if s > 0 else 0
        hr = np.nanmean(rets > 0) * 100
        if abs(sharpe) > 0.3:
            print(f"  {sig_name:<24} @{fwd_days}天: "
                  f"{m:+.2f}% Sharpe={sharpe:.2f} 胜率{hr:.0f}% n={len(rets)}")

print(f"\n✅ 因子信号分析v2完毕")
