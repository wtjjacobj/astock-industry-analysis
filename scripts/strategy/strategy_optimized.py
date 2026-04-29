#!/usr/bin/env python3
"""
策略1优化版 — 三个方向并行回测
方向A: 收紧条件(减少持仓数量)
方向B: 龙头股版(每个行业只买市值最大1只)
方向C: 高Sharpe稀疏策略(适合小资金)
"""
import os, warnings
warnings.filterwarnings("ignore")
import numpy as np
import pandas as pd
import duckdb
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as mdates

DB = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
OUTDIR = os.path.expanduser("~/Projects/stock/output/rotation/backtest")
os.makedirs(OUTDIR, exist_ok=True)

# ═══ Bloomberg暗色风格 ═══
BG='#2b2b2b'; PANEL='#333333'; GRID='#444444'; GOLD='#FFD700'; CYAN='#00BCD4'
PURPLE='#AA00FF'; GREEN='#00E676'; RED='#FF5252'; ORANGE='#FF8C00'
WHITE='#FFFFFF'; GRAY='#888888'
plt.rcParams.update({
    'figure.facecolor':BG,'axes.facecolor':PANEL,'axes.edgecolor':GRAY,
    'axes.labelcolor':WHITE,'xtick.color':GRAY,'ytick.color':GRAY,
    'text.color':WHITE,'grid.color':GRID,'grid.alpha':0.3,
    'font.family':'Arial','font.size':10,'axes.grid':True,
    'legend.facecolor':PANEL,'legend.edgecolor':GRAY,'legend.labelcolor':WHITE,
})

# ═══ 加载数据 ═══
con = duckdb.connect(DB, read_only=True)
print("📦 加载数据...")

raw = con.execute("""
    SELECT d.date, m.industry_name, d.code, d.close, d.open,
           d.amount, d.turnover, d.outstanding_share
    FROM stock_daily d
    JOIN stock_industry_l3_map m ON d.code = m.code
    WHERE m.industry_name IS NOT NULL
    ORDER BY d.date, m.industry_name, d.outstanding_share DESC
""").fetchdf()
raw['date'] = pd.to_datetime(raw['date'])
print(f"  原始行数: {len(raw):,}")

# 行业级聚合
ind_agg = raw.groupby(['date','industry_name']).agg(
    avg_close=('close', lambda x: np.average(x, weights=raw.loc[x.index,'outstanding_share']) if raw.loc[x.index,'outstanding_share'].sum()>0 else np.nan),
    avg_open=('open', lambda x: np.average(x, weights=raw.loc[x.index,'outstanding_share']) if raw.loc[x.index,'outstanding_share'].sum()>0 else np.nan),
    total_amount=('amount','sum'),
    avg_turnover=('turnover', lambda x: np.average(x, weights=raw.loc[x.index,'outstanding_share']) if raw.loc[x.index,'outstanding_share'].sum()>0 else np.nan),
).reset_index()
ind_agg['date'] = pd.to_datetime(ind_agg['date'])

close_pv = ind_agg.pivot(index='date',columns='industry_name',values='avg_close').sort_index()
open_pv = ind_agg.pivot(index='date',columns='industry_name',values='avg_open').sort_index()
amt_pv = ind_agg.pivot(index='date',columns='industry_name',values='total_amount').sort_index()
turn_pv = ind_agg.pivot(index='date',columns='industry_name',values='avg_turnover').sort_index()

# 龙头股: 每个行业每天市值最大的股票(用于方向B)
top_stocks = raw.groupby(['date','industry_name']).first().reset_index()  # 已按市值降序
stock_pv = top_stocks.pivot(index='date',columns='industry_name',values='close').sort_index()
stock_codes = top_stocks.pivot(index='date',columns='industry_name',values='code').sort_index()

T, N = close_pv.shape
dates = close_pv.index
industries = close_pv.columns
print(f"  {T}天 × {N}行业")

