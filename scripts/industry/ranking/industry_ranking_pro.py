#!/usr/bin/env python3
"""行业成交额 & 换手率排名 — Plotly暗色专业版"""
import os, duckdb, pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import plotly.express as px

DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT_DIR = os.path.expanduser('~/Projects/stock/output/industry')
os.makedirs(OUTPUT_DIR, exist_ok=True)

# ── 专业配色 ──
COLORS = {
    'bg': '#0d1117',
    'card': '#161b22',
    'border': '#30363d',
    'text': '#e6edf3',
    'text_sub': '#8b949e',
    'red': '#f85149',
    'orange': '#d29922',
    'yellow': '#e3b341',
    'green': '#3fb950',
    'blue': '#58a6ff',
    'purple': '#bc8cff',
    'cyan': '#39d2c0',
    'gradient_red': ['#f85149', '#da3633', '#b62324', '#8b1a1a', '#6e1010'],
    'gradient_blue': ['#58a6ff', '#388bfd', '#1f6feb', '#1158c7', '#0d419d'],
}

# ── 数据 ──
def get_rankings():
    conn = duckdb.connect(DB_PATH, read_only=True)
    max_date = conn.execute("SELECT MAX(date) FROM stock_daily WHERE turnover IS NOT NULL").fetchone()[0]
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
      AND d.amount IS NOT NULL AND d.outstanding_share IS NOT NULL AND d.outstanding_share > 0
    GROUP BY m.industry_name
    """).fetchdf()
    conn.close()
    df['amount_yi'] = df['total_amount'] / 1e8
    df['cap_yi'] = df['total_float_cap'] / 1e8
    return df, max_date

def _bar_color(rank, total):
    if rank <= 3: return COLORS['red']
    if rank <= 5: return COLORS['orange']
    if rank <= 10: return COLORS['yellow']
    if rank <= 20: return COLORS['blue']
    return COLORS['text_sub']

def _turnover_color(rate):
    if rate > 4: return COLORS['red']
    if rate > 3: return COLORS['orange']
    if rate > 2: return COLORS['yellow']
    if rate > 1.5: return COLORS['green']
    return COLORS['blue']

# ── 图1: 成交额排名 ──
def plot_amount(df, date_str):
    df = df.sort_values('amount_yi', ascending=True).reset_index(drop=True)
    colors = [_bar_color(i+1, len(df)) for i in range(len(df))]
    
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=[f"{r['industry_name']}  ({r['stock_count']}只)" for _, r in df.iterrows()],
        x=df['amount_yi'],
        orientation='h',
        marker_color=colors,
        marker_line_color=COLORS['border'],
        marker_line_width=0.5,
        text=[f"{r['amount_yi']:.0f}亿" for _, r in df.iterrows()],
        textposition='outside',
        textfont=dict(color=COLORS['text'], size=11, family='Arial'),
        hovertemplate='<b>%{y}</b><br>成交额: %{x:.0f}亿元<extra></extra>',
    ))
    
    fig.update_layout(
        title=dict(text=f'📊 申万31行业成交额排名', font=dict(size=22, color=COLORS['text'], family='Arial'),
                   subtitle=dict(text=f'{date_str}  |  单位：亿元', font=dict(size=13, color=COLORS['text_sub']))),
        paper_bgcolor=COLORS['bg'],
        plot_bgcolor=COLORS['bg'],
        font=dict(color=COLORS['text']),
        height=900, width=1200,
        margin=dict(l=160, r=80, t=80, b=40),
        xaxis=dict(
            title='', showgrid=True, gridcolor=COLORS['border'], gridwidth=0.5,
            tickfont=dict(color=COLORS['text_sub']), zeroline=False,
        ),
        yaxis=dict(
            showgrid=False, tickfont=dict(color=COLORS['text'], size=12, family='Arial'),
        ),
        showlegend=False,
    )
    
    # TOP5标注
    for i in range(5):
        fig.add_annotation(
            x=df.iloc[-(i+1)]['amount_yi'], y=df.iloc[-(i+1)]['industry_name'] + f"  ({df.iloc[-(i+1)]['stock_count']}只)",
            text=f'#{i+1}', showarrow=False, font=dict(color=COLORS['red'], size=14, family='Arial Bold'),
            xanchor='left', xshift=60,
        )
    
    path = os.path.join(OUTPUT_DIR, 'industry_amount_ranking.png')
    fig.write_image(path, scale=2)
    print(f"  ✓ 成交额排名: {path}")
    return path

# ── 图2: 换手率排名 ──
def plot_turnover(df, date_str):
    df = df.sort_values('turnover_rate', ascending=True).reset_index(drop=True)
    colors = [_turnover_color(r['turnover_rate']) for _, r in df.iterrows()]
    
    fig = go.Figure()
    fig.add_trace(go.Bar(
        y=[f"{r['industry_name']}  ({r['stock_count']}只)" for _, r in df.iterrows()],
        x=df['turnover_rate'],
        orientation='h',
        marker_color=colors,
        marker_line_color=COLORS['border'],
        marker_line_width=0.5,
        text=[f"{r['turnover_rate']:.2f}%" for _, r in df.iterrows()],
        textposition='outside',
        textfont=dict(color=COLORS['text'], size=11, family='Arial'),
        hovertemplate='<b>%{y}</b><br>换手率: %{x:.2f}%<extra></extra>',
    ))
    
    fig.update_layout(
        title=dict(text='🔥 申万31行业换手率排名（活跃度）', font=dict(size=22, color=COLORS['text'], family='Arial'),
                   subtitle=dict(text=f'{date_str}  |  换手率 = 成交额 / 流通市值 × 100%', font=dict(size=13, color=COLORS['text_sub']))),
        paper_bgcolor=COLORS['bg'],
        plot_bgcolor=COLORS['bg'],
        font=dict(color=COLORS['text']),
        height=900, width=1200,
        margin=dict(l=160, r=80, t=80, b=40),
        xaxis=dict(title='', showgrid=True, gridcolor=COLORS['border'], gridwidth=0.5,
                   tickfont=dict(color=COLORS['text_sub']), zeroline=False, ticksuffix='%'),
        yaxis=dict(showgrid=False, tickfont=dict(color=COLORS['text'], size=12, family='Arial')),
        showlegend=False,
    )
    
    # 活跃度标注
    for i in range(3):
        fig.add_annotation(
            x=df.iloc[-(i+1)]['turnover_rate'], y=df.iloc[-(i+1)]['industry_name'] + f"  ({df.iloc[-(i+1)]['stock_count']}只)",
            text='🔥', showarrow=False, font=dict(size=16), xanchor='left', xshift=50,
        )
    
    path = os.path.join(OUTPUT_DIR, 'industry_turnover_ranking.png')
    fig.write_image(path, scale=2)
    print(f"  ✓ 换手率排名: {path}")
    return path

# ── 图3: 双维度散点图（四象限） ──
def plot_scatter(df, date_str):
    med_a = df['amount_yi'].median()
    med_t = df['turnover_rate'].median()
    
    # 四象限着色
    def quadrant(row):
        if row['amount_yi'] >= med_a and row['turnover_rate'] >= med_t: return '★ 重点关注'
        if row['amount_yi'] < med_a and row['turnover_rate'] >= med_t: return '⚡ 题材炒作'
        if row['amount_yi'] >= med_a and row['turnover_rate'] < med_t: return '🏦 大盘蓝筹'
        return '😴 无人问津'
    
    quad_colors = {'★ 重点关注': COLORS['red'], '⚡ 题材炒作': COLORS['orange'],
                   '🏦 大盘蓝筹': COLORS['blue'], '😴 无人问津': COLORS['text_sub']}
    
    df['quadrant'] = df.apply(quadrant, axis=1)
    
    fig = go.Figure()
    
    for q in ['★ 重点关注', '⚡ 题材炒作', '🏦 大盘蓝筹', '😴 无人问津']:
        subset = df[df['quadrant'] == q]
        if subset.empty: continue
        fig.add_trace(go.Scatter(
            x=subset['amount_yi'], y=subset['turnover_rate'],
            mode='markers+text',
            name=q,
            marker=dict(
                color=quad_colors[q], size=subset['stock_count'] ** 0.6 * 6,
                opacity=0.85, line=dict(color='white', width=1.5),
            ),
            text=subset['industry_name'],
            textposition='top center',
            textfont=dict(color=COLORS['text'], size=10, family='Arial'),
            hovertemplate='<b>%{text}</b><br>成交额: %{x:.0f}亿<br>换手率: %{y:.2f}%<br>股票数: ' + 
                          ' / '.join([str(int(r['stock_count'])) for _, r in subset.iterrows()]) + '<extra></extra>',
            customdata=subset['stock_count'],
        ))
    
    # 象限分割线
    fig.add_hline(y=med_t, line_dash='dash', line_color=COLORS['border'], line_width=1.5, opacity=0.6)
    fig.add_vline(x=med_a, line_dash='dash', line_color=COLORS['border'], line_width=1.5, opacity=0.6)
    
    # 象限标注
    x_max, x_min = df['amount_yi'].max(), df['amount_yi'].min()
    y_max, y_min = df['turnover_rate'].max(), df['turnover_rate'].min()
    pad_x, pad_y = (x_max - x_min) * 0.05, (y_max - y_min) * 0.05
    
    annotations = [
        dict(x=x_max*0.95, y=y_max*0.95, text='大量 + 活跃<br><b>★ 重点关注</b>', 
             font=dict(color=COLORS['red'], size=13, family='Arial'), xanchor='right', yanchor='top'),
        dict(x=x_min*1.1, y=y_max*0.95, text='小量 + 活跃<br><b>⚡ 题材炒作</b>',
             font=dict(color=COLORS['orange'], size=13, family='Arial'), xanchor='left', yanchor='top'),
        dict(x=x_max*0.95, y=y_min*1.02, text='大量 + 冷门<br><b>🏦 大盘蓝筹</b>',
             font=dict(color=COLORS['blue'], size=13, family='Arial'), xanchor='right', yanchor='bottom'),
        dict(x=x_min*1.1, y=y_min*1.02, text='小量 + 冷门<br><b>😴 无人问津</b>',
             font=dict(color=COLORS['text_sub'], size=13, family='Arial'), xanchor='left', yanchor='bottom'),
    ]
    
    fig.update_layout(
        title=dict(text='🎯 行业资金规模 vs 活跃度（四象限分析）', font=dict(size=22, color=COLORS['text'], family='Arial'),
                   subtitle=dict(text=f'{date_str}  |  气泡大小 = 行业股票数量', font=dict(size=13, color=COLORS['text_sub']))),
        paper_bgcolor=COLORS['bg'],
        plot_bgcolor=COLORS['bg'],
        font=dict(color=COLORS['text']),
        height=800, width=1200,
        margin=dict(l=80, r=40, t=80, b=60),
        xaxis=dict(title=dict(text='成交额（亿元）', font=dict(size=14, color=COLORS['text'])),
                   showgrid=True, gridcolor=COLORS['border'], gridwidth=0.5,
                   tickfont=dict(color=COLORS['text_sub']), zeroline=False),
        yaxis=dict(title=dict(text='换手率（%）= 成交额 / 流通市值', font=dict(size=14, color=COLORS['text'])),
                   showgrid=True, gridcolor=COLORS['border'], gridwidth=0.5,
                   tickfont=dict(color=COLORS['text_sub']), zeroline=False, ticksuffix='%'),
        legend=dict(
            bgcolor=COLORS['card'], bordercolor=COLORS['border'], borderwidth=1,
            font=dict(color=COLORS['text'], size=12, family='Arial'),
            x=0.01, y=0.01, xanchor='left', yanchor='bottom',
        ),
        annotations=annotations,
    )
    
    path = os.path.join(OUTPUT_DIR, 'industry_amount_vs_turnover.png')
    fig.write_image(path, scale=2)
    print(f"  ✓ 四象限散点图: {path}")
    return path

# ── 图4: 双维度对照表 ──
def plot_combined_table(df, date_str):
    """成交额排名 vs 换手率排名 对照表"""
    df_a = df.sort_values('amount_yi', ascending=False).reset_index(drop=True)
    df_a['amt_rank'] = df_a.index + 1
    df_t = df.sort_values('turnover_rate', ascending=False).reset_index(drop=True)
    df_t['turnover_rank'] = df_t.index + 1
    
    merged = df_a[['industry_name', 'amt_rank', 'amount_yi', 'turnover_rate']].merge(
        df_t[['industry_name', 'turnover_rank']], on='industry_name'
    ).sort_values('amt_rank')
    
    fig = make_subplots(rows=1, cols=2, horizontal_spacing=0.02)
    
    # 左: 成交额
    colors_a = [COLORS['red'] if i < 3 else COLORS['orange'] if i < 5 else COLORS['blue'] if i < 10 else COLORS['text_sub'] 
                for i in merged['amt_rank']]
    fig.add_trace(go.Bar(
        y=merged['industry_name'], x=merged['amount_yi'], orientation='h',
        marker_color=colors_a, name='成交额',
        text=[f"#{r['amt_rank']}  {r['amount_yi']:.0f}亿" for _, r in merged.iterrows()],
        textposition='outside', textfont=dict(color=COLORS['text'], size=9),
    ), row=1, col=1)
    
    # 右: 换手率
    colors_t = [COLORS['red'] if r['turnover_rank'] <= 3 else COLORS['orange'] if r['turnover_rank'] <= 5 else COLORS['blue'] if r['turnover_rank'] <= 10 else COLORS['text_sub']
                for _, r in merged.iterrows()]
    fig.add_trace(go.Bar(
        y=merged['industry_name'], x=merged['turnover_rate'], orientation='h',
        marker_color=colors_t, name='换手率',
        text=[f"#{r['turnover_rank']}  {r['turnover_rate']:.2f}%" for _, r in merged.iterrows()],
        textposition='outside', textfont=dict(color=COLORS['text'], size=9),
    ), row=1, col=2)
    
    fig.update_layout(
        title=dict(text='📊 成交额排名 ← → 换手率排名 对照', font=dict(size=20, color=COLORS['text']),
                   subtitle=dict(text=f'{date_str}', font=dict(size=13, color=COLORS['text_sub']))),
        paper_bgcolor=COLORS['bg'], plot_bgcolor=COLORS['bg'],
        font=dict(color=COLORS['text']), height=1000, width=1600,
        showlegend=False, barmode='group',
        margin=dict(l=120, r=120, t=80, b=40),
    )
    fig.update_xaxes(showgrid=True, gridcolor=COLORS['border'], row=1, col=1)
    fig.update_xaxes(showgrid=True, gridcolor=COLORS['border'], ticksuffix='%', row=1, col=2)
    fig.update_yaxes(showgrid=False, tickfont=dict(size=11, color=COLORS['text']), row=1, col=1)
    fig.update_yaxes(showgrid=False, visible=False, row=1, col=2)
    
    path = os.path.join(OUTPUT_DIR, 'industry_dual_ranking.png')
    fig.write_image(path, scale=2)
    print(f"  ✓ 双维度对照表: {path}")
    return path

def main():
    df, max_date = get_rankings()
    
    print(f"数据日期: {max_date}, 行业数: {len(df)}")
    print(f"\n生成专业级图表...")
    plot_amount(df, max_date)
    plot_turnover(df, max_date)
    plot_scatter(df, max_date)
    plot_combined_table(df, max_date)
    print(f"\n✅ 4张图表全部生成完成！")

if __name__ == "__main__":
    main()
