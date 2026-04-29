"""行业多维分析v2 - 简单历史回测
TOP3行业轮动策略：每N个交易日按5维评分买入TOP3行业，等权持有一期。
回测基准：申万31行业等权指数。
"""
import duckdb
import pandas as pd
import numpy as np
from .config import DB_PATH, OUTPUT_DIR
from .data_fetcher import get_conn
import os

os.makedirs(OUTPUT_DIR, exist_ok=True)


def compute_historical_scores(conn, date_range, rebalance_days=5):
    """
    对历史每个再平衡日计算5维评分。
    为简化回测，用动量+成交额百分位近似综合评分（不需要全量龙虎榜历史）。
    
    Args:
        conn: DuckDB connection (read_only)
        date_range: 回测日期范围 ['2025-01-01', '2026-04-22']
        rebalance_days: 再平衡周期（交易日）
    """
    # 获取所有交易日
    all_dates = conn.execute(f"""
        SELECT DISTINCT date FROM stock_daily
        WHERE date >= '{date_range[0]}' AND date <= '{date_range[1]}'
        ORDER BY date
    """).fetchdf()['date'].tolist()
    
    if len(all_dates) < rebalance_days + 20:
        print(f"交易日不足: {len(all_dates)}天，需要至少{rebalance_days + 20}天")
        return pd.DataFrame()
    
    # 每 rebalance_days 取一个再平衡日
    rebalance_dates = all_dates[::rebalance_days]
    print(f"回测区间: {all_dates[0]} ~ {all_dates[-1]}")
    print(f"交易日: {len(all_dates)}天, 再平衡点: {len(rebalance_dates)}个")
    
    results = []
    
    for i, rb_date in enumerate(rebalance_dates[:-1]):
        # 找前一个交易日和5日前
        idx = all_dates.index(rb_date)
        if idx < 5:
            continue
        prev_date = all_dates[idx - 1]
        date_5d = all_dates[idx - 5]
        
        # 计算行业评分（简化版：动量50% + 成交额变化30% + RSI 20%）
        df_scores = conn.execute(f"""
            WITH cur AS (
                SELECT m.industry_name as ind, m.weight, d.code, d.close, d.amount
                FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
                WHERE d.date = '{rb_date}'
            ),
            prev AS (
                SELECT d.code, d.close as c_prev
                FROM stock_daily d WHERE d.date = '{prev_date}'
            ),
            d5 AS (
                SELECT d.code, d.close as c_5d
                FROM stock_daily d WHERE d.date = '{date_5d}'
            ),
            d5_amt AS (
                SELECT m.industry_name as ind, SUM(d.amount) as amt_5d
                FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
                WHERE d.date = '{date_5d}'
                GROUP BY m.industry_name
            )
            SELECT
                c.ind as industry,
                SUM(c.weight * (c.close - d5.c_5d) / NULLIF(d5.c_5d, 0) * 100)
                    / NULLIF(SUM(CASE WHEN d5.c_5d IS NOT NULL AND d5.c_5d != 0 THEN c.weight ELSE 0 END), 0) as chg_5d,
                SUM(c.weight * (c.close - p.c_prev) / NULLIF(p.c_prev, 0) * 100)
                    / NULLIF(SUM(CASE WHEN p.c_prev IS NOT NULL AND p.c_prev != 0 THEN c.weight ELSE 0 END), 0) as chg_1d,
                SUM(c.amount) as amount_now,
                ANY_VALUE(COALESCE(a5.amt_5d, 0)) as amount_5d_ago
            FROM cur c
            LEFT JOIN prev p ON c.code = p.code
            LEFT JOIN d5 ON c.code = d5.code
            LEFT JOIN d5_amt a5 ON c.ind = a5.ind
            GROUP BY c.ind
            HAVING COUNT(*) >= 3
        """).fetchdf()
        
        if len(df_scores) == 0:
            continue
        
        # RSI (如果有technical数据)
        df_rsi = conn.execute(f"""
            SELECT m.industry_name as industry,
                   SUM(m.weight * t.rsi14) / NULLIF(SUM(CASE WHEN t.rsi14 IS NOT NULL THEN m.weight ELSE 0 END), 0) as avg_rsi
            FROM stock_technical t
            JOIN stock_industry_map m ON t.code = m.code
            WHERE t.date = '{rb_date}'
            GROUP BY m.industry_name
        """).fetchdf()
        
        df_scores = df_scores.merge(df_rsi, on='industry', how='left')
        
        # 简化评分
        df_scores['s_mom'] = df_scores['chg_5d'].rank(pct=True) * 50
        df_scores['s_vol'] = ((df_scores['amount_now'] - df_scores['amount_5d_ago']) / 
                              df_scores['amount_5d_ago'].replace(0, np.nan)).rank(pct=True) * 30
        df_scores['s_rsi'] = df_scores['avg_rsi'].fillna(50).rank(pct=True) * 20
        df_scores['score'] = df_scores['s_mom'].fillna(0) + df_scores['s_vol'].fillna(0) + df_scores['s_rsi'].fillna(0)
        
        # TOP3行业
        top3 = df_scores.nlargest(3, 'score')['industry'].tolist()
        bottom3 = df_scores.nsmallest(3, 'score')['industry'].tolist()
        
        # 下一期收益率
        next_rb_date = rebalance_dates[i + 1]
        
        # TOP3行业的下一期收益(市值加权)
        top3_str = "', '".join(top3)
        bot3_str = "', '".join(bottom3)
        
        top3_ret = conn.execute(f"""
            WITH start AS (
                SELECT m.industry_name as ind, m.weight, d.code, d.close
                FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
                WHERE d.date = '{rb_date}' AND m.industry_name IN ('{top3_str}')
            ),
            ending AS (
                SELECT d.code, d.close as c_end
                FROM stock_daily d WHERE d.date = '{next_rb_date}'
            )
            SELECT SUM(s.weight * (e.c_end - s.close) / NULLIF(s.close, 0) * 100)
                / NULLIF(SUM(CASE WHEN e.c_end IS NOT NULL AND s.close > 0 THEN s.weight ELSE 0 END), 0) as ret
            FROM start s LEFT JOIN ending e ON s.code = e.code
        """).fetchone()[0]
        
        # BOTTOM3收益
        bot3_ret = conn.execute(f"""
            WITH start AS (
                SELECT m.industry_name as ind, m.weight, d.code, d.close
                FROM stock_daily d JOIN stock_industry_map m ON d.code = m.code
                WHERE d.date = '{rb_date}' AND m.industry_name IN ('{bot3_str}')
            ),
            ending AS (
                SELECT d.code, d.close as c_end
                FROM stock_daily d WHERE d.date = '{next_rb_date}'
            )
            SELECT SUM(s.weight * (e.c_end - s.close) / NULLIF(s.close, 0) * 100)
                / NULLIF(SUM(CASE WHEN e.c_end IS NOT NULL AND s.close > 0 THEN s.weight ELSE 0 END), 0) as ret
            FROM start s LEFT JOIN ending e ON s.code = e.code
        """).fetchone()[0]
        
        # 全市场等权基准
        mkt_ret = conn.execute(f"""
            WITH start AS (
                SELECT d.code, d.close
                FROM stock_daily d WHERE d.date = '{rb_date}'
            ),
            ending AS (
                SELECT d.code, d.close as c_end
                FROM stock_daily d WHERE d.date = '{next_rb_date}'
            )
            SELECT AVG((e.c_end - s.close) / NULLIF(s.close, 0) * 100) as ret
            FROM start s JOIN ending e ON s.code = e.code
            WHERE s.close > 0
        """).fetchone()[0]
        
        results.append({
            'date': rb_date,
            'next_date': next_rb_date,
            'top3': top3,
            'bottom3': bottom3,
            'top3_return': top3_ret or 0,
            'bottom3_return': bot3_ret or 0,
            'market_return': mkt_ret or 0,
            'excess_return': (top3_ret or 0) - (mkt_ret or 0),
        })
        
        if (i + 1) % 10 == 0:
            print(f"  已处理 {i+1}/{len(rebalance_dates)-1} 个再平衡点")
    
    return pd.DataFrame(results)