# ═══ 计算因子 ═══
print("🔧 计算7因子...")
close = close_pv.values; opens = open_pv.values; amounts = amt_pv.values; turnovers = turn_pv.values
stock_close = stock_pv.values  # 龙头股价格

log_ret = np.log(close / np.roll(close,1,axis=0)); log_ret[0]=np.nan
ma20=np.zeros_like(close); ma60=np.zeros_like(close)
for j in range(N):
    ma20[:,j]=pd.Series(close[:,j]).rolling(20).mean().values
    ma60[:,j]=pd.Series(close[:,j]).rolling(60).mean().values

f_bias20=(close-ma20)/np.where(ma20==0,np.nan,ma20)*100
f_bias60=(close-ma60)/np.where(ma60==0,np.nan,ma60)*100
f_ret20=np.zeros_like(close); f_bull=np.zeros_like(close)
for j in range(N):
    f_ret20[:,j]=pd.Series(close[:,j]).pct_change(20).values*100
    f_bull[:,j]=(pd.Series(close[:,j])-pd.Series(opens[:,j])).rolling(20).sum().values

dv=np.where(log_ret<0,log_ret,0); uv=np.where(log_ret>0,log_ret,0)
dv_std=np.zeros_like(close); uv_std=np.zeros_like(close)
for j in range(N):
    dv_std[:,j]=pd.Series(dv[:,j]).rolling(20).std().values
    uv_std[:,j]=pd.Series(uv[:,j]).rolling(20).std().values
f_skew=dv_std/np.where(uv_std==0,np.nan,uv_std)

amt_ma5=np.zeros_like(close); amt_ma20=np.zeros_like(close)
for j in range(N):
    amt_ma5[:,j]=pd.Series(amounts[:,j]).rolling(5).mean().values
    amt_ma20[:,j]=pd.Series(amounts[:,j]).rolling(20).mean().values
f_decay=(amt_ma5-amt_ma20)/np.where(amt_ma20==0,np.nan,amt_ma20)*100

def rank_pct(arr):
    r=np.full_like(arr,np.nan)
    for i in range(arr.shape[0]):
        row=arr[i]; v=~np.isnan(row)
        if v.sum()<10: continue
        r[i,v]=pd.Series(row[v]).rank(pct=True).values
    return r

factors={
    'MA20偏离':rank_pct(f_bias20),
    '波动率偏斜':rank_pct(f_skew),
    '多空力量':rank_pct(f_bull),
    '换手率':rank_pct(turnovers),
    '20日跌幅':rank_pct(f_ret20),
    'MA60偏离':rank_pct(f_bias60),
    '额衰减率':rank_pct(f_decay),
}
f_arr=list(factors.values())

# 回撤
high_20d=np.zeros_like(close)
high_60d=np.zeros_like(close)
for j in range(N):
    high_20d[:,j]=pd.Series(close[:,j]).rolling(20).max().values
    high_60d[:,j]=pd.Series(close[:,j]).rolling(60).max().values
dd_20d=(close-high_20d)/np.where(high_20d==0,np.nan,high_20d)*100
dd_60d=(close-high_60d)/np.where(high_60d==0,np.nan,high_60d)*100

print("  因子计算完毕")

# ═══ 定义信号 ═══
print("\n📊 定义策略信号...")

strategies = {}

# ── 方向A: 收紧条件 ──
cold_count_25 = sum((f<0.25).astype(int) for f in f_arr)
cold_count_15 = sum((f<0.15).astype(int) for f in f_arr)
cold_count_10 = sum((f<0.10).astype(int) for f in f_arr)

