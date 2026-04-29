#!/usr/bin/env python3
"""
二级行业(131个)四象限气泡图 — 确认版 + 极端值截断 + 力导向防重叠
策略：线性刻度，但把极端行业截断到轴边界，释放中间空间
"""
import os, duckdb, numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.font_manager import FontProperties
from matplotlib.colors import Normalize

plt.rcParams['font.family'] = ['Heiti TC', 'STHeiti', 'sans-serif']
plt.rcParams['axes.unicode_minus'] = False

font_path = "/System/Library/Fonts/STHeiti Medium.ttc"
font_prop = FontProperties(fname=font_path, size=13)
font_prop_title = FontProperties(fname=font_path, size=22, weight='bold')
font_prop_label = FontProperties(fname=font_path, size=18)
font_prop_tick = FontProperties(fname=font_path, size=14)

BG_COLOR = '#2b2b2b'
PANEL_COLOR = '#333333'
GRID_COLOR = '#444444'
TEXT_COLOR = '#e0e0e0'
TEXT_DIM = '#888888'
SPINE_COLOR = '#666666'
QUAD_HOT  = '#ef5350'
QUAD_FAST = '#ff9800'
QUAD_COLD = '#90a4ae'
QUAD_DEEP = '#42a5f5'

# ── 数据 ──
con = duckdb.connect(os.path.expanduser("~/Projects/stock/data/stock_enhanced.db"), read_only=True)
max_date = con.execute("SELECT MAX(date) FROM stock_daily WHERE turnover IS NOT NULL").fetchone()[0]

df = con.execute(f"""
SELECT 
    m.industry_name,
    SUM(d.amount) / 1e8 as amount_yi,
    SUM(d.amount) / NULLIF(SUM(d.close * d.outstanding_share), 0) * 100 as turnover_rate,
    COUNT(DISTINCT d.code) as stock_count
FROM stock_daily d
JOIN stock_industry_l2_map m ON d.code = m.code
WHERE d.date = '{max_date}'
  AND d.amount IS NOT NULL AND d.outstanding_share IS NOT NULL AND d.outstanding_share > 0
GROUP BY m.industry_name
""").fetchdf()
con.close()

median_amt = df['amount_yi'].median()
median_turn = df['turnover_rate'].median()

norm = Normalize(vmin=df['turnover_rate'].quantile(0.05), vmax=df['turnover_rate'].quantile(0.95))
cmap = plt.cm.RdYlBu_r

def adaptive_text_color(rgba):
    r, g, b = rgba[0], rgba[1], rgba[2]
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return '#1a1a2e' if luminance > 0.55 else '#f0f0f0'

# ── 截断极端值 ──
# 用P90作为轴边界，超出部分截断到边界附近
q90_amt = df['amount_yi'].quantile(0.90)
q10_amt = df['amount_yi'].quantile(0.02)  # 下界用P2
q90_turn = df['turnover_rate'].quantile(0.90)
q10_turn = df['turnover_rate'].quantile(0.02)

# 轴边界留一点padding
x_max = q90_amt * 1.15
x_min = max(q10_amt * 0.85, 0)
y_max = q90_turn * 1.15
y_min = max(q10_turn * 0.85, 0)

# 截断后的绘图坐标（真实值用于着色/大小，截断值用于位置）
plot_amt = df['amount_yi'].clip(lower=x_min, upper=x_max)
plot_turn = df['turnover_rate'].clip(lower=y_min, upper=y_max)

# 标记被截断的行业（用于标注箭头）
clipped_right = df['amount_yi'] > x_max
clipped_top = df['turnover_rate'] > y_max
clipped = clipped_right | clipped_top

