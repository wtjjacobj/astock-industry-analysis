#!/usr/bin/env python3
"""
排名指标探索器 — 生成K线+单指标排名的实验图
用法: python3 rank_explorer.py <行业名> [时间段:1y/2y/5y]
例:   python3 rank_explorer.py 半导体 1y
"""
import sys, os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import duckdb

# ── 配色 ──
BG = "#2b2b2b"; PN = "#333333"; UP = "#FF4455"; DN = "#00C97A"
AC = "#F5C518"; GR = "#444444"; TX = "#e0e0e0"; T2 = "#9AABB8"
M20 = "#74B9FF"; ORANGE = "#FF8C00"

plt.rcParams.update({
    "font.family": ["sans-serif"],
    "font.sans-serif": ["STHeiti Medium", "Heiti SC", "PingFang SC", "Arial Unicode MS"],
    "axes.unicode_minus": False,
})

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/explorer")
os.makedirs(OUTDIR, exist_ok=True)

TARGET = sys.argv[1] if len(sys.argv) > 1 else "半导体"
PERIOD = sys.argv[2] if len(sys.argv) > 2 else "1y"
DPI = 150

con = duckdb.connect(DB, read_only=True)

# ── 解析行业 ──
def strip_suffix(s):
    for x in ["Ⅱ", "Ⅲ", "—", "－", "-"]:
        s = s.split(x)[0]
    return s.strip()

level = None
MAP_TABLE = None
MAP_COL = None
resolved_name = None
DISPLAY_NAME = TARGET
target_key = None

# L2优先（数据最全，可计算最多指标）
l2 = con.execute("SELECT DISTINCT industry_name FROM stock_industry_l2_map").fetchdf()['industry_name'].tolist()
for n in l2:
    if TARGET in n or TARGET in strip_suffix(n):
        resolved_name = n; level = "L2"; MAP_TABLE = "stock_industry_l2_map"; MAP_COL = "industry_name"; DISPLAY_NAME = n; break

# L1
if not level:
    l1 = con.execute("SELECT DISTINCT industry_name FROM stock_industry_map").fetchdf()['industry_name'].tolist()
    for n in l1:
        if TARGET in n or TARGET in strip_suffix(n):
            resolved_name = n; level = "L1"; MAP_TABLE = "stock_industry_map"; MAP_COL = "industry_name"; DISPLAY_NAME = n; break

# THS作为最后fallback
ths_name_in_db = None
if not level:
    ths_names = con.execute("SELECT DISTINCT industry_name FROM ths_industry_daily").fetchdf()['industry_name'].tolist()
    for n in ths_names:
        if TARGET in n or TARGET in strip_suffix(n):
            ths_name_in_db = n; level = "THS"; break

if not level:
    print(f"❌ 未找到行业: {TARGET}"); sys.exit(1)

print(f"🔍 {DISPLAY_NAME} ({level})")

# ── 获取K线数据 ──
# 优先stock_daily聚合（有完整OHLC）
ohlc = pd.DataFrame()
if MAP_TABLE:
    ohlc = con.execute(f"""
        SELECT d.date,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
               SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
               SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
               SUM(d.amount) as total_amount,
               SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover,
               COUNT(*) as stock_count
        FROM stock_daily d
        JOIN {MAP_TABLE} m ON d.code = m.code
        WHERE m.{MAP_COL} = '{resolved_name}'
        GROUP BY d.date
        ORDER BY d.date
    """).fetchdf()
    ohlc['date'] = pd.to_datetime(ohlc['date'])
    ohlc = ohlc.set_index('date').sort_index()

# Fallback THS
if ohlc.empty and ths_name_in_db:
    ohlc = con.execute(f"""
        SELECT date, open, high, low, close, amount
        FROM ths_industry_daily WHERE industry_name = '{ths_name_in_db}'
        ORDER BY date
    """).fetchdf()
    ohlc['date'] = pd.to_datetime(ohlc['date'])
    ohlc = ohlc.set_index('date').sort_index()
    ohlc.columns = ['avg_open', 'avg_high', 'avg_low', 'avg_close', 'total_amount']
    ohlc['avg_turnover'] = 0
    ohlc['stock_count'] = 0

# 截取时间段
if PERIOD == "1y":
    ohlc = ohlc.last('365D')
elif PERIOD == "2y":
    ohlc = ohlc.last('730D')
