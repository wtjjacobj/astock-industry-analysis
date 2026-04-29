#!/usr/bin/env python3
"""Generate L2 Industry (131) Comprehensive Ranking Horizontal Bar Chart."""

import os
import re
import duckdb
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from scipy.stats import percentileofscore

# ── Configuration ──────────────────────────────────────────────────
DB_PATH = "/Users/wangtangjie/Projects/stock/data/stock_enhanced.db"
OUTPUT_PATH = os.path.expanduser("~/Projects/stock/output/industry/industry_l2_ranking.png")
FONT_PATH = "/System/Library/Fonts/STHeiti Medium.ttc"

# Colors
BG_COLOR = "#2b2b2b"
PANEL_COLOR = "#333333"
GRID_COLOR = "#444444"
TEXT_COLOR = "#e0e0e0"
SPINE_COLOR = "#666666"

# Weights for each dimension
WEIGHTS = {
    "amount_pct": 0.20,
    "turnover_pct": 0.20,
    "mom1d_pct": 0.20,
    "mom5d_pct": 0.20,
    "winrate_pct": 0.20,
}

TOP_N = 30

# ── Helper ─────────────────────────────────────────────────────────
def clean_industry_name(name: str) -> str:
    """Remove Roman numeral suffixes like Ⅱ, Ⅲ."""
    return re.sub(r'[ⅡⅢⅣⅠ]', '', name).strip()


def pct_rank(series: pd.Series) -> pd.Series:
    """Convert to percentile rank 0-100."""
    return series.rank(pct=True) * 100


# ── Data Query ─────────────────────────────────────────────────────
con = duckdb.connect(DB_PATH, read_only=True)

# Get latest trading date
latest_date = con.execute(
    "SELECT MAX(date) FROM stock_daily"
).fetchone()[0]
print(f"Latest trading date: {latest_date}")

# Need ~15 trading days for 5-day momentum lookback
# Query daily data for the last 20 trading days
sql = """
WITH recent_dates AS (
    SELECT DISTINCT date
    FROM stock_daily
    ORDER BY date DESC
    LIMIT 20
),
filtered AS (
    SELECT d.date, d.code, d.open, d.close, d.high, d.low,
           d.amount, d.turnover, d.outstanding_share
    FROM stock_daily d
    JOIN recent_dates r ON d.date = r.date
)
SELECT f.*, m.industry_name
FROM filtered f
JOIN stock_industry_l2_map m ON f.code = m.code
ORDER BY f.code, f.date
"""
df = con.execute(sql).fetchdf()
con.close()

print(f"Loaded {len(df)} rows, {df['code'].nunique()} stocks, "
      f"{df['industry_name'].nunique()} industries")

# ── Compute Metrics per Stock ──────────────────────────────────────
df = df.sort_values(["code", "date"])

# Previous close for 1-day momentum
df["prev_close"] = df.groupby("code")["close"].shift(1)
df["mom1d"] = df["close"] / df["prev_close"] - 1

# For each stock on the latest date, compute:
# - latest amount (成交额)
# - latest turnover (换手率, already a rate)
# - 1-day momentum
# - 5-day momentum: avg(close last 5 days) / avg(close prev 5 days) - 1
# - win rate: count of positive days in last 5 / 5

def compute_stock_metrics(code, group):
    group = group.sort_values("date")
    latest = group.iloc[-1]
    
    n = len(group)
    close_vals = group["close"].values
    
    # 5-day momentum
    if n >= 10:
        avg_recent5 = close_vals[-5:].mean()
        avg_prev5 = close_vals[-10:-5].mean()
        mom5d = avg_recent5 / avg_prev5 - 1 if avg_prev5 != 0 else 0
    elif n >= 6:
        half = n // 2
        avg_recent = close_vals[half:].mean()
        avg_prev = close_vals[:half].mean()
        mom5d = avg_recent / avg_prev - 1 if avg_prev != 0 else 0
    else:
        mom5d = np.nan
    
    # Win rate: positive close-to-close days in last 5
    if n >= 2:
        last_n = min(5, n - 1)
        daily_returns = group["close"].diff().iloc[-last_n:]
        winrate = (daily_returns > 0).sum() / last_n
    else:
        winrate = np.nan
    
    return pd.Series({
        "code": code,
        "industry_name": latest["industry_name"],
        "amount": latest["amount"],
        "turnover": latest["turnover"],
        "mom1d": latest["mom1d"],
        "mom5d": mom5d,
        "winrate": winrate,
    })

results = []
for code, group in df.groupby("code"):
    results.append(compute_stock_metrics(code, group))
stock_metrics = pd.DataFrame(results)
stock_metrics = stock_metrics.dropna(subset=["mom1d", "mom5d", "winrate"])

print(f"Stock metrics: {len(stock_metrics)} stocks with complete data")

# ── Aggregate to Industry Level (median) ──────────────────────────
industry_agg = stock_metrics.groupby("industry_name").agg({
    "amount": "median",
    "turnover": "median",
    "mom1d": "median",
    "mom5d": "median",
    "winrate": "median",
}).reset_index()