strategies['A1:回撤>15%+≥5因子<15%'] = (dd_20d<-15) & (cold_count_15>=5)
strategies['A2:回撤>15%+≥5因子<10%'] = (dd_20d<-15) & (cold_count_10>=5)
strategies['A3:回撤>20%+≥3因子<25%'] = (dd_20d<-20) & (cold_count_25>=3)
strategies['A4:回撤>20%+≥5因子<15%'] = (dd_20d<-20) & (cold_count_15>=5)
strategies['A5:回撤>25%+≥3因子<25%'] = (dd_20d<-25) & (cold_count_25>=3)
strategies['A6:60日回撤>20%+冷门共振'] = (dd_60d<-20) & (cold_count_25>=3)
strategies['A7:回撤>15%+换手率极低<10%'] = (dd_20d<-15) & (factors['换手率']<0.10)
strategies['A8:回撤>15%+换手率极低+≥3冷'] = (dd_20d<-15) & (factors['换手率']<0.10) & (cold_count_25>=3)
strategies['A9:回撤>20%+换手率极低<10%'] = (dd_20d<-20) & (factors['换手率']<0.10)
strategies['A10:60日偏离<-20%'] = f_bias60 < -20

# ── 方向B: 龙头股(信号同原版, 但买龙头1只) ──
strategies['B1:原版信号+龙头股'] = (dd_20d<-15) & (cold_count_25>=3)  # 信号, 实际用stock_close交易
strategies['B2:A4信号+龙头股'] = (dd_20d<-20) & (cold_count_15>=5)
strategies['B3:A7信号+龙头股'] = (dd_20d<-15) & (factors['换手率']<0.10)

# ── 方向C: 高Sharpe稀疏策略 ──
strategies['C1:60日偏离<-15%'] = f_bias60 < -15
strategies['C2:多空热+MA60冷'] = (factors['多空力量']>0.80) & (factors['MA60偏离']<0.20)
strategies['C3:多空热+20日跌冷'] = (factors['多空力量']>0.80) & (factors['20日跌幅']<0.20)
strategies['C4:波动率偏斜热+换手率冷'] = (factors['波动率偏斜']>0.80) & (factors['换手率']<0.20)
strategies['C5:MA60偏离S2→S0'] = (np.roll(np.floor(factors['MA60偏离']*5).clip(0,4).astype(int),1,axis=0)==2) & (np.floor(factors['MA60偏离']*5).clip(0,4).astype(int)==0)
strategies['C6:60日偏离<-15%+冷门共振'] = (f_bias60<-15) & (cold_count_25>=3)
strategies['C7:回撤>15%+冷门共振+放量确认'] = (dd_20d<-15) & (cold_count_25>=3) & (np.where(amt_ma20==0,np.nan,amt_ma5/amt_ma20)>1.0)

# ═══ 回测引擎 ═══
HOLD=10; WARMUP=120

