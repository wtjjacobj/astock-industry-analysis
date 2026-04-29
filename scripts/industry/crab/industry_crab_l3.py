"""
通用行业螃蟹图 — 支持任意L1/L2/L3行业
用法: python3 industry_crab_universal.py <行业名> [--dpi 150]
示例: python3 industry_crab_universal.py 半导体
      python3 industry_crab_universal.py 电力
      python3 industry_crab_universal.py 白酒
"""
import os, sys, warnings, re
warnings.filterwarnings('ignore')
import numpy as np
import pandas as pd
import duckdb
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

# ── 配色 ──
BG = "#2b2b2b"; PN = "#333333"; UP = "#FF4455"; DN = "#00C97A"
AC = "#F5C518"; GR = "#444444"; TX = "#e0e0e0"; T2 = "#9AABB8"
M20 = "#74B9FF"; ORANGE = "#FF8C00"; PURPLE = "#E040FB"; LGREEN = "#76FF03"; PINK = "#FF4081"; GREEN = "#00E676"

plt.rcParams.update({
    "font.family": ["sans-serif"],
    "font.sans-serif": ["Heiti TC", "PingFang SC", "Arial Unicode MS"],
    "axes.unicode_minus": False,
})

TARGET = sys.argv[1] if len(sys.argv) > 1 else "半导体"
DPI = 150
for i, a in enumerate(sys.argv):
    if a == '--dpi' and i + 1 < len(sys.argv):
        DPI = int(sys.argv[i + 1])

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/industry/")
os.makedirs(OUTDIR, exist_ok=True)

con = duckdb.connect(DB, read_only=True)

# ════════════════════════════════════════════════
# 1. 行业名解析 — 自动检测L1/L2/L3/THS
# ════════════════════════════════════════════════
print(f"\n🔍 解析行业: {TARGET}")

def strip_suffix(name):
    """去掉申万分类的罗马数字后缀 Ⅱ/Ⅲ/Ⅳ/Ⅰ"""
    return re.sub(r'[ⅠⅡⅢⅣⅤ]+$', '', name).strip()

# 获取所有行业名
l1_names = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM stock_industry_map").fetchall()]
l2_raw = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM stock_industry_l2_map").fetchall()]
l3_raw = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM stock_industry_l3_map").fetchall()] if con.execute("SELECT count(*) FROM information_schema.tables WHERE table_name='stock_industry_l3_map'").fetchone()[0] > 0 else []
ths_names = [r[0] for r in con.execute("SELECT DISTINCT industry_name FROM ths_industry_daily").fetchall()]

l2_stripped = {strip_suffix(n): n for n in l2_raw}
l3_stripped = {strip_suffix(n): n for n in l3_raw}

# 匹配优先级: 精确匹配 > 去后缀匹配 > THS
resolved_name = None
level = None

# L1精确
if TARGET in l1_names:
    resolved_name, level = TARGET, 'L1'
# L2精确
elif TARGET in l2_raw:
    resolved_name, level = TARGET, 'L2'
# L2去后缀
elif TARGET in l2_stripped:
    resolved_name, level = l2_stripped[TARGET], 'L2'
# L3精确
elif TARGET in l3_raw:
    resolved_name, level = TARGET, 'L3'
# L3去后缀
elif TARGET in l3_stripped:
    resolved_name, level = l3_stripped[TARGET], 'L3'
# THS精确
elif TARGET in ths_names:
    resolved_name, level = TARGET, 'THS'
# 模糊匹配（包含）
else:
    for n in l1_names:
        if TARGET in n:
            resolved_name, level = n, 'L1'; break
    if not resolved_name:
        for clean, orig in l2_stripped.items():
            if TARGET in clean:
                resolved_name, level = orig, 'L2'; break
    if not resolved_name:
        for n in ths_names:
            if TARGET in n:
                resolved_name, level = n, 'THS'; break

if not resolved_name:
    print(f"❌ 未找到行业: {TARGET}")
    print(f"   可用L1: {', '.join(l1_names[:10])}...")
    print(f"   可用L2: {', '.join(list(l2_stripped.keys())[:10])}...")
    print(f"   可用THS: {', '.join(ths_names[:10])}...")
    sys.exit(1)

