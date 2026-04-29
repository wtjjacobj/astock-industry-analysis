"""行业多维分析v2 - 持仓行业健康度分析
从transactions表计算当前持仓，按行业聚合，
用5维评分体系给每个持仓行业打健康度分。
"""
import duckdb
import pandas as pd
import numpy as np
from .config import DB_PATH, OUTPUT_DIR
from .data_fetcher import get_conn, get_trade_dates
from .scorer import pct_score, compute_tech_score
import os

os.makedirs(OUTPUT_DIR, exist_ok=True)


def get_current_holdings(conn):
    """从transactions表推算当前持仓(买入-卖出)"""
    return conn.execute("""
        WITH buys AS (
            SELECT code, name, SUM(qty) as buy_qty, SUM(amount) as buy_amount
            FROM transactions WHERE side = 'buy'
            GROUP BY code, name
        ),
        sells AS (
            SELECT code, SUM(qty) as sell_qty, SUM(amount) as sell_amount
            FROM transactions WHERE side = 'sell'
            GROUP BY code
        )
        SELECT b.code, b.name,
               b.buy_qty - COALESCE(s.sell_qty, 0) as qty,
               b.buy_amount - COALESCE(s.sell_amount, 0) as total_cost
        FROM buys b
        LEFT JOIN sells s ON b.code = s.code
        WHERE b.buy_qty - COALESCE(s.sell_qty, 0) > 0
    """).fetchdf()


