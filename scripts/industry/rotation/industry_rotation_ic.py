#!/usr/bin/env python3
"""
行业轮动IC引擎 v1 — L3三级行业(336个)
目标：计算5个因子每月对下月收益的IC序列，确定数据驱动的权重
输出：IC时间序列、IR、Walk-Forward权重、月度评分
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
# 1. 数据加载 — L3全行业日频聚合
# ════════════════════════════════════════════════
print("📦 加载L3全行业数据...")
raw = con.execute("""
    SELECT d.date, m.industry_name,
           SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
           SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
           SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
           SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover,
           COUNT(*) as stock_count
    FROM stock_daily d
    JOIN stock_industry_l3_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    GROUP BY d.date, m.industry_name
""").fetchdf()
raw['date'] = pd.to_datetime(raw['date'])
print(f"  日频记录: {len(raw):,}")
print(f"  行业数: {raw['industry_name'].nunique()}")
print(f"  日期范围: {raw['date'].min().date()} ~ {raw['date'].max().date()}")

con.close()

# ════════════════════════════════════════════════
# 2. 日频pivot → 月频聚合
# ════════════════════════════════════════════════
print("\n📊 构建月频数据...")

close_pv = raw.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
open_pv = raw.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
high_pv = raw.pivot(index='date', columns='industry_name', values='avg_high').sort_index()
low_pv = raw.pivot(index='date', columns='industry_name', values='avg_low').sort_index()
amt_pv = raw.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
turn_pv = raw.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()

# 月频: 取每月最后一个交易日的close/open，月内sum(amount)，月内mean(turnover)
monthly_close = close_pv.resample('ME').last()
monthly_open = open_pv.resample('ME').first()
monthly_high = high_pv.resample('ME').max()
monthly_low = low_pv.resample('ME').min()
monthly_amt = amt_pv.resample('ME').sum()
monthly_turn = turn_pv.resample('ME').mean()

# 月收益(下月，用于预测)
monthly_ret = monthly_close.pct_change().shift(-1) * 100  # 当月末→下月末
# 当月收益
monthly_ret_cur = monthly_close.pct_change() * 100

print(f"  月数: {len(monthly_close)}")
print(f"  行业数: {monthly_close.shape[1]}")

# ════════════════════════════════════════════════
# 3. 计算5个因子的月频排名
# ════════════════════════════════════════════════
print("\n🔧 计算5因子月频排名...")

# 因子1: MA20偏离度 → 月末那天的值
# 用日频算MA20，取月末最后一天
ma20_daily = close_pv.rolling(20).mean()
bias_daily = (close_pv - ma20_daily) / ma20_daily.replace(0, np.nan) * 100
bias_monthly = bias_daily.resample('ME').last()  # 月末最后一天的偏离度
rank_bias = bias_monthly.rank(ascending=False, axis=1)

# 因子2: 波动率偏斜(下行波/上行波)
log_ret_daily = np.log(close_pv / close_pv.shift(1))
up_ret = log_ret_daily.where(log_ret_daily > 0, 0)
down_ret = log_ret_daily.where(log_ret_daily < 0, 0)
down_vol_daily = down_ret.rolling(20).std() * np.sqrt(252) * 100
up_vol_daily = up_ret.rolling(20).std() * np.sqrt(252) * 100
skew_daily = down_vol_daily / up_vol_daily.replace(0, np.nan)
skew_monthly = skew_daily.resample('ME').last()
rank_skew = skew_monthly.rank(ascending=False, axis=1)

# 因子3: 多空力量(20日close-open累计)
bull_daily = (close_pv - open_pv).rolling(20).sum()
bull_monthly = bull_daily.resample('ME').last()
rank_bull = bull_monthly.rank(ascending=False, axis=1)

# 因子4: 换手率(月均)
rank_turn = monthly_turn.rank(ascending=False, axis=1)

# 因子5: 成交额(月总)
rank_amt = monthly_amt.rank(ascending=False, axis=1)

factors = {
    'MA20偏离': rank_bias,
    '波动率偏斜': rank_skew,
    '多空力量': rank_bull,
    '换手率': rank_turn,
}
# 成交额IC不显著(t=0.97)，排除

# ════════════════════════════════════════════════
# 3b. 策略B额外因子：反转类
# ════════════════════════════════════════════════
print("\n🔧 计算反转因子...")

# 反转因子1: 过去20日跌幅排名(跌得越多排名越靠前→后续可能反弹)
ret_20d = close_pv.pct_change(20) * 100
ret_20d_monthly = ret_20d.resample('ME').last()
rank_ret20 = ret_20d_monthly.rank(ascending=True, axis=1)  # asc=True: 跌最多排第1

# 反转因子2: MA60偏离度(更长周期超买超卖)
ma60_daily = close_pv.rolling(60).mean()
bias60_daily = (close_pv - ma60_daily) / ma60_daily.replace(0, np.nan) * 100
bias60_monthly = bias60_daily.resample('ME').last()
rank_bias60 = bias60_monthly.rank(ascending=True, axis=1)  # asc=True: 偏离越低(超卖)排第1

# 反转因子3: 成交额衰减率(关注度下降→冷门→反转机会)
amt_ma5 = amt_pv.rolling(5).mean()
amt_ma20 = amt_pv.rolling(20).mean()
amt_decay = (amt_ma5 - amt_ma20) / amt_ma20.replace(0, np.nan) * 100
amt_decay_monthly = amt_decay.resample('ME').last()
rank_amt_decay = amt_decay_monthly.rank(ascending=True, axis=1)  # asc=True: 衰减最多排第1

# 策略B的因子集: 原有4个 + 3个反转因子
factors_b = {
    'MA20偏离': rank_bias,
    '波动率偏斜': rank_skew,
    '多空力量': rank_bull,
    '换手率': rank_turn,
    '20日跌幅': rank_ret20,
    'MA60偏离': rank_bias60,
    '额衰减率': rank_amt_decay,
}

# IC方向对齐：检查IC符号，负IC因子需反转排名
# IC<0意味着排名靠前(值小)的行业下月收益反而低，需要反转
# 策略A: 原始因子IC方向对齐
# 策略B: 新因子集IC方向对齐
# 先统一用原始factors做IC计算，后面按策略分开

# ════════════════════════════════════════════════
# 4. IC计算 — 两个因子集分别计算
# ════════════════════════════════════════════════
print("\n📈 计算IC时间序列...")

# 对齐: 用共同的非NaN日期
common_dates = monthly_ret.dropna(how='all').index

def compute_ic_series(factor_dict, ret_df, common_dt, min_stocks=20):
    """计算因子集的IC时间序列"""
    # 先找所有因子共有的日期
    cd = common_dt.copy()
    for f in factor_dict.values():
        cd = cd.intersection(f.dropna(how='all').index)
    
    result = {}
    for fname, frank in factor_dict.items():
        ics = []
        dates = []
        for dt in cd:
            f_vals = frank.loc[dt].dropna()
            r_vals = ret_df.loc[dt].dropna()
            common_stocks = f_vals.index.intersection(r_vals.index)
            if len(common_stocks) < min_stocks:
                ics.append(np.nan)
                dates.append(dt)
                continue
            ic, _ = stats.spearmanr(f_vals[common_stocks], r_vals[common_stocks])
            ics.append(ic)
            dates.append(dt)
        result[fname] = pd.Series(ics, index=dates, name=fname)
    return pd.DataFrame(result), cd

# 策略A: 4因子
ic_df_a, common_dates_a = compute_ic_series(factors, monthly_ret, common_dates)
print(f"  策略A有效月数: {len(common_dates_a)}")

# 策略B: 7因子
ic_df_b, common_dates_b = compute_ic_series(factors_b, monthly_ret, common_dates)
print(f"  策略B有效月数: {len(common_dates_b)}")

# ════════════════════════════════════════════════
# 5. IC统计汇总 — 两个策略
# ════════════════════════════════════════════════

def print_ic_stats(ic_df, label):
    print(f"\n{'='*80}")
    print(f"  IC统计汇总 — {label}")
    print(f"{'='*80}")
    print(f"{'因子':<12} {'IC均值':>8} {'IC标准差':>8} {'IR':>8} {'IC>0%':>7} {'t统计量':>8} {'显著性':>6}")
    print("-" * 70)
    for fname in ic_df.columns:
        ic = ic_df[fname].dropna()
        if len(ic) == 0: continue
        ic_mean = ic.mean()
        ic_std = ic.std()
        ir = ic_mean / ic_std if ic_std > 0 else 0
        ic_pos = (ic > 0).mean() * 100
        t_stat = ic_mean / (ic_std / np.sqrt(len(ic))) if ic_std > 0 else 0
        sig = "***" if abs(t_stat) > 3 else "**" if abs(t_stat) > 2.5 else "*" if abs(t_stat) > 2 else ""
        print(f"{fname:<12} {ic_mean:>8.4f} {ic_std:>8.4f} {ir:>8.3f} {ic_pos:>6.1f}% {t_stat:>8.2f} {sig:>6}")
    print(f"\n  *** p<0.001  ** p<0.005  * p<0.01  (t>2.0=显著)")

print_ic_stats(ic_df_a, "策略A(4因子动量)")
print_ic_stats(ic_df_b, "策略B(7因子动量+反转)")

# ════════════════════════════════════════════════
# 6. Walk-Forward权重 + 回测 — 通用函数
# ════════════════════════════════════════════════

def walk_forward_backtest(factor_dict, ic_df, common_dt, ret_df, label, reverse=False):
    """
    Walk-Forward回测
    reverse=True: 策略A翻转版(选Bottom5而非Top5)
    """
    SHRINKAGE = 0.30
    IC_LOOKBACK = 24
    
    eval_dates = common_dt[IC_LOOKBACK:]
    
    monthly_scores = {}
    monthly_weights = {}
    
    # 先用IC方向对齐因子
    aligned_factors = {}
    for fname in factor_dict:
        ic_col = ic_df[fname] if fname in ic_df.columns else None
        if ic_col is None:
            continue
        ic_mean = ic_col.dropna().mean()
        frank = factor_dict[fname].copy()
        # IC<0的因子反转排名(使排名靠前=好信号)
        if ic_mean < 0:
            rev = frank.copy()
            for idx in rev.index:
                n = rev.loc[idx].notna().sum()
                if n > 0:
                    rev.loc[idx] = n + 1 - rev.loc[idx]
            aligned_factors[fname] = rev
        else:
            aligned_factors[fname] = frank
    
    for dt in eval_dates:
        if dt not in ic_df.index:
            continue
        loc = ic_df.index.get_loc(dt)
        ic_window = ic_df.iloc[max(0, loc - IC_LOOKBACK):loc]
        
        if len(ic_window) < 12:
            continue
        
        # IC-IR权重
        ir_vals = {}
        for fname in aligned_factors:
            ic_w = ic_window[fname].dropna() if fname in ic_window.columns else pd.Series()
            if len(ic_w) < 6:
                ir_vals[fname] = 0
            else:
                ir_vals[fname] = ic_w.mean() / ic_w.std() if ic_w.std() > 0 else 0
        
        ir_abs = {k: max(v, 0) for k, v in ir_vals.items()}
        ir_sum = sum(ir_abs.values()) if sum(ir_abs.values()) > 0 else 1
        
        weights = {}
        n_f = len(aligned_factors)
        for fname in aligned_factors:
            w_icir = ir_abs[fname] / ir_sum
            w_equal = 1.0 / n_f
            weights[fname] = SHRINKAGE * w_equal + (1 - SHRINKAGE) * w_icir
        
        monthly_weights[dt] = weights
        
        # 评分: 排名值小=好 → (总数-排名)反转后越大越好
        scores = {}
        for fname, frank in aligned_factors.items():
            if dt not in frank.index:
                continue
            f_vals = frank.loc[dt]
            for ind in f_vals.index:
                if pd.isna(f_vals[ind]):
                    continue
                if ind not in scores:
                    scores[ind] = 0
                scores[ind] += weights[fname] * (len(f_vals.dropna()) - f_vals[ind])
        
        # 归一化到0-100
        if scores:
            s_vals = list(scores.values())
            s_min, s_max = min(s_vals), max(s_vals)
            rng = s_max - s_min if s_max > s_min else 1
            monthly_scores[dt] = {ind: (s - s_min) / rng * 100 for ind, s in scores.items()}
    
    # 回测
    top5_rets, bottom5_rets, ls_rets = [], [], []
    
    for dt in monthly_scores:
        if dt not in ret_df.index:
            continue
        score_s = pd.Series(monthly_scores[dt])
        ret_s = ret_df.loc[dt]
        common = score_s.index.intersection(ret_s.dropna().index)
        if len(common) < 20:
            continue
        
        score_c = score_s[common]
        ret_c = ret_s[common]
        
        if reverse:
            # 翻转: Bottom5做多(低分=超卖=反弹机会)
            top = score_c.nsmallest(5)  # 低分做多
            bot = score_c.nlargest(5)   # 高分做空
        else:
            top = score_c.nlargest(5)
            bot = score_c.nsmallest(5)
        
        top_ret = ret_c[top.index].mean()
        bot_ret = ret_c[bot.index].mean()
        
        top5_rets.append(top_ret)
        bottom5_rets.append(bot_ret)
        ls_rets.append(top_ret - bot_ret)
    
    top5_rets = np.array(top5_rets)
    bottom5_rets = np.array(bottom5_rets)
    ls_rets = np.array(ls_rets)
    
    # 五分位测试
    quintile_rets = {q: [] for q in range(1, 6)}
    for dt in monthly_scores:
        if dt not in ret_df.index:
            continue
        score_s = pd.Series(monthly_scores[dt])
        ret_s = ret_df.loc[dt]
        common = score_s.index.intersection(ret_s.dropna().index)
        if len(common) < 20:
            continue
        score_c = score_s[common]
        ret_c = ret_s[common]
        score_pct = score_c.rank(pct=True)
        for q in range(1, 6):
            lo = (q - 1) / 5
            hi = q / 5
            mask = (score_pct >= lo) & (score_pct < hi) if q < 5 else (score_pct >= lo)
            if mask.sum() > 0:
                quintile_rets[q].append(ret_c[mask].mean())
    
    # 十分位测试（用全部336行业，不限于Top5）
    decile_rets = {q: [] for q in range(1, 11)}
    for dt in monthly_scores:
        if dt not in ret_df.index:
            continue
        score_s = pd.Series(monthly_scores[dt])
        ret_s = ret_df.loc[dt]
        common = score_s.index.intersection(ret_s.dropna().index)
        if len(common) < 20:
            continue
        score_c = score_s[common]
        ret_c = ret_s[common]
        score_pct = score_c.rank(pct=True)
        for q in range(1, 11):
            lo = (q - 1) / 10
            hi = q / 10
            mask = (score_pct >= lo) & (score_pct < hi) if q < 10 else (score_pct >= lo)
            if mask.sum() > 0:
                decile_rets[q].append(ret_c[mask].mean())
    
    # Top10% / Bottom10% long-short (约34个行业 vs 34个行业)
    top10_rets, bot10_rets, ls10_rets = [], [], []
    for dt in monthly_scores:
        if dt not in ret_df.index:
            continue
        score_s = pd.Series(monthly_scores[dt])
        ret_s = ret_df.loc[dt]
        common = score_s.index.intersection(ret_s.dropna().index)
        if len(common) < 30:
            continue
        score_c = score_s[common]
        ret_c = ret_s[common]
        n = len(common)
        if reverse:
            top_n = max(1, n // 10)
            top = score_c.nsmallest(top_n)
            bot = score_c.nlargest(top_n)
        else:
            top_n = max(1, n // 10)
            top = score_c.nlargest(top_n)
            bot = score_c.nsmallest(top_n)
        top10_rets.append(ret_c[top.index].mean())
        bot10_rets.append(ret_c[bot.index].mean())
        ls10_rets.append(ret_c[top.index].mean() - ret_c[bot.index].mean())
    
    top10_arr = np.array(top10_rets)
    bot10_arr = np.array(bot10_rets)
    ls10_arr = np.array(ls10_rets)
    
    return {
        'top5_avg': np.nanmean(top5_rets),
        'bot5_avg': np.nanmean(bottom5_rets),
        'ls_avg': np.nanmean(ls_rets),
        'ls_ir': np.nanmean(ls_rets) / (np.nanstd(ls_rets) * np.sqrt(12)) if np.nanstd(ls_rets) > 0 else 0,
        'win_rate': np.nanmean(ls_rets > 0) * 100 if len(ls_rets) > 0 else 0,
        'months': len(ls_rets),
        'quintiles': {q: np.nanmean(quintile_rets[q]) for q in range(1, 6)},
        'deciles': {q: np.nanmean(decile_rets[q]) for q in range(1, 11)},
        'top10_avg': np.nanmean(top10_arr) if len(top10_arr) > 0 else 0,
        'bot10_avg': np.nanmean(bot10_arr) if len(bot10_arr) > 0 else 0,
        'ls10_avg': np.nanmean(ls10_arr) if len(ls10_arr) > 0 else 0,
        'ls10_ir': np.nanmean(ls10_arr) / (np.nanstd(ls10_arr) * np.sqrt(12)) if np.nanstd(ls10_arr) > 0 else 0,
        'ls10_win': np.nanmean(ls10_arr > 0) * 100 if len(ls10_arr) > 0 else 0,
        'monthly_scores': monthly_scores,
        'monthly_weights': monthly_weights,
    }

def print_backtest(result, label):
    print(f"\n{'='*70}")
    print(f"  {label}")
    print(f"{'='*70}")
    
    # 组合对比: Top5 vs Top10%(~34个行业)
    print(f"  ┌──────────────────────────────────────────────┐")
    print(f"  │  Top5 vs Bottom5:                            │")
    print(f"  │  多空月收 {result['ls_avg']:>7.2f}%  IR {result['ls_ir']:>6.3f}  胜率 {result['win_rate']:>5.1f}% │")
    print(f"  │  Top10% vs Bottom10% (~34行业):              │")
    print(f"  │  多空月收 {result['ls10_avg']:>7.2f}%  IR {result['ls10_ir']:>6.3f}  胜率 {result['ls10_win']:>5.1f}% │")
    print(f"  └──────────────────────────────────────────────┘")
    print(f"  月数: {result['months']}")
    
    # 十分位
    d = result['deciles']
    print(f"\n  十分位月均收益(每组~34行业):")
    print(f"  {'分位':<5} {'月收益':>8} {'年化':>8}  {'bar'}")
    print("  " + "-" * 50)
    max_r = max(abs(v) for v in d.values() if not np.isnan(v)) if d else 1
    for qi in range(1, 11):
        r = d[qi]
        bar_len = int(abs(r) / max_r * 20) if max_r > 0 else 0
        bar = "█" * bar_len
        direction = "+" if r >= 0 else "-"
        print(f"  D{qi:<3} {r:>7.2f}% {r*12:>7.1f}%  {direction}{bar}")
    
    # 单调性
    means = [d[i] for i in range(1, 11)]
    mono_up = all(means[i] <= means[i+1] for i in range(9))
    mono_down = all(means[i] >= means[i+1] for i in range(9))
    
    d10 = d[10]
    d1 = d[1]
    print(f"\n  D10-D1 spread: {(d10-d1)*12:>+.1f}% 年化")
    print(f"  单调性: {'✅ 严格递增' if mono_up else '✅ 严格递减' if mono_down else '❌ 非单调'}")

# 跑4个策略
print("\n🔄 Walk-Forward回测 — 4个策略对比...")

strategies = [
    ("策略A: 4因子动量(正向)", factors, ic_df_a, common_dates_a, False),
    ("策略A: 4因子动量(翻转)", factors, ic_df_a, common_dates_a, True),
    ("策略B: 7因子混合(正向)", factors_b, ic_df_b, common_dates_b, False),
    ("策略B: 7因子混合(翻转)", factors_b, ic_df_b, common_dates_b, True),
]

results = {}
for label, fdict, icdf, cdt, rev in strategies:
    print(f"\n  跑 {label}...")
    r = walk_forward_backtest(fdict, icdf, cdt, monthly_ret, label, reverse=rev)
    print_backtest(r, label)
    results[label] = r

# ════════════════════════════════════════════════
# 7. 输出336行业完整评分 — 4个策略
# ════════════════════════════════════════════════
print("\n" + "="*80)
print("  336行业完整评分排名 — 4策略对比")
print("="*80)

# 找最新一期（4个策略共有的最新日期）
all_latest = []
for label, r in results.items():
    if r['monthly_scores']:
        all_latest.append(max(r['monthly_scores'].keys()))
latest_dt = min(all_latest)  # 取最保守的
print(f"  评分日期: {latest_dt.strftime('%Y-%m-%d')}")

# 构建汇总DataFrame
score_tables = {}
for label, r in results.items():
    if latest_dt not in r['monthly_scores']:
        continue
    scores = pd.Series(r['monthly_scores'][latest_dt], name=label)
    score_tables[label] = scores.sort_values(ascending=False)

# 合并4个策略的评分
if score_tables:
    # 用短列名
    short_names = {
        "策略A: 4因子动量(正向)": "A正向",
        "策略A: 4因子动量(翻转)": "A翻转",
        "策略B: 7因子混合(正向)": "B正向",
        "策略B: 7因子混合(翻转)": "B翻转",
    }
    
    combined = pd.DataFrame(score_tables)
    combined.columns = [short_names.get(c, c) for c in combined.columns]
    
    # 计算综合排名(4策略平均分)
    combined['综合均分'] = combined.mean(axis=1)
    combined = combined.sort_values('综合均分', ascending=False)
    
    # 加排名列
    for col in combined.columns:
        combined[f'{col}_排名'] = combined[col].rank(ascending=False, method='min').astype(int)
    
    # 重新排列列: 分数和排名交替
    cols_ordered = []
    for col in ['A正向', 'A翻转', 'B正向', 'B翻转', '综合均分']:
        if col in combined.columns:
            cols_ordered.append(col)
            if f'{col}_排名' in combined.columns:
                cols_ordered.append(f'{col}_排名')
    combined = combined[cols_ordered]
    
    # 打印Top20和Bottom20
    print(f"\n  Top20行业:")
    print(f"  {'行业':<14} {'A正向':>6} {'排名':>4} {'A翻转':>6} {'排名':>4} {'B正向':>6} {'排名':>4} {'B翻转':>6} {'排名':>4} {'综合':>6} {'排名':>4}")
    print("  " + "-" * 90)
    for ind, row in combined.head(20).iterrows():
        vals = []
        for col in ['A正向', 'A翻转', 'B正向', 'B翻转', '综合均分']:
            v = row.get(col, np.nan)
            r = row.get(f'{col}_排名', np.nan)
            if pd.isna(v):
                vals.extend(['  -', ' -'])
            else:
                vals.extend([f"{v:>5.1f}", f"{int(r):>3}" if not pd.isna(r) else " -"])
        print(f"  {ind:<14} " + " ".join(vals))
    
    print(f"\n  Bottom20行业:")
    for ind, row in combined.tail(20).iterrows():
        vals = []
        for col in ['A正向', 'A翻转', 'B正向', 'B翻转', '综合均分']:
            v = row.get(col, np.nan)
            r = row.get(f'{col}_排名', np.nan)
            if pd.isna(v):
                vals.extend(['  -', ' -'])
            else:
                vals.extend([f"{v:>5.1f}", f"{int(r):>3}" if not pd.isna(r) else " -"])
        print(f"  {ind:<14} " + " ".join(vals))
    
    # 保存完整CSV
    out_csv = os.path.join(OUTDIR, "l3_full_scores_latest.csv")
    combined.to_csv(out_csv, encoding='utf-8-sig')
    print(f"\n  ✅ 完整336行业评分 → {out_csv}")

    # 权重输出
    print(f"\n  各策略最新因子权重:")
    for label, r in results.items():
        if latest_dt in r['monthly_weights']:
            w = r['monthly_weights'][latest_dt]
            sn = short_names.get(label, label)
            wstr = "  ".join(f"{k[:4]}:{v:.0%}" for k, v in sorted(w.items(), key=lambda x: -x[1]))
            print(f"    {sn}: {wstr}")

print(f"\n✅ IC引擎运行完毕")