DISPLAY_NAME = strip_suffix(resolved_name) if level in ('L2', 'L3') else resolved_name
print(f"✅ 解析结果: {resolved_name} ({level})")

# ════════════════════════════════════════════════
# 2. 获取行业指数数据
# ════════════════════════════════════════════════

# 确定stock_daily用的map表
if level == 'L1':
    MAP_TABLE = 'stock_industry_map'
    MAP_COL = 'industry_name'
elif level == 'L2':
    MAP_TABLE = 'stock_industry_l2_map'
    MAP_COL = 'industry_name'
elif level == 'L3':
    MAP_TABLE = 'stock_industry_l3_map'
    MAP_COL = 'industry_name'
else:
    # THS行业：尝试在L2里找对应
    MAP_TABLE = None
    MAP_COL = None
    # 尝试用THS名在L2 map里找
    for clean, orig in l2_stripped.items():
        if TARGET in clean or clean in TARGET:
            MAP_TABLE = 'stock_industry_l2_map'
            MAP_COL = 'industry_name'
            resolved_name = orig  # 用L2名查stock_daily
            break
    if not MAP_TABLE:
        # 最终fallback：用L1模糊匹配
        for n in l1_names:
            if TARGET in n or n in TARGET:
                MAP_TABLE = 'stock_industry_map'
                MAP_COL = 'industry_name'
                resolved_name = n
                break

# ── THS数据 ──
ths = pd.DataFrame()
ths_name_in_db = None
for candidate in [TARGET, DISPLAY_NAME, resolved_name]:
    if candidate in ths_names:
        ths_name_in_db = candidate
        break

if ths_name_in_db:
    ths = con.execute(f"""
        SELECT date, open, high, low, close, amount
        FROM ths_industry_daily WHERE industry_name = '{ths_name_in_db}'
        ORDER BY date
    """).fetchdf()
    ths['date'] = pd.to_datetime(ths['date'])
    ths = ths.set_index('date').sort_index()
print(f"  THS数据: {len(ths)}天" if len(ths) > 0 else "  THS数据: 无")

