"""行业多维分析v2 - 技术信号预警"""
import pandas as pd
import numpy as np


def scan_alerts(df_signals):
    """全市场技术信号预警扫描"""
    if len(df_signals) == 0:
        return []

    alerts = []

    for _, row in df_signals.iterrows():
        stock_alerts = []
        name = row.get('stock_name', row['code'])
        industry = row['industry']

        # RSI超买/超卖
        if pd.notna(row.get('rsi14')):
            if row['rsi14'] > 80:
                stock_alerts.append(f"RSI极度超买({row['rsi14']:.0f})")
            elif row['rsi14'] > 70:
                stock_alerts.append(f"RSI超买({row['rsi14']:.0f})")
            elif row['rsi14'] < 20:
                stock_alerts.append(f"RSI极度超卖({row['rsi14']:.0f})")
            elif row['rsi14'] < 30:
                stock_alerts.append(f"RSI超卖({row['rsi14']:.0f})")

        # MACD金叉/死叉
        if pd.notna(row.get('macd_hist')) and pd.notna(row.get('macd_signal')):
            if row['macd_hist'] > 0 and row['macd_signal'] > 0:
                stock_alerts.append("MACD多头")
            elif row['macd_hist'] > 0 and row['macd_signal'] <= 0:
                stock_alerts.append("MACD金叉")

        # KDJ超买/超卖
        if pd.notna(row.get('kdj_j')):
            if row['kdj_j'] > 100:
                stock_alerts.append(f"KDJ超买(J={row['kdj_j']:.0f})")
            elif row['kdj_j'] < 0:
                stock_alerts.append(f"KDJ超卖(J={row['kdj_j']:.0f})")

        # BOLL突破
        if pd.notna(row.get('boll_pos')):
            if row['boll_pos'] > 95:
                stock_alerts.append("突破布林上轨")
            elif row['boll_pos'] < 5:
                stock_alerts.append("跌破布林下轨")

        if stock_alerts:
            alerts.append({
                'code': row['code'],
                'name': name,
                'industry': industry,
                'close': row['close'],
                'amount': row['amount'],
                'signals': stock_alerts,
                'signal_count': len(stock_alerts),
            })

    # 按信号数量+成交额排序
    alerts.sort(key=lambda x: (x['signal_count'], x['amount']), reverse=True)
    return alerts


def industry_alert_summary(alerts):
    """行业级预警汇总"""
    if not alerts:
        return pd.DataFrame()

    df = pd.DataFrame(alerts)
    summary = df.groupby('industry').agg(
        alert_count=('code', 'count'),
        multi_signal=('signal_count', lambda x: (x >= 2).sum()),
        total_amount=('amount', 'sum'),
        top_stock=('name', 'first'),
    ).reset_index()
    summary = summary.sort_values(['multi_signal', 'alert_count'], ascending=False)
    return summary
