"""
半导体行业指数 + 成交额排名/换手率排名 双线叠加 (螃蟹投研风格)
数据源: THS(1Y日K) + stock_daily聚合(2Y/5Y周K)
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
M20 = "#74B9FF"; CYAN = "#00FFFF"; ORANGE = "#FF8C00"

plt.rcParams.update({
    "font.family": ["sans-serif"],
    "font.sans-serif": ["Heiti TC", "PingFang SC", "Arial Unicode MS"],
    "axes.unicode_minus": False,
})

TARGET = sys.argv[1] if len(sys.argv) > 1 else "半导体"
DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/industry/")
os.makedirs(OUTDIR, exist_ok=True)

con = duckdb.connect(DB, read_only=True)

# Resolve L2 industry name (fuzzy match for Ⅱ/Ⅲ suffixes)
l2_names = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM stock_industry_l2_map").fetchall()]
L2_TARGET = None
for n in l2_names:
    # Strip Ⅱ/Ⅲ/Ⅳ suffixes and compare
    clean = n.rstrip('ⅡⅢⅣⅠ').strip()
    if clean == TARGET:
        L2_TARGET = n
        break
if not L2_TARGET:
    L2_TARGET = TARGET  # fallback

# ── 1. THS数据 (1Y日K) ──
print(f"Loading THS data for {TARGET}...")
ths = con.execute(f"""
    SELECT date, open, high, low, close, amount
    FROM ths_industry_daily WHERE industry_name = '{TARGET}'
    ORDER BY date
""").fetchdf()
ths['date'] = pd.to_datetime(ths['date'])
ths = ths.set_index('date').sort_index()
print(f"  THS: {len(ths)} days")

# ── 2. THS全行业排名 ──
print("Computing THS rankings...")
ths_all = con.execute("""
    SELECT industry_name, date, close, amount
    FROM ths_industry_daily ORDER BY date
""").fetchdf()
ths_all['date'] = pd.to_datetime(ths_all['date'])
ths_amt_pv = ths_all.pivot(index='date', columns='industry_name', values='amount').sort_index()

# 成交额排名(ascending=False → 第1名=最大成交额)
ths_amt_rank = ths_amt_pv.rank(ascending=False, axis=1)

# 换手率排名: THS没有换手率，用amount/close近似(成交量/市值)
ths_close_pv = ths_all.pivot(index='date', columns='industry_name', values='close').sort_index()
ths_turn_proxy = ths_amt_pv / ths_close_pv
ths_turn_rank = ths_turn_proxy.rank(ascending=False, axis=1)

print(f"  THS ranks: {len(ths_amt_rank.columns)} industries")

# ── 3. stock_daily聚合 (L2 map) ──
print(f"Loading stock_daily for {TARGET}...")
sd_ohlc = con.execute(f"""
    SELECT d.date,
           SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
           SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
           SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
           SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover,
           COUNT(*) as stock_count
    FROM stock_daily d
    JOIN stock_industry_l2_map m ON d.code = m.code
    WHERE m.industry_name = '{L2_TARGET}'
    GROUP BY d.date
    ORDER BY d.date
""").fetchdf()
sd_ohlc['date'] = pd.to_datetime(sd_ohlc['date'])
sd_ohlc = sd_ohlc.set_index('date').sort_index()
print(f"  stock_daily: {len(sd_ohlc)} days")

# 周K聚合
weekly = pd.DataFrame()
weekly['open'] = sd_ohlc['avg_open'].resample('W').first()
weekly['close'] = sd_ohlc['avg_close'].resample('W').last()
weekly['high'] = sd_ohlc['avg_high'].resample('W').max()
weekly['low'] = sd_ohlc['avg_low'].resample('W').min()
weekly['amount'] = sd_ohlc['total_amount'].resample('W').sum()
weekly['turnover'] = sd_ohlc['avg_turnover'].resample('W').mean()
weekly = weekly.dropna()
print(f"  Weekly: {len(weekly)} weeks")

# ── 4. stock_daily全L2成交额排名+换手率排名 ──
print("Computing L2 rankings...")
sd_all = con.execute("""
    SELECT d.date, m.industry_name,
           AVG(d.close) as avg_close,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover
    FROM stock_daily d
    JOIN stock_industry_l2_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    GROUP BY d.date, m.industry_name