# ── stock_daily聚合 ──
sd_ohlc = pd.DataFrame()
if MAP_TABLE:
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
        JOIN {MAP_TABLE} m ON d.code = m.code
        WHERE m.{MAP_COL} = '{resolved_name}'
        GROUP BY d.date
        ORDER BY d.date
    """).fetchdf()
    sd_ohlc['date'] = pd.to_datetime(sd_ohlc['date'])
    sd_ohlc = sd_ohlc.set_index('date').sort_index()
print(f"  stock_daily聚合: {len(sd_ohlc)}天" if len(sd_ohlc) > 0 else "  stock_daily聚合: 无")

# 周K
weekly = pd.DataFrame()
if len(sd_ohlc) > 10:
    weekly = pd.DataFrame()
    weekly['open'] = sd_ohlc['avg_open'].resample('W').first()
    weekly['close'] = sd_ohlc['avg_close'].resample('W').last()
    weekly['high'] = sd_ohlc['avg_high'].resample('W').max()
    weekly['low'] = sd_ohlc['avg_low'].resample('W').min()
    weekly['amount'] = sd_ohlc['total_amount'].resample('W').sum()
    weekly['turnover'] = sd_ohlc['avg_turnover'].resample('W').mean()
    weekly = weekly.dropna()
print(f"  周K: {len(weekly)}周" if len(weekly) > 0 else "  周K: 无")

# ════════════════════════════════════════════════
# 3. 排名计算
# ════════════════════════════════════════════════

# THS全行业排名
ths_amt_rank = pd.DataFrame()
ths_turn_rank = pd.DataFrame()
if ths_name_in_db:
    ths_all = con.execute("""
        SELECT industry_name, date, close, amount
        FROM ths_industry_daily ORDER BY date
    """).fetchdf()
    ths_all['date'] = pd.to_datetime(ths_all['date'])
    ths_amt_pv = ths_all.pivot(index='date', columns='industry_name', values='amount').sort_index()
    ths_amt_rank = ths_amt_pv.rank(ascending=False, axis=1)
    ths_close_pv = ths_all.pivot(index='date', columns='industry_name', values='close').sort_index()
    ths_turn_proxy = ths_amt_pv / ths_close_pv.replace(0, np.nan)
    ths_turn_rank = ths_turn_proxy.rank(ascending=False, axis=1)

# stock_daily全L2排名
sd_amt_rank = pd.DataFrame()
sd_turn_rank = pd.DataFrame()
rank_key = None
if MAP_TABLE == 'stock_industry_l2_map':
    print("计算L2全行业排名...")
    sd_all = con.execute("""
        SELECT d.date, m.industry_name,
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
    # ── 新增3个指标排名 ──
    sd_close_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close
        FROM stock_daily d
        JOIN stock_industry_l2_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_close_all['date'] = pd.to_datetime(sd_close_all['date'])
    sd_close_pv = sd_close_all.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    log_ret = np.log(sd_close_pv / sd_close_pv.shift(1))
    sd_vol_rank = (log_ret.rolling(20).std() * np.sqrt(252) * 100).rank(ascending=False, axis=1)
    ma20_all = sd_close_pv.rolling(20).mean()
    sd_bias_rank = ((sd_close_pv - ma20_all) / ma20_all.replace(0, np.nan) * 100).rank(ascending=False, axis=1)
    vp_div = sd_close_pv.pct_change(20) * 100 - sd_amt_pv.pct_change(20) * 100
    sd_vpdiv_rank = vp_div.rank(ascending=False, axis=1)
    # 波动率偏斜(下行波/上行波, >1=下行更猛)
    up_ret = log_ret.where(log_ret > 0, 0)
    down_vol = (log_ret.where(log_ret < 0, 0)).rolling(20).std() * np.sqrt(252) * 100
    up_vol = up_ret.rolling(20).std() * np.sqrt(252) * 100
    sd_skew_rank = (down_vol / up_vol.replace(0, np.nan)).rank(ascending=False, axis=1)
    # 多空力量(20日close-open累计)
    sd_open_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open
        FROM stock_daily d
        JOIN stock_industry_l2_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_open_all['date'] = pd.to_datetime(sd_open_all['date'])
    sd_open_pv = sd_open_all.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
    sd_bull_rank = (sd_close_pv - sd_open_pv).rolling(20).sum().rank(ascending=False, axis=1)
    # 找目标行业的排名列
    rank_key = resolved_name if resolved_name in sd_amt_rank.columns else None
    if not rank_key:
        for col in sd_amt_rank.columns:
            if TARGET in strip_suffix(col):
                rank_key = col; break

