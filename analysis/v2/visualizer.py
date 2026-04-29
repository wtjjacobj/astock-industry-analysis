"""行业多维分析v2 - 可视化模块"""
import os
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
import seaborn as sns
from .config import OUTPUT_DIR, TOP_N

# 中文字体
plt.rcParams['font.sans-serif'] = ['PingFang SC', 'Heiti SC', 'Arial Unicode MS', 'SimHei']
plt.rcParams['axes.unicode_minus'] = False

os.makedirs(OUTPUT_DIR, exist_ok=True)


def plot_ranking(df, save=True, show=False):
    """行业综合评分排名条形图"""
    fig, ax = plt.subplots(figsize=(14, 10))

    colors = []
    for score in df['total_score']:
        if score >= 75:
            colors.append('#e74c3c')      # 强势-红
        elif score >= 60:
            colors.append('#e67e22')      # 偏多-橙
        elif score >= 45:
            colors.append('#95a5a6')      # 中性-灰
        elif score >= 30:
            colors.append('#3498db')      # 偏空-蓝
        else:
            colors.append('#2c3e50')      # 回避-深蓝

    industries = df['industry'].values[::-1]
    scores = df['total_score'].values[::-1]
    colors_rev = colors[::-1]

    bars = ax.barh(industries, scores, color=colors_rev, edgecolor='white', linewidth=0.5)

    # 分数标注
    for bar, score in zip(bars, scores):
        ax.text(bar.get_width() + 0.5, bar.get_y() + bar.get_height()/2,
                f'{score:.1f}', va='center', fontsize=9, fontweight='bold')

    ax.set_xlabel('综合评分', fontsize=12)
    ax.set_title('A股申万31行业多维综合评分', fontsize=14, fontweight='bold', pad=15)
    ax.set_xlim(0, 105)
    ax.axvline(x=60, color='orange', linestyle='--', alpha=0.5, label='偏多线(60)')
    ax.axvline(x=45, color='blue', linestyle='--', alpha=0.5, label='偏空线(45)')
    ax.legend(loc='lower right', fontsize=9)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)

    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'industry_ranking.png')
    if save:
        fig.savefig(path, dpi=150, bbox_inches='tight')
    if show:
        plt.show()
    plt.close(fig)
    return path


def plot_heatmap(df_heatmap, title='申万31行业涨跌热力图', filename='industry_heatmap.png', save=True, show=False):
    """行业涨跌热力图 (时间×行业)"""
    if len(df_heatmap) == 0:
        return None

    pivot = df_heatmap.pivot_table(index='date', columns='industry', values='chg_pct', aggfunc='mean')

    # 按最后一日涨跌排序列
    if len(pivot) > 0:
        last_row = pivot.iloc[-1]
        pivot = pivot[last_row.sort_values(ascending=False).index]

    fig, ax = plt.subplots(figsize=(18, 8))
    sns.heatmap(pivot.T, cmap='RdYlGn', center=0, annot=False,
                linewidths=0.3, linecolor='white',
                cbar_kws={'label': '日涨跌幅(%)', 'shrink': 0.8},
                ax=ax)

    ax.set_title(title, fontsize=14, fontweight='bold', pad=15)
    ax.set_xlabel('')
    ax.set_ylabel('')
    ax.set_xticklabels([d[-5:] for d in pivot.index.astype(str)], rotation=45, ha='right', fontsize=8)
    ax.set_yticklabels(ax.get_yticklabels(), fontsize=8)

    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, filename)
    if save:
        fig.savefig(path, dpi=150, bbox_inches='tight')
    if show:
        plt.show()
    plt.close(fig)
    return path


def plot_radar(df, top_n=5, save=True, show=False):
    """TOP行业雷达图 - 5维能力对比"""
    from math import pi

    df_top = df.head(top_n)
    categories = ['动量1日', '动量5日', '龙虎榜', '技术信号', '量价趋势']
    keys = ['s_mom_1d', 's_mom_5d', 's_lhb', 's_tech', 's_vol']

    fig, ax = plt.subplots(figsize=(10, 10), subplot_kw=dict(projection='polar'))

    angles = [n / len(categories) * 2 * pi for n in range(len(categories))]
    angles += angles[:1]

    colors = plt.cm.Set1(np.linspace(0, 1, top_n))

    for idx, (_, row) in enumerate(df_top.iterrows()):
        values = [row.get(k, 50) for k in keys]
        values += values[:1]
        ax.plot(angles, values, 'o-', linewidth=2, label=row['industry'],
                color=colors[idx], markersize=5)
        ax.fill(angles, values, alpha=0.1, color=colors[idx])

    ax.set_xticks(angles[:-1])
    ax.set_xticklabels(categories, fontsize=11)
    ax.set_ylim(0, 100)
    ax.set_title(f'TOP{top_n}行业5维雷达图', fontsize=14, fontweight='bold', pad=20)
    ax.legend(loc='upper right', bbox_to_anchor=(1.3, 1.1), fontsize=10)

    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'industry_radar.png')
    if save:
        fig.savefig(path, dpi=150, bbox_inches='tight')
    if show:
        plt.show()
    plt.close(fig)
    return path


def plot_sector_rotation(df_heatmap, save=True, show=False):
    """板块轮动图 - 行业强弱随时间变化"""
    if len(df_heatmap) == 0:
        return None

    # 每日按涨跌排名，取TOP5和BOTTOM5
    dates = sorted(df_heatmap['date'].unique())
    if len(dates) < 3:
        return None

    fig, ax = plt.subplots(figsize=(16, 8))

    # 按5日累计涨跌着色
    industries = df_heatmap['industry'].unique()
    colors = plt.cm.tab20(np.linspace(0, 1, len(industries)))
    color_map = dict(zip(industries, colors))

    for ind in industries:
        ind_data = df_heatmap[df_heatmap['industry'] == ind].sort_values('date')
        if len(ind_data) < 3:
            continue
        # 5日滚动累计涨跌
        ind_data = ind_data.copy()
        ind_data['cum_5d'] = ind_data['chg_pct'].rolling(5, min_periods=1).sum()
        ax.plot(ind_data['date'], ind_data['cum_5d'],
                label=ind, color=color_map[ind], alpha=0.7, linewidth=1.5)

    ax.axhline(y=0, color='black', linewidth=0.5)
    ax.set_title('行业板块轮动 - 5日累计涨跌趋势', fontsize=14, fontweight='bold', pad=15)
    ax.set_ylabel('5日累计涨跌(%)', fontsize=11)
    ax.legend(loc='upper left', bbox_to_anchor=(1.01, 1), ncol=2, fontsize=8)
    ax.spines['top'].set_visible(False)
    ax.spines['right'].set_visible(False)

    plt.tight_layout()
    path = os.path.join(OUTPUT_DIR, 'sector_rotation.png')
    if save:
        fig.savefig(path, dpi=150, bbox_inches='tight')
    if show:
        plt.show()
    plt.close(fig)
    return path
