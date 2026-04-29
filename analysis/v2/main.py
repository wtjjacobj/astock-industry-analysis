"""行业多维分析v2 - 主入口"""
from .data_fetcher import (
    get_conn, get_trade_dates,
    fetch_momentum, fetch_lhb, fetch_technical_signals,
    fetch_volume_trend, fetch_industry_leaders,
    fetch_heatmap_data, fetch_ths_heatmap, fetch_signal_alerts,
)
from .scorer import score_all
from .leaders import identify_leaders, get_top_industry_leaders
from .signals import scan_alerts, industry_alert_summary
from .visualizer import plot_ranking, plot_heatmap, plot_radar, plot_sector_rotation
from .report import generate_report, print_summary
from .config import OUTPUT_DIR
import os
import pandas as pd


def run_full_analysis(visualize=True, report=True):
    """完整行业多维分析"""
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    conn = get_conn(read_only=True)

    dates = get_trade_dates(conn, 30)
    latest = dates[0]
    prev_date = dates[min(1, len(dates)-1)]
    date_5d = dates[min(4, len(dates)-1)]
    date_20d = dates[min(19, len(dates)-1)]

    print(f"[1/7] 拉取动量数据...")
    df_momentum = fetch_momentum(conn, latest, prev_date, date_5d, date_20d)
    print(f"  {len(df_momentum)} 个行业")

    print(f"[2/7] 拉取龙虎榜...")
    df_lhb = fetch_lhb(conn, date_5d)
    print(f"  {len(df_lhb)} 个行业有龙虎榜记录")

    print(f"[3/7] 拉取技术信号...")
    df_tech = fetch_technical_signals(conn, latest)
    print(f"  {len(df_tech)} 个行业")

    print(f"[4/7] 拉取量价趋势...")
    df_vol = fetch_volume_trend(conn, latest, date_5d, date_20d)
    print(f"  {len(df_vol)} 个行业")

    print(f"[5/7] 计算综合评分...")
    df_scored = score_all(df_momentum, df_lhb, df_tech, df_vol)
    print(f"  评分完成, TOP3: {', '.join(df_scored.head(3)['industry'].tolist())}")

    # 行业龙头
    print(f"[6/7] 识别行业龙头...")
    df_all_stocks = fetch_industry_leaders(conn, latest, prev_date, top_n=5)
    leaders = get_top_industry_leaders(df_all_stocks, df_scored, n_industries=10, top_n=3)
    print(f"  {len(leaders)} 只龙头股")

    # 信号预警
    print(f"[7/7] 扫描技术信号预警...")
    df_signals = fetch_signal_alerts(conn, latest)
    alerts = scan_alerts(df_signals)
    alert_summary = industry_alert_summary(alerts)
    print(f"  {len(alerts)} 只触发预警")

    # 终端输出
    print_summary(df_scored, latest)

    # 龙头输出
    if leaders is not None and len(leaders) > 0:
        print(f"\n--- TOP10行业龙头 ---")
        for industry in df_scored.head(10)['industry']:
            ind_l = leaders[leaders['industry'] == industry]
            if len(ind_l) > 0:
                names = []
                for _, r in ind_l.iterrows():
                    nm = r.get('stock_name', r['code'])
                    if pd.notna(nm):
                        names.append(f"{nm}({r['close']:.1f})")
                if names:
                    print(f"  {industry}: {', '.join(names)}")

    # 预警输出
    multi_alerts = [a for a in alerts if a['signal_count'] >= 2]
    if multi_alerts:
        print(f"\n--- ⚠️ 多信号共振 ({len(multi_alerts)}只) ---")
        for a in multi_alerts[:10]:
            print(f"  {a['name']}({a['code']}) {a['industry']} "
                  f"{a['close']:.2f}元 | {'; '.join(a['signals'])}")

    # 可视化
    paths = {}
    if visualize:
        print(f"\n生成可视化图表...")
        paths['ranking'] = plot_ranking(df_scored)
        print(f"  ✓ 综合排名图: {paths['ranking']}")

        # 申万热力图
        df_hm = fetch_heatmap_data(conn, n_days=20)
        if len(df_hm) > 0:
            paths['heatmap'] = plot_heatmap(df_hm, title='申万31行业20日涨跌热力图')
            print(f"  ✓ 行业热力图: {paths['heatmap']}")

            paths['rotation'] = plot_sector_rotation(df_hm)
            if paths['rotation']:
                print(f"  ✓ 板块轮动图: {paths['rotation']}")

        # THS热力图
        df_ths = fetch_ths_heatmap(conn, n_days=20)
        if len(df_ths) > 0:
            paths['ths_heatmap'] = plot_heatmap(
                df_ths, title='THS 90行业20日涨跌热力图',
                filename='ths_industry_heatmap.png'
            )
        if paths.get('ths_heatmap'):
            print(f"  ✓ THS热力图: {paths['ths_heatmap']}")

        # 雷达图
        paths['radar'] = plot_radar(df_scored, top_n=5)
        print(f"  ✓ 雷达图: {paths['radar']}")

    # 报告
    report_text = None
    report_path = None
    if report:
        report_text, report_path = generate_report(
            df_scored, leaders, alerts, alert_summary, latest
        )
        print(f"\n  ✓ 报告: {report_path}")

    conn.close()

    return {
        'scored': df_scored,
        'leaders': leaders,
        'alerts': alerts,
        'alert_summary': alert_summary,
        'report': report_text,
        'report_path': report_path,
        'charts': paths,
        'date': latest,
    }


if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == 'portfolio':
            from .portfolio_health import analyze_portfolio_health, print_portfolio_health, save_portfolio_report
            result = analyze_portfolio_health()
            if result:
                print_portfolio_health(result)
                save_portfolio_report(result)
        elif cmd == 'backtest':
            from .backtest_rotation import compute_historical_scores, print_backtest_results, save_backtest_report
            start = sys.argv[2] if len(sys.argv) > 2 else '2025-06-01'
            end = sys.argv[3] if len(sys.argv) > 3 else '2026-04-22'
            conn = get_conn(read_only=True)
            df_bt = compute_historical_scores(conn, [start, end], rebalance_days=5)
            conn.close()
            if len(df_bt) > 0:
                print_backtest_results(df_bt)
                save_backtest_report(df_bt)
        elif cmd == 'drill':
            # 保留drill兼容性
            level = int(sys.argv[2]) if len(sys.argv) > 2 else 1
            parent = sys.argv[3] if len(sys.argv) > 3 else None
            from .multi_level import get_conn as ml_conn, multi_level_analysis, print_level_results, get_trade_dates
            from .scorer import score_all as ml_score
            conn = ml_conn(read_only=True)
            dates = get_trade_dates(conn, 10)
            latest = dates[0]
            prev_date = dates[1]
            date_5d = dates[min(4, len(dates)-1)]
            df_mom, df_lhb, df_tech, df_vol = multi_level_analysis(
                conn, level=level, parent=parent, latest=latest, prev_date=prev_date, date_5d=date_5d
            )
            df_scored = ml_score(df_mom, df_lhb, df_tech, df_vol)
            print_level_results(df_scored, level, parent)
            conn.close()
        else:
            print(f"Usage: python3 -m v2.main [portfolio|backtest|drill] [args...]")
    else:
        result = run_full_analysis(visualize=True, report=True)