elif MAP_TABLE == 'stock_industry_map':
    print("计算L1全行业排名...")
    sd_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.amount) as total_amount,
               SUM(d.turnover * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_turnover
        FROM stock_daily d
        JOIN stock_industry_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_all['date'] = pd.to_datetime(sd_all['date'])
    sd_amt_pv = sd_all.pivot(index='date', columns='industry_name', values='total_amount').sort_index()
    sd_amt_rank = sd_amt_pv.rank(ascending=False, axis=1)
    sd_turn_pv = sd_all.pivot(index='date', columns='industry_name', values='avg_turnover').sort_index()
    sd_turn_rank = sd_turn_pv.rank(ascending=False, axis=1)
    # ── 新增3个指标排名 ──
    sd_close_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close
        FROM stock_daily d
        JOIN stock_industry_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_close_all['date'] = pd.to_datetime(sd_close_all['date'])
    sd_close_pv = sd_close_all.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    log_ret = np.log(sd_close_pv / sd_close_pv.shift(1))
    sd_vol_rank = (log_ret.rolling(20).std() * np.sqrt(252) * 100).rank(ascending=False, axis=1)
    ma20_all = sd_close_pv.rolling(20).mean()
    sd_bias_rank = ((sd_close_pv - ma20_all) / ma20_all.replace(0, np.nan) * 100).rank(ascending=False, axis=1)
    vp_div = sd_close_pv.pct_change(20) * 100 - sd_amt_pv.pct_change(20) * 100
    sd_vpdiv_rank = vp_div.rank(ascending=False, axis=1)
    # 波动率偏斜
    up_ret = log_ret.where(log_ret > 0, 0)
    down_vol = (log_ret.where(log_ret < 0, 0)).rolling(20).std() * np.sqrt(252) * 100
    up_vol = up_ret.rolling(20).std() * np.sqrt(252) * 100
    sd_skew_rank = (down_vol / up_vol.replace(0, np.nan)).rank(ascending=False, axis=1)
    # 多空力量
    sd_open_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open
        FROM stock_daily d
        JOIN stock_industry_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_open_all['date'] = pd.to_datetime(sd_open_all['date'])
    sd_open_pv = sd_open_all.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
    sd_bull_rank = (sd_close_pv - sd_open_pv).rolling(20).sum().rank(ascending=False, axis=1)
    rank_key = resolved_name if resolved_name in sd_amt_rank.columns else None

elif MAP_TABLE == 'stock_industry_l3_map':
    print("计算L3全行业排名(336行业)...")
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
    # ── 3个趋势指标排名 ──
    sd_close_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.close * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_close
        FROM stock_daily d
        JOIN stock_industry_l3_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_close_all['date'] = pd.to_datetime(sd_close_all['date'])
    sd_close_pv = sd_close_all.pivot(index='date', columns='industry_name', values='avg_close').sort_index()
    log_ret = np.log(sd_close_pv / sd_close_pv.shift(1))
    ma20_all = sd_close_pv.rolling(20).mean()
    sd_bias_rank = ((sd_close_pv - ma20_all) / ma20_all.replace(0, np.nan) * 100).rank(ascending=False, axis=1)
    # 波动率偏斜
    up_ret = log_ret.where(log_ret > 0, 0)
    down_vol = (log_ret.where(log_ret < 0, 0)).rolling(20).std() * np.sqrt(252) * 100
    up_vol = up_ret.rolling(20).std() * np.sqrt(252) * 100
    sd_skew_rank = (down_vol / up_vol.replace(0, np.nan)).rank(ascending=False, axis=1)
    # 多空力量
    sd_open_all = con.execute("""
        SELECT d.date, m.industry_name,
               SUM(d.open * d.outstanding_share) / NULLIF(SUM(d.outstanding_share), 0) as avg_open
        FROM stock_daily d
        JOIN stock_industry_l3_map m ON d.code = m.code
        WHERE m.industry_name IS NOT NULL
        GROUP BY d.date, m.industry_name
    """).fetchdf()
    sd_open_all['date'] = pd.to_datetime(sd_open_all['date'])
    sd_open_pv = sd_open_all.pivot(index='date', columns='industry_name', values='avg_open').sort_index()
    sd_bull_rank = (sd_close_pv - sd_open_pv).rolling(20).sum().rank(ascending=False, axis=1)
    rank_key = resolved_name if resolved_name in sd_amt_rank.columns else None

# 排名fallback值（行业中位数）
RANK_FALLBACK = 45 if level in ('L1', 'THS') else 168

con.close()

# ════════════════════════════════════════════════
# 4. 绘图函数
# ════════════════════════════════════════════════

def get_rank_series(rank_df, key, index, fallback=RANK_FALLBACK):
    """获取排名Series，对齐到目标index"""
    if rank_df.empty or not key or key not in rank_df.columns:
        return pd.Series(fallback, index=index)
    return rank_df[key].reindex(index, method='ffill').fillna(fallback)

def draw_crab(dates, close, opens, highs, lows, amounts,
              amt_ranks, turn_ranks, title_suffix, has_candle, out_path):
    n = len(dates)
    if n < 20:
        print(f"  ⚠️ 跳过 {out_path}: 仅{n}根K线")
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
    pct[1:] = (close[1:] - close[:-1]) / np.where(close[:-1] != 0, close[:-1], 1) * 100

    ilo, ihi = np.nanmin(close), np.nanmax(close)
    irng = max(ihi - ilo, 0.01)
    clo, chi = ilo * 0.97, ihi * 1.03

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

    # ── K线图 ──
    ax = ax0
    ax.set_facecolor(PN)

    if has_candle and not np.all(np.isnan(opens)):
        for i in range(n):
            c = UP if pct[i] >= 0 else DN
            op, cl = opens[i], close[i]
            hi = highs[i] if not np.isnan(highs[i]) else max(op, cl)
            lo = lows[i] if not np.isnan(lows[i]) else min(op, cl)
            ax.plot([x[i], x[i]], [lo, hi], color=c, lw=1.0, zorder=3)
            bb, bh = min(op, cl), max(abs(cl - op), 0.02)
            ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                         facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    else:
        ax.plot(x, close, color="#FFFFFF", lw=1.0, alpha=0.3, zorder=3)
        for i in range(1, n):
            c = UP if pct[i] >= 0 else DN
            ax.plot([x[i-1], x[i]], [close[i-1], close[i]], color=c, lw=1.8, alpha=0.9, zorder=3)

    ax.plot(x, ma20, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")

    # ── 右侧排名轴 ──
    ax2 = ax.twinx()
    ax2.set_facecolor('none')
    ax2.plot(x, amt_ranks, color=AC, lw=1.6, alpha=0.70, zorder=5,
             label=f"成交额排名(均#{round(avg_amt_rank)})", solid_capstyle="round")
    ax2.plot(x, turn_ranks, color=ORANGE, lw=1.6, alpha=0.70, zorder=5,
             label=f"换手率排名(均#{round(avg_turn_rank)})", solid_capstyle="round")

    rk_lo = max(0, int(rk_min) - 2)  # 留2格余量，防止#1排名线超出顶部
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
               edgecolor="#4a5060", ncol=2, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))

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

    date_s = str(dates[0])[:10] + "~" + str(dates[-1])[:10]
    fig.text(0.5, 0.97, f"{DISPLAY_NAME} | {title_suffix}",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945,
             f"均额{round(avg_amt)}亿/天 | 成交额排名#{round(avg_amt_rank)} | 换手率排名#{round(avg_turn_rank)} | {date_s}",
             ha="center", fontsize=13, color=T2)

    plt.savefig(out_path, dpi=DPI, facecolor=BG, bbox_inches='tight')
    plt.close()
    print(f"  ✅ {out_path} ({n} bars)")

