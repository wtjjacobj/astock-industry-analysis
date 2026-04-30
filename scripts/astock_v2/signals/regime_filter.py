"""
Regime Filter — 大盘环境过滤器（连续化版本）
============================================

输出每天一个 [0, 1] 的连续"激进度"系数，而非离散的 3 档。

逻辑：
- 基于 price vs MA250 的偏离百分比，通过 sigmoid 映射到 [0, 1]
- 斜率 < 0 时额外打 8 折
- 正常市场：clamp 到 [0.2, 1.0]（最差也保留 20% 仓位）
- 严重熊市（price < 0.9 * MA250）：clamp 到 [0.0, 0.3]
- 5 日 EMA 平滑，避免仓位突变
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .. import config as C


def _sigmoid(x: np.ndarray | float) -> np.ndarray | float:
    """Numerically stable sigmoid"""
    return np.where(x >= 0,
                    1 / (1 + np.exp(-x)),
                    np.exp(x) / (1 + np.exp(x)))


class RegimeFilter:
    def __init__(self, index_close: pd.Series,
                 ma_long: int = None,
                 slope_days: int = None):
        self.index_close = index_close.dropna() if index_close is not None else None
        self.ma_long = ma_long or C.REGIME_MA_LONG
        self.slope_days = slope_days or C.REGIME_SLOPE_DAYS
        self._scale: pd.Series | None = None

    def compute(self) -> pd.Series:
        """返回 dates → 仓位激进度系数 ∈ [0, 1]（连续值）"""
        if self.index_close is None or len(self.index_close) == 0:
            return pd.Series(dtype=float)

        s = self.index_close
        ma = s.rolling(self.ma_long).mean()

        # 1. 价格 vs MA250 的偏离百分比
        price_vs_ma_pct = (s - ma) / ma * 100  # e.g. -15 means 15% below MA250

        # 2. 斜率用百分比变化（而非绝对价格变化），消除指数点位漂移偏差
        slope = s.pct_change(self.slope_days)

        # 3. sigmoid 映射: 中心在 0（即价格 = MA250 时 score=0.5）
        #    /5 控制灵敏度：偏离 5% → sigmoid(1)=0.73，偏离 -5% → sigmoid(-1)=0.27
        regime_score = pd.Series(
            _sigmoid((price_vs_ma_pct.values - 0) / 5),
            index=s.index
        )

        # 4. 斜率 < 0 时打 8 折（趋势向下时更保守）
        regime_score[slope < 0] *= 0.8

        # 5. 严重熊市（价格低于 MA250 的 90%，即偏离 > -10%）单独 clamp
        severe_bear = s < ma * 0.9
        # 正常范围: [0.2, 1.0]
        regime_score = regime_score.clip(0.2, 1.0)
        # 严重熊市: [0.0, 0.3]
        regime_score[severe_bear] = regime_score[severe_bear].clip(0.0, 0.3)

        # 6. warmup 期（MA 未计算出来）默认 1.0
        regime_score[ma.isna()] = 1.0

        # 7. 5 日 EMA 平滑，避免仓位突然跳变
        regime_score = regime_score.ewm(span=5, adjust=False).mean()

        self._scale = regime_score
        return regime_score

    def aligned_to(self, dates: pd.DatetimeIndex) -> pd.Series:
        """对齐到目标日期 (用 ffill 处理周末)"""
        if self._scale is None:
            self.compute()
        if self._scale is None or len(self._scale) == 0:
            return pd.Series(1.0, index=dates)
        return self._scale.reindex(dates, method='ffill').fillna(1.0)
