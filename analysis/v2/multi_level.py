"""行业多维分析v2 - 多级下钻数据层(市值加权版)"""
import duckdb
import pandas as pd
import numpy as np
from .config import DB_PATH


def get_conn(read_only=True):
    return duckdb.connect(DB_PATH, read_only=read_only)


def get_trade_dates(conn, n=30):
    rows = conn.execute(f"""
        SELECT DISTINCT date FROM stock_daily ORDER BY date DESC LIMIT {n}
    """).fetchall()
    return [r[0] for r in rows]


def get_industry_map_table(level=1):
    if level == 1:
        return 'stock_industry_map'
    return f'stock_industry_l{level}_map'


def get_level_industries(conn, level=1, parent=None):
    table = get_industry_map_table(level)
    if parent:
        return conn.execute(f"""
            SELECT DISTINCT industry_code, industry_name, parent_industry
            FROM {table}
            WHERE parent_industry = '{parent}'
            ORDER BY industry_name
        """).fetchdf()
    else:
        return conn.execute(f"""
            SELECT DISTINCT industry_code, industry_name,
                   {f"parent_industry," if level > 1 else ""}
                   COUNT(*) as stock_count
            FROM {table}
            GROUP BY industry_code, industry_name, {f"parent_industry," if level > 1 else ""}
            HAVING COUNT(*) >= 3
            ORDER BY stock_count DESC
        """).fetchdf()


def multi_level_analysis(conn, level=1, parent=None, latest=None, prev_date=None, date_5d=None):
    """通用多级分析 - 市值加权"""
    table = get_industry_map_table(level)
    if latest is None:
        dates = get_trade_dates(conn, 10)
        latest = dates[0]
        prev_date = dates[1]
        date_5d = dates[min(4, len(dates)-1)]

    parent_filter = ""
    if parent:
        parent_filter = f"AND m.parent_industry = '{parent}'"

    # 动量(市值加权)
    df_mom = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind,
                   {f"m.parent_industry as parent," if level > 1 else ""}
                   m.weight, d.code, d.close, d.amount, d.turnover
            FROM stock_daily d JOIN {table} m ON d.code = m.code
            WHERE d.date = '{latest}' {parent_filter}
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
            c.ind as industry,
            {("c.parent as parent_industry,") if level > 1 else ""}
            COUNT(*) as stock_count,
            SUM(c.weight * (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100)
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL AND p.c_prev != 0 THEN c.weight ELSE 0 END), 0) as chg_1d,
            SUM(c.weight * (c.close - d5.c_5d) / NULLIF(d5.c_5d, 0) * 100)
                / NULLIF(SUM(CASE WHEN d5.c_5d IS NOT NULL AND d5.c_5d != 0 THEN c.weight ELSE 0 END), 0) as chg_5d,
            SUM(c.amount) as amount_now,
            SUM(c.weight * c.turnover) / NULLIF(SUM(CASE WHEN c.turnover IS NOT NULL THEN c.weight ELSE 0 END), 0) * 100 as turnover_wavg,
            SUM(CASE WHEN c.close > p.c_prev THEN c.weight ELSE 0 END)
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL THEN c.weight ELSE 0 END), 0) * 100 as advance_pct
        FROM cur c
        LEFT JOIN prev p ON c.code = p.code
        LEFT JOIN d5 ON c.code = d5.code
        GROUP BY c.ind {", c.parent" if level > 1 else ""}
        HAVING COUNT(*) >= 2
        ORDER BY chg_5d DESC
    """).fetchdf()

    # 龙虎榜
    df_lhb = conn.execute(f"""
        SELECT m.industry_name as industry,
               SUM(l.net_buy) as lhb_net_buy,
               COUNT(*) as lhb_count
        FROM lhb l
        JOIN {table} m ON l.code = m.code
        WHERE l.date >= '{date_5d}' {parent_filter}
        GROUP BY m.industry_name
    """).fetchdf()

    # 技术信号(市值加权 - 用SQL)
    df_tech = conn.execute(f"""
        SELECT m.industry_name as industry,
               SUM(m.weight * t.rsi14) / NULLIF(SUM(CASE WHEN t.rsi14 IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_rsi,
               SUM(m.weight * t.macd_hist) / NULLIF(SUM(CASE WHEN t.macd_hist IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_macd_hist,
               SUM(m.weight * CASE WHEN t.boll_upper > t.boll_lower
                    THEN (d.close - t.boll_lower) / (t.boll_upper - t.boll_lower) * 100
                    ELSE 50 END) / NULLIF(SUM(m.weight), 0) as avg_boll_pos,
               SUM(m.weight * t.kdj_k) / NULLIF(SUM(CASE WHEN t.kdj_k IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_kdj_k
        FROM stock_technical t
        JOIN stock_daily d ON t.code = d.code AND t.date = d.date
        JOIN {table} m ON t.code = m.code
        WHERE t.date = '{latest}' {parent_filter}
        GROUP BY m.industry_name
    """).fetchdf()

    # 量价趋势(总成交额对比，不加权)
    df_vol = conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind,
                   SUM(d.amount) as amt_total
            FROM stock_daily d JOIN {table} m ON d.code = m.code
            WHERE d.date = '{latest}' {parent_filter}
            GROUP BY m.industry_name
        ),
        d5 AS (
            SELECT m.industry_name as ind,
                   SUM(d.amount) as amt_total
            FROM stock_daily d JOIN {table} m ON d.code = m.code
            WHERE d.date = '{date_5d}' {parent_filter}
            GROUP BY m.industry_name
        )
        SELECT c.ind as industry,
               (c.amt_total - COALESCE(a5.amt_total, c.amt_total))
                   / NULLIF(a5.amt_total, 0) * 100 as amt_vs_5d
        FROM cur c LEFT JOIN d5 a5 ON c.ind = a5.ind
    """).fetchdf()

    return df_mom, df_lhb, df_tech, df_vol


def print_level_results(df_scored, level, parent=None):
    prefix = f"{'二' if level==2 else '三'}级行业"
    if parent:
        prefix = f"{parent} → {prefix}"

    print(f"\n{'='*70}")
    print(f"  {prefix}分析 | 市值加权")
    print(f"  共{len(df_scored)}个细分行业")
    print(f"{'='*70}")

    header = f"{'#':>3} {'行业':12} {'评分':>5} {'评级':4} {'5日%':>7} {'成交(亿)':>9} {'RSI':>5} {'量vs5d':>7}"
    print(header)
    print("-" * 70)

    for rank, (_, row) in enumerate(df_scored.head(20).iterrows(), 1):
        chg = row.get('chg_5d', 0)
        amt = row.get('amount_now', 0) / 1e8
        rsi = row.get('avg_rsi', 0)
        vol = row.get('amt_vs_5d', 0)

        def fmt(val, f='{:.1f}'):
            if pd.isna(val): return '-'
            return f.format(val)

        print(f"{rank:>3} {row['industry']:12} {row['total_score']:>5.1f} "
              f"{str(row['rating']):4} {fmt(chg, '{:+.2f}'):>7} "
              f"{fmt(amt, '{:.1f}'):>9} {fmt(rsi):>5} "
              f"{fmt(vol, '{:+.1f}'):>7}")

    if len(df_scored) > 20:
        print(f"\n  ... 后{len(df_scored)-20}个行业省略")