# ════════════════════════════════════════════════
# 5. 生成图表
# ════════════════════════════════════════════════
print(f"\n📊 生成 {DISPLAY_NAME} 螃蟹图...")

# ── 1Y: 优先THS日K，fallback到stock_daily日K ──
if len(ths) >= 100:
    w = min(244, len(ths))
    d = ths.index[-w:]
    ths_amt_r = get_rank_series(ths_amt_rank, ths_name_in_db, d, 45)
    ths_turn_r = get_rank_series(ths_turn_rank, ths_name_in_db, d, 45)
    draw_crab(
        d, ths.loc[d, 'close'].values,
        ths.loc[d, 'open'].values, ths.loc[d, 'high'].values, ths.loc[d, 'low'].values,
        ths.loc[d, 'amount'].values,
        ths_amt_r.values, ths_turn_r.values,
        f"THS日K指数与排名(近1年)", True,
        os.path.join(OUTDIR, f"{DISPLAY_NAME}_1y.png"))
elif len(sd_ohlc) >= 100:
    w = min(244, len(sd_ohlc))
    d = sd_ohlc.index[-w:]
    sd_amt_r = get_rank_series(sd_amt_rank, rank_key, d, RANK_FALLBACK)
    sd_turn_r = get_rank_series(sd_turn_rank, rank_key, d, RANK_FALLBACK)
    draw_crab(
        d, sd_ohlc.loc[d, 'avg_close'].values,
        sd_ohlc.loc[d, 'avg_open'].values, sd_ohlc.loc[d, 'avg_high'].values, sd_ohlc.loc[d, 'avg_low'].values,
        sd_ohlc.loc[d, 'total_amount'].values,
        sd_amt_r.values, sd_turn_r.values,
        f"日K指数与排名(近1年)", True,
        os.path.join(OUTDIR, f"{DISPLAY_NAME}_1y.png"))