# ── 力导向防重叠 ──
def force_directed_repel(ax, xs, ys, n_iter=150):
    n = len(xs)
    xlim = ax.get_xlim()
    ylim = ax.get_ylim()
    dpi = fig.dpi
    fig_w, fig_h = fig.get_size_inches()
    char_h = 16 / dpi / fig_h * (ylim[1] - ylim[0])
    char_w = 60 / dpi / fig_w * (xlim[1] - xlim[0])
    kw = char_w * 1.1
    kh = char_h * 1.4

    pos_x = np.array(xs, dtype=float)
    pos_y = np.array(ys, dtype=float)

    for _ in range(n_iter):
        dx = np.zeros(n)
        dy = np.zeros(n)
        for i in range(n):
            for j in range(i + 1, n):
                ddx = pos_x[i] - pos_x[j]
                ddy = pos_y[i] - pos_y[j]
                ox = kw - abs(ddx)
                oy = kh - abs(ddy)
                if ox > 0 and oy > 0:
                    fx = ox * 0.25
                    fy = oy * 0.25
                    fx_dir = np.sign(ddx) if abs(ddx) > 1e-10 else (1.0 if i % 2 == 0 else -1.0)
                    fy_dir = np.sign(ddy) if abs(ddy) > 1e-10 else (1.0 if i % 2 == 0 else -1.0)
                    dx[i] += fx * fx_dir; dy[i] += fy * fy_dir
                    dx[j] -= fx * fx_dir; dy[j] -= fy * fy_dir
        dx -= (pos_x - np.array(xs)) * 0.06
        dy -= (pos_y - np.array(ys)) * 0.06
        pos_x += dx * 0.8
        pos_y += dy * 0.8
    return pos_x, pos_y

# ── 绘图 ──
fig, ax = plt.subplots(figsize=(22, 16), facecolor=BG_COLOR)
ax.set_facecolor(PANEL_COLOR)
ax.grid(True, color=GRID_COLOR, alpha=0.5, linewidth=0.6)
ax.set_axisbelow(True)

# 气泡大小截断（和坐标同样的策略）
q90_count = df['stock_count'].quantile(0.90)
plot_count = df['stock_count'].clip(upper=q90_count)
sizes = (plot_count ** 0.7) * 250

# 被截断大小的行业标记
clipped_size = df['stock_count'] > q90_count

colors = [cmap(norm(v)) for v in df['turnover_rate']]
scatter = ax.scatter(plot_amt, plot_turn,
                     s=sizes, c=colors, alpha=0.85,
                     edgecolors='none', zorder=3)

# 设定轴范围
ax.set_xlim(x_min - (x_max - x_min)*0.02, x_max + (x_max - x_min)*0.02)
ax.set_ylim(y_min - (y_max - y_min)*0.02, y_max + (y_max - y_min)*0.02)

# 坐标轴样式
ax.set_xlabel('成交额（亿元）', fontproperties=font_prop_label, color=TEXT_COLOR, labelpad=12)
ax.set_ylabel('换手率（%）', fontproperties=font_prop_label, color=TEXT_COLOR, labelpad=12)
ax.tick_params(axis='both', colors=TEXT_COLOR, labelsize=14,
               length=6, width=1.5, direction='in')
for spine in ax.spines.values():
    spine.set_color(SPINE_COLOR)
    spine.set_linewidth(1.8)
for label in ax.get_xticklabels():
    label.set_fontproperties(font_prop_tick)
for label in ax.get_yticklabels():
    label.set_fontproperties(font_prop_tick)

fig.canvas.draw()

# 力导向（在截断坐标上做）
xs = plot_amt.values
ys = plot_turn.values
names = [n.replace('Ⅱ', '').replace('Ⅲ', '').strip() for n in df['industry_name']]
new_x, new_y = force_directed_repel(ax, xs, ys, n_iter=200)

# 画文字标签
for i, (_, row) in enumerate(df.iterrows()):
    name = names[i]
    t_norm_val = norm(row['turnover_rate'])
    bubble_color = cmap(t_norm_val)
    text_c = adaptive_text_color(bubble_color)
    # 被截断的行业只显示行业名
    label_text = name
    ax.text(new_x[i], new_y[i], label_text, fontproperties=font_prop, color=text_c,
            ha='center', va='center', zorder=5)

# 分割虚线
ax.axhline(y=median_turn, color='#aaaaaa', linestyle='--', linewidth=2.2, alpha=0.85, zorder=2)
ax.axvline(x=median_amt, color='#aaaaaa', linestyle='--', linewidth=2.2, alpha=0.85, zorder=2)

