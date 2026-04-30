"""
回测引擎 — 现金账户级模拟
==========================

核心特性：
  - 真实"现金 + 股票"账户，而非"日均收益"伪净值
  - 入场用次日开盘价（避免 look-ahead）
  - 双边扣交易成本（佣金 + 印花税 + 滑点）
  - 个股级 P&L
  - 支持样本内 / 样本外切分
  - 持仓管理：每日检查止损 / 持仓到期 / 信号变弱 → 退出
  - 信号触发：每周/每日 rebalance 一次目标持仓

使用示例：
    engine = BacktestEngine(market, fundamentals, risk, names, l1_map)
    result = engine.run(start='2017-01-01', end='2026-04-30',
                        oos_start='2024-04-30')
    result.summary()
"""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import List, Optional, Dict
import math

import numpy as np
import pandas as pd

from .. import config as C
from ..data.loader import MarketPanel, FundamentalsPanel, RiskPanel
from ..signals.industry_scorer import IndustryScorer, IndustryScores
from ..signals.regime_filter import RegimeFilter
from ..selection.stock_selector import StockSelector
from ..portfolio.allocator import PortfolioAllocator, TargetPosition
from ..portfolio.risk_manager import RiskManager


# ═══════════════════════════════════════════════════════════════════
# 数据结构
# ═══════════════════════════════════════════════════════════════════
@dataclass
class Position:
    """单一持仓"""
    code: str
    name: str
    industry: str
    l1: str
    shares: int
    entry_price: float
    entry_date: pd.Timestamp
    entry_industry_score: float
    cost_basis: float           # 入场总成本（含费）

    def market_value(self, price: float) -> float:
        if pd.isna(price):
            return self.shares * self.entry_price  # 停牌按入场价代替
        return self.shares * price

    def days_held(self, today: pd.Timestamp) -> int:
        return (today - self.entry_date).days


@dataclass
class Trade:
    code: str
    name: str
    industry: str
    side: str                   # "buy" / "sell"
    date: pd.Timestamp
    price: float
    shares: int
    amount: float
    fee: float
    reason: str = ""


@dataclass
class BacktestResult:
    nav: pd.Series                          # 总净值（基数 1.0）
    cash: pd.Series
    positions_value: pd.Series
    n_positions: pd.Series
    trades: pd.DataFrame
    daily_positions: pd.DataFrame           # 每日持仓快照
    metadata: dict = field(default_factory=dict)

    def summary(self):
        from .analytics import summary_table
        return summary_table(self)


