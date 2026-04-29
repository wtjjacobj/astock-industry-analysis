#!/usr/bin/env python3
"""
C5+A2 信号检测 + M2选股 + 四重过滤(确认版)
过滤: 排除ST + 日成交额>1000万 + 前5大≥25% + 质押率<30%
输出明天(2026-04-28 周一)操作建议
"""
import numpy as np, pandas as pd, duckdb, sqlite3, os, warnings, time
warnings.filterwarnings('ignore')

t0 = time.time()
DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
HOLDER_DB = os.path.expanduser('~/Projects/stock/data/holder.db')

con = duckdb.connect(DB, read_only=True)

# 行业聚合
raw = con.execute("""
SELECT d.date, m.industry_name,
  SUM(d.close*d.outstanding_share)*1.0/NULLIF(SUM(d.outstanding_share),0) as ac,
  SUM(d.open*d.outstanding_share)*1.0/NULLIF(SUM(d.outstanding_share),0) as ao,
  SUM(d.amount) as ta,
  SUM(d.turnover*d.outstanding_share)*1.0/NULLIF(SUM(d.outstanding_share),0) as at
FROM stock_daily d JOIN stock_industry_l3_map m ON d.code=m.code
WHERE m.industry_name IS NOT NULL GROUP BY d.date, m.industry_name
""").fetchdf()

# 个股(近200天)
sr = con.execute("""
SELECT d.date, d.code, d.close, d.open, d.high, d.low, d.amount, d.turnover, d.outstanding_share, m.industry_name
FROM stock_daily d JOIN stock_industry_l3_map m ON d.code=m.code
WHERE m.industry_name IS NOT NULL AND d.outstanding_share>0 AND d.date >= '2025-09-01'
""").fetchdf()

# 股票名
sinfo = con.execute("SELECT code, name FROM stock_info").fetchdf()
st = con.execute("SELECT code FROM stock_info WHERE name LIKE '%ST%' OR name LIKE '%*ST%'").fetchdf()
con.close()
st_s = set(st['code'].tolist())
name_map = dict(zip(sinfo['code'], sinfo['name']))

# ═══ 四重过滤 ═══
# 1+2: ST + 流动性(在个股筛选时做)
# 3: 前5大股东≥25%
low_holder = set()
if os.path.exists(HOLDER_DB):
    ch = sqlite3.connect(HOLDER_DB)
    hdf = pd.read_sql("""
        SELECT code, top5_ratio FROM stock_top5_holder
        WHERE (code, report_date) IN (SELECT code, MAX(report_date) FROM stock_top5_holder GROUP BY code)
    """, ch)
    ch.close()
    low_holder = set(hdf[hdf['top5_ratio'] < 25]['code'].tolist())

# 4: 质押率<30%
high_pledge = set()
try:
    import akshare as ak
    pldf = ak.stock_gpzy_pledge_ratio_em(date='20250425')
    for _, row in pldf.iterrows():
        code = str(row['股票代码']).zfill(6)
        try:
            if float(row['质押比例']) >= 30:
                high_pledge.add(code)
        except: pass
except Exception as e:
    print(f"⚠️ 质押数据下载失败: {e}, 跳过质押过滤")

excluded = st_s | low_holder | high_pledge
print(f"四重过滤: ST={len(st_s)} | 股东<25%={len(low_holder)} | 质押≥30%={len(high_pledge)} | 合计排除={len(excluded)}")

# ═══ 因子+信号 ═══
raw['date'] = pd.to_datetime(raw['date'])
sr['date'] = pd.to_datetime(sr['date'])

cpv = raw.pivot(index='date', columns='industry_name', values='ac').sort_index()
opv = raw.pivot(index='date', columns='industry_name', values='ao').sort_index()
apv = raw.pivot(index='date', columns='industry_name', values='ta').sort_index()
tpv = raw.pivot(index='date', columns='industry_name', values='at').sort_index()

T, N = cpv.shape; dts = cpv.index; inds = cpv.columns
cl = cpv.values; op = opv.values; am = apv.values; tn = tpv.values
print(f"数据: {T}天 x {N}行业, 最新={dts[-1].strftime('%Y-%m-%d')}")

lr = np.log(cl / np.roll(cl, 1, axis=0)); lr[0] = np.nan
m20 = np.zeros_like(cl); m60 = np.zeros_like(cl)
for j in range(N):
    m20[:,j] = pd.Series(cl[:,j]).rolling(20).mean().values
    m60[:,j] = pd.Series(cl[:,j]).rolling(60).mean().values

