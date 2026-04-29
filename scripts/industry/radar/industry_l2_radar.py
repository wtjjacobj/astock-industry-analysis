"""
二级行业 TOP5 雷达图（五维对比）
Dimensions: 成交额, 换手率, 1日动量, 5日动量, 涨幅比
Style: BG=#2b2b2b, PANEL=#333333, TEXT=#e0e0e0, STHeiti Medium
"""
import os, sys
import numpy as np
import duckdb

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

sys.path.insert(0, os.path.expanduser('~/Projects/stock/scripts'))
from chart_style import get_font

# ---------- Config ----------
DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT_PATH = os.path.expanduser('~/Projects/stock/output/industry/industry_l2_radar.png')
FONT_PATH = '/System/Library/Fonts/STHeiti Medium.ttc'

# Confirmed dark style
BG_COLOR   = '#2b2b2b'
PANEL_COLOR = '#333333'
TEXT_COLOR  = '#e0e0e0'
GRID_COLOR  = '#4a4a4a'

COLORS = ['#ef5350', '#ff9800', '#26a69a', '#42a5f5', '#ab47bc']
FILL_ALPHA = 0.18
LINE_ALPHA = 0.85
DIMS = ['成交额', '换手率', '1日动量', '5日动量', '涨幅比']

# ---------- Data ----------
def compute_l2_metrics():
    con = duckdb.connect(DB_PATH, read_only=True)
    df = con.execute("""
        WITH latest AS (
            SELECT MAX(date) AS end_date FROM stock_daily
        ),
        date_marks AS (
            SELECT
                l.end_date,
                l.end_date - INTERVAL '1 DAY'  AS d1,
                l.end_date - INTERVAL '5 DAY'  AS d5
            FROM latest l
        ),
        -- Aggregate per l2-industry per date
        ind_daily AS (
            SELECT
                m.industry_name,
                sd.date,
                SUM(sd.amount)                                        AS total_amount,
                AVG(sd.turnover)                                      AS avg_turnover,
                COUNT(DISTINCT sd.code)                               AS stock_count
            FROM stock_daily sd
            JOIN stock_industry_l2_map m ON sd.code = m.code
            CROSS JOIN date_marks dm
            WHERE sd.date >= dm.d5
            GROUP BY m.industry_name, sd.date
        ),
        -- Latest-day: 成交额, 换手率
        latest_vals AS (
            SELECT i.industry_name, i.total_amount, i.avg_turnover
            FROM ind_daily i
            CROSS JOIN date_marks dm
            WHERE i.date = dm.end_date
        ),
        -- 1日动量: today's total_amount vs 5d-avg
        mom_1d AS (
            SELECT
                lv.industry_name,
                CASE
                    WHEN a5.amt_5d > 0 THEN lv.total_amount / a5.amt_5d
                    ELSE 0
                END AS momentum_1d
            FROM latest_vals lv
            JOIN (
                SELECT industry_name, AVG(total_amount) AS amt_5d
                FROM ind_daily
                GROUP BY industry_name
            ) a5 ON lv.industry_name = a5.industry_name
        ),
        -- 5日动量: recent 5-day avg total_amount vs prior 5-day avg
        -- Simplified: ratio of last-3-day avg to 5-day avg
        mom_5d AS (
            SELECT
                i.industry_name,
                AVG(CASE WHEN i.date > dm.d1 THEN i.total_amount ELSE NULL END) AS amt_recent,
                AVG(i.total_amount) AS amt_5d_avg
            FROM ind_daily i
            CROSS JOIN date_marks dm
            GROUP BY i.industry_name
        ),
        -- 涨幅比: proportion of up-days in last 5 days across all stocks in industry
        rise_ratio AS (
            SELECT
                m.industry_name,
                SUM(CASE WHEN sd.close > sd.open THEN 1.0 ELSE 0.0 END)
                    / NULLIF(COUNT(*), 0) AS rise_pct
            FROM stock_daily sd
            JOIN stock_industry_l2_map m ON sd.code = m.code
            CROSS JOIN date_marks dm
            WHERE sd.date > dm.d5
            GROUP BY m.industry_name
        )
        SELECT
            lv.industry_name,
            lv.total_amount                                              AS 成交额,
            lv.avg_turnover                                              AS 换手率,
            COALESCE(m1.momentum_1d, 0)                                 AS "1日动量",
            CASE WHEN m5.amt_5d_avg > 0
                 THEN COALESCE(m5.amt_recent, 0) / m5.amt_5d_avg
                 ELSE 0 END                                             AS "5日动量",
            COALESCE(rr.rise_pct, 0)                                    AS 涨幅比
        FROM latest_vals lv
        JOIN mom_1d m1 ON lv.industry_name = m1.industry_name
        JOIN mom_5d m5 ON lv.industry_name = m5.industry_name
        LEFT JOIN rise_ratio rr ON lv.industry_name = rr.industry_name
        ORDER BY lv.industry_name
    """).fetchdf()
    con.close()
    return df


