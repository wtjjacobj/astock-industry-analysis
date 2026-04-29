"""
多时间窗口行业指数+排名叠加图 (螃蟹投研风格)
自动输出: 近1年/2年/5年 三个窗口

数据源自动选择:
- TARGET在THS体系 → 用THS日线(OHLC可画K线) + stock_daily聚合补长周期
- TARGET在申万一级 → 全部用stock_daily聚合(折线图)
"""
import os, sys, warnings
warnings.filterwarnings('ignore')
import numpy as np
import pandas as pd
import duckdb
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BG = "#2b2b2b"; PN = "#333333"; UP = "#FF4455"; DN = "#00C97A"
AC = "#F5C518"; GR = "#444444"; TX = "#e0e0e0"; T2 = "#9AABB8"
M20 = "#74B9FF"; ORANGE = "#E67E22"

plt.rcParams.update({
    "font.family": ["Heiti TC", "STHeiti", "sans-serif"],
    "axes.unicode_minus": False,
})

TARGET = sys.argv[1] if len(sys.argv) > 1 else "半导体"
con = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)

# ---- Determine data source ----
l1_names = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM stock_industry_map").fetchall()]
ths_names = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM ths_industry_daily").fetchall()]

IN_L1 = TARGET in l1_names
IN_THS = TARGET in ths_names

print(f"Target: {TARGET}, In L1: {IN_L1}, In THS: {IN_THS}")

if not IN_L1 and not IN_THS:
    print(f"ERROR: {TARGET} not found in any system")
    sys.exit(1)

# ---- Helper: compute daily rankings from a pivot ----
def compute_ranks(close_pv, amt_pv):
    mom = close_pv.pct_change(5) * 100
    scores = pd.DataFrame(0.0, index=close_pv.index, columns=close_pv.columns)
    for date in close_pv.index:
        a = amt_pv.loc[date].dropna()
        m = mom.loc[date].dropna()
        c = a.index.intersection(m.index)
        if len(c) < 5: continue
        scores.loc[date, c] = a[c].rank(pct=True)*40 + m[c].rank(pct=True)*60
    return scores.rank(ascending=False, axis=1)


# ============================================================
# Load THS data (short history, has OHLC)
# ============================================================
ths_close = ths_open = ths_high = ths_low = ths_amt = ths_ranks = None
if IN_THS:
    ths = con.execute("""
        SELECT industry_name, date, open, high, low, close, amount
        FROM ths_industry_daily ORDER BY date
    """).fetchdf()
    ths_close = ths.pivot(index='date', columns='industry_name', values='close').sort_index()
    ths_open = ths.pivot(index='date', columns='industry_name', values='open').sort_index()
    ths_high = ths.pivot(index='date', columns='industry_name', values='high').sort_index()
    ths_low = ths.pivot(index='date', columns='industry_name', values='low').sort_index()
    ths_amt = ths.pivot(index='date', columns='industry_name', values='amount').sort_index()
    ths_ranks = compute_ranks(ths_close, ths_amt)
    print(f"THS data: {len(ths_close)} days, {ths_close.index[0]}~{ths_close.index[-1]}")


# ============================================================
# Load stock_daily aggregated (long history, line chart only)
# ============================================================
# For THS-only industries, find component stocks from l2/l3 map
if IN_L1:
    map_table = "stock_industry_map"
    where_clause = f"m.industry_name = '{TARGET}'"
else:
    # Try l3 map first, then l2
    r3 = con.execute(f"SELECT COUNT(*) FROM stock_industry_l3_map WHERE industry_name = '{TARGET}'").fetchone()
    r2 = con.execute(f"SELECT COUNT(*) FROM stock_industry_l2_map WHERE industry_name = '{TARGET}'").fetchone()
    if r3[0] > 0:
        map_table = "stock_industry_l3_map"
    elif r2[0] > 0:
        map_table = "stock_industry_l2_map"
    else:
        map_table = None
    where_clause = f"m.industry_name = '{TARGET}'"
    print(f"Using map table: {map_table} for {TARGET}")

if map_table or IN_L1:
    tbl = map_table if not IN_L1 else "stock_industry_map"
    sd = con.execute(f"""
        SELECT d.date, '{TARGET}' as industry_name,
               AVG(d.close) as avg_close,
               SUM(d.amount) as total_amount,
               COUNT(*) as stock_count
        FROM stock_daily d
        JOIN {tbl} m ON d.code = m.code
        WHERE {where_clause.replace('m.', 'm.')}
        GROUP BY d.date
    """).fetchdf()
else:
    sd = pd.DataFrame()

