"""
Regime Filter — 大盘环境过滤器（反转策略专用版）
==================================================

反转策略的核心洞察：信号在市场恐慌时最强，在牛市中几乎无效。
因此，regime filter 的逻辑与传统趋势策略完全相反：

信号强度按市场状态：
  严重熊市 (price < 0.9*MA250): IC=+0.138, alpha=+2.59% → 满仓甚至加码 (1.1)
  熊市   (price < MA250):       IC=+0.064, alpha=+1.91% → 高仓位 (0.9)
  牛市   (price > MA250):       IC=+0.003, alpha=+0.65% → 低仓位 (0.5-0.7)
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
        # IC=+0.138, alpha=+2.59%/20d, hit rate=63%
        # 信号在此环境最强，最大 conviction
        severe_bear = s < ma * 0.9
        regime_scale[severe_bear] = 1.1

        # --- 普通熊市: price < MA250 but not severe ---
        # IC=+0.064, alpha=+1.91%/20d
        bear = (s < ma) & ~severe_bear
        regime_scale[bear] = 0.9

        # --- 牛市: price >= MA250 ---
        # IC=+0.003, alpha=+0.65%/20d — 信号很弱
        bull = (s >= ma) & ~ma.isna()
        # 牛市中还要看斜率：上涨趋势中反转完全失效，横盘/回调时略有机会
        regime_scale[bull & (slope > 0)] = 0.5   # Trending up — reversal doesn't work
        regime_scale[bull & (slope <= 0)] = 0.7   # Sideways/dipping — some opportunity

        # 3. warmup 期（MA 未计算出来）默认 1.0
        #    反转策略需要早期参与，不限制
        regime_scale[ma.isna()] = 1.0

        # 4. 3 日 EMA 平滑（比之前的 span=5 更快响应）
        #    反转策略需要快速响应市场状态变化
        regime_scale = regime_scale.ewm(span=3, adjust=False).mean()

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
