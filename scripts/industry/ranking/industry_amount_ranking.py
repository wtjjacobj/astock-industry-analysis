#!/usr/bin/env python3
"""行业成交额 & 换手率排名"""
import os, sys
sys.path.insert(0, os.path.dirname(__file__))
import duckdb
import pandas as pd
import matplotlib.pyplot as plt
import matplotlib
import numpy as np
matplotlib.use('Agg')
plt.rcParams['font.sans-serif'] = ['Arial Unicode MS', 'PingFang SC']
plt.rcParams['axes.unicode_minus'] = False

DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT_DIR = os.path.expanduser('~/Projects/stock/output/industry')
os.makedirs(OUTPUT_DIR, exist_ok=True)

def get_rankings():
    conn = duckdb.connect(DB_PATH, read_only=True)
    
    # 最新交易日
    max_date = conn.execute("SELECT MAX(date) FROM stock_daily WHERE turnover IS NOT NULL").fetchone()[0]
    print(f"数据日期: {max_date}")
    
    # 行业成交额 + 流通市值
    df = conn.execute(f"""
    SELECT 
        m.industry_name,
        SUM(d.amount) as total_amount,
        SUM(d.close * d.outstanding_share) as total_float_cap,
        SUM(d.amount) / NULLIF(SUM(d.close * d.outstanding_share), 0) * 100 as turnover_rate,
        COUNT(DISTINCT d.code) as stock_count
    FROM stock_daily d
    JOIN stock_industry_map m ON d.code = m.code
    WHERE d.date = '{max_date}'
      AND d.amount IS NOT NULL
      AND d.outstanding_share IS NOT NULL
      AND d.outstanding_share > 0
    GROUP BY m.industry_name
    ORDER BY total_amount DESC
    """).fetchdf()
    conn.close()
    
    df['total_amount_yi'] = df['total_amount'] / 1e8  # 转亿
    df['total_float_cap_yi'] = df['total_float_cap'] / 1e8
    
    # 排名1: 成交额排名
    df_amount = df.sort_values('total_amount', ascending=False).reset_index(drop=True)
    df_amount.index = df_amount.index + 1
    
    # 排名2: 换手率排名
    df_turnover = df.sort_values('turnover_rate', ascending=False).reset_index(drop=True)
    df_turnover.index = df_turnover.index + 1
    
    return df_amount, df_turnover, max_date

