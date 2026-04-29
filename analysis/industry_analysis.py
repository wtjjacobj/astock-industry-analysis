#!/usr/bin/env python3
"""
A股行业多维分析 v2
统用申万25行业体系，数据全部来自 stock_daily + stock_industry_map
维度:
  D1 行业动量(1d/5d/20d) 30%
  D2 成交活跃度 15%
  D3 龙虎榜游资热度 20%
  D4 行业技术信号(RSI/MACD/布林) 20%
  D5 量价趋势(成交额变化率) 15%
"""
import duckdb
import pandas as pd
import numpy as np
from datetime import datetime
import os

DB = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')

def get_trade_dates(conn, n=30):
    rows = conn.execute(f"""
        SELECT DISTINCT date FROM stock_daily ORDER BY date DESC LIMIT {n}
    """).fetchall()
    return [r[0] for r in rows]

def compute_industry_signals(conn, latest, date_5d, date_20d):
    """
    对每个申万行业，聚合成分股的stock_daily数据，
    计算行业级技术指标(等权平均RSI/MACD/布林位置)
    """
    # 取所有成分股的技术指标
    df = conn.execute(f"""
        SELECT m.industry_name, t.rsi14, t.macd_hist,
               t.boll_upper, t.boll_middle, t.boll_lower,
               d.close, d.amount
        FROM stock_technical t
        JOIN stock_daily d ON t.code = d.code AND t.date = d.date
        JOIN stock_industry_map m ON t.code = m.code
        WHERE t.date = '{latest}'
    """).fetchdf()

    if len(df) == 0:
        return pd.DataFrame()

    # 计算布林带位置: (close - lower) / (upper - lower) * 100
    boll_range = df['boll_upper'] - df['boll_lower']
    df['boll_pos'] = np.where(
        boll_range > 0,
        (df['close'] - df['boll_lower']) / boll_range * 100,
        50.0
    )

    # 行业内等权平均技术指标
    result = df.groupby('industry_name').agg(
        stock_count=('close', 'count'),
        avg_close=('close', 'mean'),
        avg_rsi=('rsi14', 'mean'),
        avg_macd_hist=('macd_hist', 'mean'),
        avg_boll_pos=('boll_pos', 'mean'),
        total_amount=('amount', 'sum'),
    ).reset_index()

    # 技术信号评分
    def tech_score(row):
        score = 50
        rsi = row['avg_rsi']
        macd = row['avg_macd_hist']
        boll = row['avg_boll_pos']

        if pd.notna(rsi):
            if 50 <= rsi <= 70: score += 10 + (rsi - 50) / 20 * 10
            elif rsi > 70: score -= 10
            elif 30 <= rsi < 50: score += 5
            else: score += 15

        if pd.notna(macd):
            if macd > 0: score += 10
            else: score -= 5

        if pd.notna(boll):
            if 50 <= boll <= 80: score += 10
            elif boll > 80: score -= 10
            elif boll < 20: score += 5

        return min(max(score, 0), 100)

    result['tech_score'] = result.apply(tech_score, axis=1)
    return result.rename(columns={'industry_name': 'industry'})

