"""
Regime Filter — 大盘环境过滤器
================================

IC是相对排序能力，不是绝对收益。熊市IC高只说明猜对了相对顺序。
在系统性下跌中所有行业都跌，IC高≠赚钱。因此不减仓是错的。

仓位策略：
  严重熊市 (price < 0.9*MA250): 减仓到 0.5
  熊市   (price < MA250):       减仓到 0.7
  牛市   (price > MA250):       满仓 1.0
  牛市下跌中 (slope < 0):       微减到 0.8
"""
from __future__ import annotations
import numpy as np
import pandas as pd

from .. import config as C


class RegimeFilter:
    def __init__(self, index_close: pd.Series,
                 ma_long: int = None,
                 slope_days: int = None):
        self.index_close = index_close.dropna() if index_close is not None else None
        self.ma_long = ma_long or C.REGIME_MA_LONG
        self.slope_days = slope_days or C.REGIME_SLOPE_DAYS
        self._scale: pd.Series | None = None

    def compute(self) -> pd.Series:
        """返回 dates → 仓位激进度系数（连续值）

        反转策略的 regime：市场越惨，信号越强，仓位越大。
        """
        if self.index_close is None or len(self.index_close) == 0:
            return pd.Series(dtype=float)

        s = self.index_close
        ma = s.rolling(self.ma_long).mean()

        # 1. 斜率用百分比变化，消除指数点位漂移偏差
        slope = s.pct_change(self.slope_days)

        # 2. 构建反转策略的 regime scale
        #    核心：市场越差 → 信号越强 → 仓位越大
        regime_scale = pd.Series(np.nan, index=s.index, dtype=float)

        # --- 严重熊市: price < 0.9 * MA250 ---
        # IC高但IC≠PnL，系统性下跌中减仓保护本金
        severe_bear = s < ma * 0.9
        regime_scale[severe_bear] = 0.5

        # --- 普通熊市: price < MA250 but not severe ---
        bear = (s < ma) & ~severe_bear
        regime_scale[bear] = 0.7

        # --- 牛市: price >= MA250 ---
        bull = (s >= ma) & ~ma.isna()
        regime_scale[bull & (slope > 0)] = 1.0   # 正常满仓
        regime_scale[bull & (slope <= 0)] = 0.8   # 下跌中微减

        # 3. warmup 期（MA 未计算出来）默认 1.0
        regime_scale[ma.isna()] = 1.0

        # 4. 5 日 EMA 平滑
        regime_scale = regime_scale.ewm(span=5, adjust=False).mean()

        # 5. 处理残留 NaN（slope 首几行为 NaN）
        regime_scale = regime_scale.fillna(1.0)

        self._scale = regime_scale
        return regime_scale

    def aligned_to(self, dates: pd.DatetimeIndex) -> pd.Series:
        """对齐到目标日期 (用 ffill 处理周末)"""
        if self._scale is None:
            self.compute()
        if self._scale is None or len(self._scale) == 0:
            return pd.Series(1.0, index=dates)
        return self._scale.reindex(dates, method='ffill').fillna(1.0)