else:
    print("  ⚠️ 1Y数据不足，跳过")

# ── 2Y: stock_daily日K ──
if len(sd_ohlc) >= 200:
    w2 = min(488, len(sd_ohlc))
    d2 = sd_ohlc.index[-w2:]
    sd_amt_r = get_rank_series(sd_amt_rank, rank_key, d2, RANK_FALLBACK)
    sd_turn_r = get_rank_series(sd_turn_rank, rank_key, d2, RANK_FALLBACK)
    draw_crab(
        d2, sd_ohlc.loc[d2, 'avg_close'].values,
        sd_ohlc.loc[d2, 'avg_open'].values, sd_ohlc.loc[d2, 'avg_high'].values, sd_ohlc.loc[d2, 'avg_low'].values,
        sd_ohlc.loc[d2, 'total_amount'].values,
        sd_amt_r.values, sd_turn_r.values,
        "日K指数与排名(近2年)", True,
        os.path.join(OUTDIR, f"{DISPLAY_NAME}_2y.png"))
else:
    print("  ⚠️ 2Y数据不足，跳过")

# ── 5Y: 周K ──
if len(weekly) >= 20:
    w5 = min(260, len(weekly))
    d5 = weekly.index[-w5:]
    wk_amt_r = get_rank_series(sd_amt_rank, rank_key, d5, RANK_FALLBACK)
    wk_turn_r = get_rank_series(sd_turn_rank, rank_key, d5, RANK_FALLBACK)
    draw_crab(
        d5, weekly.loc[d5, 'close'].values,
        weekly.loc[d5, 'open'].values, weekly.loc[d5, 'high'].values, weekly.loc[d5, 'low'].values,
        weekly.loc[d5, 'amount'].values,
        wk_amt_r.values, wk_turn_r.values,
        "周K指数与排名(近5年)", True,
        os.path.join(OUTDIR, f"{DISPLAY_NAME}_5y.png"))
else:
    print("  ⚠️ 5Y数据不足，跳过")

print(f"\n✅ {DISPLAY_NAME} 螃蟹图生成完毕！")

# ════════════════════════════════════════════════
# 6. 三线合一趋势指标图（MA20偏离 + 波动率偏斜 + 多空力量）
# ════════════════════════════════════════════════

