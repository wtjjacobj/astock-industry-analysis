#!/usr/bin/env python3
"""
排名指标探索器v2 — 批量生成K线+单指标排名实验图
用法: python3 rank_explorer_v2.py <行业名> [时间段:1y/2y/5y]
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
OUTDIR = os.path.expanduser("~/Projects/stock/output/explorer_v2")
os.makedirs(OUTDIR, exist_ok=True)

TARGET = sys.argv[1] if len(sys.argv) > 1 else "电力"
PERIOD = sys.argv[2] if len(sys.argv) > 2 else "1y"
DPI = 150

con = duckdb.connect(DB, read_only=True)

# ── 解析行业 ──
def strip_suffix(s):
    for x in ["Ⅱ", "Ⅲ", "—", "－", "-"]:
        s = s.split(x)[0]
    return s.strip()

level = None; MAP_TABLE = None; MAP_COL = None
resolved_name = None; DISPLAY_NAME = TARGET; target_key = None

l2 = con.execute("SELECT DISTINCT industry_name FROM stock_industry_l2_map").fetchdf()['industry_name'].tolist()
for n in l2:
    if TARGET in n or TARGET in strip_suffix(n):
        resolved_name = n; level = "L2"; MAP_TABLE = "stock_industry_l2_map"
        MAP_COL = "industry_name"; DISPLAY_NAME = n; break

if not level:
    l1 = con.execute("SELECT DISTINCT industry_name FROM stock_industry_map").fetchdf()['industry_name'].tolist()
    for n in l1:
        if TARGET in n or TARGET in strip_suffix(n):
            resolved_name = n; level = "L1"; MAP_TABLE = "stock_industry_map"
            MAP_COL = "industry_name"; DISPLAY_NAME = n; break

if not level:
    print(f"❌ 未找到行业: {TARGET}"); sys.exit(1)

print(f"🔍 {DISPLAY_NAME} ({level})")

if not MAP_TABLE:
    print("❌ 仅支持L2/L1行业"); sys.exit(1)

# ── 获取K线 ──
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
    GROUP BY d.date ORDER BY d.date
""").fetchdf()
ohlc['date'] = pd.to_datetime(ohlc['date'])
ohlc = ohlc.set_index('date').sort_index()

if PERIOD == "1y": ohlc = ohlc.last('365D')
elif PERIOD == "2y": ohlc = ohlc.last('730D')
elif PERIOD == "5y": ohlc = ohlc.last('1825D')

print(f"  K线: {len(ohlc)}天")

# ════════════════════════════════════════════════
# 计算全行业各指标排名
# ════════════════════════════════════════════════
print("计算全行业排名...")
RANK_FB = 45 if level == "L1" else 65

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

target_key = resolved_name
if target_key not in close_pv.columns:
    for c in close_pv.columns:
        if TARGET in strip_suffix(c):
            target_key = c; break

# ── 基础指标 ──
daily_ret = close_pv.pct_change() * 100
log_ret = np.log(close_pv / close_pv.shift(1))

# ────────────────────────────────────────
# 16个指标排名
# ────────────────────────────────────────

ranks = {}  # name -> DataFrame

# 1. 成交额排名
ranks['成交额'] = amt_pv.rank(ascending=False, axis=1)

# 2. 换手率排名
ranks['换手率'] = turn_pv.rank(ascending=False, axis=1)

# 3. 波动率排名(20日realized vol年化)
vol20 = log_ret.rolling(20).std() * np.sqrt(252) * 100
ranks['波动率'] = vol20.rank(ascending=False, axis=1)

# 4. MA20偏离度排名
ma20 = close_pv.rolling(20).mean()
bias = (close_pv - ma20) / ma20.replace(0, np.nan) * 100
ranks['MA20偏离'] = bias.rank(ascending=False, axis=1)

# 5. 量价背离排名(价20日涨幅 - 额20日涨幅)
vp_div = close_pv.pct_change(20) * 100 - amt_pv.pct_change(20) * 100
ranks['量价背离'] = vp_div.rank(ascending=False, axis=1)

# 6. 下行波动率排名(只算下跌日的波动)
neg_ret = log_ret.where(log_ret < 0, 0)
down_vol = neg_ret.rolling(20).std() * np.sqrt(252) * 100
ranks['下行波动率'] = down_vol.rank(ascending=False, axis=1)

# 7. 换手率变化率排名(5日)
turn_chg = turn_pv.pct_change(5) * 100
ranks['换手率变化'] = turn_chg.rank(ascending=False, axis=1)

# 8. 自相关排名(5日收益率的自相关)
def rolling_autocorr(s, window=20, lag=5):
    return s.rolling(window).apply(lambda x: x.autocorr(lag=lag) if len(x) > lag else np.nan, raw=False)

autocorr_df = pd.DataFrame(index=close_pv.index, columns=close_pv.columns, dtype=float)
for col in close_pv.columns:
    autocorr_df[col] = rolling_autocorr(daily_ret[col], 20, 5)
