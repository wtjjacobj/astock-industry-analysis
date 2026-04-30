"""
全局配置 — astock-industry-analysis v2

将所有阈值、路径、超参数集中到这里，避免散落在各脚本中。
"""
from __future__ import annotations
import os
from dataclasses import dataclass, field
from typing import Literal


# ═══════════════════════════════════════════════════════════════════
# 数据路径（按你的实际环境调整）
# ═══════════════════════════════════════════════════════════════════
DB_PATH = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
HOLDER_DB = os.path.expanduser("~/Projects/stock/data/holder.db")

# 输出目录
OUTDIR = os.path.expanduser("~/Projects/stock/output/v2")
os.makedirs(OUTDIR, exist_ok=True)


# ═══════════════════════════════════════════════════════════════════
# 回测期 & 样本外
# ═══════════════════════════════════════════════════════════════════
BACKTEST_START = "2016-01-01"
# 样本外起点：之后的所有日期都不参与调参，仅用于验证
OOS_START = "2024-04-30"


# ═══════════════════════════════════════════════════════════════════
# 策略模式
# ═══════════════════════════════════════════════════════════════════
# 'blend': 原有 A+C 连续化混合（默认）
# 'a10'  : 纯 A10 策略（60日MA偏离 < -20% 的二值信号）
# 'a9'   : A9 策略（回撤>20% + 换手率极低）
STRATEGY_MODE = "blend"  # Claude审计：a9是A1-A10 grid search产物，blend更稳健


# ═══════════════════════════════════════════════════════════════════
# 资金 & 仓位
# ═══════════════════════════════════════════════════════════════════
INITIAL_CAPITAL = 400_000.0          # 40 万本金
TARGET_POSITIONS = 8                 # 目标持仓数
MAX_POSITIONS = 8                    # 持仓硬上限
MAX_PER_L1 = 2                       # 单 L1 一级行业最多 2 个仓位
MAX_WEIGHT_PER_STOCK = 0.15          # 单股仓位上限 15%
MIN_LOT = 100                        # A 股最小一手
MAX_SINGLE_PCT = 0.15                # 单股不超过总资产15%

# ═══════════════════════════════════════════════════════════════════
# 交易成本（双边）
# ═══════════════════════════════════════════════════════════════════
COMMISSION = 0.00025                 # 佣金，万 2.5
STAMP_TAX = 0.0005                   # 印花税，仅卖方
TRANSFER_FEE = 0.00001               # 过户费
SLIPPAGE = 0.001                     # 滑点估计 (10bp)，超跌股偏保守
COST_RATE = 0.0013                   # 双边交易成本（简化版）

# ═══════════════════════════════════════════════════════════════════
# 第 1 层：行业信号
# ═══════════════════════════════════════════════════════════════════
WARMUP_DAYS = 120                    # 因子需要的最小历史

# 反转主导信号（A 类）— 连续打分而非二值
A_DD_LOOKBACK = 20                   # 回撤计算窗口
A_DD_THRESHOLD = -0.10               # 至少跌 10% 才算候选（连续衰减用）
A_COLD_FACTOR_MIN_PCT = 0.20         # 冷门因子定义：分位 < 20% 算"冷"
A_MIN_COLD_FACTORS = 3               # 至少 3 个因子在冷区才能进入候选

# A10 策略：60日MA偏离阈值
SIGNAL_TOP_A_THRESHOLD = -20         # A10策略：60日MA偏离阈值（%）

# 动量类信号（C 类）— 用连续 z-score 替代离散桶
C_MA60_ZSCORE_DROP = 1.0             # MA60 偏离 z-score 单日下跳 ≥ 1σ
C_MA60_PERCENTILE_MAX = 0.20         # 当前分位 < 20%
C_ZSCORE_WINDOW = 120               # C-score z-score 时序标准化窗口

# 行业信号合成权重
SIGNAL_BLEND_A = 0.7                 # A 类（反转）权重
SIGNAL_BLEND_C = 0.3                 # C 类（动量）权重

# 大盘 regime filter
INDEX_CODE = "SH000001"              # 全A等权指数作为 regime 基准
REGIME_MA_LONG = 250                 # 长期趋势线
REGIME_MA_WINDOW = 250               # 大盘MA250判断
REGIME_SLOPE_DAYS = 20               # 斜率计算窗口
REGIME_BEAR_REDUCE = 0.5             # 熊市仓位上限 = 正常 × 0.5
REGIME_ENABLED = True                # 启用regime filter


