#!/usr/bin/env python3
"""
M2选股 — 指定L3行业内超卖最深个股 + 四重过滤
用法: python3 m2_stock_pick.py 焦煤 宠物食品 固废治理 焦炭Ⅲ
"""
import numpy as np, pandas as pd, duckdb, sqlite3, os, warnings
warnings.filterwarnings('ignore')

DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
HOLDER_DB = os.path.expanduser('~/Projects/stock/data/holder.db')

targets = __import__('sys').argv[1:] if len(__import__('sys').argv) > 1 else ['焦煤','宠物食品','固废治理','焦炭Ⅲ']

con = duckdb.connect(DB, read_only=True)

# 行业→成分股映射
imap_raw = con.execute("""
    SELECT m.code, m.industry_name
    FROM stock_industry_l3_map m
    WHERE m.industry_name IS NOT NULL
""").fetchdf()
# 去重保留第一个
imap = imap_raw.drop_duplicates(subset=['code'], keep='first').set_index('code')['industry_name'].to_dict()

# 个股近期数据(含turnover)
sr = con.execute("""
    SELECT d.date, d.code, d.close, d.open, d.amount, d.turnover, d.outstanding_share
    FROM stock_daily d
    WHERE d.outstanding_share > 0 AND d.date >= '2025-09-01'
""").fetchdf()
sr['date'] = pd.to_datetime(sr['date'])

# 股票名+ST
sinfo = con.execute("SELECT code, name FROM stock_info").fetchdf()
name_map = dict(zip(sinfo['code'], sinfo['name']))
st_codes = set(sinfo[sinfo['name'].str.contains('ST', na=False)]['code'].tolist())

con.close()

# 四重过滤: ST
excluded = set(st_codes)

# 四重过滤: 前5大股东<25%
low_holder = set()
if os.path.exists(HOLDER_DB):
    ch = sqlite3.connect(HOLDER_DB)
    hdf = pd.read_sql("""
        SELECT code, top5_ratio FROM stock_top5_holder
        WHERE (code, report_date) IN (SELECT code, MAX(report_date) FROM stock_top5_holder GROUP BY code)
    """, ch)
    ch.close()
    low_holder = set(hdf[hdf['top5_ratio'] < 25]['code'].tolist())

# 四重过滤: 质押率≥30%
high_pledge = set()
try:
    import akshare as ak
    from tqdm import tqdm
    pldf = ak.stock_gpzy_pledge_ratio_em(date='20250425')
    for _, row in pldf.iterrows():
        code = str(row.get('股票代码', '')).zfill(6)
        ratio = row.get('质押比例', 0)
        if isinstance(ratio, str):
            ratio = float(ratio.replace('%', ''))
        if ratio >= 30:
            high_pledge.add(code)
except Exception as e:
    print(f"⚠️ 质押数据跳过: {e}")

excluded |= low_holder | high_pledge
print(f"四重过滤: ST={len(st_codes)} | 股东<25%={len(low_holder)} | 质押≥30%={len(high_pledge)} | 合计排除={len(excluded)}")

# pivot
sr_dedup = sr.drop_duplicates(subset=['date','code'], keep='first')
sc = sr_dedup.pivot(index='date', columns='code', values='close').sort_index().sort_index(axis=1)
sa = sr_dedup.pivot(index='date', columns='code', values='amount').sort_index().sort_index(axis=1)
st = sr_dedup.pivot(index='date', columns='code', values='turnover').sort_index().sort_index(axis=1)
so = sr_dedup.pivot(index='date', columns='code', values='open').sort_index().sort_index(axis=1)

last_date = sc.index[-1]
print(f"数据截止: {last_date.strftime('%Y-%m-%d')}")

# ═══════════ 逐行业M2选股 ═══════════
print(f"\n{'='*70}")
print(f"  M2选股 — 行业内超卖最深个股")
print(f"  排序: 20日跌幅(越小=超卖越深) → 成交额 → 换手率")
print(f"{'='*70}")