ranks['自相关'] = autocorr_df.rank(ascending=False, axis=1)

# 9. 日内反转率排名 = (close-open)/(high-low)
intraday = (close_pv - open_pv) / (high_pv - low_pv).replace(0, np.nan)
ranks['日内反转'] = intraday.rank(ascending=False, axis=1)

# 10. Z-Score排名(60日)
roll_mean60 = close_pv.rolling(60).mean()
roll_std60 = close_pv.rolling(60).std()
zscore = (close_pv - roll_mean60) / roll_std60.replace(0, np.nan)
ranks['ZScore'] = zscore.rank(ascending=False, axis=1)

# 11. 振幅排名 = (high-low)/close
amp = (high_pv - low_pv) / close_pv.replace(0, np.nan) * 100
ranks['振幅'] = amp.rank(ascending=False, axis=1)

# 12. 成交额变化率排名(5日)
amt_chg5 = amt_pv.pct_change(5) * 100
ranks['成交额变化'] = amt_chg5.rank(ascending=False, axis=1)

# 13. 连涨天数排名
is_up = (close_pv > close_pv.shift(1)).astype(int)
streak = pd.DataFrame(index=is_up.index, columns=is_up.columns, dtype=float)
for col in is_up.columns:
    s = is_up[col]; cnt = 0; vals = []
    for v in s:
        cnt = cnt + 1 if v == 1 else 0
        vals.append(cnt)
    streak[col] = vals
ranks['连涨天数'] = streak.rank(ascending=False, axis=1)

# 14. 波动率偏斜排名(上行波动/下行波动, 比值大=下行更猛)
up_ret = log_ret.where(log_ret > 0, 0)
up_vol = up_ret.rolling(20).std() * np.sqrt(252) * 100
vol_skew = down_vol / up_vol.replace(0, np.nan)  # >1=下行更猛
ranks['波动率偏斜'] = vol_skew.rank(ascending=False, axis=1)

# 15. 多空力量比排名(20日内(close-open)累计和)
body_sum = (close_pv - open_pv).rolling(20).sum()
ranks['多空力量'] = body_sum.rank(ascending=False, axis=1)

# 16. 大单占比排名(amount/turnover近似单笔金额)
# amount是总成交额(元), turn_pv是换手率, 用amount/turnover作为"大单度"近似
# 但turn_pv已经是行业聚合的均值, 用amount直接作为"资金参与度"的绝对量
# 更好的: 用amount/count(个股数)看平均每只个股的成交额
count_pv = all_ind.pivot(index='date', columns='industry_name', values='stock_count').sort_index()
avg_stock_amt = amt_pv / count_pv.replace(0, np.nan)  # 每只个股平均成交额
ranks['个股均额'] = avg_stock_amt.rank(ascending=False, axis=1)

con.close()

# ── 指标元信息 ──
META = {
    '成交额':     ("#F5C518", "日成交额在全行业排名。市场关注度"),
    '换手率':     ("#FF8C00", "日均换手率排名。筹码活跃度"),
    '波动率':     ("#E040FB", "20日realized vol年化排名。🔥低波动骤降=暴风雨前宁静"),
    'MA20偏离':   ("#76FF03", "close距MA20百分比排名。🔥过高=超买，过低=超卖"),
    '量价背离':   ("#FF4081", "价20日涨幅-额20日涨幅。高排名=价涨量缩(看空背离)"),
    '下行波动率': ("#FF1744", "仅下跌日的波动率排名。🔥骤升=恐慌抛售，常是底部"),
    '换手率变化': ("#FFEB3B", "5日换手率增长率排名。🔥突变=关注度拐点"),
    '自相关':     ("#00BCD4", "5日收益率自相关排名。🔥高=动量持续，低=均值回归"),
    '日内反转':   ("#AA00FF", "(close-open)/(high-low)排名。🔥连续低值后反转概率高"),
    'ZScore':     ("#00E676", "收盘价在60日内的标准差位置。🔥Z>2=统计显著偏高"),
    '振幅':       ("#FF5722", "日内(high-low)/close排名。高=分歧大"),
    '成交额变化': ("#FFC107", "5日成交额增长率排名。放量加速=情绪拐点"),
    '连涨天数':   ("#9C27B0", "连续上涨天数排名。🔥连涨后反转概率递增"),
    '波动率偏斜': ("#F50057", "下行波动/上行波动排名。🔥高=跌比涨猛"),
    '多空力量':   ("#00C853", "20日(close-open)累计和排名。正值=多方主导"),
    '个股均额':   ("#18FFFF", "每只个股平均成交额排名。高=机构/大资金主导"),
}

# ════════════════════════════════════════════════
# 绘图
# ════════════════════════════════════════════════
idx = ohlc.index
close_arr = ohlc['avg_close'].values
open_arr = ohlc['avg_open'].values
high_arr = ohlc['avg_high'].values
low_arr = ohlc['avg_low'].values
amt_arr = ohlc['total_amount'].values

