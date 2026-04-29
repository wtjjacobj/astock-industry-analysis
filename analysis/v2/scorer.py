"""行业多维分析v2 - 评分引擎"""
import pandas as pd
import numpy as np
from .config import WEIGHTS


def pct_score(series, higher_better=True):
    """百分位评分 (0-100)"""
    rank = series.rank(pct=True, na_option='bottom')
    if not higher_better:
        rank = 1 - rank
    return (rank * 100).round(1)


def compute_tech_score(avg_rsi, avg_macd_hist, avg_boll_pos, avg_kdj_k=None):
    """技术信号综合评分 (基准50，范围0-100)"""
    score = 50

    # RSI
    if pd.notna(avg_rsi):
        if 50 <= avg_rsi <= 70:
            score += 10 + (avg_rsi - 50) / 20 * 10
        elif avg_rsi > 70:
            score -= 10
        elif 30 <= avg_rsi < 50:
            score += 5
        else:
            score += 15

    # MACD histogram
    if pd.notna(avg_macd_hist):
        if avg_macd_hist > 0:
            score += 10
        else:
            score -= 5

    # BOLL位置
    if pd.notna(avg_boll_pos):
        if 50 <= avg_boll_pos <= 80:
            score += 10
        elif avg_boll_pos > 80:
            score -= 10
        elif avg_boll_pos < 20:
            score += 5

    # KDJ (bonus)
    if avg_kdj_k is not None and pd.notna(avg_kdj_k):
        if 50 <= avg_kdj_k <= 80:
            score += 5
        elif avg_kdj_k > 80:
            score -= 5

    return min(max(score, 0), 100)


def score_all(df_momentum, df_lhb, df_tech, df_vol):
    """合并所有维度，计算综合评分"""
    df = df_momentum.copy()

    # Merge龙虎榜
    df = df.merge(df_lhb, on='industry', how='left')
    for c in ['lhb_stocks', 'lhb_count']:
        if c in df.columns:
            df[c] = df[c].fillna(0).astype(int)
    if 'lhb_net_buy' in df.columns:
        df['lhb_net_buy'] = df['lhb_net_buy'].fillna(0)

    # Merge技术
    tech_cols = ['industry', 'avg_rsi', 'avg_macd_hist', 'avg_boll_pos',
                 'avg_kdj_k', 'macd_direction']
    if len(df_tech) > 0:
        available = [c for c in tech_cols if c in df_tech.columns]
        df = df.merge(df_tech[available], on='industry', how='left')

    # 计算技术评分
    if 'avg_rsi' in df.columns:
        df['tech_score'] = df.apply(
            lambda r: compute_tech_score(
                r.get('avg_rsi'), r.get('avg_macd_hist'),
                r.get('avg_boll_pos'), r.get('avg_kdj_k')
            ), axis=1
        )
    else:
        df['tech_score'] = 50
    df['tech_score'] = df['tech_score'].fillna(50)

    # Merge量价
    df = df.merge(df_vol, on='industry', how='left')

    # 百分位评分（容错：列不存在则跳过）
    for score_col, data_col in [
        ('s_mom_1d', 'chg_1d'), ('s_mom_5d', 'chg_5d'), ('s_mom_20d', 'chg_20d'),
        ('s_amount', 'amount_now'), ('s_turnover', 'turnover_wavg'), ('s_advance', 'advance_pct'),
        ('s_lhb', 'lhb_net_buy'), ('s_vol', 'amt_vs_5d'),
    ]:
        if data_col in df.columns:
            df[score_col] = pct_score(df[data_col])
        else:
            df[score_col] = 50.0  # 默认中位分

    df['s_tech'] = df['tech_score']

    # 综合加权
    df['total_score'] = sum(
        df[col] * w for col, w in WEIGHTS.items() if col in df.columns
    ).round(1)

    # 评级
    df['rating'] = pd.cut(
        df['total_score'], bins=[0, 30, 45, 60, 75, 100],
        labels=['回避', '偏空', '中性', '偏多', '强势']
    )

    df = df.sort_values('total_score', ascending=False).reset_index(drop=True)
    df.index = df.index + 1  # 排名从1开始
    df.index.name = 'rank'
    return df