def analyze_portfolio_health():
    """主入口：持仓行业健康度分析"""
    conn = get_conn(read_only=True)

    # 1. 当前持仓
    holdings = get_current_holdings(conn)
    if len(holdings) == 0:
        print("无持仓记录")
        conn.close()
        return None

    print(f"持仓股数: {len(holdings)}")

    # 2. JOIN行业映射
    holdings_with_industry = conn.execute("""
        SELECT h.code, h.name, h.qty, h.total_cost,
               COALESCE(m.industry_name, '未分类') as industry
        FROM (SELECT 'holdings' as dummy) dummy
        LEFT JOIN LATERAL (
            SELECT code, name, qty, total_cost
            FROM (VALUES {}) AS t(code, name, qty, total_cost)
        ) h ON true
        LEFT JOIN stock_industry_map m ON h.code = m.code
    """.format(
        ', '.join([
            f"('{r['code']}', '{r['name']}', {r['qty']}, {r['total_cost']:.2f})"
            for _, r in holdings.iterrows()
        ])
    ) if len(holdings) < 100 else """
        SELECT h.code, h.name, h.qty, h.total_cost,
               COALESCE(m.industry_name, '未分类') as industry
        FROM (VALUES {}) AS t(code, name, qty, total_cost) h
        LEFT JOIN stock_industry_map m ON h.code = m.code
    """.format(
        ', '.join([
            f"('{r['code']}', '{r['name']}', {r['qty']}, {r['total_cost']:.2f})"
            for _, r in holdings.iterrows()
        ])
    )).fetchdf() if len(holdings) > 0 else pd.DataFrame()

    # Simpler approach: merge in pandas
    industry_map = conn.execute("""
        SELECT code, industry_name FROM stock_industry_map
    """).fetchdf()

    holdings = holdings.merge(industry_map, on='code', how='left')
    holdings['industry'] = holdings['industry_name'].fillna('未分类')
    holdings.drop(columns=['industry_name'], inplace=True)

    print(f"映射行业: {holdings['industry'].nunique()}个")

    # 3. 按行业聚合持仓
    industry_portfolio = holdings.groupby('industry').agg(
        stock_count=('code', 'count'),
        total_cost=('total_cost', 'sum'),
        avg_cost=('total_cost', 'mean'),
        codes=('code', list),
        names=('name', list),
    ).reset_index()
    industry_portfolio = industry_portfolio.sort_values('total_cost', ascending=False)

    # 4. 获取交易日
    dates = get_trade_dates(conn, 30)
    latest = dates[0]
    prev_date = dates[min(1, len(dates)-1)]
    date_5d = dates[min(4, len(dates)-1)]

    # 5. 对每个持仓行业算5维评分
    portfolio_industries = holdings['industry'].unique().tolist()
    portfolio_industries = [i for i in portfolio_industries if i != '未分类']

    if not portfolio_industries:
        print("无行业映射的持仓")
        conn.close()
        return None

    # 动量(只看持仓行业)
    industry_list = "', '".join(portfolio_industries)
    df_mom = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, m.weight, d.code, d.close, d.amount
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{latest}' AND m.industry_name IN ('{industry_list}')
        ),
        prev AS (
            SELECT d.code, d.close as c_prev
            FROM stock_daily d WHERE d.date = '{prev_date}'
        ),
        d5 AS (
            SELECT d.code, d.close as c_5d
            FROM stock_daily d WHERE d.date = '{date_5d}'
        )
        SELECT
            c.ind as industry, COUNT(*) as stock_count,
            SUM(c.weight * (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100)
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL AND p.c_prev != 0 THEN c.weight ELSE 0 END), 0) as chg_1d,
            SUM(c.weight * (c.close - d5.c_5d) / NULLIF(d5.c_5d, 0) * 100)
                / NULLIF(SUM(CASE WHEN d5.c_5d IS NOT NULL AND d5.c_5d != 0 THEN c.weight ELSE 0 END), 0) as chg_5d,
            SUM(c.amount) as amount_now,
            SUM(CASE WHEN c.close > p.c_prev THEN c.weight ELSE 0 END)
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL THEN c.weight ELSE 0 END), 0) * 100 as advance_pct
        FROM cur c LEFT JOIN prev p ON c.code = p.code LEFT JOIN d5 ON c.code = d5.code
        GROUP BY c.ind HAVING COUNT(*) >= 1
    """).fetchdf()

    # 龙虎榜
    df_lhb = conn.execute(f"""
        SELECT m.industry_name as industry, SUM(l.net_buy) as lhb_net_buy, COUNT(*) as lhb_count
        FROM lhb l JOIN stock_industry_map m ON l.code = m.code
        WHERE l.date >= '{date_5d}' AND m.industry_name IN ('{industry_list}')
        GROUP BY m.industry_name
    """).fetchdf()

    # 技术信号
    df_tech = conn.execute(f"""
        SELECT m.industry_name as industry,
               SUM(m.weight * t.rsi14) / NULLIF(SUM(CASE WHEN t.rsi14 IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_rsi,
               SUM(m.weight * t.macd_hist) / NULLIF(SUM(CASE WHEN t.macd_hist IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_macd_hist,
               SUM(m.weight * CASE WHEN t.boll_upper > t.boll_lower
                    THEN (d.close - t.boll_lower) / (t.boll_upper - t.boll_lower) * 100 ELSE 50 END)
                    / NULLIF(SUM(m.weight), 0) as avg_boll_pos,
               SUM(m.weight * t.kdj_k) / NULLIF(SUM(CASE WHEN t.kdj_k IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_kdj_k
        FROM stock_technical t
        JOIN stock_daily d ON t.code = d.code AND t.date = d.date
        JOIN stock_industry_map m ON t.code = m.code
        WHERE t.date = '{latest}' AND m.industry_name IN ('{industry_list}')
        GROUP BY m.industry_name
    """).fetchdf()

    # 量价趋势
    df_vol = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, SUM(d.amount) as amt_total
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{latest}' AND m.industry_name IN ('{industry_list}')
            GROUP BY m.industry_name
        ),
        d5 AS (
            SELECT m.industry_name as ind, SUM(d.amount) as amt_total
            FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date = '{date_5d}' AND m.industry_name IN ('{industry_list}')
            GROUP BY m.industry_name
        )
        SELECT c.ind as industry,
               (c.amt_total - COALESCE(a5.amt_total, c.amt_total))
                   / NULLIF(a5.amt_total, 0) * 100 as amt_vs_5d
        FROM cur c LEFT JOIN d5 a5 ON c.ind = a5.ind
    """).fetchdf()

    conn.close()

    # 6. 评分(和scorer.score_all一致)
    df = df_mom.copy()
    df = df.merge(df_lhb, on='industry', how='left')
    for c in ['lhb_stocks', 'lhb_count']:
        if c in df.columns:
            df[c] = df[c].fillna(0).astype(int)
    if 'lhb_net_buy' in df.columns:
        df['lhb_net_buy'] = df['lhb_net_buy'].fillna(0)

    if len(df_tech) > 0:
        df = df.merge(df_tech, on='industry', how='left')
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

    df = df.merge(df_vol, on='industry', how='left')

    for score_col, data_col in [
        ('s_mom_1d', 'chg_1d'), ('s_mom_5d', 'chg_5d'),
        ('s_amount', 'amount_now'), ('s_advance', 'advance_pct'),
        ('s_lhb', 'lhb_net_buy'), ('s_vol', 'amt_vs_5d'),
    ]:
        if data_col in df.columns:
            df[score_col] = pct_score(df[data_col])
        else:
            df[score_col] = 50.0

    df['s_tech'] = df['tech_score']

    from .config import WEIGHTS
    df['total_score'] = sum(
        df[col] * w for col, w in WEIGHTS.items() if col in df.columns
    ).round(1)

    df['rating'] = pd.cut(
        df['total_score'], bins=[0, 30, 45, 60, 75, 100],
        labels=['回避', '偏空', '中性', '偏多', '强势']
    )
    df = df.sort_values('total_score', ascending=False).reset_index(drop=True)

    # 7. Merge持仓信息
    df = df.merge(
        industry_portfolio[['industry', 'stock_count', 'total_cost', 'codes', 'names']],
        on='industry', how='left', suffixes=('', '_port')
    )

    return df, holdings, latest


def print_portfolio_health(df_health):
    """打印持仓行业健康度"""
    if df_health is None:
        return

    df, holdings, latest = df_health

    print(f"\n{'='*70}")
    print(f"  持仓行业健康度 | {latest}")
    print(f"  共{len(df)}个持仓行业")
    print(f"{'='*70}")

    header = f"{'#':>3} {'行业':8} {'评分':>5} {'评级':4} {'5日%':>7} {'RSI':>5} {'持仓股':>6} {'成本(万)':>9}"
    print(header)
    print("-" * 70)

    for rank, (_, row) in enumerate(df.iterrows(), 1):
        chg = row.get('chg_5d', 0)
        rsi = row.get('avg_rsi', 0)
        cost = row.get('total_cost', 0) / 1e4
        stocks = row.get('stock_count_port', row.get('stock_count', 0))

        def fmt(val, f='{:.1f}'):
            if pd.isna(val): return '-'
            return f.format(val)

        rating = str(row['rating']) if pd.notna(row['rating']) else '-'
        print(f"{rank:>3} {row['industry']:8} {row['total_score']:>5.1f} "
              f"{rating:4} {fmt(chg, '{:+.2f}'):>7} {fmt(rsi):>5} "
              f"{int(stocks):>6} {fmt(cost, '{:.1f}'):>9}")

    # 详细：每只持仓股在行业中的位置
    print(f"\n--- 持仓股详情 ---")
    for _, row in df.iterrows():
        ind = row['industry']
        names_list = row.get('names', [])
        codes_list = row.get('codes', [])
        if isinstance(names_list, list) and len(names_list) > 0:
            stocks_str = ', '.join([f"{n}" for n, c in zip(names_list, codes_list)])
            rating = str(row['rating']) if pd.notna(row['rating']) else '-'
            print(f"  {ind}({row['total_score']:.0f}分{rating}): {stocks_str}")

    # 风险提示
    risk = df[df['total_score'] < 40]
    if len(risk) > 0:
        print(f"\n⚠️ 低分行业(< 40分):")
        for _, row in risk.iterrows():
            rating = str(row['rating']) if pd.notna(row['rating']) else '-'
            print(f"  {row['industry']}: {row['total_score']:.1f}({rating}) — 考虑减仓或止损")

    # 集中度提示
    total_cost_all = df['total_cost'].sum()
    for _, row in df.iterrows():
        pct = row['total_cost'] / total_cost_all * 100 if total_cost_all > 0 else 0
        if pct > 30:
            print(f"⚠️ {row['industry']} 集中度{pct:.1f}% > 30% — 分散风险")


def save_portfolio_report(df_health):
    """保存持仓健康度报告"""
    if df_health is None:
        return None

    df, holdings, latest = df_health
    lines = [f"# 持仓行业健康度报告", f"**日期**: {latest}", ""]

    total_cost = df['total_cost'].sum()

    for _, row in df.iterrows():
        rating = str(row['rating']) if pd.notna(row['rating']) else '-'
        pct = row['total_cost'] / total_cost * 100 if total_cost > 0 else 0
        chg = row.get('chg_5d', 0)
        lines.append(
            f"### {row['industry']} ({row['total_score']:.1f}分 {rating})"
        )
        lines.append(f"- 持仓占比: {pct:.1f}%")
        lines.append(f"- 5日涨跌: {chg:+.2f}%")
        lines.append(f"- RSI: {row.get('avg_rsi', 0):.1f}")

        names_list = row.get('names', [])
        codes_list = row.get('codes', [])
        if isinstance(names_list, list) and len(names_list) > 0:
            lines.append(f"- 持仓股: {', '.join(names_list)}")
        lines.append("")

    path = os.path.join(OUTPUT_DIR, f'portfolio_health_{latest}.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print(f"  ✓ 报告: {path}")
    return path


if __name__ == '__main__':
    result = analyze_portfolio_health()
    if result:
        print_portfolio_health(result)
        save_portfolio_report(result)
