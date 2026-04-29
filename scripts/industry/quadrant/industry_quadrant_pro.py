#!/usr/bin/env python3
"""行业四象限散点图 — Bloomberg风格专业版 v3"""
import os, duckdb, pandas as pd, numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.patches import FancyBboxPatch
from matplotlib.colors import LinearSegmentedColormap
import matplotlib
matplotlib.use('Agg')

# ── TradingView Pro 风格配色 ──
C = {
    'bg':       '#131722',      # TradingView经典深色背景
    'bg2':      '#1e222d',      # 卡片/面板背景
    'grid':     '#2a2e39',      # 网格线
    'axis':     '#787b86',      # 坐标轴刻度文字（清晰可见）
    'text':     '#d1d4dc',      # 主文字
    'sub':      '#787b86',      # 副文字
    'q1':       '#f85149',      # 右上：大量+活跃
    'q2':       '#ffa502',      # 左上：小量+活跃
    'q3':       '#2962ff',      # 右下：大量+冷门
    'q4':       '#434651',      # 左下：小量+冷门
    'hot':      '#f85149',
    'warm':     '#ff6348',
    'cool':     '#26a69a',      # TradingView涨色
    'cold':     '#2962ff',
    'line':     '#363a45',      # 分割线
    'accent':   '#ffa502',
    'white':    '#ffffff',
    'spine':    '#363a45',      # 坐标轴线
}

# ── 统一字体：STHeiti黑体（Mac自带，中文渲染最清晰） ──
FONT = 'STHeiti'

plt.rcParams.update({
    'font.family': [FONT, 'PingFang HK', 'Arial Unicode MS', 'sans-serif'],
    'font.size': 12,
    'axes.unicode_minus': False,
    'figure.facecolor': C['bg'],
    'axes.facecolor': C['bg'],
    'text.color': C['text'],
    'axes.labelcolor': C['text'],
    'xtick.color': C['axis'],
    'ytick.color': C['axis'],
})

DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT = os.path.expanduser('~/Projects/stock/output/industry')

def get_data():
    conn = duckdb.connect(DB_PATH, read_only=True)
    max_date = conn.execute("SELECT MAX(date) FROM stock_daily WHERE turnover IS NOT NULL").fetchone()[0]
    df = conn.execute(f"""
    SELECT 
        m.industry_name,
        SUM(d.amount) / 1e8 as amount_yi,
        SUM(d.close * d.outstanding_share) / 1e8 as cap_yi,
        SUM(d.amount) / NULLIF(SUM(d.close * d.outstanding_share), 0) * 100 as turnover_rate,
        COUNT(DISTINCT d.code) as stock_count
    FROM stock_daily d
    JOIN stock_industry_map m ON d.code = m.code
    WHERE d.date = '{max_date}'
      AND d.amount IS NOT NULL AND d.outstanding_share IS NOT NULL AND d.outstanding_share > 0
    GROUP BY m.industry_name
    """).fetchdf()
    conn.close()
    return df, max_date

def quadrant(row, med_a, med_t):
    if row['amount_yi'] >= med_a and row['turnover_rate'] >= med_t: return 'Q1'
    if row['amount_yi'] < med_a and row['turnover_rate'] >= med_t: return 'Q2'
    if row['amount_yi'] >= med_a and row['turnover_rate'] < med_t: return 'Q3'
    return 'Q4'