def backtest(signal_mask, use_stock=False, hold=HOLD):
    """
    Walk-Forward回测
    use_stock=True: 用龙头股价格交易(方向B)
    """
    trade_close = stock_close if use_stock else close
    daily_pooled=np.zeros(T); daily_count=np.zeros(T)
    
    for i in range(WARMUP, T-hold):
        mask=signal_mask[i]
        triggered=np.where(mask & ~np.isnan(trade_close[i]))[0]
        if len(triggered)==0: continue
        
        for j in triggered:
            ei=min(i+hold,T-1)
            daily_count[i:ei]+=1
        
        for j in triggered:
            ei=min(i+hold,T-1)
            ep=trade_close[i,j]; xp=trade_close[ei,j]
            if np.isnan(ep) or np.isnan(xp): continue
            pr=xp/ep-1
            dr=(1+pr)**(1.0/hold)-1 if pr>-1 else -1.0/hold
            for d in range(hold):
                if i+d<T: daily_pooled[i+d]+=dr
    
    vm=daily_count>0
    nr=np.zeros(T)
    nr[vm]=daily_pooled[vm]/daily_count[vm]
    
    vs=WARMUP
    rets=nr[vs:]
    cnts=daily_count[vs:]
    dts=dates[vs:]
    
    if len(rets)==0 or np.all(rets==0):
        return None
    
    nav=np.cumprod(1+rets); nav=nav/nav[0]
    
    ann=(nav[-1]**(252/len(rets))-1)*100 if nav[-1]>0 else -100
    vol=np.std(rets)*np.sqrt(252)*100
    sharpe=np.mean(rets)/np.std(rets)*np.sqrt(252) if np.std(rets)>0 else 0
    peak=np.maximum.accumulate(nav)
    mdd=np.min((nav-peak)/peak)*100
    wr=np.sum(rets>0)/len(rets)*100
    
    # 平均持仓行业数
    avg_pos=np.nanmean(cnts[cnts>0]) if np.any(cnts>0) else 0
    max_pos=np.max(cnts)
    sig_days=np.sum(cnts>0)
    
    # 分年
    yearly={}
    for yr in sorted(set(d.year for d in dts)):
        my=np.array([d.year==yr for d in dts])
        yr_r=rets[my]
        if len(yr_r)<20: continue
        yr_nav=np.cumprod(1+yr_r)
        yr_ret=yr_nav[-1]/yr_nav[0]-1
        yr_sharpe=np.mean(yr_r)/np.std(yr_r)*np.sqrt(252) if np.std(yr_r)>0 else 0
        yr_peak=np.maximum.accumulate(yr_nav)
        yr_dd=np.min((yr_nav-yr_peak)/yr_peak)*100
        yearly[yr]={'ret':yr_ret*100,'sharpe':yr_sharpe,'dd':yr_dd,
                    'pos':np.nanmean(cnts[my][cnts[my]>0]) if np.any(cnts[my]>0) else 0}
    
    return {'ann':ann,'sharpe':sharpe,'mdd':mdd,'wr':wr,
            'avg_pos':avg_pos,'max_pos':max_pos,'sig_days':sig_days,
            'yearly':yearly,'nav':nav,'dts':dts}

# ═══ 运行 ═══
print(f"\n🔄 回测{len(strategies)}个策略...")

results=[]
for name, mask in strategies.items():
    use_stock = name.startswith('B')
    print(f"  {name}...", end=" ", flush=True)
    r = backtest(mask, use_stock=use_stock)
    if r:
        results.append((name, r))
        print(f"年化{r['ann']:>+6.1f}% SR={r['sharpe']:.2f} DD={r['mdd']:>5.1f}% 持仓{r['avg_pos']:.0f}行业(峰值{r['max_pos']:.0f})")
    else:
        print("无有效数据")

# ═══ 按方向分组输出 ═══
def print_group(prefix, title):
    group = [(n,r) for n,r in results if n.startswith(prefix)]
    if not group: return
    group.sort(key=lambda x:-x[1]['sharpe'])
    print(f"\n{'='*100}")
    print(f"  {title}")
    print(f"{'='*100}")
    print(f"  {'策略':<32} {'年化':>7} {'Sharpe':>7} {'回撤':>6} {'胜率':>5} {'均仓':>5} {'峰值':>5}")
    print("  "+"-"*75)
    for n,r in group:
        mark="🔥" if r['sharpe']>1.5 else "⭐" if r['sharpe']>0.8 else "✓" if r['sharpe']>0.3 else "✗"
        print(f"  {mark} {n[3:] if n.startswith(prefix+':') else n:<30} "
              f"{r['ann']:>+6.1f}% {r['sharpe']:>7.3f} {r['mdd']:>5.1f}% "
              f"{r['wr']:>4.0f}% {r['avg_pos']:>5.0f} {r['max_pos']:>5.0f}")
    
    # 最佳策略分年
    best=group[0]
    yr_data=best[1]['yearly']
    if yr_data:
        print(f"\n  最佳({best[0][3:]})分年表现:")
        print(f"  {'年份':>6} | {'收益':>7} | {'Sharpe':>7} | {'回撤':>6} | {'均仓':>5}")
        print("  "+"-"*45)
        for yr,y in sorted(yr_data.items()):
            print(f"  {yr:>6} | {y['ret']:>+6.1f}% | {y['sharpe']:>7.3f} | {y['dd']:>5.1f}% | {y['pos']:>5.0f}")

