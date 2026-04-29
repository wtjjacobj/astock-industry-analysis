"""行业多维分析v2 - 行业龙头识别"""
import pandas as pd
import numpy as np


def identify_leaders(df_all_stocks, top_n=3):
    """
    每个行业识别龙头股 - 基于多维排名：
    1. 成交额(流动性权重最高)
    2. 日涨跌幅(动量)
    3. RSI强度
    4. MACD方向
    """
    if len(df_all_stocks) == 0:
        return pd.DataFrame()

    df = df_all_stocks.copy()

    # 个股综合评分
    df['score_amount'] = df.groupby('industry')['amount'].rank(pct=True) * 30
    df['score_chg'] = df.groupby('industry')['chg_1d'].rank(pct=True) * 30
    df['score_rsi'] = df.groupby('industry')['rsi14'].rank(pct=True) * 20
    df['score_macd'] = df.groupby('industry')['macd_hist'].rank(pct=True) * 20

    df['leader_score'] = (
        df['score_amount'].fillna(0) +
        df['score_chg'].fillna(0) +
        df['score_rsi'].fillna(0) +
        df['score_macd'].fillna(0)
    ).round(1)

    # 每行业取top_n
    leaders = (
        df.groupby('industry', group_keys=False)
        .apply(lambda g: g.nlargest(top_n, 'leader_score'))
        .reset_index(drop=True)
    )

    # 在行业内排名
    leaders['rank_in_industry'] = leaders.groupby('industry').cumcount() + 1

    return leaders


def get_top_industry_leaders(df_all_stocks, industry_scores, n_industries=5, top_n=3):
    """获取评分最高的N个行业的龙头"""
    top_industries = industry_scores.head(n_industries)['industry'].tolist()
    df_top = df_all_stocks[df_all_stocks['industry'].isin(top_industries)]
    return identify_leaders(df_top, top_n=top_n)