elif PERIOD == "5y":
    ohlc = ohlc.last('1825D')

print(f"  K线数据: {len(ohlc)}天")

# ════════════════════════════════════════════════
# 计算全行业各指标排名
# ════════════════════════════════════════════════
RANK_FALLBACK = 45 if level in ('L1', 'THS') else 65

# 获取全行业聚合数据
if MAP_TABLE:
    print("计算全行业指标排名...")
    all_ind = con.execute(f"""
        SELECT d.date, m.industry_name,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
               SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
               SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
               SUM(d.amount) as total_amount,
               SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover,
               COUNT(*) as stock_count
        FROM stock_daily d
        JOIN {MAP_TABLE} m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    all_ind['date'] = pd.to_datetime(all_ind['date'])
    
    close_pv = all_ind.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    open_pv = all_ind.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
    high_pv = all_ind.pivot(index='date', columns='industry_name', values='avg_high').sort_index()
    low_pv = all_ind.pivot(index='date', columns='industry_name', values='avg_low').sort_index()
    amt_pv = all_ind.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
    turn_pv = all_ind.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()
    count_pv = all_ind.pivot(index='date', columns='industry_name', values='stock_count').sort_index()
    
    target_key = resolved_name
    if target_key not in close_pv.columns:
        for c in close_pv.columns:
            if TARGET in strip_suffix(c):
                target_key = c; break
    daily_ret = close_pv.pct_change() * 100
    rank_pct = daily_ret.rank(ascending=False, axis=1)
    
    # ── 指标2: 波动率排名 (20日realized vol) ──
    log_ret = np.log(close_pv / close_pv.shift(1))
    vol20 = log_ret.rolling(20).std() * np.sqrt(252) * 100
    rank_vol = vol20.rank(ascending=False, axis=1)
    
    # ── 指标3: 上涨家数占比排名 ──
    # 用个股数据：close > open 的比例
    stock_up = con.execute(f"""
        SELECT d.date, m.industry_name,
               SUM(CASE WHEN d.close > d.open THEN 1 ELSE 0 END) as up_count,
               COUNT(*) as total_count
        FROM stock_daily d
        JOIN {MAP_TABLE} m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    stock_up['date'] = pd.to_datetime(stock_up['date'])
    up_pv = stock_up.pivot(index='date', columns='industry_name', values='up_count').sort_index()
    tot_pv = stock_up.pivot(index='date', columns='industry_name', values='total_count').sort_index()
    up_ratio = (up_pv / tot_pv.replace(0, np.nan)) * 100
    rank_breadth = up_ratio.rank(ascending=False, axis=1)
    
    # ── 指标4: 振幅排名 ──
    amplitude = (high_pv - low_pv) / close_pv.replace(0, np.nan) * 100
    rank_amp = amplitude.rank(ascending=False, axis=1)
    
    # ── 指标5: 成交额变化率排名 (5日) ──
    amt_chg = amt_pv.pct_change(5) * 100
    rank_amt_chg = amt_chg.rank(ascending=False, axis=1)
    
    # ── 指标6: 连涨天数排名 ──
    is_up = (close_pv > close_pv.shift(1)).astype(int)
    # 计算连涨天数：连续up的累计天数
    streak = pd.DataFrame(index=is_up.index, columns=is_up.columns, dtype=float)
    for col in is_up.columns:
        s = is_up[col]
        cnt = 0
        vals = []
        for v in s:
            if v == 1:
                cnt += 1
            else:
                cnt = 0
            vals.append(cnt)
        streak[col] = vals
    rank_streak = streak.rank(ascending=False, axis=1)
    
    # ── 指标7: 量价背离排名 ──
    # 价格20日涨幅 vs 成交额20日涨幅的差值
    price_chg20 = close_pv.pct_change(20) * 100
    amt_chg20 = amt_pv.pct_change(20) * 100
    vp_diverge = price_chg20 - amt_chg20  # 正=价涨量缩(背离), 负=价跌量增(背离)
    rank_vp_div = vp_diverge.rank(ascending=False, axis=1)  # 高排名=价涨量不涨
    
    # ── 指标8: MA20偏离度排名 ──
    ma20 = close_pv.rolling(20).mean()
    ma_bias = (close_pv - ma20) / ma20.replace(0, np.nan) * 100
    rank_bias = ma_bias.rank(ascending=False, axis=1)
    
    # ── 指标9: 成交额排名(原版) ──
    rank_amt = amt_pv.rank(ascending=False, axis=1)
    
    # ── 指标10: 换手率排名(原版) ──
    rank_turn = turn_pv.rank(ascending=False, axis=1)

    # 所有指标汇总
    indicators = [
        ("涨跌幅", "日涨跌幅在全行业的排名。排名靠前=当天涨幅最大。🔥与K线直接对应", rank_pct, "#00E676"),
        ("波动率", "20日realized vol年化。排名靠前=近期最折腾。🔥低波动率骤降=暴风雨前的宁静", rank_vol, "#E040FB"),
        ("上涨家数占比", "行业内close>open的股票比例。🔥与指数背离=不健康行情", rank_breadth, "#00BCD4"),
        ("振幅", "日内(high-low)/close。排名靠前=日内波动最大", rank_amp, "#FF5722"),
        ("成交额变化率", "5日成交额增长率。🔥放量加速=情绪拐点", rank_amt_chg, "#FFEB3B"),
        ("连涨天数", "连续上涨天数。🔥连涨后反转概率递增", rank_streak, "#9C27B0"),
        ("量价背离", "价格20日涨幅-成交额20日涨幅。高排名=价涨量缩(看空背离)", rank_vp_div, "#FF4081"),
        ("MA20偏离度", "close距MA20的百分比。🔥过高=超买，过低=超卖", rank_bias, "#76FF03"),
    ]

elif ths_name_in_db:
    # THS fallback - fewer indicators
    ths_all = con.execute("""
        SELECT industry_name, date, close, amount
        FROM ths_industry_daily ORDER BY date
    """).fetchdf()
    ths_all['date'] = pd.to_datetime(ths_all['date'])
    
    close_pv = ths_all.pivot(index='date', columns='industry_name', values='close').sort_index()
    amt_pv = ths_all.pivot(index='date', columns='industry_name', values='amount').sort_index()
    
    target_key = ths_name_in_db
    
    daily_ret = close_pv.pct_change() * 100
    rank_pct = daily_ret.rank(ascending=False, axis=1)
    
    log_ret = np.log(close_pv / close_pv.shift(1))
    vol20 = log_ret.rolling(20).std() * np.sqrt(252) * 100
    rank_vol = vol20.rank(ascending=False, axis=1)
    
    rank_amt = amt_pv.rank(ascending=False, axis=1)
    
    turn_proxy = amt_pv / close_pv.replace(0, np.nan)
    rank_turn = turn_proxy.rank(ascending=False, axis=1)
    
    ma20 = close_pv.rolling(20).mean()
    ma_bias = (close_pv - ma20) / ma20.replace(0, np.nan) * 100
    rank_bias = ma_bias.rank(ascending=False, axis=1)
    
    indicators = [
        ("涨跌幅", "日涨跌幅排名", rank_pct, "#00E676"),
        ("波动率", "20日波动率排名", rank_vol, "#E040FB"),
        ("MA20偏离度", "均线偏离度排名", rank_bias, "#76FF03"),
    ]

con.close()

# ── 对齐到K线日期 ──
idx = ohlc.index
close_arr = ohlc['avg_close'].values
open_arr = ohlc['avg_open'].values
high_arr = ohlc['avg_high'].values
low_arr = ohlc['avg_low'].values
amt_arr = ohlc['total_amount'].values

def get_rank(rank_df):
    if rank_df.empty or target_key not in rank_df.columns:
        return pd.Series(RANK_FALLBACK, index=idx)
    return rank_df[target_key].reindex(idx, method='ffill').fillna(RANK_FALLBACK)

# ════════════════════════════════════════════════
# 绘图函数
# ════════════════════════════════════════════════
def draw_experiment(close, opens, highs, lows, amounts, rank_vals,
                    ind_name, ind_desc, color, out_path):
    n = len(close)
    if n < 20:
        print(f"  ⚠️ 跳过 {out_path}: 仅{n}根K线")
        return
    
    x = np.arange(n)
    ds = [str(d)[5:10] for d in idx]
    st = max(1, n // 14)
    xt = list(range(0, n, st))
    xl = [ds[i] for i in xt]
    
    close = np.array(close, dtype=float)
    opens = np.array(opens, dtype=float)
    highs = np.array(highs, dtype=float)
    lows = np.array(lows, dtype=float)
    amounts = np.array(amounts, dtype=float)
    rank_vals = np.array(rank_vals, dtype=float)
    
    pct = np.zeros(n)
    pct[1:] = (close[1:] - close[:-1]) / np.where(close[:-1] != 0, close[:-1], 1) * 100
    
    ilo, ihi = np.nanmin(close), np.nanmax(close)
    clo, chi = ilo * 0.97, ihi * 1.03
    
    ma20_arr = pd.Series(close).rolling(min(20, n)).mean().values
    amt_yi = amounts / 1e8
    avg_rank = float(np.nanmean(rank_vals))
    
    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
                                    gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
                                    facecolor=BG, sharex=True)
    
    # ── K线图 ──
    ax = ax0
    ax.set_facecolor(PN)
    for i in range(n):
        c = UP if pct[i] >= 0 else DN
        op, cl = opens[i], close[i]
        hi = highs[i] if not np.isnan(highs[i]) else max(op, cl)
        lo = lows[i] if not np.isnan(lows[i]) else min(op, cl)
        ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
        bb, bh = min(op, cl), max(abs(cl - op), 0.02)
        ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                     facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    
    ax.plot(x, ma20_arr, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")
    
    # ── 右侧排名轴 ──
    ax2 = ax.twinx()
    ax2.set_facecolor('none')
    ax2.plot(x, rank_vals, color=color, lw=2.0, alpha=0.80, zorder=5,
             label=f"{ind_name}排名(均#{round(avg_rank)})", solid_capstyle="round")
    
    rk_min, rk_max = np.nanmin(rank_vals), np.nanmax(rank_vals)
    rk_lo = max(0, int(rk_min) - 2)
    rk_hi = int(rk_max) + 2
    ax2.set_ylim(rk_hi, rk_lo)
    rank_ticks = list(range(rk_lo, rk_hi, max(1, (rk_hi - rk_lo) // 8)))
    if rk_lo not in rank_ticks: rank_ticks.insert(0, rk_lo)
    ax2.set_yticks(rank_ticks)
    ax2.set_yticklabels([f"#{r}" for r in rank_ticks], fontsize=10, color=T2)
    ax2.tick_params(direction='in', axis='y', length=5, labelcolor=T2)
    ax2.set_ylabel("行业排名", fontsize=13, labelpad=10, color=T2, rotation=270)
    for spine in ax2.spines.values(): spine.set_visible(False)
    ax2.legend(loc="upper left", fontsize=13, framealpha=0.40, facecolor="#2a2f3d",
               edgecolor="#4a5060", ncol=1, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))
    
    # ── 成交额柱 ──
    ax = ax1
    ax.set_facecolor(PN)
    bc = [UP if pct[i] >= 0 else DN for i in range(n)]
    ax.bar(x, amt_yi, color=bc, alpha=0.85, width=0.76, zorder=3)
    ax.set_xlim(-0.5, n+0.5)
    ax.set_ylim(0, np.nanmax(amt_yi) * 1.1)
    ax.grid(True, color=GR, lw=0.6, alpha=0.4, axis="y")
    ax.set_ylabel("成交额(亿)", fontsize=14, labelpad=8, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelsize=11, colors="#FFFFFF")
    
    date_s = str(idx[0])[:10] + "~" + str(idx[-1])[:10]
    fig.text(0.5, 0.97, f"{DISPLAY_NAME} | {ind_name}排名实验 ({PERIOD})",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945,
             f"{ind_desc} | 均排名#{round(avg_rank)} | {date_s}",
             ha="center", fontsize=13, color=T2)
    
    plt.savefig(out_path, dpi=DPI, facecolor=BG, bbox_inches='tight')
    plt.close()
    print(f"  ✅ {os.path.basename(out_path)}")

# ════════════════════════════════════════════════
# 批量生成
# ════════════════════════════════════════════════
print(f"\n📊 生成 {DISPLAY_NAME} 实验图 ({PERIOD})...")

for ind_name, ind_desc, rank_df, color in indicators:
    rank_vals = get_rank(rank_df)
    out_path = os.path.join(OUTDIR, f"{DISPLAY_NAME}_{ind_name}_{PERIOD}.png")
    draw_experiment(close_arr, open_arr, high_arr, low_arr, amt_arr,
                    rank_vals.values, ind_name, ind_desc, color, out_path)

print(f"\n✅ {len(indicators)}张实验图生成完毕 → {OUTDIR}")
