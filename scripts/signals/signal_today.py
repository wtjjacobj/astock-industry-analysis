#!/usr/bin/env python3
"""
C5+A2 信号检测 + M2选股 + 三重过滤
输出明天操作建议
"""
import numpy as np, pandas as pd, duckdb, sqlite3, os, warnings
warnings.filterwarnings('ignore')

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

# 股东过滤
low_holder = set()
if os.path.exists(HOLDER_DB):
    ch = sqlite3.connect(HOLDER_DB)
    hdf = pd.read_sql("""
        SELECT code, top5_ratio FROM stock_top5_holder
        WHERE (code, report_date) IN (SELECT code, MAX(report_date) FROM stock_top5_holder GROUP BY code)
    """, ch)
    ch.close()
    low_holder = set(hdf[hdf['top5_ratio'] < 20]['code'].tolist())

print(f"过滤: ST={len(st_s)} | 前5大<20%={len(low_holder)}")

raw['date'] = pd.to_datetime(raw['date'])
sr['date'] = pd.to_datetime(sr['date'])

cpv = raw.pivot(index='date', columns='industry_name', values='ac').sort_index()
opv = raw.pivot(index='date', columns='industry_name', values='ao').sort_index()
apv = raw.pivot(index='date', columns='industry_name', values='ta').sort_index()
tpv = raw.pivot(index='date', columns='industry_name', values='at').sort_index()

T, N = cpv.shape; dts = cpv.index; inds = cpv.columns
cl = cpv.values; op = opv.values; am = apv.values; tn = tpv.values
print(f"数据: {T}天 x {N}行业, 最新={dts[-1].strftime('%Y-%m-%d')}")

# 因子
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

# 信号
bs = np.floor(fac[5]*5).clip(0,4).astype(int)
pb = np.roll(bs,1,axis=0); pb[0] = -1
sig_c5 = (pb==2) & (bs==0)
sig_a2 = (dd20<-15) & (c10>=5)

# 找最后一个完整数据日(倒数第二天,因为最后一天可能不完整)
last_idx = T - 2
last_date = dts[last_idx]
print(f"\n信号检测日: {last_date.strftime('%Y-%m-%d')} (次日开盘操作)")

c5_ind = np.where(sig_c5[last_idx] & ~np.isnan(cl[last_idx]))[0]
a2_ind = np.where(sig_a2[last_idx] & ~np.isnan(cl[last_idx]))[0]

# 近5天趋势
print(f"\n{'='*60}")
print(f"近5天信号趋势")
print(f"{'='*60}")
for offset in range(5):
    idx = last_idx - offset
    if idx < 0: break
    d = dts[idx]
    c5n = np.where(sig_c5[idx] & ~np.isnan(cl[idx]))[0]
    a2n = np.where(sig_a2[idx] & ~np.isnan(cl[idx]))[0]
    c5_names = ','.join(inds[c5n[:4]]) if len(c5n) > 0 else '-'
    a2_names = ','.join(inds[a2n[:4]]) if len(a2n) > 0 else '-'
    print(f"  {d.strftime('%m-%d')}: C5={len(c5n)}({c5_names}) | A2={len(a2n)}({a2_names})")

# 当天信号详情
print(f"\n{'='*60}")
print(f"  {last_date.strftime('%Y-%m-%d')} C5信号: {len(c5_ind)}个行业")
print(f"{'='*60}")
if len(c5_ind) == 0:
    print("  无C5信号触发")
for j in c5_ind:
    bias60 = (cl[last_idx,j] - m60[last_idx,j]) / m60[last_idx,j] * 100 if m60[last_idx,j] > 0 else 0
    ret20 = fr[last_idx,j]
    print(f"  {inds[j]}: MA60偏离={bias60:+.1f}% 20日跌幅={ret20:+.1f}%")

print(f"\n{'='*60}")
print(f"  {last_date.strftime('%Y-%m-%d')} A2信号: {len(a2_ind)}个行业")
print(f"{'='*60}")
if len(a2_ind) == 0:
    print("  无A2信号触发")
for j in a2_ind:
    bias60 = (cl[last_idx,j] - m60[last_idx,j]) / m60[last_idx,j] * 100 if m60[last_idx,j] > 0 else 0
    ret20 = fr[last_idx,j]
    dd_val = dd20[last_idx,j]
    cold_val = int(c10[last_idx,j])
    print(f"  {inds[j]}: 回撤={dd_val:+.1f}% 冷因子={cold_val}/7 MA60偏离={bias60:+.1f}%")

# 个股选择
print(f"\n{'='*60}")
print(f"  个股选择 (M2超卖最深 + ST/流动性/股权三重过滤)")
print(f"{'='*60}")

sc = sr.pivot(index='date', columns='code', values='close').sort_index().sort_index(axis=1)
sa = sr.pivot(index='date', columns='code', values='amount').sort_index().sort_index(axis=1)
imap = sr[['code','industry_name']].drop_duplicates().set_index('code')['industry_name'].to_dict()

all_triggered = list(c5_ind) + list(a2_ind)
sig_labels = {}
for j in c5_ind: sig_labels[j] = 'C5'
for j in a2_ind: sig_labels[j] = 'A2'

dt_ts = last_date
results = []

for j in all_triggered:
    ind_name = inds[j]
    sig_type = sig_labels[j]
    codes_list = [c for c, n in imap.items() if n == ind_name]

    candidates = []
    for c in codes_list:
        if c in st_s or c in low_holder or c not in sc.columns:
            continue
        if dt_ts not in sc.index:
            continue
        p = sc.loc[dt_ts, c]
        if isinstance(p, pd.Series): p = p.iloc[0]
        if np.isnan(p) or p <= 0: continue

        a = sa.loc[dt_ts, c] if dt_ts in sa.index else np.nan
        if isinstance(a, pd.Series): a = a.iloc[0]
        if np.isnan(a) or a < 1e7: continue

        di = sc.index.get_loc(dt_ts)
        if di < 20: continue
        p20 = sc.iloc[di-20][c]
        if isinstance(p20, pd.Series): p20 = p20.iloc[0]
        if np.isnan(p20) or p20 <= 0: continue
        r20 = (p/p20 - 1) * 100

        candidates.append((c, p, r20, a))

    if not candidates:
        print(f"  [{sig_type}] {ind_name}: 无符合条件的个股")
        continue

    candidates.sort(key=lambda x: x[2])
    top3 = candidates[:3]

    print(f"\n  [{sig_type}] {ind_name}:")
    for rank, (c, p, r20, a) in enumerate(top3, 1):
        n = name_map.get(c, c)
        mark = ">>>" if rank == 1 else "    "
        print(f"  {mark} #{rank} {n}({c}) 价格={p:.2f} 20日跌幅={r20:+.1f}% 成交额={a/1e8:.2f}亿")
        if rank == 1:
            results.append(dict(sig=sig_type, ind=ind_name, code=c, name=n, price=p, ret20=r20, amt=a))

# 持仓提醒
print(f"\n{'='*60}")
print(f"  当前持仓提醒")
print(f"{'='*60}")
print(f"  浙富控股(002266) — C5信号(固废治理), 4万, 卖出日5月2日")
print(f"  美锦能源(000723) — A2信号(焦炭), 3万, 卖出日5月2日")

# 汇总
if results:
    print(f"\n{'='*60}")
    print(f"  明日操作汇总")
    print(f"{'='*60}")
    for r in results:
        print(f"  [{r['sig']}] {r['ind']} -> {r['name']}({r['code']}) @ {r['price']:.2f} (20日跌{r['ret20']:+.1f}%)")
else:
    print(f"\n  明日无新开仓信号")