""").fetchdf()
sd_all['date'] = pd.to_datetime(sd_all['date'])

sd_amt_pv = sd_all.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
sd_amt_rank = sd_amt_pv.rank(ascending=False, axis=1)

sd_turn_pv = sd_all.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()
sd_turn_rank = sd_turn_pv.rank(ascending=False, axis=1)

_L2_RANK_KEY = L2_TARGET if L2_TARGET in sd_amt_rank.columns else TARGET
sd_amt_target = sd_amt_rank.get(_L2_RANK_KEY, pd.Series(65, index=sd_amt_pv.index))
sd_turn_target = sd_turn_rank.get(_L2_RANK_KEY, pd.Series(65, index=sd_turn_pv.index))
print(f"  L2 ranks: {len(sd_amt_pv.columns)} industries")

con.close()

# 周K排名
wk_amt_rank = sd_amt_target.reindex(weekly.index, method='ffill').fillna(65)
wk_turn_rank = sd_turn_target.reindex(weekly.index, method='ffill').fillna(65)

# ── Drawing ──
def draw_crab(dates, close, opens, highs, lows, amounts,
              amt_ranks, turn_ranks, title_suffix, has_candle, out_path, dpi=150):
    n = len(dates)
    if n < 20:
        print(f"  Skip {out_path}: only {n} bars")
        return
    
    x = np.arange(n)
    ds = [str(d)[5:10] if hasattr(d, 'strftime') else str(d)[5:10] for d in dates]
    st = max(1, n // 14)
    xt = list(range(0, n, st))
    xl = [ds[i] for i in xt]
    
    close = np.array(close, dtype=float)
    opens = np.array(opens, dtype=float) if opens is not None else np.full(n, np.nan)
    highs = np.array(highs, dtype=float) if highs is not None else np.full(n, np.nan)
    lows = np.array(lows, dtype=float) if lows is not None else np.full(n, np.nan)
    amounts = np.array(amounts, dtype=float)
    amt_ranks = np.array(amt_ranks, dtype=float)
    turn_ranks = np.array(turn_ranks, dtype=float)
    
    pct = np.zeros(n)
    pct[1:] = (close[1:] - close[:-1]) / np.where(close[:-1]!=0, close[:-1], 1) * 100
    
    ilo = np.nanmin(close); ihi = np.nanmax(close); irng = ihi - ilo
    if irng == 0: irng = 1
    clo = ilo * 0.97; chi = ihi * 1.03
    
    # 两条排名线直接用twinx的排名坐标系绘制
    rk_min = min(np.nanmin(amt_ranks), np.nanmin(turn_ranks))
    rk_max = max(np.nanmax(amt_ranks), np.nanmax(turn_ranks))
    amt_yy = amt_ranks
    turn_yy = turn_ranks
    avg_amt_rank = float(np.nanmean(amt_ranks))
    avg_turn_rank = float(np.nanmean(turn_ranks))
    amt_yi = amounts / 1e8
    avg_amt = float(np.nanmean(amt_yi))
    ma20 = pd.Series(close).rolling(min(20, n)).mean().values
    
    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
                                    gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
                                    facecolor=BG, sharex=True)
    
    ax = ax0
    ax.set_facecolor(PN)
    
    # K线
    if has_candle and not np.all(np.isnan(opens)):
        for i in range(n):
            c = UP if pct[i] >= 0 else DN
            op = opens[i]; cl = close[i]
            hi = highs[i] if not np.isnan(highs[i]) else max(op, cl)
            lo = lows[i] if not np.isnan(lows[i]) else min(op, cl)
            ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
            bb = min(op, cl); bh = max(abs(cl - op), 0.02)
            ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                         facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    else:
        ax.plot(x, close, color="#FFFFFF", lw=1.0, alpha=0.3, zorder=3)
        for i in range(1, n):
            c = UP if pct[i] >= 0 else DN
            ax.plot([x[i-1], x[i]], [close[i-1], close[i]],
                    color=c, lw=1.8, alpha=0.9, zorder=3)
    
    ax.plot(x, ma20, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")
    
    # ── 右侧排名Y轴（twinx，独立坐标系）──
    ax2 = ax.twinx()
    ax2.set_facecolor('none')
    # 排名线直接画在ax2上，#1在顶部
    ax2.plot(x, amt_yy, color=AC, lw=1.6, alpha=0.70, zorder=5,
             label=f"成交额排名(均#{round(avg_amt_rank)})", solid_capstyle="round")
    ax2.plot(x, turn_yy, color=ORANGE, lw=1.6, alpha=0.70, zorder=5,
             label=f"换手率排名(均#{round(avg_turn_rank)})", solid_capstyle="round")
    
    rk_lo = max(1, int(rk_min) - 1)
    rk_hi = int(rk_max) + 2
    ax2.set_ylim(rk_hi, rk_lo)  # 反转：排名1在上面
    rank_ticks = list(range(rk_lo, rk_hi, max(1, (rk_hi - rk_lo) // 8)))
    if rk_lo not in rank_ticks:
        rank_ticks.insert(0, rk_lo)
    ax2.set_yticks(rank_ticks)
    ax2.set_yticklabels([f"#{r}" for r in rank_ticks], fontsize=10, color=T2)
    ax2.tick_params(direction='in', axis='y', length=5, labelcolor=T2)
    ax2.set_ylabel("行业排名", fontsize=13, labelpad=10, color=T2, rotation=270)
    for spine in ax2.spines.values():
        spine.set_visible(False)
    ax2.legend(loc="upper left", fontsize=13, framealpha=0.40, facecolor="#2a2f3d",
               edgecolor="#4a5060", ncol=2, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))
    
    # ── 成交额柱状图 ──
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
    
    date_s = str(dates[0])[:10] + "~" + str(dates[-1])[:10]
    fig.text(0.5, 0.97, f"{TARGET} | {title_suffix}",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945,
             f"均额{round(avg_amt)}亿/天 | 成交额排名#{round(avg_amt_rank)} | 换手率排名#{round(avg_turn_rank)} | {date_s}",
             ha="center", fontsize=13, color=T2)
    
    plt.savefig(out_path, dpi=dpi, facecolor=BG, bbox_inches='tight')
    plt.close()
    print(f"  Saved: {out_path} ({n} bars)")

# ── Generate Charts ──
print(f"\n=== Generating {TARGET} charts ===")

# 1Y: THS日K
if len(ths) >= 244:
    w = 244
    d = ths.index[-w:]
    draw_crab(
        d, ths.loc[d, 'close'].values,
        ths.loc[d, 'open'].values, ths.loc[d, 'high'].values, ths.loc[d, 'low'].values,
        ths.loc[d, 'amount'].values,
        ths_amt_rank.loc[d, TARGET].values if TARGET in ths_amt_rank.columns else np.full(w, 45),
        ths_turn_rank.loc[d, TARGET].values if TARGET in ths_turn_rank.columns else np.full(w, 45),
        "THS日K指数与排名(近1年)", True,
        os.path.join(OUTDIR, f"{TARGET}_1y.png"), dpi=150)

# 2Y: 日K (stock_daily, 市值加权)
if len(sd_ohlc) >= 488:
    w2 = 488
    d2 = sd_ohlc.index[-w2:]
    draw_crab(
        d2, sd_ohlc.loc[d2, 'avg_close'].values,
        sd_ohlc.loc[d2, 'avg_open'].values, sd_ohlc.loc[d2, 'avg_high'].values, sd_ohlc.loc[d2, 'avg_low'].values,
        sd_ohlc.loc[d2, 'total_amount'].values,
        sd_amt_target.reindex(d2, method='ffill').fillna(65).values,
        sd_turn_target.reindex(d2, method='ffill').fillna(65).values,
        "日K指数与排名(近2年)", True,
        os.path.join(OUTDIR, f"{TARGET}_2y.png"), dpi=150)

# 5Y: 周K
if len(weekly) >= 20:
    w5 = min(260, len(weekly))
    d5 = weekly.index[-w5:]
    draw_crab(
        d5, weekly.loc[d5, 'close'].values,
        weekly.loc[d5, 'open'].values, weekly.loc[d5, 'high'].values, weekly.loc[d5, 'low'].values,
        weekly.loc[d5, 'amount'].values,
        wk_amt_rank.reindex(d5, method='ffill').fillna(65).values,
        wk_turn_rank.reindex(d5, method='ffill').fillna(65).values,
        "周K指数与排名(近5年)", True,
        os.path.join(OUTDIR, f"{TARGET}_5y.png"), dpi=150)

print("\nDone!")