def minmax_normalize(df, columns):
    """Min-Max normalize each column to [0, 1]."""
    result = df[['industry_name']].copy()
    for col in columns:
        mn, mx = df[col].min(), df[col].max()
        if mx - mn > 0:
            result[col] = (df[col] - mn) / (mx - mn)
        else:
            result[col] = 0.0
    return result


def select_top5(norm_df, columns):
    """Pick top 5 industries by average normalized score."""
    norm_df = norm_df.copy()
    norm_df['composite'] = norm_df[columns].mean(axis=1)
    top5 = norm_df.nlargest(5, 'composite')
    return top5


# ---------- Chart ----------
def draw_radar(top5_df):
    N = len(DIMS)
    angles = np.linspace(0, 2 * np.pi, N, endpoint=False).tolist()
    angles += angles[:1]  # close polygon

    fig, ax = plt.subplots(figsize=(12, 12), subplot_kw=dict(polar=True),
                           facecolor=BG_COLOR)
    ax.set_facecolor(PANEL_COLOR)

    # Grid & spine styling
    ax.spines['polar'].set_color(GRID_COLOR)
    ax.spines['polar'].set_linewidth(1.5)
    ax.grid(color=GRID_COLOR, alpha=0.5, linewidth=0.6)
    ax.set_axisbelow(True)

    # Radial ticks: 0-1 range
    ax.set_ylim(0, 1)
    ax.set_yticks([0.2, 0.4, 0.6, 0.8, 1.0])
    ax.set_yticklabels(['0.2', '0.4', '0.6', '0.8', '1.0'],
                       fontproperties=get_font(10, bold=False),
                       fontsize=10, color='#888888')

    # Draw each industry polygon
    for idx, row in top5_df.iterrows():
        values = [row[d] for d in DIMS]
        values += values[:1]
        ax.plot(angles, values, color=COLORS[idx], linewidth=2.5,
                alpha=LINE_ALPHA, label=row['industry_name'])
        ax.fill(angles, values, color=COLORS[idx], alpha=FILL_ALPHA)

    # Axis labels
    ax.set_xticks(angles[:-1])
    xticklabels = ax.set_xticklabels(DIMS)
    fp_label = get_font(14, bold=True)
    for lbl in xticklabels:
        lbl.set_fontproperties(fp_label)
        lbl.set_color(TEXT_COLOR)
        lbl.set_fontsize(14)

    # Title
    ax.set_title('二级行业 TOP5 五维对比雷达图',
                 fontproperties=get_font(22, bold=True),
                 color=TEXT_COLOR, pad=30)

    # Legend
    leg = ax.legend(loc='upper right', bbox_to_anchor=(1.28, 1.12),
                    fontsize=12, framealpha=0.35, facecolor=PANEL_COLOR,
                    edgecolor=GRID_COLOR)
    fp_leg = get_font(12, bold=False)
    for t in leg.get_texts():
        t.set_fontproperties(fp_leg)
        t.set_color(TEXT_COLOR)

    plt.tight_layout()
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    fig.savefig(OUTPUT_PATH, dpi=180, bbox_inches='tight',
                facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved: {OUTPUT_PATH}")


# ---------- Main ----------
if __name__ == '__main__':
    print("Computing L2 industry metrics...")
    raw = compute_l2_metrics()
    print(f"  {len(raw)} L2 industries with data")

    norm = minmax_normalize(raw, DIMS)
    top5 = select_top5(norm, DIMS)
    print(f"  TOP5 L2: {top5['industry_name'].tolist()}")
    print(top5[DIMS + ['composite']].to_string(index=False))

    draw_radar(top5.reset_index(drop=True))