con.close()

has_sd = len(sd) > 0
if has_sd:
    sd_pivot_close = sd.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    sd_pivot_amt = sd.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
    sd_ret = sd_pivot_close.pct_change()
    if TARGET in sd_ret.columns:
        tgt_ret = sd_ret[TARGET].dropna()
        sd_index = (1 + tgt_ret).cumprod() * 100

    # ── 周K聚合：从stock_daily按行业聚合OHLC再按周resample ──
    con_ohlc = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)
    tbl_ohlc = map_table if not IN_L1 else "stock_industry_map"
    sd_ohlc = con_ohlc.execute(f"""
        SELECT d.date, '{TARGET}' as industry_name,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
               SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as wk_high,
               SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as wk_low,
               SUM(d.amount) as total_amount
        FROM stock_daily d
        JOIN {tbl_ohlc} m ON d.code = m.code
        WHERE {where_clause}
        GROUP BY d.date
        ORDER BY d.date
    """).fetchdf()
    con_ohlc.close()

    sd_ohlc['date'] = pd.to_datetime(sd_ohlc['date'])
    sd_ohlc = sd_ohlc.set_index('date')
    # 按周聚合
    weekly = pd.DataFrame()
    weekly['open'] = sd_ohlc['avg_open'].resample('W').first()
    weekly['close'] = sd_ohlc['avg_close'].resample('W').last()
    weekly['high'] = sd_ohlc['wk_high'].resample('W').max()
    weekly['low'] = sd_ohlc['wk_low'].resample('W').min()
    weekly['amount'] = sd_ohlc['total_amount'].resample('W').sum()
    weekly = weekly.dropna()

    # 周K等权指数（从close算）
    wk_ret = weekly['close'].pct_change().dropna()
    weekly_index = (1 + wk_ret).cumprod() * 100
    # Full ranking across L1 industries for context
    sd_all = con = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)
    sd_full = sd_all.execute("""
        SELECT d.date, m.industry_name,
               AVG(d.close) as avg_close,
               SUM(d.amount) as total_amount
        FROM stock_daily d
        JOIN stock_industry_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_all.close()
    
    sd_full_close = sd_full.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    sd_full_amt = sd_full.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
    # Just compute target's rank within L1 industries
    sd_full_mom = sd_full_close.pct_change(5) * 100
    sd_full_scores = pd.DataFrame(0.0, index=sd_full_close.index, columns=sd_full_close.columns)
    for date in sd_full_close.index:
        a = sd_full_amt.loc[date].dropna()
        m = sd_full_mom.loc[date].dropna()
        c = a.index.intersection(m.index)
        if len(c) < 5: continue
        sd_full_scores.loc[date, c] = a[c].rank(pct=True)*40 + m[c].rank(pct=True)*60
    sd_full_ranks = sd_full_scores.rank(ascending=False, axis=1)
    print(f"stock_daily: {len(sd_pivot_close)} days, {sd_pivot_close.index[0]}~{sd_pivot_close.index[-1]}")
    
    # Map target to parent L1 for ranking context
    if not IN_L1:
        # Find parent L1 industry for ranking
        con2 = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)
        parent_r = con2.execute(f"""
            SELECT DISTINCT parent_industry FROM stock_industry_l3_map 
            WHERE industry_name = '{TARGET}'
            UNION
            SELECT DISTINCT parent_industry FROM stock_industry_l2_map
            WHERE industry_name = '{TARGET}'
        """).fetchall()
        con2.close()
        if parent_r:
            parent_l1 = parent_r[0][0]
            print(f"Parent L1: {parent_l1}")
            # Use parent L1's rank as proxy
            if parent_l1 in sd_full_ranks.columns:
                sd_target_ranks = sd_full_ranks[parent_l1]
            else:
                sd_target_ranks = pd.Series(15, index=sd_pivot_close.index)
        else:
            sd_target_ranks = pd.Series(15, index=sd_pivot_close.index)
    else:
        if TARGET in sd_full_ranks.columns:
            sd_target_ranks = sd_full_ranks[TARGET]
        else:
            sd_target_ranks = pd.Series(15, index=sd_pivot_close.index)


# ============================================================
# Drawing function
# ============================================================
def draw_chart(dates_list, close_arr, open_arr, high_arr, low_arr,
               amount_arr, rank_arr, title_suffix, has_ohlc, out_path):
    n = len(dates_list)
    if n < 20:
        print(f"Skip {out_path}: only {n} days")
        return
    x = np.arange(n)
    ds = [str(d)[5:10] for d in dates_list]
    st = max(1, n // 15)
    xt = list(range(0, n, st))
    xl = [ds[i] for i in xt]
    
    pct = np.zeros(n)
    pct[1:] = (close_arr[1:] - close_arr[:-1]) / np.where(close_arr[:-1]!=0, close_arr[:-1], 1) * 100
    rank_vals = rank_arr.astype(float)
    ilo = np.nanmin(close_arr); ihi = np.nanmax(close_arr); irng = ihi - ilo
    if irng == 0: irng = 1
    clo = ilo * 0.97; chi = ihi * 1.03
    rk_min = np.nanmin(rank_vals); rk_max = np.nanmax(rank_vals)
    ryy = (rk_max - rank_vals) / (rk_max - rk_min + 1) * irng * 0.82 + ilo
    avg_rank = float(np.nanmean(rank_vals))
    amt_yi = amount_arr / 1e8
    avg_amt = float(np.nanmean(amt_yi))
    ma20 = pd.Series(close_arr).rolling(20).mean().values
    
    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
                                    gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
                                    facecolor=BG, sharex=True)
    
    ax = ax0
    if has_ohlc and open_arr is not None and not np.all(np.isnan(open_arr)):
        for i in range(n):
            c = UP if pct[i] >= 0 else DN
            op = open_arr[i]; cl = close_arr[i]
            hi = high_arr[i] if not np.isnan(high_arr[i]) else max(op, cl)
            lo = low_arr[i] if not np.isnan(low_arr[i]) else min(op, cl)
            ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
            bb = min(op, cl); bh = max(abs(cl - op), 0.02)
            ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                         facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    else:
        ax.plot(x, close_arr, color="#FFFFFF", lw=1.0, alpha=0.3, zorder=3)
        for i in range(1, n):
            c = UP if pct[i] >= 0 else DN
            ax.plot([x[i-1], x[i]], [close_arr[i-1], close_arr[i]],
                    color=c, lw=1.8, alpha=0.9, zorder=3)
    
    ax.plot(x, ma20, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    # 排名线：细线低alpha，辅助角色不抢主角
    ax.plot(x, ryy, color=AC, lw=1.4, alpha=0.60, zorder=5, label="综合排名",
            solid_capstyle="round")
    sc = ax.scatter(x, ryy, c=amt_yi, cmap="plasma", s=16,
                    edgecolors="none", zorder=6, alpha=0.7,
                    vmin=np.nanpercentile(amt_yi, 5), vmax=np.nanpercentile(amt_yi, 95))
    
    ax.axhline(np.nanmean(ryy), color="#00FFFF", lw=0.8, ls="--", alpha=0.30, zorder=2)
    ax.annotate(f" 均排名#{round(avg_rank)}",
               xy=(n//2, np.nanmean(ryy)), xytext=(n//2+n*0.08, np.nanmean(ryy)+irng*0.05),
               fontsize=11, fontweight="bold", color="#00FFFF", alpha=0.7,
               arrowprops=dict(arrowstyle="->", color="#00FFFF", lw=1.0, alpha=0.6),
               bbox=dict(boxstyle="round,pad=0.2", facecolor=BG, edgecolor="#00FFFF", lw=0.8, alpha=0.7))
    
    hi_i = int(np.nanargmin(rank_vals))
    ax.annotate(f" #{int(np.nanmin(rank_vals))}", xy=(hi_i, ryy[hi_i]),
               xytext=(hi_i, ryy[hi_i]+irng*0.07),
               arrowprops=dict(arrowstyle="->", color=UP, lw=1.2), color=UP,
               fontsize=12, fontweight="bold", ha="center", alpha=0.85,
               bbox=dict(boxstyle="round,pad=0.4", facecolor=BG, edgecolor=UP, lw=1.2, alpha=0.85))
    
    ci_i = int(np.nanargmax(rank_vals))
    ax.annotate(f" #{int(np.nanmax(rank_vals))}", xy=(ci_i, ryy[ci_i]),
               xytext=(ci_i, ryy[ci_i]-irng*0.07),
               arrowprops=dict(arrowstyle="->", color=DN, lw=1.2), color=DN,
               fontsize=12, fontweight="bold", ha="center", alpha=0.85,
               bbox=dict(boxstyle="round,pad=0.4", facecolor=BG, edgecolor=DN, lw=1.2, alpha=0.85))
    
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi); ax.set_facecolor(PN)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(axis="x", length=5); ax.tick_params(labelcolor="#FFFFFF")
    ax.legend(loc="upper left", fontsize=14, framealpha=0.40, facecolor="#2a2f3d",
              edgecolor="#4a5060", ncol=3, labelcolor="#FFFFFF")
    
    ax = ax1
    bc = [UP if pct[i] >= 0 else DN for i in range(n)]
    ax.bar(x, amt_yi, color=bc, alpha=0.85, width=0.76, zorder=3)
    ax.set_facecolor(PN); ax.set_xlim(-0.5, n+0.5)
    ax.set_ylim(0, max(amt_yi) * 1.1)  # 明确限制Y轴范围
    ax.grid(True, color=GR, lw=0.6, alpha=0.4, axis="y")
    ax.set_ylabel("成交额(亿)", fontsize=14, labelpad=8, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(axis="x", length=5); ax.tick_params(labelsize=11, colors="#FFFFFF")
    st2 = max(1, n // 10)
    for i in range(0, n, st2):
        if i < len(amt_yi):
            ax.text(i, amt_yi[i]+max(amt_yi)*0.02, str(round(amt_yi[i])),
                    ha="center", fontsize=10, color=T2, alpha=0.85)
    
    date_s = str(dates_list[0])[:10] + "~" + str(dates_list[-1])[:10]
    fig.text(0.5, 0.97, f"{TARGET} | {title_suffix}",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945,
             f"均额{round(avg_amt)}亿/天 | 均排名#{round(avg_rank)} | {date_s}",
             ha="center", fontsize=13, color=T2)
    plt.savefig(out_path, dpi=150, facecolor=BG)
    plt.close()
    print(f"Saved: {out_path}")


# ============================================================
# Generate 3 windows
# ============================================================
outdir = os.path.expanduser("~/Projects/stock/output/industry/")

# --- 1Y: THS K-line ---
if IN_THS:
    w = min(244, len(ths_close))
    d = ths_close.index[-w:]
    draw_chart(d,
               ths_close.loc[d, TARGET].values,
               ths_open.loc[d, TARGET].values,
               ths_high.loc[d, TARGET].values,
               ths_low.loc[d, TARGET].values,
               ths_amt.loc[d, TARGET].values,
               ths_ranks.loc[d, TARGET].values,
               "指数与排名(近1年)", True,
               os.path.join(outdir, f"{TARGET}_1y.png"))

# --- 2Y and 5Y: 周K蜡烛图 ---
if has_sd and len(weekly) > 20:
    # 周K排名：取每周最后一个交易日的日排名
    wk_ranks = sd_target_ranks.reindex(weekly.index, method='ffill').fillna(15)

    w2 = min(104, len(weekly))  # ~2年=104周
    d2 = weekly.index[-w2:]
    draw_chart(d2,
               weekly.loc[d2, 'close'].values,
               weekly.loc[d2, 'open'].values,
               weekly.loc[d2, 'high'].values,
               weekly.loc[d2, 'low'].values,
               weekly.loc[d2, 'amount'].values,
               wk_ranks.reindex(d2, method='ffill').fillna(15).values,
               "周K指数与排名(近2年)", True,
               os.path.join(outdir, f"{TARGET}_2y.png"))
    
    w5 = min(260, len(weekly))  # ~5年=260周
    d5 = weekly.index[-w5:]
    draw_chart(d5,
               weekly.loc[d5, 'close'].values,
               weekly.loc[d5, 'open'].values,
               weekly.loc[d5, 'high'].values,
               weekly.loc[d5, 'low'].values,
               weekly.loc[d5, 'amount'].values,
               wk_ranks.reindex(d5, method='ffill').fillna(15).values,
               "周K指数与排名(近5年)", True,
               os.path.join(outdir, f"{TARGET}_5y.png"))
elif has_sd:
    # fallback: 数据不够画周K，用日线折线
    w2 = min(488, len(sd_index))
    d2 = sd_index.index[-w2:]
    draw_chart(d2,
               sd_index.loc[d2].values,
               None, None, None,
               sd_pivot_amt[TARGET].reindex(d2).fillna(0).values,
               sd_target_ranks.reindex(d2).fillna(15).values,
               "等权指数与排名(近2年)", False,
               os.path.join(outdir, f"{TARGET}_2y.png"))
    
    w5 = min(1220, len(sd_index))
    d5 = sd_index.index[-w5:]
    draw_chart(d5,
               sd_index.loc[d5].values,
               None, None, None,
               sd_pivot_amt[TARGET].reindex(d5).fillna(0).values,
               sd_target_ranks.reindex(d5).fillna(15).values,
               "等权指数与排名(近5年)", False,
               os.path.join(outdir, f"{TARGET}_5y.png"))

print("\nDone!")