# ═══════════════════════════════════════════════════════════════════
# 第 2 层：个股选择 — 反转主导（60% 反转 + 40% 质量过滤）
# ═══════════════════════════════════════════════════════════════════
# 因子合成权重
FACTOR_WEIGHTS = {
    # 反转因子组（合计 60%）
    "rev_20d_ret": 0.30,             # 20 日反转
    "rev_5d_ret": 0.15,              # 5 日反转
    "rev_dd_from_high": 0.15,        # 离 60 日高点距离
    # 质量因子组（合计 40%）
    "qual_roe": 0.10,                # ROE TTM
    "qual_debt_ratio": 0.10,         # 资产负债率（取负）
    "qual_goodwill_ratio": 0.10,     # 商誉 / 净资产（取负）
    "qual_op_margin": 0.10,          # 销售净利率
}

# 流动性下限（被动过滤）
MIN_AMOUNT = 30_000_000              # 日均成交额 ≥ 3000 万
MIN_AMOUNT_LOOKBACK = 20

# 风险负面过滤
EXCLUDE_ST = True
EXCLUDE_SUSPEND = True               # 当日停牌排除
MAX_PLEDGE_RATIO = 0.30              # 大股东质押比例 < 30%
MAX_GOODWILL_RATIO = 0.50            # 商誉/净资产 < 50%
MAX_RECENT_DECLINE = -0.40           # 20 日跌幅 < -40% 直接排除（接刀风险）
EXCLUDE_PROFIT_WARN = True           # 排除最近 60 天发布业绩预亏的
EXCLUDE_LOCKUP_RELEASE_DAYS = 30     # 30 天内有解禁压力的剔除

# 每行业取多少只候选
TOP_N_PER_INDUSTRY = 3               # 行业内打分前 3 进入组合候选池


# ═══════════════════════════════════════════════════════════════════
# 第 3 层：组合管理 & 风控
# ═══════════════════════════════════════════════════════════════════
HOLD_DAYS = 15                       # 持仓周期 15 个交易日（Claude：35天匹配IC峰值=过拟合IC曲线）
STOPLOSS_PCT = -0.10                 # 个股止损 -10%（Claude审计后修正：-8%太频繁，-15%太宽）
STOP_LOSS_PCT = -0.10                # 个股止损线 -10%（兼容命名）
TAKEPROFIT_PCT = 0.20                # 止盈 +20%（可选）
USE_STOPLOSS = True                  # 启用止损（Claude审计：禁用止损=选择偏差）
USE_TAKEPROFIT = False
SCORE_DROP_THRESHOLD = 0.5           # 行业分数塌方退出阈值（Claude建议：0.3太敏感，0.5更稳健）
USE_SCORE_DROP_EXIT = True           # 启用信号失效退出（Claude：信号消失=持有逻辑消失）

# 行业内权重
WeightingScheme = Literal["equal", "score"]
INTRA_INDUSTRY_WEIGHTING: WeightingScheme = "score"

# 行业间权重
InterIndustryScheme = Literal["equal", "risk_parity", "score"]
INTER_INDUSTRY_WEIGHTING: InterIndustryScheme = "score"


# ═══════════════════════════════════════════════════════════════════
# 回测细节
# ═══════════════════════════════════════════════════════════════════
ENTRY_PRICE = "next_open"            # 次日开盘价入场
EXIT_PRICE = "open"                  # 退出也用开盘价
REBALANCE_FREQ_DAYS = 5              # 每5个交易日rebalance（平衡信号捕捉和换手成本）

# 输出
SAVE_TRADES = True
SAVE_NAV = True
PLOT_NAV = True


@dataclass
class Config:
    """以 dataclass 形式暴露所有参数，便于代码里以 cfg.xxx 访问"""
    db_path: str = DB_PATH
    holder_db: str = HOLDER_DB
    outdir: str = OUTDIR

    backtest_start: str = BACKTEST_START
    oos_start: str = OOS_START

    initial_capital: float = INITIAL_CAPITAL
    target_positions: int = TARGET_POSITIONS
    max_positions: int = MAX_POSITIONS
    max_per_l1: int = MAX_PER_L1
    max_weight_per_stock: float = MAX_WEIGHT_PER_STOCK

    commission: float = COMMISSION
    stamp_tax: float = STAMP_TAX
    transfer_fee: float = TRANSFER_FEE
    slippage: float = SLIPPAGE

    warmup_days: int = WARMUP_DAYS
    hold_days: int = HOLD_DAYS
    stoploss_pct: float = STOPLOSS_PCT
    use_stoploss: bool = USE_STOPLOSS
    use_takeprofit: bool = USE_TAKEPROFIT
    use_score_drop_exit: bool = USE_SCORE_DROP_EXIT
    rebalance_freq_days: int = REBALANCE_FREQ_DAYS

    factor_weights: dict = field(default_factory=lambda: FACTOR_WEIGHTS)


# 默认全局实例
CFG = Config()