# ═══════════════════════════════════════════════════════════════════
# 引擎
# ═══════════════════════════════════════════════════════════════════
class BacktestEngine:
    def __init__(self,
                 market: MarketPanel,
                 fundamentals: Optional[FundamentalsPanel] = None,
                 risk: Optional[RiskPanel] = None,
                 names: Optional[dict] = None,
                 l1_map: Optional[dict] = None,
                 index_close: Optional[pd.Series] = None,
                 initial_capital: float = None,
                 rebalance_every: int = 5,
                 ):
        self.market = market
        self.fundamentals = fundamentals
        self.risk = risk
        self.names = names or {}
        self.l1_map = l1_map or {}
        self.initial_capital = initial_capital or C.INITIAL_CAPITAL
        # 从配置读取 rebalance 频率，而非硬编码
        self.rebalance_every = rebalance_every if rebalance_every != 5 else getattr(C, 'REBALANCE_FREQ_DAYS', 5)

        # 子模块
        self.scorer = IndustryScorer(market)
        self.scores: Optional[IndustryScores] = None
        self.selector = StockSelector(market, fundamentals, risk, names)
        self.allocator = PortfolioAllocator()
        self.regime = RegimeFilter(index_close)
        self.regime.compute()
        # 传入交易日历给 RiskManager，用于精确计算持仓交易日
        self.risk_mgr = RiskManager(trading_dates=market.dates)
        # 保存基准指数数据
        self._index_close = index_close

    # ─────────────────────────────────────────────
    # 交易成本
    # ─────────────────────────────────────────────
    def _buy_cost(self, amount: float) -> float:
        """买入费用：佣金 + 过户费 + 滑点"""
        return amount * (C.COMMISSION + C.TRANSFER_FEE + C.SLIPPAGE)

    def _sell_cost(self, amount: float) -> float:
        """卖出费用：佣金 + 印花税 + 过户费 + 滑点"""
        return amount * (C.COMMISSION + C.STAMP_TAX + C.TRANSFER_FEE + C.SLIPPAGE)

    # ─────────────────────────────────────────────
    # 主回测循环
    # ─────────────────────────────────────────────
    def run(self,
            start: Optional[str] = None,
            end: Optional[str] = None,
            oos_start: Optional[str] = None,
            verbose: bool = True,
            ) -> BacktestResult:
        m = self.market
        all_dates = m.dates
        warmup = C.WARMUP_DAYS

        start = pd.Timestamp(start) if start else all_dates[warmup]
        end = pd.Timestamp(end) if end else all_dates[-1]

        # 1. 一次性算出整段时间的行业分数
        if verbose:
            print(f"\n{'═'*60}\n  开始回测  {start.date()} ~ {end.date()}\n{'═'*60}")
        self.scores = self.scorer.score()

        # regime
        regime_series = self.regime.aligned_to(all_dates)

        # 2. 状态变量
        cash = self.initial_capital
        positions: Dict[str, Position] = {}
        trades: List[Trade] = []
        nav_records = []
        cash_records = []
        pos_records = []
        n_pos_records = []
        daily_snap = []
        date_records = []

        # 3. 主循环
        backtest_dates = all_dates[(all_dates >= start) & (all_dates <= end)]
        last_rebalance_idx = -10**9

        for i, date in enumerate(backtest_dates):
            # ─── 第一步：评估当前持仓的退出 ───
            to_close = []
            for code, pos in positions.items():
                if code not in m.stk_close.columns:
                    continue
                cur_price = m.stk_close.loc[date, code] if date in m.stk_close.index else np.nan

                # 获取当日最低价（用于 gap-down 保护检测）
                current_low = np.nan
                if hasattr(m, 'stk_low') and code in m.stk_low.columns and date in m.stk_low.index:
                    current_low = m.stk_low.loc[date, code]

                # 如果是被退市/不见的，按入场价平仓（保守）
                if pd.isna(cur_price):
                    cur_price = pos.entry_price

                # 当前行业分数
                cur_ind_score = (self.scores.blend.loc[date, pos.industry]
                                 if pos.industry in self.scores.blend.columns
                                 and date in self.scores.blend.index
                                 else np.nan)

                decision = self.risk_mgr.check(
                    entry_price=pos.entry_price,
                    current_price=cur_price,
                    days_held=pos.days_held(date),
                    cur_industry_score=cur_ind_score,
                    entry_industry_score=pos.entry_industry_score,
                    entry_date=pos.entry_date,
                    today=date,
                    current_low=current_low,
                )
                if decision.should_exit:
                    to_close.append((code, pos, decision.reason, decision.info, cur_price))

            # 执行平仓（用次日开盘价；这里简化为当日收盘价，因为停损实时触发更现实）
            # 真实做法：当日触发 → 次日开盘平。下面用次日 open 实现：
            for code, pos, reason, info, cur_price in to_close:
                next_idx = i + 1
                if next_idx >= len(backtest_dates):
                    exec_price = cur_price  # 最后一天直接收盘价平
                else:
                    next_date = backtest_dates[next_idx]
                    try:
                        exec_price = float(m.stk_open.loc[next_date, code])
                        if not np.isfinite(exec_price) or exec_price <= 0:
                            exec_price = cur_price
                    except (KeyError, TypeError, ValueError):
                        exec_price = cur_price
                # 止损滑点已包含在 SLIPPAGE 配置中，不额外惩罚

                proceeds = pos.shares * exec_price
                fee = self._sell_cost(proceeds)
                cash += proceeds - fee
                trades.append(Trade(code=code, name=pos.name, industry=pos.industry,
                                    side='sell',
                                    date=backtest_dates[min(next_idx, len(backtest_dates)-1)],
                                    price=exec_price, shares=pos.shares,
                                    amount=proceeds, fee=fee,
                                    reason=f"{reason}({info})"))
                positions.pop(code)

            # ─── 第二步：决定是否 rebalance（每 N 天一次）───
            should_rebalance = (i - last_rebalance_idx) >= self.rebalance_every

            if should_rebalance and i + 1 < len(backtest_dates):
                # 当日决策 → 次日开盘建仓
                decision_date = date
                exec_date = backtest_dates[i + 1]

                regime_scale = float(regime_series.get(decision_date, 1.0))

                # a) Top 行业
                ind_picks = self.scorer.select_top_industries(
                    self.scores, decision_date,
                    top_n=max(C.MAX_POSITIONS, 8),
                    max_per_l1=C.MAX_PER_L1,
                    l1_map=self.l1_map,
                )
                if not ind_picks.empty:
                    # b) 每行业 Top N 候选股
                    stock_picks = self.selector.select_top_n_per_industry(
                        decision_date,
                        ind_picks['industry'].tolist(),
                        top_n=C.TOP_N_PER_INDUSTRY,
                    )
                    if not stock_picks.empty:
                        # c) 生成目标仓位
                        targets = self.allocator.allocate(
                            ind_picks, stock_picks, regime_scale=regime_scale)

                        # d) 当前总资产 (用 exec_date 的 open 估值)
                        cur_value = self._portfolio_value(positions, decision_date)
                        total_capital = cash + cur_value
                        if not np.isfinite(total_capital) or total_capital <= 0:
                            continue

                        # e) 找出需要新开/加仓的（v2 暂只做 "新开+清仓" 不做加减仓）
                        cur_codes = set(positions.keys())
                        target_codes = {t.code for t in targets}
                        to_buy = [t for t in targets if t.code not in cur_codes]

                        # 已持但已不在目标 → 如果还没到强制退出，也保留持仓
                        # 这样组合具有惯性，避免高换手

                        # f) 用次日开盘价建仓
                        slots_left = C.MAX_POSITIONS - len(positions)
                        buys_executed = 0
                        for t in to_buy:
                            if buys_executed >= slots_left:
                                break
                            if t.code not in m.stk_open.columns:
                                continue
                            try:
                                price = float(m.stk_open.loc[exec_date, t.code])
                            except (KeyError, TypeError, ValueError):
                                price = np.nan
                            if not np.isfinite(price) or price <= 0:
                                continue

                            target_amount = total_capital * t.weight
                            if not np.isfinite(target_amount):
                                continue
                            shares = int(target_amount / price / C.MIN_LOT) * C.MIN_LOT
                            if shares < C.MIN_LOT:
                                continue
                            cost = shares * price
                            fee = self._buy_cost(cost)
                            if cash < cost + fee:
                                continue
                            cash -= (cost + fee)
                            positions[t.code] = Position(
                                code=t.code, name=t.name,
                                industry=t.industry, l1=t.l1,
                                shares=shares, entry_price=price,
                                entry_date=exec_date,
                                entry_industry_score=t.industry_score,
                                cost_basis=cost + fee,
                            )
                            trades.append(Trade(code=t.code, name=t.name,
                                                industry=t.industry, side='buy',
                                                date=exec_date, price=price,
                                                shares=shares, amount=cost, fee=fee,
                                                reason=f"signal(score={t.score:.2f})"))
                            buys_executed += 1

                        last_rebalance_idx = i

            # ─── 第三步：记录当日净值 ───
            mv = self._portfolio_value(positions, date)
            total = cash + mv
            nav_records.append(total / self.initial_capital)
            cash_records.append(cash)
            pos_records.append(mv)
            n_pos_records.append(len(positions))
            date_records.append(date)
            daily_snap.append({
                'date': date,
                'cash': cash, 'pos_value': mv, 'total': total,
                'n_pos': len(positions),
                'regime_scale': float(regime_series.get(date, 1.0)),
            })

            if verbose and (i % 250 == 0 or i == len(backtest_dates) - 1):
                print(f"  {date.date()}  NAV={total/self.initial_capital:.3f}  "
                      f"持仓={len(positions):>2}  现金={cash/1e4:.1f}万")

        # 4. 返回结果
        nav = pd.Series(nav_records, index=date_records, name='nav')
        cash_s = pd.Series(cash_records, index=date_records, name='cash')
        pos_s = pd.Series(pos_records, index=date_records, name='pos_value')
        n_s = pd.Series(n_pos_records, index=date_records, name='n_positions')
        trades_df = pd.DataFrame([t.__dict__ for t in trades])
        snap = pd.DataFrame(daily_snap).set_index('date')

        meta = {
            'start': start, 'end': end,
            'oos_start': pd.Timestamp(oos_start) if oos_start else None,
            'initial_capital': self.initial_capital,
            'rebalance_every': self.rebalance_every,
            'n_trades': len(trades_df),
        }

        # 基准 NAV（沪深300 / 上证指数归一化净值）
        benchmark_nav = None
        if self._index_close is not None and len(self._index_close) > 0:
            idx_aligned = self._index_close.reindex(date_records, method='ffill').dropna()
            if len(idx_aligned) > 0:
                benchmark_nav = (idx_aligned / idx_aligned.iloc[0])
                benchmark_nav.name = 'benchmark_nav'
                meta['benchmark_name'] = getattr(self._index_close, 'name', 'index')

        return BacktestResult(
            nav=nav, cash=cash_s, positions_value=pos_s,
            n_positions=n_s, trades=trades_df, daily_positions=snap,
            metadata=meta,
        )

    # ─────────────────────────────────────────────
    # 辅助：计算当前持仓市值
    # ─────────────────────────────────────────────
    def _portfolio_value(self, positions: Dict[str, Position],
                         date: pd.Timestamp) -> float:
        m = self.market
        v = 0.0
        for code, pos in positions.items():
            if code not in m.stk_close.columns or date not in m.stk_close.index:
                v += pos.shares * pos.entry_price
                continue
            p = m.stk_close.loc[date, code]
            if pd.isna(p):
                p = pos.entry_price
            v += pos.shares * p
        return v
