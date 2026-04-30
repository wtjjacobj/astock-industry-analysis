"""
风险管理 — 个股层、组合层
=========================

回测引擎在每根 bar 调用 RiskManager.check 来决定是否提前平仓。

规则：
  - 个股止损：相对入场价跌幅超过 STOPLOSS_PCT
  - 个股止盈：超过 TAKEPROFIT_PCT (可关闭)
  - 持有天数：达到 HOLD_DAYS (按实际交易日计算) 强制退出
  - 组合层：今日 regime_scale 比上一日骤降 (>0.3) → 触发降仓
  - 行业分数塌方退出：可通过 USE_SCORE_DROP_EXIT 关闭
"""
from __future__ import annotations
import logging
from dataclasses import dataclass
from typing import Literal, Optional, Sequence

import numpy as np
import pandas as pd

from .. import config as C

log = logging.getLogger(__name__)

ExitReason = Literal["stoploss", "takeprofit", "max_hold", "regime_cut",
                     "score_drop", "other"]


@dataclass
class ExitDecision:
    should_exit: bool
    reason: Optional[ExitReason] = None
    info: str = ""


class RiskManager:
    def __init__(self,
                 stoploss_pct: float = None,
                 takeprofit_pct: float = None,
                 hold_days: int = None,
                 use_stoploss: bool = None,
                 use_takeprofit: bool = None,
                 trading_dates: Optional[Sequence[pd.Timestamp]] = None):
        self.stoploss_pct = stoploss_pct if stoploss_pct is not None else C.STOPLOSS_PCT
        self.takeprofit_pct = takeprofit_pct if takeprofit_pct is not None else C.TAKEPROFIT_PCT
        self.hold_days = hold_days or C.HOLD_DAYS
        self.use_stoploss = C.USE_STOPLOSS if use_stoploss is None else use_stoploss
        self.use_takeprofit = C.USE_TAKEPROFIT if use_takeprofit is None else use_takeprofit
        self.use_score_drop_exit = getattr(C, 'USE_SCORE_DROP_EXIT', False)
        # 交易日历：用于精确计算持仓交易日天数
        self.trading_dates: Optional[pd.DatetimeIndex] = None
        if trading_dates is not None:
            self.trading_dates = pd.DatetimeIndex(trading_dates)

    def _trading_days_held(self, entry_date: pd.Timestamp, today: pd.Timestamp) -> int:
        """计算实际交易日天数（而非日历天数）"""
        if self.trading_dates is not None:
            mask = (self.trading_dates >= entry_date) & (self.trading_dates <= today)
            # 减去 entry_date 本身（第0天），得到持仓经过的交易日数
            return int(mask.sum()) - 1
        # fallback: 日历天数 × 0.71 ≈ 交易日
        return (today - entry_date).days

    def check(self,
              entry_price: float,
              current_price: float,
              days_held: int,
              cur_industry_score: float = None,
              entry_industry_score: float = None,
              entry_date: pd.Timestamp = None,
              today: pd.Timestamp = None,
              current_low: float = None,
              ) -> ExitDecision:
        """对单只持仓做风控判定

        Parameters
        ----------
        entry_date, today : 传入后用于精确计算交易日天数（优先于 days_held）
        current_low : 当日最低价，用于 gap-down 保护检测
        """
        if entry_price is None or current_price is None or pd.isna(current_price):
            return ExitDecision(should_exit=False)

        ret = current_price / entry_price - 1.0

        # 止损（含盘中低价保护）
        # 使用盘中最低价判断：即使收盘价未触及止损线，
        # 盘中低点触及也应触发止损（更贴近真实市价止损单行为）
        low_ret = None
        if current_low is not None and not np.isnan(current_low):
            low_ret = current_low / entry_price - 1.0

        # 止损触发条件：收盘价触线 OR 盘中最低价触线
        trigger_ret = None
        if self.use_stoploss:
            if ret <= self.stoploss_pct:
                trigger_ret = ret
            elif low_ret is not None and low_ret <= self.stoploss_pct:
                trigger_ret = low_ret
                log.info("盘中低价触发止损: 最低亏损 %.1f%%, 收盘亏损 %.1f%%",
                         low_ret * 100, ret * 100)

        if trigger_ret is not None:
            # gap-down 告警
            if trigger_ret < self.stoploss_pct * 1.5:
                log.warning("gap-down 保护触发: 实际亏损 %.1f%%, 止损线 %.1f%%",
                            trigger_ret * 100, self.stoploss_pct * 100)
            return ExitDecision(should_exit=True, reason="stoploss",
                                info=f"亏损{trigger_ret*100:.1f}%触发止损")

        # 止盈
        if self.use_takeprofit and ret >= self.takeprofit_pct:
            return ExitDecision(should_exit=True, reason="takeprofit",
                                info=f"盈利{ret*100:.1f}%触发止盈")

        # 最大持有（优先用交易日计算）
        actual_days = days_held
        if entry_date is not None and today is not None:
            actual_days = self._trading_days_held(entry_date, today)
        if actual_days >= self.hold_days:
            return ExitDecision(should_exit=True, reason="max_hold",
                                info=f"持仓满 {actual_days} 个交易日")

        # 行业分数大幅塌方（信号失效）— 信号消失=持有逻辑消失
        if self.use_score_drop_exit:
            threshold = getattr(C, 'SCORE_DROP_THRESHOLD', 0.5)
            if (cur_industry_score is not None
                    and entry_industry_score is not None
                    and not pd.isna(cur_industry_score)
                    and entry_industry_score - cur_industry_score > threshold):
                return ExitDecision(should_exit=True, reason="score_drop",
                                    info=f"行业分数较入场时下降>{threshold}")

        return ExitDecision(should_exit=False)
