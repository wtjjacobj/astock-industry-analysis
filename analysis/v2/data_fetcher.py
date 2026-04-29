"""行业多维分析v2 - 数据层：市值加权版
核心变化: 所有聚合从AVG(等权)改为 SUM(weight * value) / SUM(weight) (市值加权)
weight来源: 申万官方指数权重(stock_industry_map.weight)
"""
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


def _weight_expr(table_alias='m'):
    """市值加权聚合辅助: 返回weight列引用"""
    return f'{table_alias}.weight'


def fetch_momentum(conn, latest, prev_date, date_5d, date_20d, table='stock_industry_map', parent_filter=''):
    """D1: 行业动量 - 市值加权涨跌幅"""
    return conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, m.weight, d.code, d.close, d.amount, d.turnover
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
        ),
        d20 AS (
            SELECT d.code, d.close as c_20d
            FROM stock_daily d WHERE d.date = '{date_20d}'
        )
        SELECT
            c.ind as industry,
            COUNT(*) as stock_count,
            SUM(c.weight * (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100) 
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL AND p.c_prev != 0 THEN c.weight ELSE 0 END), 0) as chg_1d,
            SUM(c.weight * (c.close - d5.c_5d) / NULLIF(d5.c_5d, 0) * 100) 
                / NULLIF(SUM(CASE WHEN d5.c_5d IS NOT NULL AND d5.c_5d != 0 THEN c.weight ELSE 0 END), 0) as chg_5d,
            SUM(c.weight * (c.close - d20.c_20d) / NULLIF(d20.c_20d, 0) * 100) 
                / NULLIF(SUM(CASE WHEN d20.c_20d IS NOT NULL AND d20.c_20d != 0 THEN c.weight ELSE 0 END), 0) as chg_20d,
            SUM(c.amount) as amount_now,
            SUM(c.weight * c.turnover) / NULLIF(SUM(CASE WHEN c.turnover IS NOT NULL THEN c.weight ELSE 0 END), 0) * 100 as turnover_wavg,
            SUM(CASE WHEN c.close > p.c_prev THEN c.weight ELSE 0 END) 
                / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL THEN c.weight ELSE 0 END), 0) * 100 as advance_pct
        FROM cur c
        LEFT JOIN prev p ON c.code = p.code
        LEFT JOIN d5 ON c.code = d5.code
        LEFT JOIN d20 ON c.code = d20.code
        GROUP BY c.ind
        HAVING COUNT(*) >= 3
        ORDER BY chg_5d DESC
    """).fetchdf()


def fetch_lhb(conn, date_5d, table='stock_industry_map', parent_filter=''):
    """D3: 龙虎榜游资热度"""
    return conn.execute(f"""
        SELECT m.industry_name as industry,
               COUNT(DISTINCT l.code) as lhb_stocks,
               SUM(l.net_buy) as lhb_net_buy,
               SUM(l.buy_amount) as lhb_buy,
               COUNT(*) as lhb_count
        FROM lhb l
        JOIN {table} m ON l.code = m.code
        WHERE l.date >= '{date_5d}' {parent_filter}
        GROUP BY m.industry_name
    """).fetchdf()


def fetch_technical_signals(conn, latest, table='stock_industry_map', parent_filter=''):
    """D4: 行业技术信号 - 市值加权RSI/MACD/BOLL/KDJ"""
    df = conn.execute(f"""
        SELECT m.industry_name, m.weight,
               t.rsi14, t.macd_hist, t.macd_signal, t.macd,
               t.boll_upper, t.boll_middle, t.boll_lower,
               t.kdj_k, t.kdj_d, t.kdj_j,
               d.close, d.amount, d.code
        FROM stock_technical t
        JOIN stock_daily d ON t.code = d.code AND t.date = d.date
        JOIN {table} m ON t.code = m.code
        WHERE t.date = '{latest}' {parent_filter}
    """).fetchdf()

    if len(df) == 0:
        return pd.DataFrame()

    # BOLL位置
    boll_range = df['boll_upper'] - df['boll_lower']
    df['boll_pos'] = np.where(
        boll_range > 0,
        (df['close'] - df['boll_lower']) / boll_range * 100,
        50.0
    )

    # 市值加权聚合
    def wavg(group, col):
        valid = group.dropna(subset=[col])
        if len(valid) == 0:
            return np.nan
        return (valid[col] * valid['weight']).sum() / valid['weight'].sum()

    result = pd.DataFrame()
    result['industry'] = df.groupby('industry_name').apply(lambda g: g.name)
    result = result.reset_index(drop=True)
    
    industries = df['industry_name'].unique()
    rows = []
    for ind in industries:
        g = df[df['industry_name'] == ind]
        rows.append({
            'industry': ind,
            'stock_count': len(g),
            'avg_rsi': wavg(g, 'rsi14'),
            'avg_macd_hist': wavg(g, 'macd_hist'),
            'avg_macd_signal': wavg(g, 'macd_signal'),
            'avg_boll_pos': wavg(g, 'boll_pos'),
            'avg_kdj_k': wavg(g, 'kdj_k'),
            'avg_kdj_d': wavg(g, 'kdj_d'),
            'total_amount': g['amount'].sum(),
            'macd_direction': '多头' if wavg(g, 'macd_hist') > 0 else '空头',
        })
    
    result = pd.DataFrame(rows)
    return result


def fetch_volume_trend(conn, latest, date_5d, date_20d, table='stock_industry_map', parent_filter=''):
    """D5: 量价趋势 - 行业总成交额变化率（不加权）"""
    return conn.execute(f"""
        WITH cur AS (
            SELECT m.industry_name as ind, 
                   SUM(d.amount) as amt_total_now
            FROM stock_daily d JOIN {table} m ON d.code = m.code
            WHERE d.date = '{latest}' {parent_filter}
            GROUP BY m.industry_name
        ),
        d5 AS (
            SELECT m.industry_name as ind,
                   SUM(d.amount) as amt_total_5d
            FROM stock_daily d JOIN {table} m ON d.code = m.code
            WHERE d.date = '{date_5d}' {parent_filter}
            GROUP BY m.industry_name
        )
        SELECT c.ind as industry,
               (c.amt_total_now - COALESCE(a5.amt_total_5d, c.amt_total_now)) 
                   / NULLIF(a5.amt_total_5d, 0) * 100 as amt_vs_5d
        FROM cur c
        LEFT JOIN d5 a5 ON c.ind = a5.ind
    """).fetchdf()


def fetch_industry_leaders(conn, latest, prev_date, top_n=3):
    """行业龙头识别"""
    return conn.execute(f"""
        WITH cur AS (
            SELECT d.code, d.close, d.amount, d.date
            FROM stock_daily d WHERE d.date = '{latest}'
        ),
        prev AS (
            SELECT d.code, d.close as c_prev
            FROM stock_daily d WHERE d.date = '{prev_date}'
        )
        SELECT
            m.industry_name as industry,
            m.weight,
            c.code,
            COALESCE(s.name, c.code) as stock_name,
            c.close,
            (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100 as chg_1d,
            c.amount,
            t.rsi14,
            t.macd_hist,
            CASE WHEN t.boll_upper > t.boll_lower
                 THEN (c.close - t.boll_lower) / (t.boll_upper - t.boll_lower) * 100
                 ELSE 50 END as boll_pos
        FROM cur c
        JOIN prev p ON c.code = p.code
        JOIN stock_industry_map m ON c.code = m.code
        LEFT JOIN stock_info s ON c.code = s.code
        LEFT JOIN stock_technical t ON c.code = t.code AND t.date = '{latest}'
        WHERE c.amount > 0
        ORDER BY m.industry_name, m.weight DESC
    """).fetchdf()


def fetch_heatmap_data(conn, n_days=20):
    """热力图数据 - 申万31行业N日涨跌矩阵(市值加权)"""
    dates = get_trade_dates(conn, n_days + 5)
    if len(dates) < 2:
        return pd.DataFrame()
    start_date = dates[-1]

    return conn.execute(f"""
        WITH pairs AS (
            SELECT
                m.industry_name as industry,
                d.date,
                d.close,
                m.weight,
                LEAD(d.close) OVER (PARTITION BY d.code ORDER BY d.date DESC) as prev_close,
                ROW_NUMBER() OVER (PARTITION BY d.code ORDER BY d.date DESC) as rn
            FROM stock_daily d
            JOIN stock_industry_map m ON d.code = m.code
            WHERE d.date >= '{start_date}'
        )
        SELECT industry, date,
               SUM(weight * (close - prev_close) / NULLIF(prev_close, 0) * 100) 
                   / NULLIF(SUM(CASE WHEN prev_close IS NOT NULL AND prev_close > 0 THEN weight ELSE 0 END), 0) as chg_pct
        FROM pairs
        WHERE rn <= {n_days + 1} AND prev_close IS NOT NULL
        GROUP BY industry, date
        ORDER BY industry, date
    """).fetchdf()


def fetch_ths_heatmap(conn, n_days=20):
    """THS 90行业热力图"""
    return conn.execute(f"""
        WITH dates AS (
            SELECT DISTINCT date FROM ths_industry_daily
            ORDER BY date DESC LIMIT {n_days + 1}
        ),
        ranked AS (
            SELECT t.industry_name, t.date, t.close,
                   LEAD(t.close) OVER (PARTITION BY t.industry_name ORDER BY t.date DESC) as prev_close
            FROM ths_industry_daily t
            WHERE t.date IN (SELECT date FROM dates)
        )
        SELECT industry_name as industry, date,
               (close - prev_close) / NULLIF(prev_close, 0) * 100 as chg_pct
        FROM ranked
        WHERE prev_close IS NOT NULL
        ORDER BY industry_name, date
    """).fetchdf()


def fetch_signal_alerts(conn, latest):
    """技术信号预警扫描"""
    return conn.execute(f"""
        SELECT
            m.industry_name as industry,
            t.code,
            COALESCE(s.name, t.code) as stock_name,
            t.rsi14,
            t.macd_hist,
            t.macd_signal,
            t.kdj_k, t.kdj_d, t.kdj_j,
            CASE WHEN t.boll_upper > t.boll_lower
                 THEN (d.close - t.boll_lower) / (t.boll_upper - t.boll_lower) * 100
                 ELSE 50 END as boll_pos,
            d.close,
            d.amount
        FROM stock_technical t
        JOIN stock_daily d ON t.code = d.code AND t.date = d.date
        JOIN stock_industry_map m ON t.code = m.code
        LEFT JOIN stock_info s ON t.code = s.code
        WHERE t.date = '{latest}'
          AND (
              t.rsi14 > 70 OR t.rsi14 < 30
              OR (t.macd_hist > 0 AND t.macd_signal > 0)
              OR t.kdj_j > 100 OR t.kdj_j < 0
          )
        ORDER BY d.amount DESC
    """).fetchdf()