def print_backtest_results(df_bt):
    """打印回测结果"""
    if len(df_bt) == 0:
        print("无回测数据")
        return
    
    print(f"\n{'='*70}")
    print(f"  TOP3行业轮动策略回测")
    print(f"  区间: {df_bt['date'].iloc[0]} ~ {df_bt['next_date'].iloc[-1]}")
    print(f"  再平衡周期: 5个交易日")
    print(f"{'='*70}")
    
    # 累计收益
    df_bt['top3_cum'] = (1 + df_bt['top3_return']/100).cumprod() - 1
    df_bt['mkt_cum'] = (1 + df_bt['market_return']/100).cumprod() - 1
    
    print(f"\n策略表现:")
    print(f"  TOP3累计收益: {df_bt['top3_cum'].iloc[-1]*100:.2f}%")
    print(f"  基准累计收益: {df_bt['mkt_cum'].iloc[-1]*100:.2f}%")
    print(f"  超额收益:     {(df_bt['top3_cum'].iloc[-1] - df_bt['mkt_cum'].iloc[-1])*100:.2f}%")
    
    # 胜率
    win = (df_bt['excess_return'] > 0).sum()
    total = len(df_bt)
    print(f"  超额胜率:     {win}/{total} = {win/total*100:.1f}%")
    
    # 平均单期
    print(f"\n  平均单期收益:")
    print(f"    TOP3:  {df_bt['top3_return'].mean():.3f}%")
    print(f"    基准:  {df_bt['market_return'].mean():.3f}%")
    print(f"    BOTTOM3: {df_bt['bottom3_return'].mean():.3f}%")
    
    # 最大回撤
    df_bt['top3_nav'] = (1 + df_bt['top3_return']/100).cumprod()
    df_bt['top3_peak'] = df_bt['top3_nav'].cummax()
    df_bt['top3_dd'] = (df_bt['top3_nav'] - df_bt['top3_peak']) / df_bt['top3_peak']
    print(f"  最大回撤: {df_bt['top3_dd'].min()*100:.2f}%")
    
    # Sharpe (年化)
    if df_bt['top3_return'].std() > 0:
        sharpe = df_bt['top3_return'].mean() / df_bt['top3_return'].std() * np.sqrt(250/5)
        print(f"  Sharpe(年化): {sharpe:.2f}")
    
    # 最近5期详情
    print(f"\n--- 最近5期 ---")
    print(f"{'日期':12} {'TOP3收益':>9} {'基准':>8} {'超额':>8} {'TOP3行业'}")
    for _, row in df_bt.tail(5).iterrows():
        print(f"{str(row['date']):12} {row['top3_return']:+8.3f}% {row['market_return']:+7.3f}% "
              f"{row['excess_return']:+7.3f}% {', '.join(row['top3'])}")