print_group('A', '方向A: 收紧条件版 (减少持仓)')
print_group('B', '方向B: 龙头股版 (每行业1只龙头)')
print_group('C', '方向C: 高Sharpe稀疏策略 (小资金)')

# ═══ 资金需求估算 ═══
print(f"\n{'='*100}")
print(f"  资金需求估算 (40万本金)")
print(f"{'='*100}")

for n,r in results:
    avg=r['avg_pos']; maxp=r['max_pos']
    use_stock = n.startswith('B')
    per = 3000 if use_stock else 5000  # 龙头股每只3000, 行业ETF每个5000
    avg_cap = avg*per/10000
    max_cap = maxp*per/10000
    # 考虑回撤的安全垫: 本金 = 峰值仓位 / (1-最大回撤)
    needed = max_cap / max(0.3, 1+r['mdd']/100)
    feasible = "✅" if needed <= 40 else "⚠️" if needed <= 100 else "❌"
    if r['sharpe'] > 0.3:
        print(f"  {feasible} {n:<32} 峰值{max_cap:.0f}万 需要{needed:.0f}万 (均仓{avg:.0f}个)")

# ═══ 净值曲线图 ═══
print(f"\n📊 画图...")

# 每个方向Top3画净值曲线
fig, axes = plt.subplots(3, 1, figsize=(16, 18))
fig.suptitle('策略1优化版 — 三方向对比', fontsize=16, fontweight='bold', color=WHITE, y=0.98)

colors_all = [GOLD, CYAN, PURPLE, GREEN, ORANGE, RED, '#FF69B4', '#7B68EE', '#20B2AA', '#ADFF2F']

for ax_idx, (prefix, title) in enumerate([
    ('A', '方向A: 收紧条件版'),
    ('B', '方向B: 龙头股版'),
    ('C', '方向C: 高Sharpe稀疏策略'),
]):
    ax = axes[ax_idx]
    group = sorted([(n,r) for n,r in results if n.startswith(prefix)], key=lambda x:-x[1]['sharpe'])
    for i, (n,r) in enumerate(group[:5]):
        c = colors_all[i % len(colors_all)]
        ax.plot(r['dts'], r['nav'], color=c, lw=1.5, alpha=0.9,
                label=f"{n[3:]} (SR={r['sharpe']:.2f}, DD={r['mdd']:.0f}%)")
    ax.set_title(title, fontsize=12, color=WHITE)
    ax.set_ylabel('净值')
    ax.legend(fontsize=8, ncol=2, loc='upper left')
    ax.set_yscale('log')
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    ax.xaxis.set_major_locator(mdates.YearLocator())
    ax.grid(True, alpha=0.2)

plt.tight_layout()
fig_path = os.path.join(OUTDIR, 'strategy_optimized_comparison.png')
plt.savefig(fig_path, dpi=150, bbox_inches='tight', facecolor=BG)
plt.close()
print(f"  ✅ {fig_path}")

# 保存CSV
rows=[]
for n,r in results:
    row={'策略':n,'年化%':round(r['ann'],1),'Sharpe':round(r['sharpe'],3),
         '最大回撤%':round(r['mdd'],1),'胜率%':round(r['wr'],0),
         '均仓行业':round(r['avg_pos'],0),'峰值行业':r['max_pos']}
    for yr,y in sorted(r.get('yearly',{}).items()):
        row[f'{yr}年%']=round(y['ret'],1)
    rows.append(row)
pd.DataFrame(rows).to_csv(os.path.join(OUTDIR,'optimized_backtest_summary.csv'),index=False,encoding='utf-8-sig')

print(f"\n✅ 全部完毕")