# 右侧和顶部标注截断提示
ax.text(x_max, y_min, '→', fontsize=14, color=TEXT_DIM, ha='right', va='bottom', alpha=0.6)
xlim = ax.get_xlim()
ylim = ax.get_ylim()
xr = xlim[1] - xlim[0]
yr = ylim[1] - ylim[0]

# 四象限标注（位置跟随分割线，每个象限取自身区域的中心偏上/偏下）
xlim = ax.get_xlim()
ylim = ax.get_ylim()

# 四个象限的实际范围
# 左上: [xlim[0], median_amt] × [median_turn, ylim[1]] = 题材活跃
# 右上: [median_amt, xlim[1]] × [median_turn, ylim[1]] = 热门主线
# 左下: [xlim[0], median_amt] × [ylim[0], median_turn] = 冷门低仓
# 右下: [median_amt, xlim[1]] × [ylim[0], median_turn] = 大盘沉淀
def quad_center(x_lo, x_hi, y_lo, y_hi, x_frac=0.5, y_frac=0.65):
    """取象限内某比例位置作为标注点"""
    return x_lo + (x_hi - x_lo) * x_frac, y_lo + (y_hi - y_lo) * y_frac

quad_pos = [
    (*quad_center(median_amt, xlim[1], median_turn, ylim[1], 0.5, 0.70), '🔥', '热门主线', QUAD_HOT),
    (*quad_center(xlim[0], median_amt, median_turn, ylim[1], 0.50, 0.70), '⚡', '题材活跃', QUAD_FAST),
    (*quad_center(xlim[0], median_amt, ylim[0], median_turn, 0.50, 0.30), '❄️', '冷门低仓', QUAD_COLD),
    (*quad_center(median_amt, xlim[1], ylim[0], median_turn, 0.5, 0.30), '🏦', '大盘沉淀', QUAD_DEEP),
]

for px, py, icon, label, color in quad_pos:
    ax.text(px, py, icon, fontsize=26, color=color,
            ha='center', va='center', alpha=0.95, zorder=4)
    yr = ylim[1] - ylim[0]
    ax.text(px, py - yr*0.03, label,
            fontproperties=FontProperties(fname=font_path, size=20, weight='bold'),
            color=color, ha='center', va='center', alpha=0.9, zorder=4)

# Colorbar
sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
sm.set_array([])
cbar = plt.colorbar(sm, ax=ax, shrink=0.6, aspect=30, pad=0.02)
cbar.set_label('换手率', fontproperties=FontProperties(fname=font_path, size=14), color=TEXT_COLOR)
cbar.ax.tick_params(colors=TEXT_COLOR, labelsize=12)
cbar.outline.set_edgecolor(SPINE_COLOR)

# Legend
# Legend（用截断后的P90值作为最大参考）
max_show = int(q90_count)
for n, sz in [(10, 10**0.7*250), (30, 30**0.7*250), (max_show, max_show**0.7*250)]:
    ax.scatter([], [], s=sz, c=TEXT_DIM, alpha=0.5,
               edgecolors='none', label=f'{n}只')
legend = ax.legend(title='成分股数', loc='lower right', fontsize=11,
                   title_fontsize=12, facecolor=PANEL_COLOR,
                   edgecolor=SPINE_COLOR, labelcolor=TEXT_COLOR)

ax.set_title('申万二级行业全景（131个）| 资金 vs 活跃度',
             fontproperties=font_prop_title, color=TEXT_COLOR, pad=20)

plt.tight_layout()
out = os.path.expanduser("~/Projects/stock/output/industry/industry_l2_quadrant.png")
fig.savefig(out, dpi=180, bbox_inches='tight', facecolor=fig.get_facecolor())
plt.close()
print(f"OK {out}")
print(f"Industries: {len(df)}, Median amount: {median_amt:.1f}亿, Median turnover: {median_turn:.2f}%")
print(f"Axis range: [{x_min:.1f}, {x_max:.1f}]亿 × [{y_min:.2f}, {y_max:.2f}]%")
print(f"Clipped: {clipped.sum()} pos ({clipped_right.sum()} right, {clipped_top.sum()} top)")
print(f"Size clipped: {clipped_size.sum()} industries (>{q90_count:.0f} stocks), P90={q90_count:.0f}")