def draw_triple_rank(dates, close, opens, highs, lows, amounts,
                     bias_rk, skew_rk, bull_rk, period_label,
                     has_candle, out_path):
    """K线 + 3条趋势指标排名线 + 成交额柱"""
    n = len(dates)
    if n < 20:
        print(f"  ⚠️ 跳过 {out_path}: 仅{n}根K线")
        return
    x = np.arange(n)
    ds = [str(d)[5:10] for d in dates]
    st = max(1, n // 14)
    xt = list(range(0, n, st)); xl = [ds[i] for i in xt]

    cl = np.array(close, dtype=float)
    op = np.array(opens, dtype=float)
    hi = np.array(highs, dtype=float)
    lo = np.array(lows, dtype=float)
    am = np.array(amounts, dtype=float)
    bias_rk = np.array(bias_rk, dtype=float)
    skew_rk = np.array(skew_rk, dtype=float)
    bull_rk = np.array(bull_rk, dtype=float)

    pct = np.zeros(n)
    pct[1:] = (cl[1:] - cl[:-1]) / np.where(cl[:-1] != 0, cl[:-1], 1) * 100
    ilo, ihi = np.nanmin(cl), np.nanmax(cl)
    clo, chi = ilo * 0.97, ihi * 1.03
    ma20v = pd.Series(cl).rolling(min(20, n)).mean().values
    amt_yi = am / 1e8

    fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(20, 10),
        gridspec_kw={'height_ratios': [3.2, 1.2], 'hspace': 0.18},
        facecolor=BG, sharex=True)

    # K线
    ax = ax0; ax.set_facecolor(PN)
    if has_candle and not np.all(np.isnan(op)):
        for i in range(n):
            c = UP if pct[i] >= 0 else DN
            o_, c_ = op[i], cl[i]
            h_ = hi[i] if not np.isnan(hi[i]) else max(o_, c_)
            l_ = lo[i] if not np.isnan(lo[i]) else min(o_, c_)
            ax.plot([x[i], x[i]], [l_, h_], color=c, lw=1.0, zorder=3)
            bb, bh = min(o_, c_), max(abs(c_ - o_), 0.02)
            ax.add_patch(plt.Rectangle((x[i]-0.38, bb), 0.76, bh,
                         facecolor=c, edgecolor="none", alpha=0.92, zorder=3))
    else:
        for i in range(1, n):
            c = UP if pct[i] >= 0 else DN
            ax.plot([x[i-1], x[i]], [cl[i-1], cl[i]], color=c, lw=1.8, alpha=0.9, zorder=3)
    ax.plot(x, ma20v, color=M20, lw=1.8, label="MA20", alpha=0.9, zorder=4)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(clo, chi)
    ax.grid(True, color=GR, lw=0.7, alpha=0.4, axis="y")
    ax.set_ylabel("行业指数", fontsize=16, labelpad=10, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelcolor="#FFFFFF")

    # 排名轴(3条线)
    ax2 = ax.twinx(); ax2.set_facecolor('none')
    avg_bias = float(np.nanmean(bias_rk))
    avg_skew = float(np.nanmean(skew_rk))
    avg_bull = float(np.nanmean(bull_rk))
    ax2.plot(x, bias_rk, color="#00BCD4", lw=1.6, alpha=0.70, zorder=5,
             label=f"MA20偏离(均#{round(avg_bias)})", solid_capstyle="round")
    ax2.plot(x, skew_rk, color="#AA00FF", lw=1.6, alpha=0.70, zorder=5,
             label=f"波动率偏斜(均#{round(avg_skew)})", solid_capstyle="round")
    ax2.plot(x, bull_rk, color="#FFD600", lw=1.6, alpha=0.70, zorder=5,
             label=f"多空力量(均#{round(avg_bull)})", solid_capstyle="round")

    all_rv = np.concatenate([bias_rk, skew_rk, bull_rk])
    rk_lo = max(0, int(np.nanmin(all_rv)) - 2)
    rk_hi = int(np.nanmax(all_rv)) + 2
    ax2.set_ylim(rk_hi, rk_lo)
    rt = list(range(rk_lo, rk_hi, max(1, (rk_hi - rk_lo) // 8)))
    if rk_lo not in rt: rt.insert(0, rk_lo)
    ax2.set_yticks(rt)
    ax2.set_yticklabels([f"#{r}" for r in rt], fontsize=10, color=T2)
    ax2.tick_params(direction='in', axis='y', length=5, labelcolor=T2)
    ax2.set_ylabel("行业排名", fontsize=13, labelpad=10, color=T2, rotation=270)
    for sp in ax2.spines.values(): sp.set_visible(False)
    ax2.legend(loc="upper left", fontsize=12, framealpha=0.40, facecolor="#2a2f3d",
               edgecolor="#4a5060", ncol=3, labelcolor="#FFFFFF", bbox_to_anchor=(0.0, 0.92))

    # 成交额柱
    ax = ax1; ax.set_facecolor(PN)
    bc = [UP if pct[i] >= 0 else DN for i in range(n)]
    ax.bar(x, amt_yi, color=bc, alpha=0.85, width=0.76, zorder=3)
    ax.set_xlim(-0.5, n+0.5); ax.set_ylim(0, np.nanmax(amt_yi) * 1.1)
    ax.grid(True, color=GR, lw=0.6, alpha=0.4, axis="y")
    ax.set_ylabel("成交额(亿)", fontsize=14, labelpad=8, color="#FFFFFF")
    ax.set_xticks(xt); ax.set_xticklabels(xl, fontsize=11, color="#FFFFFF")
    ax.tick_params(direction='in', axis='both', length=5, labelsize=11, colors="#FFFFFF")

    date_s = str(dates[0])[:10] + "~" + str(dates[-1])[:10]
    fig.text(0.5, 0.97, f"{DISPLAY_NAME} | 趋势指标排名 {period_label}",
             ha="center", fontsize=21, fontweight="bold", color="#FFFFFF")
    fig.text(0.5, 0.945,
             f"MA20偏离#{round(avg_bias)} | 波动率偏斜#{round(avg_skew)} | 多空力量#{round(avg_bull)} | {date_s}",
             ha="center", fontsize=13, color=T2)
    plt.savefig(out_path, dpi=DPI, facecolor=BG, bbox_inches='tight')
    plt.close()
    print(f"  ✅ {out_path} ({n} bars)")

# ── 生成三线合一图 ──
print(f"\n📊 生成 {DISPLAY_NAME} 趋势指标排名图...")

has_triple = ('sd_bias_rank' in dir() and 'sd_skew_rank' in dir() and 'sd_bull_rank' in dir())

if has_triple and rank_key:
    # 1Y
    if len(sd_ohlc) >= 100:
        w = min(244, len(sd_ohlc))
        d = sd_ohlc.index[-w:]
        draw_triple_rank(
            d, sd_ohlc.loc[d, 'avg_close'].values,
            sd_ohlc.loc[d, 'avg_open'].values, sd_ohlc.loc[d, 'avg_high'].values,
            sd_ohlc.loc[d, 'avg_low'].values, sd_ohlc.loc[d, 'total_amount'].values,
            get_rank_series(sd_bias_rank, rank_key, d, RANK_FALLBACK).values,
            get_rank_series(sd_skew_rank, rank_key, d, RANK_FALLBACK).values,
            get_rank_series(sd_bull_rank, rank_key, d, RANK_FALLBACK).values,
            "(近1年)", True,
            os.path.join(OUTDIR, f"{DISPLAY_NAME}_趋势指标_1y.png"))

    # 2Y
    if len(sd_ohlc) >= 200:
        w2 = min(488, len(sd_ohlc))
        d2 = sd_ohlc.index[-w2:]
        draw_triple_rank(
            d2, sd_ohlc.loc[d2, 'avg_close'].values,
            sd_ohlc.loc[d2, 'avg_open'].values, sd_ohlc.loc[d2, 'avg_high'].values,
            sd_ohlc.loc[d2, 'avg_low'].values, sd_ohlc.loc[d2, 'total_amount'].values,
            get_rank_series(sd_bias_rank, rank_key, d2, RANK_FALLBACK).values,
            get_rank_series(sd_skew_rank, rank_key, d2, RANK_FALLBACK).values,
            get_rank_series(sd_bull_rank, rank_key, d2, RANK_FALLBACK).values,
            "(近2年)", True,
            os.path.join(OUTDIR, f"{DISPLAY_NAME}_趋势指标_2y.png"))

    # 5Y周K
    if len(weekly) >= 20:
        w5 = min(260, len(weekly))
        d5 = weekly.index[-w5:]
        draw_triple_rank(
            d5, weekly.loc[d5, 'close'].values,
            weekly.loc[d5, 'open'].values, weekly.loc[d5, 'high'].values,
            weekly.loc[d5, 'low'].values, weekly.loc[d5, 'amount'].values,
            get_rank_series(sd_bias_rank, rank_key, d5, RANK_FALLBACK).values,
            get_rank_series(sd_skew_rank, rank_key, d5, RANK_FALLBACK).values,
            get_rank_series(sd_bull_rank, rank_key, d5, RANK_FALLBACK).values,
            "(近5年周K)", True,
            os.path.join(OUTDIR, f"{DISPLAY_NAME}_趋势指标_5y.png"))
else:
    print("  ⚠️ 无L2/L1排名数据，跳过趋势指标图")

print(f"\n✅ {DISPLAY_NAME} 全部图表生成完毕！")
