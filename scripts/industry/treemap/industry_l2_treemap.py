#!/usr/bin/env python3
"""二级行业板块轮动图 (Treemap) — 成交额面积 + 换手率着色"""

import duckdb
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.font_manager as fm
import squarify
import os

# ── 路径 & 字体 ─────────────────────────────────────────────
DB_PATH   = "/Users/wangtangjie/Projects/stock/data/stock_enhanced.db"
OUT_DIR   = os.path.expanduser("~/Projects/stock/output/industry")
OUT_FILE  = os.path.join(OUT_DIR, "industry_l2_treemap.png")
FONT_PATH = "/System/Library/Fonts/STHeiti Medium.ttc"

os.makedirs(OUT_DIR, exist_ok=True)

# ── 颜色主题 ────────────────────────────────────────────────
BG    = "#2b2b2b"
PANEL = "#333333"
TEXT  = "#e0e0e0"

# ── 查询数据 ────────────────────────────────────────────────
con = duckdb.connect(DB_PATH, read_only=True)
query = """
WITH latest AS (
    SELECT MAX(date) AS trade_date FROM stock_daily
),
daily AS (
    SELECT d.code,
           d.amount        AS amount,        -- 成交额
           d.turnover      AS turnover,       -- 换手率
           d.outstanding_share
    FROM   stock_daily d, latest l
    WHERE  d.date = l.trade_date
)
SELECT m.industry_name,
       SUM(d.amount)                                                    AS total_amount,
       SUM(d.turnover * d.amount) / NULLIF(SUM(d.amount), 0)            AS avg_turnover,
       COUNT(*)                                                         AS stock_count
FROM   daily d
JOIN   stock_industry_l2_map m ON d.code = m.code
GROUP  BY m.industry_name
ORDER  BY total_amount DESC;
"""
df = con.execute(query).fetchdf()
con.close()

print(f"共 {len(df)} 个二级行业, 成交额总计 {df['total_amount'].sum()/1e8:.0f} 亿")

# ── 清理行业名（去掉 Ⅱ / Ⅲ 后缀） ───────────────────────────
df["label_name"] = df["industry_name"].str.replace(r"[ 　]?[ⅡⅢ]$", "", regex=True)

# ── 格式化成交额 ─────────────────────────────────────────────
def fmt_amount(v):
    if v >= 1e12:
        return f"{v/1e12:.1f}万亿"
    elif v >= 1e8:
        return f"{v/1e8:.0f}亿"
    else:
        return f"{v/1e4:.0f}万"

df["amount_str"] = df["total_amount"].apply(fmt_amount)

# ── 归一化换手率 → 颜色映射 (RdYlBu_r) ─────────────────────
turnover_min = df["avg_turnover"].quantile(0.02)
turnover_max = df["avg_turnover"].quantile(0.98)
norm_vals = np.clip((df["avg_turnover"] - turnover_min) / (turnover_max - turnover_min + 1e-12), 0, 1)

cmap = plt.cm.get_cmap("RdYlBu_r")
colors = [cmap(v) for v in norm_vals]

# ── 绘图 ────────────────────────────────────────────────────
prop = fm.FontProperties(fname=FONT_PATH)
plt.rcParams.update({
    "figure.facecolor": BG,
    "axes.facecolor":   PANEL,
    "text.color":       TEXT,
    "axes.labelcolor":  TEXT,
    "xtick.color":      TEXT,
    "ytick.color":      TEXT,
    "font.family":      prop.get_name(),
})

fig, ax = plt.subplots(figsize=(24, 16), dpi=150)
fig.patch.set_facecolor(BG)
ax.set_facecolor(PANEL)

# 刻度朝内
ax.tick_params(direction="in", which="both")
ax.set_xticks([])
ax.set_yticks([])

# squarify
sizes = df["total_amount"].values
labels = df["label_name"].values

# 计算标签字号：根据面积占比动态调整
total = sizes.sum()
area_ratios = sizes / total

rects = squarify.squarify(squarify.normalize_sizes(sizes, 100, 100), 0, 0, 100, 100)

for i, (rect, color) in enumerate(zip(rects, colors)):
    x, y, dx, dy = rect["x"], rect["y"], rect["dx"], rect["dy"]
    ax.add_patch(plt.Rectangle((x, y), dx, dy, facecolor=color,
                                edgecolor="#1a1a1a", linewidth=0.8))
    # 只在面积够大的矩形中显示文字
    ar = area_ratios[i]
    if ar > 0.0025:  # 至少 0.25% 面积才显示文字
        # 计算合理的字号
        fontsize_name = max(6, min(14, int(np.sqrt(dx * dy) * 0.7)))
        fontsize_amt  = max(5, fontsize_name - 2)
        
        cx = x + dx / 2
        cy = y + dy / 2
        
        # 行业名
        ax.text(cx, cy + dy * 0.08, labels[i],
                ha="center", va="center",
                fontsize=fontsize_name, fontproperties=prop,
                color="white", fontweight="bold",
                wrap=False)
        # 成交额
        ax.text(cx, cy - dy * 0.12, df["amount_str"].iloc[i],
                ha="center", va="center",
                fontsize=fontsize_amt, fontproperties=prop,
                color="#cccccc", wrap=False)

ax.set_xlim(0, 100)
ax.set_ylim(0, 100)
ax.set_aspect("equal")
ax.axis("off")

# ── 标题 ─────────────────────────────────────────────────────
trade_date = con.close() if False else ""  # dummy — con already closed
# re-fetch date for title
con2 = duckdb.connect(DB_PATH, read_only=True)
trade_date = con2.execute("SELECT MAX(date) FROM stock_daily").fetchone()[0]
con2.close()

fig.suptitle(f"A股二级行业板块轮动图  ({trade_date})",
             fontsize=22, fontproperties=prop, color=TEXT, y=0.96,
             fontweight="bold")
fig.text(0.5, 0.935, "矩形面积 = 成交额  |  颜色 = 换手率（红=高  蓝=低）",
         ha="center", fontsize=11, fontproperties=prop, color="#aaaaaa")

# ── Colorbar ─────────────────────────────────────────────────
sm = plt.cm.ScalarMappable(cmap="RdYlBu_r",
                            norm=matplotlib.colors.Normalize(vmin=turnover_min * 100,
                                                              vmax=turnover_max * 100))
sm.set_array([])
cbar = fig.colorbar(sm, ax=ax, fraction=0.015, pad=0.01, aspect=40)
cbar.set_label("平均换手率 (%)", fontproperties=prop, fontsize=11, color=TEXT)
cbar.ax.tick_params(direction="in", labelsize=9, colors=TEXT)
cbar.outline.set_edgecolor("#555555")

plt.tight_layout(rect=[0, 0, 1, 0.92])
fig.savefig(OUT_FILE, dpi=150, bbox_inches="tight",
            facecolor=fig.get_facecolor(), edgecolor="none")
print(f"\n✅ 已保存: {OUT_FILE}")
plt.close()
