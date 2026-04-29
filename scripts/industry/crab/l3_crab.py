"""
半导体三级行业指数图 — 成交额排名(金) + 换手率排名(橙)
从L3 map取股票，stock_daily聚合周K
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
M20 = "#74B9FF"; ORANGE = "#FF8C00"

plt.rcParams.update({
    "font.family": ["sans-serif"],
    "font.sans-serif": ["Heiti TC", "PingFang SC", "Arial Unicode MS"],
    "axes.unicode_minus": False,
})

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/industry/")
os.makedirs(OUTDIR, exist_ok=True)

TARGETS = ["数字芯片设计", "分立器件", "半导体材料"]

con = duckdb.connect(DB, read_only=True)

# ── Pre-compute L3全行业排名(一次性) ──
print("Computing L3 rankings (all industries)...")
sd_all = con.execute("""
    SELECT d.date, m.industry_name,
           SUM(d.amount) as total_amount,
           SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover
    FROM stock_daily d
    JOIN stock_industry_l3_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    GROUP BY d.date, m.industry_name
""").fetchdf()
sd_all['date'] = pd.to_datetime(sd_all['date'])

sd_amt_pv = sd_all.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
sd_amt_rank = sd_amt_pv.rank(ascending=False, axis=1)

sd_turn_pv = sd_all.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()
sd_turn_rank = sd_turn_pv.rank(ascending=False, axis=1)

total_l3 = len(sd_amt_pv.columns)
print(f"  {total_l3} L3 industries ranked")

# ── Per target ──
for TARGET in TARGETS:
    print(f"\n=== {TARGET} ===")
    
    # OHLC from stock_daily
    sd = con.execute(f"""
        SELECT d.date,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close,
               SUM(d.high * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_high,
               SUM(d.low * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_low,
               SUM(d.amount) as total_amount,
               SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover,
               COUNT(*) as stock_count
        FROM stock_daily d
        JOIN stock_industry_l3_map m ON d.code = m.code
        WHERE m.industry_name = '{TARGET}'
        GROUP BY d.date
        ORDER BY d.date
    """).fetchdf()
    sd['date'] = pd.to_datetime(sd['date'])
    sd = sd.set_index('date').sort_index()
    print(f"  {len(sd)} days")
    
    if sd.empty:
        print(f"  Skip {TARGET}: no data")
        continue
    
    # Weekly aggregation
    weekly = pd.DataFrame()
    weekly['open'] = sd['avg_open'].resample('W').first()
    weekly['close'] = sd['avg_close'].resample('W').last()
    weekly['high'] = sd['avg_high'].resample('W').max()
    weekly['low'] = sd['avg_low'].resample('W').min()
    weekly['amount'] = sd['total_amount'].resample('W').sum()
    weekly['turnover'] = sd['avg_turnover'].resample('W').mean()
    weekly = weekly.dropna()
    print(f"  {len(weekly)} weeks")
    
    # Target rankings
    if TARGET in sd_amt_rank.columns:
        amt_target = sd_amt_rank[TARGET]
        turn_target = sd_turn_rank[TARGET]
    else:
        print(f"  {TARGET} not in L3 rank columns, skipping")
        continue
    
    # ── Draw function ──
    def draw(dates, close, opens, highs, lows, amounts,
             amt_ranks, turn_ranks, title_suffix, out_path, dpi=150):
        n = len(dates)
        if n < 20:
            print(f"  Skip: only {n} bars")
            return
        
        x = np.arange(n)
        ds = [str(d)[5:10] if hasattr(d, 'strftime') else str(d)[5:10] for d in dates]
        st = max(1, n // 14)
        xt = list(range(0, n, st))
        xl = [ds[i] for i in xt]
        
        close = np.array(close, dtype=float)
        opens = np.array(opens, dtype=float)
        highs = np.array(highs, dtype=float)
        lows = np.array(lows, dtype=float)
        amounts = np.array(amounts, dtype=float)
        amt_ranks = np.array(amt_ranks, dtype=float)
        turn_ranks = np.array(turn_ranks, dtype=float)
        
        pct = np.zeros(n)
        pct[1:] = (close[1:] - close[:-1]) / np.where(close[:-1]!=0, close[:-1], 1) * 100
        
        ilo = np.nanmin(close); ihi = np.nanmax(close); irng = ihi - ilo
        if irng == 0: irng = 1
        clo = ilo * 0.97; chi = ihi * 1.03
        
        rk_min = min(np.nanmin(amt_ranks), np.nanmin(turn_ranks))
        rk_max = max(np.nanmax(amt_ranks), np.nanmax(turn_ranks))
        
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
        
        # Candlesticks
        for i in range(n):
            c = UP if pct[i] >= 0 else DN
            op = opens[i]; cl = close[i]
            hi = highs[i] if not np.isnan(highs[i]) else max(op, cl)
            lo = lows[i] if not np.isnan(lows[i]) else min(op, cl)
            ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
            bb = min(op, cl); bh = max(abs(cl - op), 0.02)
            ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                         facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
        
        ax.plot(x, ma20, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
        
        ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
        ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
        ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
        ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
        ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")
        
        # ── 右侧排名Y轴（twinx，独立坐标系）──
        ax2 = ax.twinx()
        ax2.set_facecolor('none')
        ax2.plot(x, amt_ranks, color=AC, lw=1.6, alpha=0.70, zorder=5,
                 label=f"成交额排名(均#{round(avg_amt_rank)}/{total_l3})", solid_capstyle="round")
        ax2.plot(x, turn_ranks, color=ORANGE, lw=1.6, alpha=0.70, zorder=5,
                 label=f"换手率排名(均#{round(avg_turn_rank)}/{total_l3})", solid_capstyle="round")
        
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
        
        # Volume bars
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
                 f"均额{round(avg_amt)}亿{'/周' if '/周' in title_suffix else '/天'} | 成交额排名#{round(avg_amt_rank)}/{total_l3} | 换手率排名#{round(avg_turn_rank)}/{total_l3} | {date_s}",
                 ha="center", fontsize=13, color=T2)
        
        plt.savefig(out_path, dpi=dpi, facecolor=BG, bbox_inches='tight')
        plt.close()
        print(f"  Saved: {out_path} ({n} bars)")
    
    # 1Y daily K-line
    if len(sd) >= 244:
        w1 = min(244, len(sd))
        d1 = sd.index[-w1:]
        draw(d1, sd.loc[d1, 'avg_close'].values,
             sd.loc[d1, 'avg_open'].values, sd.loc[d1, 'avg_high'].values, sd.loc[d1, 'avg_low'].values,
             sd.loc[d1, 'total_amount'].values,
             amt_target.reindex(d1, method='ffill').fillna(total_l3//2).values,
             turn_target.reindex(d1, method='ffill').fillna(total_l3//2).values,
             "日K指数与排名(近1年)", os.path.join(OUTDIR, f"{TARGET}_1y.png"))
    
    # 2Y daily K-line
    if len(sd) >= 488:
        w2 = min(488, len(sd))
        d2 = sd.index[-w2:]
        draw(d2, sd.loc[d2, 'avg_close'].values,
             sd.loc[d2, 'avg_open'].values, sd.loc[d2, 'avg_high'].values, sd.loc[d2, 'avg_low'].values,
             sd.loc[d2, 'total_amount'].values,
             amt_target.reindex(d2, method='ffill').fillna(total_l3//2).values,
             turn_target.reindex(d2, method='ffill').fillna(total_l3//2).values,
             "日K指数与排名(近2年)", os.path.join(OUTDIR, f"{TARGET}_2y.png"))

    # 5Y weekly K-line
    if len(weekly) >= 20:
        w5 = min(260, len(weekly))
        d5 = weekly.index[-w5:]
        draw(d5, weekly.loc[d5, 'close'].values,
             weekly.loc[d5, 'open'].values, weekly.loc[d5, 'high'].values, weekly.loc[d5, 'low'].values,
             weekly.loc[d5, 'amount'].values,
             amt_target.reindex(d5, method='ffill').fillna(total_l3//2).values,
             turn_target.reindex(d5, method='ffill').fillna(total_l3//2).values,
             "周K指数与排名(近5年)", os.path.join(OUTDIR, f"{TARGET}_5y.png"))

con.close()
print("\nDone!")