print(f"Industry count: {len(industry_agg)}")

# ── Percentile Rank Each Dimension ─────────────────────────────────
industry_agg["amount_pct"] = pct_rank(industry_agg["amount"])
industry_agg["turnover_pct"] = pct_rank(industry_agg["turnover"])
industry_agg["mom1d_pct"] = pct_rank(industry_agg["mom1d"])
industry_agg["mom5d_pct"] = pct_rank(industry_agg["mom5d"])
industry_agg["winrate_pct"] = pct_rank(industry_agg["winrate"])

# ── Composite Score ────────────────────────────────────────────────
industry_agg["score"] = (
    WEIGHTS["amount_pct"] * industry_agg["amount_pct"] +
    WEIGHTS["turnover_pct"] * industry_agg["turnover_pct"] +
    WEIGHTS["mom1d_pct"] * industry_agg["mom1d_pct"] +
    WEIGHTS["mom5d_pct"] * industry_agg["mom5d_pct"] +
    WEIGHTS["winrate_pct"] * industry_agg["winrate_pct"]
)

# ── Clean names & sort ─────────────────────────────────────────────
industry_agg["display_name"] = industry_agg["industry_name"].apply(clean_industry_name)
industry_agg = industry_agg.sort_values("score", ascending=True)  # ascending for barh

top30 = industry_agg.tail(TOP_N).copy()

print(f"\nTOP 5 Industries:")
for _, row in top30.tail(5).iloc[::-1].iterrows():
    print(f"  {row['display_name']}: {row['score']:.1f}")

# ── Plot ───────────────────────────────────────────────────────────
font_prop = FontProperties(fname=FONT_PATH, size=12)
font_prop_title = FontProperties(fname=FONT_PATH, size=16, weight="bold")
font_prop_small = FontProperties(fname=FONT_PATH, size=9)

fig, ax = plt.subplots(figsize=(14, 14), facecolor=BG_COLOR)
ax.set_facecolor(PANEL_COLOR)

# Normalize color by score
norm = Normalize(vmin=top30["score"].min(), vmax=top30["score"].max())
cmap = plt.cm.RdYlBu_r
colors = [cmap(norm(v)) for v in top30["score"].values]

bars = ax.barh(
    range(len(top30)),
    top30["score"].values,
    color=colors,
    edgecolor="none",
    height=0.75,
)

# Y-axis labels
ax.set_yticks(range(len(top30)))
ax.set_yticklabels(
    top30["display_name"].values,
    fontproperties=font_prop,
    color=TEXT_COLOR,
)

# Score labels at bar tips
for i, (bar, score) in enumerate(zip(bars, top30["score"].values)):
    ax.text(
        bar.get_width() + 0.5,
        bar.get_y() + bar.get_height() / 2,
        f"{score:.1f}",
        va="center", ha="left",
        fontproperties=font_prop_small,
        color=TEXT_COLOR,
    )

# Title
ax.set_title(
    f"二级行业综合排名 TOP{TOP_N}  ({latest_date})",
    fontproperties=font_prop_title,
    color=TEXT_COLOR,
    pad=20,
)

# Axis styling
ax.set_xlim(0, top30["score"].max() + 8)
ax.set_xlabel("综合评分", fontproperties=font_prop, color=TEXT_COLOR, labelpad=10)
ax.tick_params(
    axis="both",
    direction="in",
    colors=TEXT_COLOR,
    labelsize=10,
)
ax.tick_params(axis="y", length=0)

# Grid
ax.xaxis.grid(True, color=GRID_COLOR, linestyle="--", linewidth=0.5, alpha=0.6)
ax.yaxis.grid(False)

# Spines
for spine in ax.spines.values():
    spine.set_color(SPINE_COLOR)
    spine.set_linewidth(0.8)

# Subtitle / methodology note
fig.text(
    0.5, 0.01,
    "评分维度: 成交额(20%) · 换手率(20%) · 1日动量(20%) · 5日动量(20%) · 涨幅比(20%)  |  各维度百分位排名加权",
    ha="center",
    fontproperties=font_prop_small,
    color=SPINE_COLOR,
)

# Colorbar
sm = ScalarMappable(cmap=cmap, norm=norm)
sm.set_array([])
cbar = fig.colorbar(sm, ax=ax, orientation="vertical", fraction=0.015, pad=0.02)
cbar.set_label("综合评分", fontproperties=font_prop, color=TEXT_COLOR)
cbar.ax.tick_params(direction="in", colors=TEXT_COLOR, labelsize=9)
cbar.outline.set_edgecolor(SPINE_COLOR)

plt.tight_layout(rect=[0, 0.03, 1, 1])

# Ensure output directory
os.makedirs(os.path.dirname(OUTPUT_PATH), exist_ok=True)
fig.savefig(OUTPUT_PATH, dpi=180, bbox_inches="tight", facecolor=BG_COLOR)
plt.close()

print(f"\n✅ Saved to {OUTPUT_PATH}")