fr = np.zeros_like(cl); fb = np.zeros_like(cl)
for j in range(N):
    fr[:,j] = pd.Series(cl[:,j]).pct_change(20).values * 100
    fb[:,j] = (pd.Series(cl[:,j]) - pd.Series(op[:,j])).rolling(20).sum().values

dv = np.where(lr < 0, lr, 0); uv = np.where(lr > 0, lr, 0)
dvs = np.zeros_like(cl); uvs = np.zeros_like(cl)
for j in range(N):
    dvs[:,j] = pd.Series(dv[:,j]).rolling(20).std().values
    uvs[:,j] = pd.Series(uv[:,j]).rolling(20).std().values

am5 = np.zeros_like(cl); am2 = np.zeros_like(cl)
for j in range(N):
    am5[:,j] = pd.Series(am[:,j]).rolling(5).mean().values
    am2[:,j] = pd.Series(am[:,j]).rolling(20).mean().values

def rp(a):
    r = np.full_like(a, np.nan)
    for i in range(a.shape[0]):
        row = a[i]; v = ~np.isnan(row)
        if v.sum() < 10: continue
        r[i,v] = pd.Series(row[v]).rank(pct=True).values
    return r

fac = [rp((cl-m20)/np.where(m20==0,np.nan,m20)*100),
       rp(dvs/np.where(uvs==0,np.nan,uvs)),
       rp(fb), rp(tn), rp(fr),
       rp((cl-m60)/np.where(m60==0,np.nan,m60)*100),
       rp((am5-am2)/np.where(am2==0,np.nan,am2)*100)]

c10 = sum((f < 0.10).astype(int) for f in fac)

h20 = np.zeros_like(cl)
for j in range(N):
    h20[:,j] = pd.Series(cl[:,j]).rolling(20).max().values
dd20 = (cl - h20) / np.where(h20==0, np.nan, h20) * 100

bs = np.floor(fac[5]*5).clip(0,4).astype(int)
pb = np.roll(bs,1,axis=0); pb[0] = -1
sig_c5 = (pb==2) & (bs==0)
sig_a2 = (dd20<-15) & (c10>=5)

# 信号检测日(最新数据日)
last_idx = T - 1
last_date = dts[last_idx]
print(f"\n📅 信号检测日: {last_date.strftime('%Y-%m-%d')} → 次日开盘操作")

c5_ind = np.where(sig_c5[last_idx] & ~np.isnan(cl[last_idx]))[0]
a2_ind = np.where(sig_a2[last_idx] & ~np.isnan(cl[last_idx]))[0]

# ═══ 近5天信号趋势 ═══
print(f"\n{'='*70}")
print(f"  近5天信号趋势")
print(f"{'='*70}")
for offset in range(5):
    idx = last_idx - offset
    if idx < 0: break
    d = dts[idx]
    c5n = np.where(sig_c5[idx] & ~np.isnan(cl[idx]))[0]
    a2n = np.where(sig_a2[idx] & ~np.isnan(cl[idx]))[0]
    c5_names = ','.join(inds[c5n[:5]]) if len(c5n) > 0 else '-'
    a2_names = ','.join(inds[a2n[:5]]) if len(a2n) > 0 else '-'
    mk = " ◄" if offset == 0 else "  "
    print(f" {mk} {d.strftime('%m-%d')}: C5={len(c5n)}({c5_names}...) | A2={len(a2n)}({a2_names}...)")

# ═══ 当天信号详情 ═══
print(f"\n{'='*70}")
print(f"  {last_date.strftime('%Y-%m-%d')} C5信号: {len(c5_ind)}个行业")
print(f"{'='*70}")
if len(c5_ind) == 0:
    print("  无C5信号触发")
for j in c5_ind:
    bias60 = (cl[last_idx,j] - m60[last_idx,j]) / m60[last_idx,j] * 100 if m60[last_idx,j] > 0 else 0
    ret20 = fr[last_idx,j]
    prev_bs = bs[last_idx-1,j] if last_idx > 0 else -1
    print(f"  {inds[j]}: MA60偏离={bias60:+.1f}% | 20日跌={ret20:+.1f}% | S{prev_bs}→S0")

print(f"\n{'='*70}")
print(f"  {last_date.strftime('%Y-%m-%d')} A2信号: {len(a2_ind)}个行业")
print(f"{'='*70}")
if len(a2_ind) == 0:
    print("  无A2信号触发")
for j in a2_ind:
    bias60 = (cl[last_idx,j] - m60[last_idx,j]) / m60[last_idx,j] * 100 if m60[last_idx,j] > 0 else 0
    ret20 = fr[last_idx,j]
    dd_val = dd20[last_idx,j]
    cold_val = int(c10[last_idx,j])
    print(f"  {inds[j]}: 回撤={dd_val:+.1f}% | 冷因子={cold_val}/7 | MA60偏={bias60:+.1f}% | 20日跌={ret20:+.1f}%")