def run_analysis():
    conn = duckdb.connect(DB, read_only=True)
    dates = get_trade_dates(conn, 30)
    latest = dates[0]
    date_5d = dates[min(4, len(dates)-1)]
    date_20d = dates[min(19, len(dates)-1)]
    prev_date = dates[min(1, len(dates)-1)]

    print(f"分析日期: {latest} (前日: {prev_date}, 5日前: {date_5d}, 20日前: {date_20d})")
    print(f"行业体系: 申万一级行业 (stock_industry_map)")
    print("=" * 110)

    # ============================
    # D1: 行业动量 (1d/5d/20d涨跌幅)
    # 通过 stock_daily JOIN stock_industry_map 聚合
    # ============================
    print("\n[D1] 行业动量")

    df_momentum = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, d.code, d.close, d.amount
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{latest}'
        ),
        prev AS (
            SELECT d.code, d.close as c_prev
            FROM stock_daily d WHERE d.date = '{prev_date}'
        ),
        d5 AS (
            SELECT d.code, d.close as c_5d
            FROM stock_daily d WHERE d.date = '{date_5d}'
        ),
        d20 AS (
            SELECT d.code, d.close as c_20d
            FROM stock_daily d WHERE d.date = '{date_20d}'
        )
        SELECT
            c.ind as industry,
            COUNT(*) as stock_count,
            AVG((c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100) as chg_1d,
            AVG((c.close - d5.c_5d) / NULLIF(d5.c_5d, 0) * 100) as chg_5d,
            AVG((c.close - d20.c_20d) / NULLIF(d20.c_20d, 0) * 100) as chg_20d,
            SUM(c.amount) as amount_now,
            SUM(CASE WHEN c.close > p.c_prev THEN 1 ELSE 0 END) * 100.0 / COUNT(*) as advance_pct
        FROM cur c
        LEFT JOIN prev p ON c.code = p.code
        LEFT JOIN d5 ON c.code = d5.code
        LEFT JOIN d20 ON c.code = d20.code
        GROUP BY c.ind
        HAVING COUNT(*) >= 3
        ORDER BY chg_5d DESC
    """).fetchdf()

    print(f"  有效行业: {len(df_momentum)}个")

    # ============================
    # D3: 龙虎榜 (近5日)
    # ============================
    print("\n[D3] 龙虎榜游资热度")

    df_lhb = conn.execute(f"""
        SELECT m.industry_name as industry,
               COUNT(DISTINCT l.code) as lhb_stocks,
               SUM(l.net_buy) as lhb_net_buy,
               SUM(l.buy_amount) as lhb_buy,
               COUNT(*) as lhb_count
        FROM lhb l
        JOIN stock_industry_map m ON l.code = m.code
        WHERE l.date >= '{date_5d}'
        GROUP BY m.industry_name
    """).fetchdf()
    print(f"  覆盖 {len(df_lhb)} 个行业")

    # ============================
    # D4+D2+D5: 技术信号 / 成交 / 量价
    # ============================
    print("\n[D4] 行业技术信号 (RSI/MACD/BOLL)")

    df_tech = compute_industry_signals(conn, latest, date_5d, date_20d)
    print(f"  覆盖 {len(df_tech)} 个行业")

    # D5: 量价趋势
    df_amt_trend = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, AVG(d.amount) as amt_avg_now
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{latest}' GROUP BY m.industry_name
        ),
        d5 AS (
            SELECT m.industry_name as ind, AVG(d.amount) as amt_avg_5d
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{date_5d}' GROUP BY m.industry_name
        ),
        d20 AS (
            SELECT m.industry_name as ind, AVG(d.amount) as amt_avg_20d
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{date_20d}' GROUP BY m.industry_name
        )
        SELECT c.ind as industry,
               (c.amt_avg_now - COALESCE(a5.amt_avg_5d, c.amt_avg_now)) / NULLIF(a5.amt_avg_5d, 0) * 100 as amt_vs_5d,
               (c.amt_avg_now - COALESCE(a20.amt_avg_20d, c.amt_avg_now)) / NULLIF(a20.amt_avg_20d, 0) * 100 as amt_vs_20d
        FROM cur c
        LEFT JOIN d5 a5 ON c.ind = a5.ind
        LEFT JOIN d20 a20 ON c.ind = a20.ind
    """).fetchdf()

    # ============================
    # 合并 & 评分
    # ============================
    df = df_momentum.copy()

    # merge 龙虎榜
    df = df.merge(df_lhb, on='industry', how='left')
    for c in ['lhb_stocks','lhb_count']:
        df[c] = df[c].fillna(0).astype(int)
    df['lhb_net_buy'] = df['lhb_net_buy'].fillna(0)

    # merge 技术
    if len(df_tech) > 0:
        df = df.merge(
            df_tech[['industry','avg_rsi','avg_macd_hist','avg_boll_pos','tech_score']],
            on='industry', how='left'
        )
    else:
        df['avg_rsi'] = np.nan; df['avg_macd_hist'] = np.nan
        df['avg_boll_pos'] = np.nan; df['tech_score'] = 50
    df['tech_score'] = df['tech_score'].fillna(50)

    # merge 量价
    df = df.merge(df_amt_trend, on='industry', how='left')

    # 百分位评分
    def pct_score(series, higher_better=True):
        rank = series.rank(pct=True, na_option='bottom')
        if not higher_better: rank = 1 - rank
        return (rank * 100).round(1)

    df['s_mom_1d']  = pct_score(df['chg_1d'])
    df['s_mom_5d']  = pct_score(df['chg_5d'])
    df['s_mom_20d'] = pct_score(df['chg_20d'])
    df['s_amount']  = pct_score(df['amount_now'])
    df['s_advance'] = pct_score(df['advance_pct'])
    df['s_lhb']     = pct_score(df['lhb_net_buy'])
    df['s_tech']    = df['tech_score']
    df['s_vol']     = pct_score(df['amt_vs_5d'])

    weights = {
        's_mom_1d':  0.10,
        's_mom_5d':  0.15,
        's_mom_20d': 0.05,
        's_amount':  0.08,
        's_advance': 0.07,
        's_lhb':     0.20,
        's_tech':    0.20,
        's_vol':     0.15,
    }

    df['total_score'] = sum(df[col] * w for col, w in weights.items()).round(1)
    df = df.sort_values('total_score', ascending=False)

    # ============================
    # 输出
    # ============================
    def fmt(val, fmt_str):
        if pd.isna(val): return '-'
        return fmt_str.format(val)

    print(f"\n{'排名':>4} {'行业':8} {'综合':>5} {'1日%':>7} {'5日%':>7} {'20日%':>7}"
          f" {'上涨%':>5} {'成交(亿)':>9} {'龙虎净买(万)':>11} {'RSI':>5} {'MACD':>7} {'BOLL':>5} {'量vs5d':>8}")
    print("-" * 115)

    for i, (_, row) in enumerate(df.head(25).iterrows()):
        print(f"{i+1:>4} {row['industry']:8} {row['total_score']:>5.1f}"
              f" {fmt(row['chg_1d'],'{:+.2f}'):>7}"
              f" {fmt(row['chg_5d'],'{:+.2f}'):>7}"
              f" {fmt(row['chg_20d'],'{:+.2f}'):>7}"
              f" {fmt(row['advance_pct'],'{:.1f}'):>5}"
              f" {row['amount_now']/1e8:>9.1f}"
              f" {row['lhb_net_buy']/1e4:>11.0f}"
              f" {fmt(row['avg_rsi'],'{:.1f}'):>5}"
              f" {fmt(row['avg_macd_hist'],'{:.2f}'):>7}"
              f" {fmt(row['avg_boll_pos'],'{:.1f}'):>5}"
              f" {fmt(row['amt_vs_5d'],'{:+.1f}'):>8}")

    print(f"\n--- 后10名 ---")
    for i, (_, row) in enumerate(df.tail(10).iterrows()):
        rank = len(df) - 9 + i
        print(f"{rank:>4} {row['industry']:8} {row['total_score']:>5.1f}"
              f" {fmt(row['chg_1d'],'{:+.2f}'):>7}"
              f" {fmt(row['chg_5d'],'{:+.2f}'):>7}"
              f" {fmt(row['chg_20d'],'{:+.2f}'):>7}"
              f" {fmt(row['advance_pct'],'{:.1f}'):>5}"
              f" {row['amount_now']/1e8:>9.1f}"
              f" {row['lhb_net_buy']/1e4:>11.0f}"
              f" {fmt(row['avg_rsi'],'{:.1f}'):>5}"
              f" {fmt(row['avg_macd_hist'],'{:.2f}'):>7}"
              f" {fmt(row['avg_boll_pos'],'{:.1f}'):>5}"
              f" {fmt(row['amt_vs_5d'],'{:+.1f}'):>8}")

    conn.close()
    return df

if __name__ == '__main__':
    df = run_analysis()
