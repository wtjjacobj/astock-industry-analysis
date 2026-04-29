"""行业多维分析v2 - 报告生成"""
import os
import pandas as pd
from datetime import datetime
from .config import OUTPUT_DIR

os.makedirs(OUTPUT_DIR, exist_ok=True)


def generate_report(df_scored, leaders, alerts, alert_summary, latest_date):
    """生成完整文字报告"""
    lines = []
    lines.append(f"# A股行业多维分析报告")
    lines.append(f"**日期**: {latest_date}")
    lines.append(f"**体系**: 申万一级31行业")
    lines.append("")

    # === 强势行业 ===
    strong = df_scored[df_scored['total_score'] >= 60]
    lines.append(f"## 强势行业 (≥60分, {len(strong)}个)")
    lines.append("")
    for rank, (_, row) in enumerate(strong.iterrows(), 1):
        chg = row.get('chg_5d', 0)
        lhb = row.get('lhb_net_buy', 0)
        lines.append(
            f"**{rank}. {row['industry']}** ({row['total_score']:.1f}分 {row['rating']}) "
            f"- 5日{chg:+.2f}% 龙虎榜净买{lhb/1e4:.0f}万 RSI{row.get('avg_rsi', 0):.1f}"
        )

        # 龙头
        if leaders is not None and len(leaders) > 0:
            ind_leaders = leaders[leaders['industry'] == row['industry']]
            if len(ind_leaders) > 0:
                ldr_str = ' | '.join([
                    f"{r['stock_name']}({r['code']}) {r['close']:.1f}元 {r.get('chg_1d',0):+.1f}%"
                    for _, r in ind_leaders.head(3).iterrows()
                    if pd.notna(r.get('stock_name'))
                ])
                if ldr_str:
                    lines.append(f"  - 龙头: {ldr_str}")
    lines.append("")

    # === 弱势行业 ===
    weak = df_scored[df_scored['total_score'] < 40]
    if len(weak) > 0:
        lines.append(f"## 回避行业 (<40分, {len(weak)}个)")
        lines.append("")
        for rank, (_, row) in enumerate(weak.iterrows(), 1):
            chg = row.get('chg_5d', 0)
            lines.append(
                f"  {rank}. **{row['industry']}** ({row['total_score']:.1f}分) "
                f"- 5日{chg:+.2f}%"
            )
        lines.append("")

    # === 信号预警 ===
    if alerts:
        lines.append(f"## 技术信号预警 (共{len(alerts)}只)")
        lines.append("")
        # 多信号优先
        multi = [a for a in alerts if a['signal_count'] >= 2]
        if multi:
            lines.append("### ⚠️ 多信号共振")
            for a in multi[:15]:
                lines.append(
                    f"  - **{a['name']}**({a['code']}) {a['industry']} "
                    f"收盘{a['close']:.2f} | {'; '.join(a['signals'])}"
                )
            lines.append("")

        if alert_summary is not None and len(alert_summary) > 0:
            lines.append("### 行业预警分布")
            lines.append("")
            for _, row in alert_summary.head(10).iterrows():
                lines.append(
                    f"  - **{row['industry']}**: {int(row['alert_count'])}只预警 "
                    f"(多信号{int(row['multi_signal'])}只)"
                )
            lines.append("")

    # === 全排名 ===
    lines.append("## 完整排名")
    lines.append("")
    lines.append("| 排名 | 行业 | 评分 | 评级 | 5日% | 龙虎榜(万) | RSI | MACD方向 |")
    lines.append("|------|------|------|------|------|-----------|-----|---------|")
    for rank, (_, row) in enumerate(df_scored.iterrows(), 1):
        lhb = row.get('lhb_net_buy', 0)
        chg = row.get('chg_5d', 0)
        rsi = row.get('avg_rsi', 0)
        direction = row.get('macd_direction', '-')
        lines.append(
            f"| {rank} | {row['industry']} | {row['total_score']:.1f} | "
            f"{row['rating']} | {chg:+.2f} | {lhb/1e4:.0f} | "
            f"{rsi:.1f} | {direction} |"
        )

    report = '\n'.join(lines)

    # 保存
    path = os.path.join(OUTPUT_DIR, f'industry_report_{latest_date}.md')
    with open(path, 'w', encoding='utf-8') as f:
        f.write(report)

    return report, path


def print_summary(df_scored, latest_date):
    """终端快速摘要"""
    print(f"\n{'='*70}")
    print(f"  A股行业多维分析 | {latest_date} | 申万31行业")
    print(f"{'='*70}")

    def fmt(val, f='{:.1f}'):
        import pandas as pd
        if pd.isna(val): return '-'
        return f.format(val)

    header = f"{'#':>3} {'行业':8} {'评分':>5} {'评级':4} {'5日%':>7} {'龙虎(万)':>9} {'RSI':>5} {'BOLL':>5} {'量vs5d':>7}"
    print(header)
    print("-" * 70)

    for rank, (_, row) in enumerate(df_scored.iterrows(), 1):
        chg = row.get('chg_5d', 0)
        lhb = row.get('lhb_net_buy', 0) / 1e4
        rsi = row.get('avg_rsi', 0)
        boll = row.get('avg_boll_pos', 0)
        vol = row.get('amt_vs_5d', 0)
        print(f"{rank:>3} {row['industry']:8} {row['total_score']:>5.1f} "
              f"{str(row['rating']):4} {fmt(chg, '{:+.2f}'):>7} "
              f"{fmt(lhb, '{:.0f}'):>9} {fmt(rsi):>5} {fmt(boll):>5} "
              f"{fmt(vol, '{:+.1f}'):>7}")