# ═══ M2选股 + 四重过滤 ═══
print(f"\n{'='*70}")
print(f"  个股选择 (M2超卖最深 + 四重过滤)")
print(f"  过滤: ST | 成交额<1000万 | 前5大<25% | 质押≥30%")
print(f"{'='*70}")

# L3映射中同一code可属多个行业，先去重保留第一个映射
sr_dedup = sr.drop_duplicates(subset=['date','code'], keep='first')
sc = sr_dedup.pivot(index='date', columns='code', values='close').sort_index().sort_index(axis=1)
sa = sr_dedup.pivot(index='date', columns='code', values='amount').sort_index().sort_index(axis=1)
imap = sr.drop_duplicates(subset=['code'], keep='first').set_index('code')['industry_name'].to_dict()

# 去重: 同一行业C5和A2都有信号时，只选一次
seen_ind = set()
all_triggered = []
sig_labels = {}
for j in c5_ind:
    if j not in seen_ind:
        all_triggered.append(j)
        sig_labels[j] = 'C5'
        seen_ind.add(j)
for j in a2_ind:
    if j not in seen_ind:
        all_triggered.append(j)
        sig_labels[j] = 'A2'
        seen_ind.add(j)
    else:
        # 既有C5又有A2，标注双信号
        for j2 in all_triggered:
            if j2 == j:
                sig_labels[j2] = 'C5+A2'

dt_ts = last_date
results = []

for j in all_triggered:
    ind_name = inds[j]
    sig_type = sig_labels[j]
    codes_list = [c for c, n in imap.items() if n == ind_name]

    candidates = []
    for c in codes_list:
        # 四重过滤
        if c in excluded or c not in sc.columns:
            continue
        if dt_ts not in sc.index:
            continue
        p = sc.loc[dt_ts, c]
        if isinstance(p, pd.Series): p = p.iloc[0]
        if np.isnan(p) or p <= 0: continue

        a = sa.loc[dt_ts, c] if dt_ts in sa.index else np.nan
        if isinstance(a, pd.Series): a = a.iloc[0]
        if np.isnan(a) or a < 1e7: continue  # 成交额>1000万

        di = sc.index.get_loc(dt_ts)
        if di < 20: continue
        p20 = sc.iloc[di-20][c]
        if isinstance(p20, pd.Series): p20 = p20.iloc[0]
        if np.isnan(p20) or p20 <= 0: continue
        r20 = (p/p20 - 1) * 100

        candidates.append((c, p, r20, a))

    if not candidates:
        print(f"\n  [{sig_type}] {ind_name}: ⚠️ 无符合条件的个股")
        continue

    candidates.sort(key=lambda x: x[2])  # M2: 超卖最深
    top3 = candidates[:3]

    print(f"\n  [{sig_type}] {ind_name} ({len(candidates)}只候选):")
    for rank, (c, p, r20, a) in enumerate(top3, 1):
        n = name_map.get(c, c)
        mark = "🎯" if rank == 1 else "  "
        exc = ""
        if c in low_holder: exc += " [股东<25%]"
        if c in high_pledge: exc += " [质押≥30%]"
        print(f"  {mark} #{rank} {n}({c}) 价格={p:.2f} 20日跌幅={r20:+.1f}% 成交额={a/1e8:.2f}亿{exc}")
        if rank == 1:
            results.append(dict(sig=sig_type, ind=ind_name, code=c, name=n, price=p, ret20=r20, amt=a))

# ═══ 明日操作汇总 ═══
print(f"\n{'='*70}")
print(f"  📋 明日(2026-04-28 周一)操作建议")
print(f"{'='*70}")

if results:
    total_capital = 0
    for i, r in enumerate(results, 1):
        capital = 40000 if r['sig'] == 'C5' else 30000
        total_capital += capital
        shares = int(capital / r['price'] / 100) * 100
        actual = shares * r['price']
        print(f"  {i}. [{r['sig']}] {r['ind']}")
        print(f"     买入: {r['name']}({r['code']})")
        print(f"     价格: {r['price']:.2f} | 20日跌: {r['ret20']:+.1f}%")
        print(f"     建议量: {shares}股 ≈ {actual:.0f}元")
        print(f"     卖出日: 持仓10个交易日后(约5月12日)")
        print()
    print(f"  合计需资金: {total_capital/10000:.1f}万 | {len(results)}只")
else:
    print("  明日无新开仓信号")

print(f"\n✅ 分析完毕({time.time()-t0:.0f}s)")