all_picks = []

for ind_name in targets:
    # 该行业全部成分股
    codes_list = [c for c, n in imap.items() if n == ind_name]

    candidates = []
    for c in codes_list:
        if c in excluded or c not in sc.columns:
            continue
        p = sc.loc[last_date, c]
        if isinstance(p, pd.Series): p = p.iloc[0]
        if np.isnan(p) or p <= 0: continue

        a = sa.loc[last_date, c] if last_date in sa.index else np.nan
        if isinstance(a, pd.Series): a = a.iloc[0]
        if np.isnan(a) or a < 1e7: continue  # 成交额>1000万

        t = st.loc[last_date, c] if last_date in st.index else np.nan
        if isinstance(t, pd.Series): t = t.iloc[0]

        di = sc.index.get_loc(last_date)
        if di < 20: continue
        p20 = sc.iloc[di-20][c]
        if isinstance(p20, pd.Series): p20 = p20.iloc[0]
        if np.isnan(p20) or p20 <= 0: continue
        r20 = (p / p20 - 1) * 100

        # 5日涨幅
        if di >= 5:
            p5 = sc.iloc[di-5][c]
            if isinstance(p5, pd.Series): p5 = p5.iloc[0]
            r5 = (p / p5 - 1) * 100 if not np.isnan(p5) and p5 > 0 else np.nan
        else:
            r5 = np.nan

        candidates.append({
            'code': c, 'name': name_map.get(c, c),
            'price': p, 'ret20': r20, 'ret5': r5,
            'amount_yi': a / 1e8, 'turnover': t,
        })

    if not candidates:
        print(f"\n  🔴 {ind_name}: 无符合条件的个股")
        continue

    # M2排序: 20日跌幅(超卖最深排最前)
    candidates.sort(key=lambda x: x['ret20'])

    print(f"\n  🟢 {ind_name} ({len(candidates)}只候选):")
    print(f"  {'排名':>4} {'代码':<8} {'名称':<10} {'价格':>8} {'20日%':>8} {'5日%':>8} {'成交(亿)':>8} {'换手%':>7}")
    print(f"  {'-'*60}")

    for rank, s in enumerate(candidates[:5], 1):
        mark = "🎯" if rank <= 3 else "  "
        print(f"  {mark}#{rank} {s['code']:<8} {s['name']:<8} {s['price']:>8.2f} {s['ret20']:>+8.1f} {s['ret5']:>+8.1f} {s['amount_yi']:>8.2f} {s['turnover']*100 if not np.isnan(s['turnover']) else 0:>7.2f}")

    # 取TOP3加入组合
    for s in candidates[:3]:
        s['industry'] = ind_name
        all_picks.append(s)

# ═══════════ 组合汇总 ═══════════
print(f"\n{'='*70}")
print(f"  📋 个股组合汇总")
print(f"{'='*70}")

if not all_picks:
    print("  无符合条件的个股组合")
else:
    print(f"\n  {'行业':<10} {'代码':<8} {'名称':<10} {'价格':>8} {'20日%':>8} {'成交(亿)':>8}")
    print(f"  {'-'*55}")
    for s in all_picks:
        mark = "★" if s == min(all_picks, key=lambda x: x['ret20']) else "☆"
        print(f"  {mark} {s['industry']:<8} {s['code']:<8} {s['name']:<8} {s['price']:>8.2f} {s['ret20']:>+8.1f} {s['amount_yi']:>8.2f}")

    # 等权组合统计
    n = len(all_picks)
    avg_ret = np.mean([s['ret20'] for s in all_picks])
    total_amt = sum(s['amount_yi'] for s in all_picks)
    print(f"\n  组合: {n}只 | 平均20日跌幅: {avg_ret:+.1f}% | 总成交: {total_amt:.2f}亿")
    print(f"  建议每只分配: {100//n}%资金")

print("\n✅ M2选股完毕")
