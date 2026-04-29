"""行业多维分析v2 - 全局配置"""
import os

DB_PATH = os.path.expanduser('~/Projects/stock/data/stock_enhanced.db')
OUTPUT_DIR = os.path.expanduser('~/Projects/stock/output/industry')

# 申万31行业评分权重
WEIGHTS = {
    's_mom_1d':   0.10,
    's_mom_5d':   0.15,
    's_mom_20d':  0.05,
    's_amount':   0.08,   # 保留：绝对成交额（总资金规模）
    's_turnover': 0.07,   # 新增：市值加权换手率（活跃度）
    's_advance':  0.05,   # 上涨家数比：调低
    's_lhb':      0.15,   # 龙虎榜：调低
    's_tech':     0.20,   # 技术信号
    's_vol':      0.15,   # 量价趋势
}

# 技术信号阈值
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30
BOLL_OVERBOUGHT = 80
BOLL_OVERSOLD = 20

# 可视化
TOP_N = 10  # 默认展示行业数
HEATMAP_DAYS = 20  # 热力图回溯天数