def plot_scatter(df, date_str):
    med_a = df['amount_yi'].median()
    med_t = df['turnover_rate'].median()
    df['q'] = df.apply(lambda r: quadrant(r, med_a, med_t), axis=1)
    t_min, t_max = df['turnover_rate'].min(), df['turnover_rate'].max()
    
    fig, ax = plt.subplots(figsize=(16, 11))
    fig.patch.set_facecolor(C['bg'])
    ax.set_facecolor(C['bg'])
    
    # 范围
    ax.set_xlim(-100, df['amount_yi'].max() * 1.30)
    ax.set_ylim(df['turnover_rate'].min() * 0.80, df['turnover_rate'].max() * 1.25)
    xl, xr = ax.get_xlim()
    yb, yt = ax.get_ylim()
    
    # ── 四象限半透明背景 ──
    ax.fill_between([med_a, xr], med_t, yt, color=C['q1'], alpha=0.06, zorder=0)
    ax.fill_between([xl, med_a], med_t, yt, color=C['q2'], alpha=0.06, zorder=0)
    ax.fill_between([med_a, xr], yb, med_t, color=C['q3'], alpha=0.06, zorder=0)
    ax.fill_between([xl, med_a], yb, med_t, color=C['q4'], alpha=0.06, zorder=0)
    
    # ── 分割线 ──
    ax.axvline(med_a, color=C['line'], linestyle='--', linewidth=1.2, alpha=0.6, zorder=1)
    ax.axhline(med_t, color=C['line'], linestyle='--', linewidth=1.2, alpha=0.6, zorder=1)
    
    # ── 象限标注 ──
    q_labels = [
        (xr * 0.97, yt * 0.97, '大量 + 活跃', '★ 重点关注', C['q1'], 'right', 'top'),
        (xl + (med_a - xl) * 0.5, yt * 0.97, '小量 + 活跃', '题材炒作', C['q2'], 'center', 'top'),
        (xr * 0.97, yb + (med_t - yb) * 0.15, '大量 + 冷门', '大盘蓝筹', C['q3'], 'right', 'bottom'),
        (xl + (med_a - xl) * 0.5, yb + (med_t - yb) * 0.15, '小量 + 冷门', '无人问津', C['q4'], 'center', 'bottom'),
    ]
    for x, y, line1, line2, color, ha, va in q_labels:
        ax.text(x, y, f'{line1}\n{line2}', fontsize=14, color=color, alpha=0.45,
                ha=ha, va=va, fontweight='bold', zorder=1)
    
    # ── 气泡 ──
    cmap = LinearSegmentedColormap.from_list('heat', [C['cold'], C['cool'], '#ffa502', C['warm'], C['hot']])
    
    for _, row in df.iterrows():
        t_norm = (row['turnover_rate'] - t_min) / (t_max - t_min) if t_max > t_min else 0.5
        color = cmap(t_norm)
        size = (row['stock_count'] ** 0.7) * 100
        
        ax.scatter(row['amount_yi'], row['turnover_rate'], 
                   s=size, c=[color], alpha=0.85, 
                   edgecolors='white', linewidths=0.8, zorder=3)
    
    # ── 行业标签（文字在气泡正中间） ──
    for _, row in df.iterrows():
        t_rank = (df['turnover_rate'].values >= row['turnover_rate']).sum()
        a_rank = (df['amount_yi'].values >= row['amount_yi']).sum()
        is_top = t_rank <= 5 or a_rank <= 5
        
        fontsize = 14 if is_top else 12
        fontweight = 'bold' if is_top else 'normal'
        text_color = C['white']
        
        ax.text(row['amount_yi'], row['turnover_rate'], row['industry_name'],
                fontsize=fontsize, color=text_color, fontweight=fontweight,
                ha='center', va='center',
                zorder=4)
    
    # ── TOP信息 ──
    df_top_a = df.nlargest(3, 'amount_yi')
    df_top_t = df.nlargest(3, 'turnover_rate')
    info_text = '成交额TOP3: ' + ' > '.join(df_top_a['industry_name'].tolist()) + '\n'
    info_text += '换手率TOP3: ' + ' > '.join(df_top_t['industry_name'].tolist())
    
    ax.text(0.99, 0.02, info_text, transform=ax.transAxes,
            fontsize=11, color=C['sub'], ha='right', va='bottom',
            bbox=dict(boxstyle='round,pad=0.5', facecolor=C['bg2'], edgecolor=C['grid'], alpha=0.85))
    
    # ── 坐标轴 ──
    ax.set_xlabel('成交额（亿元）', fontsize=15, labelpad=12, fontweight='bold')
    ax.set_ylabel('换手率（%）= 成交额 / 流通市值', fontsize=15, labelpad=12, fontweight='bold')
    ax.tick_params(axis='both', which='major', labelsize=12, colors=C['axis'], labelcolor=C['axis'])
    ax.grid(True, color=C['grid'], linewidth=0.5, alpha=0.6)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    ax.spines['left'].set_color(C['spine'])
    ax.spines['bottom'].set_color(C['spine'])
    
    # ── 标题 ──
    fig.text(0.5, 0.96, '行业资金规模 vs 活跃度', 
             fontsize=24, fontweight='bold', color=C['white'], ha='center', va='top')
    fig.text(0.5, 0.935, f'{date_str}  ·  气泡大小 = 行业股票数量  ·  颜色 = 换手率热度',
             fontsize=13, color=C['sub'], ha='center', va='top')
    
    plt.tight_layout(rect=[0.03, 0.03, 0.97, 0.92])
    
    path = os.path.join(OUTPUT, 'industry_quadrant_pro.png')
    fig.savefig(path, dpi=180, facecolor=fig.get_facecolor(), 
                edgecolor='none', bbox_inches='tight')
    plt.close()
    print(f"  ✓ 四象限图: {path}")
    return path

def main():
    df, max_date = get_data()
    print(f"数据: {max_date}, {len(df)}个行业")
    plot_scatter(df, max_date)
    print("完成！")

if __name__ == "__main__":
    main()
