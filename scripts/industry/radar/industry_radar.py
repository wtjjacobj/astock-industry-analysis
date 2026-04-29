"""
TOP5行业多维对比雷达图
Dimensions: 资金规模, 换手率, 短期动量, 中期动量, 涨面比
"""
import os, sys
import numpy as np
import duckdb

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

sys.path.insert(0, os.path.expanduser('~/Projects/stock/scripts'))
from chart_style import STYLE, get_font, setup_axes, adaptive_text_color, save_fig

# ---------- Config ----------
DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT_PATH = os.path.expanduser('~/Projects/stock/output/industry/industry_radar.png')
COLORS = ['#ef5350', '#ff9800', '#26a69a', '#42a5f5', '#ab47bc']
DIMS = ['资金规模', '换手率', '短期动量', '中期动量', '涨面比']

# ---------- Data ----------
def compute_industry_metrics():
    con = duckdb.connect(DB_PATH, read_only=True)
    df = con.execute("""
        WITH latest AS (
            SELECT MAX(date) AS end_date FROM stock_daily
        ),
        date_marks AS (
            SELECT
                l.end_date,
                l.end_date - INTERVAL '5 DAY'  AS d5,
                l.end_date - INTERVAL '20 DAY' AS d20
            FROM latest l
        ),
        -- Aggregate per industry per date
        ind_daily AS (
            SELECT
                m.industry_name,
                sd.date,
                SUM(sd.amount)                                        AS total_amount,
                AVG(sd.turnover)                                      AS avg_turnover,
                COUNT(DISTINCT sd.code)                               AS stock_count
            FROM stock_daily sd
            JOIN stock_industry_map m ON sd.code = m.code
            CROSS JOIN date_marks dm
            WHERE sd.date >= dm.d20
            GROUP BY m.industry_name, sd.date
        ),
        -- Latest-day metrics
        latest_vals AS (
            SELECT i.industry_name, i.total_amount, i.avg_turnover
            FROM ind_daily i
            CROSS JOIN date_marks dm
            WHERE i.date = dm.end_date
        ),
        -- Short-term momentum: 5-day avg total_amount
        short_term AS (
            SELECT i.industry_name, AVG(i.total_amount) AS amt_5d
            FROM ind_daily i
            CROSS JOIN date_marks dm
            WHERE i.date > dm.d5
            GROUP BY i.industry_name
        ),
        -- Mid-term momentum: 20-day avg total_amount
        mid_term AS (
            SELECT i.industry_name, AVG(i.total_amount) AS amt_20d
            FROM ind_daily i
            CROSS JOIN date_marks dm
            WHERE i.date >= dm.d20
            GROUP BY i.industry_name
        ),
        -- 涨面比 = (上涨股票数) / (总股票数)  per industry over last 5 days
        rise_ratio AS (
            SELECT
                m.industry_name,
                SUM(CASE WHEN sd.close > sd.open THEN 1 ELSE 0 END)::DOUBLE / COUNT(*) AS rise_pct
            FROM stock_daily sd
            JOIN stock_industry_map m ON sd.code = m.code
            CROSS JOIN date_marks dm
            WHERE sd.date > dm.d5
            GROUP BY m.industry_name
        )
        SELECT
            lv.industry_name,
            lv.total_amount     AS 资金规模,
            lv.avg_turnover     AS 换手率,
            st.amt_5d           AS 短期动量,
            mt.amt_20d          AS 中期动量,
            COALESCE(rr.rise_pct, 0) AS 涨面比
        FROM latest_vals lv
        JOIN short_term st ON lv.industry_name = st.industry_name
        JOIN mid_term mt   ON lv.industry_name = mt.industry_name
        LEFT JOIN rise_ratio rr ON lv.industry_name = rr.industry_name
        ORDER BY lv.industry_name
    """).fetchdf()
    con.close()
    return df

def percentile_rank(df, columns):
    """Convert each column to percentile rank [0, 100]."""
    result = df[['industry_name']].copy()
    for col in columns:
        ranked = df[col].rank(pct=True) * 100
        result[col] = ranked
    return result

def select_top5(pct_df, columns):
    """Pick top 5 industries by average percentile across all dimensions."""
    pct_df['avg_pct'] = pct_df[columns].mean(axis=1)
    top5 = pct_df.nlargest(5, 'avg_pct')
    return top5

# ---------- Chart ----------
def draw_radar(top5_df):
    N = len(DIMS)
    angles = np.linspace(0, 2 * np.pi, N, endpoint=False).tolist()
    angles += angles[:1]  # close polygon

    fig, ax = plt.subplots(figsize=(12, 12), subplot_kw=dict(polar=True),
                           facecolor='#1c1c1c')
    ax.set_facecolor('#252525')

    # Grid & spine styling
    ax.spines['polar'].set_color('#3a3a3a')
    ax.spines['polar'].set_linewidth(1.5)
    ax.grid(color='#3a3a3a', alpha=0.5, linewidth=0.6)
    ax.set_axisbelow(True)

    # Radial ticks
    ax.set_ylim(0, 100)
    ax.set_yticks([20, 40, 60, 80, 100])
    ax.set_yticklabels(['20', '40', '60', '80', '100'],
                       fontsize=10, color='#888888')

    # Draw each industry polygon
    for idx, row in top5_df.iterrows():
        values = [row[d] for d in DIMS]
        values += values[:1]
        ax.plot(angles, values, color=COLORS[idx], linewidth=2.5, alpha=0.8,
                label=row['industry_name'])
        ax.fill(angles, values, color=COLORS[idx], alpha=0.15)

    # Axis labels (14px bold)
    ax.set_xticks(angles[:-1])
    fp_label = get_font(14, bold=True)
    xticklabels = ax.set_xticklabels(DIMS)
    for lbl in xticklabels:
        lbl.set_fontproperties(fp_label)
        lbl.set_color('#e0e0e0')
        lbl.set_fontsize(14)

    # Title
    ax.set_title('TOP5行业多维对比', fontproperties=get_font(22, bold=True),
                 color='#e0e0e0', pad=30)

    # Legend (12px, upper right)
    leg = ax.legend(loc='upper right', bbox_to_anchor=(1.25, 1.12),
                    fontsize=12, framealpha=0.3, facecolor='#252525',
                    edgecolor='#3a3a3a')
    fp_leg = get_font(12, bold=False)
    for t in leg.get_texts():
        t.set_fontproperties(fp_leg)
        t.set_color('#e0e0e0')

    plt.tight_layout()
    os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
    fig.savefig(OUTPUT_PATH, dpi=180, bbox_inches='tight', facecolor=fig.get_facecolor())
    plt.close(fig)
    print(f"Saved: {OUTPUT_PATH}")

# ---------- Main ----------
if __name__ == '__main__':
    print("Computing industry metrics...")
    raw = compute_industry_metrics()
    print(f"  {len(raw)} industries with data")

    pct = percentile_rank(raw, DIMS)
    top5 = select_top5(pct, DIMS)
    print(f"  TOP5: {top5['industry_name'].tolist()}")
    print(top5[DIMS + ['avg_pct']].to_string(index=False))

    draw_radar(top5.reset_index(drop=True))
