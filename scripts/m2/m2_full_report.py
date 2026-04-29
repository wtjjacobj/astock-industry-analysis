#!/usr/bin/env python3
"""M2选股完整报告 — 含通过率、过滤详情、全部候选股"""
import duckdb, sqlite3, os, numpy as np, pandas as pd, warnings, sys
warnings.filterwarnings('ignore')

DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
HOLDER_DB = os.path.expanduser('~/Projects/stock/data/holder.db')
con = duckdb.connect(DB, read_only=True)

targets = sys.argv[1:] if len(sys.argv) > 1 else ['焦煤','宠物食品','固废治理','焦炭Ⅲ']

imap = con.execute('SELECT code, industry_name FROM stock_industry_l3_map').fetchdf()
st = set(con.execute("SELECT code FROM stock_info WHERE name LIKE '%ST%'").fetchdf()['code'].tolist())
sinfo = con.execute('SELECT code, name FROM stock_info').fetchdf()

low_holder = set()
if os.path.exists(HOLDER_DB):
    ch = sqlite3.connect(HOLDER_DB)
    hdf = pd.read_sql('SELECT code, top5_ratio FROM stock_top5_holder WHERE (code, report_date) IN (SELECT code, MAX(report_date) FROM stock_top5_holder GROUP BY code)', ch)
    ch.close()
    low_holder = set(hdf[hdf['top5_ratio']<25]['code'].tolist())

high_pledge = set()
try:
    import akshare as ak
    pldf = ak.stock_gpzy_pledge_ratio_em(date='20250425')
    for _, row in pldf.iterrows():
        code = str(row.get('股票代码','')).zfill(6)
        r = row.get('质押比例',0)
        if isinstance(r,str): r = float(r.replace('%',''))
        if r >= 30: high_pledge.add(code)
except: pass

sr = con.execute("""
    SELECT d.date, d.code, d.close, d.amount, d.turnover
    FROM stock_daily d WHERE d.outstanding_share>0 AND d.date>='2025-09-01'
""").fetchdf()
sr['date'] = pd.to_datetime(sr['date'])
con.close()

sr_d = sr.drop_duplicates(subset=['date','code'], keep='first')
sc = sr_d.pivot(index='date', columns='code', values='close').sort_index()
sa = sr_d.pivot(index='date', columns='code', values='amount').sort_index()
st_piv = sr_d.pivot(index='date', columns='code', values='turnover').sort_index()

last = sc.index[-1]
di = sc.index.get_loc(last)

for ind in targets:
    codes_all = set(imap[imap['industry_name']==ind]['code'].tolist())
    total = len(codes_all)
    
    excl_st = codes_all & st
    excl_holder = codes_all & low_holder
    excl_pledge = codes_all & high_pledge
    
    passed = []
    filtered_out = []
    
    for c in codes_all:
        name = sinfo[sinfo['code']==c]['name'].values
        name = name[0] if len(name)>0 else c
        reasons = []
        
        # 逐层检查
        is_st = c in st
        is_low_holder = c in low_holder
        is_high_pledge = c in high_pledge
        
        if is_st: reasons.append('ST')
        if is_low_holder: reasons.append('股东<25%')
        if is_high_pledge: reasons.append('质押≥30%')
        
        if reasons:
            filtered_out.append({'code':c,'name':name,'reason':','.join(reasons)})
            continue
        
        if c not in sc.columns:
            filtered_out.append({'code':c,'name':name,'reason':'无行情数据'})
            continue
            
        p = sc.loc[last, c]
        if isinstance(p, pd.Series): p = p.iloc[0]
        if np.isnan(p) or p<=0:
            filtered_out.append({'code':c,'name':name,'reason':'价格异常'})
            continue
        
        a = sa.loc[last, c] if last in sa.index else np.nan
        if isinstance(a, pd.Series): a = a.iloc[0]
        if np.isnan(a) or a<1e7:
            filtered_out.append({'code':c,'name':name,'reason':f'成交额不足({a/1e7:.0f}万)'})
            continue
        
        t = st_piv.loc[last, c] if last in st_piv.index else np.nan
        if isinstance(t, pd.Series): t = t.iloc[0]
        if di<20: continue
        p20 = sc.iloc[di-20][c]
        if isinstance(p20, pd.Series): p20 = p20.iloc[0]
        if np.isnan(p20) or p20<=0: continue
        r20 = (p/p20-1)*100
        
        passed.append({'code':c,'name':name,'price':p,'ret20':r20,'amt':a/1e8,'turn':t*100 if not np.isnan(t) else 0})
    
    passed.sort(key=lambda x: x['ret20'])
    
    print(f'\n{"="*70}')
    print(f'  {ind}')
    print(f'{"="*70}')
    print(f'  行业成分股总数: {total}只')
    print(f'  被过滤排除: {len(filtered_out)}只')
    print(f'  通过M2四重过滤: {len(passed)}只')
    print(f'  通过率: {len(passed)}/{total} = {len(passed)/total*100:.0f}%')
    
    print(f'\n  --- 被过滤掉的个股明细 ---')
    for f in filtered_out:
        print(f'  ❌ {f["name"]}({f["code"]}) → {f["reason"]}')
    
    print(f'\n  --- 通过M2的个股（按20日超卖深度排序） ---')
    print(f'  {"排名":>4} {"代码":<8} {"名称":<8} {"价格":>8} {"20日%":>8} {"成交(亿)":>8} {"换手%":>7}')
    print(f'  {"-"*55}')
    for i,p in enumerate(passed,1):
        mark = '🎯' if i<=3 else '  '
        print(f'  {mark}#{i} {p["code"]:<8} {p["name"]:<6} {p["price"]:>8.2f} {p["ret20"]:>+8.1f} {p["amt"]:>8.2f} {p["turn"]:>7.2f}')

print('\n✅ 报告完毕')