def get_rank_vals(rank_df):
    if rank_df.empty or target_key not in rank_df.columns:
        return pd.Series(RANK_FB, index=idx)
    return rank_df[target_key].reindex(idx, method='ffill').fillna(RANK_FB)

def draw_exp(rank_vals, ind_name, color, desc, out_path):
    n = len(idx)
    if n < 20:
        print(f"  ⚠️ 跳过: {ind_name}"); return
    x = np.arange(n)
    ds = [str(d)[5:10] for d in idx]
    st = max(1, n // 14)
    xt = list(range(0, n, st)); xl = [ds[i] for i in xt]

    cl = np.array(close_arr, dtype=float)
    op = np.array(open_arr, dtype=float)
    hi = np.array(high_arr, dtype=float)
    lo = np.array(low_arr, dtype=float)
    am = np.array(amt_arr, dtype=float)
    rv = np.array(rank_vals, dtype=float)

    pct = np.zeros(n)
    pct[1:] = (cl[1:] - cl[:-1]) / np.where(cl[:-1] != 0, cl[:-1], 1) * 100
    ilo, ihi = np.nanmin(cl), np.nanmax(cl)
    clo, chi = ilo * 0.97, ihi * 1.03
    ma20v = pd.Series(cl).rolling(min(20, n)).mean().values
    amt_yi = am / 1e8
    avg_rk = float(np.nanmean(rv))

    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
        gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
        facecolor=BG, sharex=True)

    ax = ax0; ax.set_facecolor(PN)
    for i in range(n):
        c = UP if pct[i] >= 0 else DN
        o_, c_ = op[i], cl[i]
        h_ = hi[i] if not np.isnan(hi[i]) else max(o_, c_)
        l_ = lo[i] if not np.isnan(lo[i]) else min(o_, c_)
        ax.plot([x[i], x[i]], [l_, h_], color=c, lw=1.0, zorder=3)
        bb, bh = min(o_, c_), max(abs(c_ - o_), 0.02)
        ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                     facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    ax.plot(x, ma20v, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")

    ax2 = ax.twinx(); ax2.set_facecolor('none')
    ax2.plot(x, rv, color=color, lw=2.0, alpha=0.80, zorder=5,
             label=f"{ind_name}(均#{round(avg_rk)})", solid_capstyle="round")
    rk_lo = max(0, int(np.nanmin(rv)) - 2)
    rk_hi = int(np.nanmax(rv)) + 2
    ax2.set_ylim(rk_hi, rk_lo)
    rt = list(range(rk_lo, rk_hi, max(1, (rk_hi - rk_lo) // 8)))
    if rk_lo not in rt: rt.insert(0, rk_lo)
    ax2.set_yticks(rt)
    ax2.set_yticklabels([f"#{r}" for r in rt], fontsize=10, color=T2)
    ax2.tick_params(direction='in', axis='y', length=5, labelcolor=T2)
    ax2.set_ylabel("行业排名", fontsize=13, labelpad=10, color=T2, rotation=270)
    for sp in ax2.spines.values(): sp.set_visible(False)
    ax2.legend(loc="upper left", fontsize=13, framealpha=0.40, facecolor="#2a2f3d",
               edgecolor="#4a5060", ncol=1, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))

    ax = ax1; ax.set_facecolor(PN)
    bc = [UP if pct[i] >= 0 else DN for i in range(n)]
    ax.bar(x, amt_yi, color=bc, alpha=0.85, width=0.76, zorder=3)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(0, np.nanmax(amt_yi) * 1.1)
    ax.grid(True, color=GR, lw=0.6, alpha=0.4, axis="y")
    ax.set_ylabel("成交额(亿)", fontsize=14, labelpad=8, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelsize=11, colors="#FFFFFF")

    date_s = str(idx[0])[:10] + "~" + str(idx[-1])[:10]
    fig.text(0.5, 0.97, f"{DISPLAY_NAME} | {ind_name} ({PERIOD})",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945, f"{desc} | 均排名#{round(avg_rk)} | {date_s}",
             ha="center", fontsize=13, color=T2)
    plt.savefig(out_path, dpi=DPI, facecolor=BG, bbox_inches='tight')
    plt.close()
    print(f"  ✅ {os.path.basename(out_path)}")

# ════════════════════════════════════════════════
# 批量生成
# ════════════════════════════════════════════════
print(f"\n📊 生成 {DISPLAY_NAME} 全指标实验图 ({PERIOD})...")

for name, rank_df in ranks.items():
    color, desc = META.get(name, ("#FFFFFF", name))
    rv = get_rank_vals(rank_df)
    out = os.path.join(OUTDIR, f"{DISPLAY_NAME}_{name}_{PERIOD}.png")
    draw_exp(rv.values, name, color, desc, out)

print(f"\n✅ {len(ranks)}张实验图 → {OUTDIR}")