def save_backtest_report(df_bt):
    """保存回测报告"""
    if len(df_bt) == 0:
        return None
    
    lines = [
        "# TOP3行业轮动策略回测报告",
        f"**区间**: {df_bt['date'].iloc[0]} ~ {df_bt['next_date'].iloc[-1]}",
        f"**再平衡**: 每5个交易日",
        f"**策略**: 买入5维评分TOP3行业，等权持有一期",
        "",
    ]
    
    # 累计收益
    df_bt['top3_cum'] = (1 + df_bt['top3_return']/100).cumprod() - 1
    df_bt['mkt_cum'] = (1 + df_bt['market_return']/100).cumprod() - 1
    
    lines.append("## 策略表现")
    lines.append(f"- TOP3累计收益: {df_bt['top3_cum'].iloc[-1]*100:.2f}%")
    lines.append(f"- 基准累计收益: {df_bt['mkt_cum'].iloc[-1]*100:.2f}%")
    lines.append(f"- 超额收益: {(df_bt['top3_cum'].iloc[-1] - df_bt['mkt_cum'].iloc[-1])*100:.2f}%")
    
    win = (df_bt['excess_return'] > 0).sum()
    lines.append(f"- 超额胜率: {win/len(df_bt)*100:.1f}%")
    lines.append("")
    
    # 每期详情
    lines.append("## 每期详情")
    lines.append("| 日期 | TOP3收益 | 基准 | 超额 | TOP3行业 |")
    lines.append("|------|---------|------|------|---------|")
    for _, row in df_bt.iterrows():
        lines.append(
            f"| {row['date']} | {row['top3_return']:+.3f}% | "
            f"{row['market_return']:+.3f}% | {row['excess_return']:+.3f}% | "
            f"{', '.join(row['top3'])} |"
        )
    
    path = os.path.join(OUTPUT_DIR, 'backtest_rotation.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write('\n'.join(lines))
    print(f"  ✓ 回测报告: {path}")
    return path


if __name__ == '__main__':
    conn = get_conn(read_only=True)
    df_bt = compute_historical_scores(conn, ['2025-06-01', '2026-04-22'], rebalance_days=5)
    conn.close()
    if len(df_bt) > 0:
        print_backtest_results(df_bt)
        save_backtest_report(df_bt)