def plot_amount_ranking(df, date_str):
    """行业成交额排名柱状图"""
    fig, ax = plt.subplots(figsize=(14, 10))
    
    colors = []
    for i, row in df.iterrows():
        if i <= 5:
            colors.append('#E74C3C')  # TOP5 红
        elif i <= 10:
            colors.append('#E67E22')  # TOP6-10 橙
        elif i <= 20:
            colors.append('#3498DB')  # 蓝
        else:
            colors.append('#95A5A6')  # 灰
    
    bars = ax.barh(range(len(df)-1, -1, -1), df['total_amount_yi'], color=colors, height=0.7)
    
    ax.set_yticks(range(len(df)-1, -1, -1))
    ax.set_yticklabels([f"{row['industry_name']}({row['stock_count']}只)" for _, row in df.iterrows()], fontsize=10)
    ax.set_xlabel('成交额（亿元）', fontsize=12)
    ax.set_title(f'申万31行业成交额排名  {date_str}', fontsize=16, fontweight='bold')
    
    # 数值标签
    for i, (idx, row) in enumerate(df.iterrows()):
        ax.text(row['total_amount_yi'] + df['total_amount_yi'].max()*0.01, len(df)-1-i, 
                f"{row['total_amount_yi']:.0f}亿", va='center', fontsize=9)
    
    ax.invert_yaxis()
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    
    # 图例
    from matplotlib.patches import Patch
    legend_elements = [Patch(facecolor='#E74C3C', label='TOP5'), 
                       Patch(facecolor='#E67E22', label='TOP6-10'),
                       Patch(facecolor='#3498DB', label='TOP11-20'),
                       Patch(facecolor='#95A5A6', label='TOP21-31')]
    ax.legend(handles=legend_elements, loc='lower right', fontsize=10)
    
    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'industry_amount_ranking.png')
    plt.savefig(path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  ✓ 成交额排名图: {path}")
    return path

def plot_turnover_ranking(df, date_str):
    """行业换手率排名柱状图"""
    fig, ax = plt.subplots(figsize=(14, 10))
    
    colors = []
    for i, row in df.iterrows():
        t = row['turnover_rate']
        if t > 5:
            colors.append('#E74C3C')  # 极度活跃
        elif t > 3:
            colors.append('#E67E22')  # 活跃
        elif t > 1.5:
            colors.append('#F1C40F')  # 正常
        elif t > 0.8:
            colors.append('#3498DB')  # 偏冷
        else:
            colors.append('#2C3E50')  # 冷门
    
    bars = ax.barh(range(len(df)-1, -1, -1), df['turnover_rate'], color=colors, height=0.7)
    
    ax.set_yticks(range(len(df)-1, -1, -1))
    ax.set_yticklabels([f"{row['industry_name']}({row['stock_count']}只)" for _, row in df.iterrows()], fontsize=10)
    ax.set_xlabel('换手率（%）= 成交额/流通市值×100%', fontsize=12)
    ax.set_title(f'申万31行业换手率排名（活跃度） {date_str}', fontsize=16, fontweight='bold')
    
    for i, (idx, row) in enumerate(df.iterrows()):
        ax.text(row['turnover_rate'] + df['turnover_rate'].max()*0.01, len(df)-1-i,
                f"{row['turnover_rate']:.2f}%", va='center', fontsize=9)
    
    ax.invert_yaxis()
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    
    from matplotlib.patches import Patch
    legend_elements = [Patch(facecolor='#E74C3C', label='极活跃(>5%)'),
                       Patch(facecolor='#E67E22', label='活跃(3-5%)'),
                       Patch(facecolor='#F1C40F', label='正常(1.5-3%)'),
                       Patch(facecolor='#3498DB', label='偏冷(0.8-1.5%)'),
                       Patch(facecolor='#2C3E50', label='冷门(<0.8%)')]
    ax.legend(handles=legend_elements, loc='lower right', fontsize=10)
    
    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'industry_turnover_ranking.png')
    plt.savefig(path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  ✓ 换手率排名图: {path}")
    return path

def plot_combined(df_amount, df_turnover, date_str):
    """双维度散点图：成交额 vs 换手率"""
    fig, ax = plt.subplots(figsize=(14, 10))
    
    # 合并数据
    merged = df_amount[['industry_name', 'total_amount_yi', 'stock_count']].merge(
        df_turnover[['industry_name', 'turnover_rate']], on='industry_name'
    )
    
    scatter = ax.scatter(merged['total_amount_yi'], merged['turnover_rate'], 
                         s=merged['stock_count']*8, alpha=0.7,
                         c=merged['turnover_rate'], cmap='RdYlGn_r', 
                         edgecolors='white', linewidth=1)
    
    # 标注行业名
    for _, row in merged.iterrows():
        ax.annotate(row['industry_name'], 
                    (row['total_amount_yi'], row['turnover_rate']),
                    fontsize=9, ha='center', va='bottom',
                    textcoords="offset points", xytext=(0, 8))
    
    # 象限分割线
    med_amount = merged['total_amount_yi'].median()
    med_turnover = merged['turnover_rate'].median()
    ax.axvline(med_amount, color='gray', linestyle='--', alpha=0.5)
    ax.axhline(med_turnover, color='gray', linestyle='--', alpha=0.5)
    
    # 象限标注
    ax.text(merged['total_amount_yi'].max()*0.95, merged['turnover_rate'].max()*0.95, 
            '大量+活跃\n★重点关注', fontsize=12, ha='right', va='top', color='#E74C3C', fontweight='bold')
    ax.text(merged['total_amount_yi'].min()*1.05, merged['turnover_rate'].max()*0.95,
            '小量+活跃\n题材炒作', fontsize=12, ha='left', va='top', color='#E67E22', fontweight='bold')
    ax.text(merged['total_amount_yi'].max()*0.95, merged['turnover_rate'].min()*1.05,
            '大量+冷门\n大盘蓝筹', fontsize=12, ha='right', va='bottom', color='#3498DB', fontweight='bold')
    ax.text(merged['total_amount_yi'].min()*1.05, merged['turnover_rate'].min()*1.05,
            '小量+冷门\n无人问津', fontsize=12, ha='left', va='bottom', color='gray')
    
    ax.set_xlabel('成交额（亿元）', fontsize=13)
    ax.set_ylabel('换手率（%）= 成交额/流通市值', fontsize=13)
    ax.set_title(f'行业资金规模 vs 活跃度  {date_str}', fontsize=16, fontweight='bold')
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)
    
    cbar = plt.colorbar(scatter, ax=ax, shrink=0.8)
    cbar.set_label('换手率(%)', fontsize=11)
    
    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'industry_amount_vs_turnover.png')
    plt.savefig(path, dpi=150, bbox_inches='tight')
    plt.close()
    print(f"  ✓ 双维度散点图: {path}")
    return path

def main():
    df_amount, df_turnover, max_date = get_rankings()
    
    print(f"\n{'='*60}")
    print(f"  行业成交额排名 TOP10  ({max_date})")
    print(f"{'='*60}")
    for i, row in df_amount.head(10).iterrows():
        print(f"  {i:2d}. {row['industry_name']:8s}  {row['total_amount_yi']:8.0f}亿  换手率{row['turnover_rate']:.2f}%  {row['stock_count']}只")
    
    print(f"\n{'='*60}")
    print(f"  行业换手率排名 TOP10  ({max_date})")
    print(f"{'='*60}")
    for i, row in df_turnover.head(10).iterrows():
        print(f"  {i:2d}. {row['industry_name']:8s}  换手率{row['turnover_rate']:.2f}%  成交{row['total_amount_yi']:.0f}亿  {row['stock_count']}只")
    
    print(f"\n生成可视化图表...")
    p1 = plot_amount_ranking(df_amount, max_date)
    p2 = plot_turnover_ranking(df_turnover, max_date)
    p3 = plot_combined(df_amount, df_turnover, max_date)
    
    print(f"\n完成！3张图表已生成。")

if __name__ == "__main__":
    main()
