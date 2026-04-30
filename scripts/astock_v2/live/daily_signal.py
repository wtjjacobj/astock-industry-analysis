#!/usr/bin/env python3
"""
实盘每日信号生成器
==================

跑当日决策 → 输出明天开盘的:
  - 行业 Top 列表（含 A 类反转分 / C 类动量分 / 综合分）
  - 每个行业的候选股 Top 3（含反转分、质量分、风险负面状态）
  - 推荐目标仓位（含建议买入金额、股数）
  - 当前持仓需要平掉的（基于止损 / 持仓到期 / 信号衰退）

用法：
    python -m astock_v2.live.daily_signal
    或在你已有的脚本里：
        from astock_v2.live.daily_signal import run_daily_signal
        run_daily_signal(capital=400000)
"""
from __future__ import annotations
import os
import argparse
from datetime import datetime
from typing import Optional

import pandas as pd

from .. import config as C
from ..data.loader import DataLoader
from ..signals.industry_scorer import IndustryScorer
from ..signals.regime_filter import RegimeFilter
from ..selection.stock_selector import StockSelector
from ..portfolio.allocator import PortfolioAllocator


def run_daily_signal(capital: float = None,
                     date: Optional[str] = None,
                     verbose: bool = True):
    capital = capital or C.INITIAL_CAPITAL

    # 1. 加载数据
    loader = DataLoader(backtest_start='2024-01-01')   # 实盘只需近期数据
    market = loader.load_market(end_date=date)
    fund = loader.load_fundamentals(market)
    risk = loader.load_risk_panel(market)
    names = loader.load_names()
    l1_map = loader.load_industry_hierarchy()
    idx = loader.load_index()
    loader.close()

    if verbose:
        print(f"\n{'═'*70}")
        print(f"  📅 实盘信号  决策日 = {market.dates[-1].date()}")
        print(f"{'═'*70}")

    # 2. 行业分数
    scorer = IndustryScorer(market)
    scores = scorer.score()

    # 3. Regime
    regime = RegimeFilter(idx)
    regime_scale = float(regime.aligned_to(market.dates).iloc[-1])
    print(f"\n  Regime 系数: {regime_scale:.2f}  "
          f"(1.0=满仓, 0.5=熊市减半)")

    # 4. Top 行业（带 L1 去相关）
    today = market.dates[-1]
    ind_picks = scorer.select_top_industries(
        scores, today,
        top_n=max(C.MAX_POSITIONS, 8),
        max_per_l1=C.MAX_PER_L1, l1_map=l1_map,
    )

    print(f"\n  ┌─ 今日 Top {len(ind_picks)} 行业 ────────────")
    print(f"  │ {'行业':<28} {'综合分':>6} {'A反转':>6} {'C动量':>6} {'L1':<10}")
    print(f"  │ {'-'*70}")
    for _, row in ind_picks.iterrows():
        print(f"  │ {row['industry']:<28} {row['score']:>6.3f} "
              f"{row['a_score']:>6.3f} {row['c_score']:>6.3f} {row['l1']:<10}")

    # 5. 每行业 Top N 候选股
    selector = StockSelector(market, fund, risk, names)
    stock_picks = selector.select_top_n_per_industry(
        today, ind_picks['industry'].tolist(),
        top_n=C.TOP_N_PER_INDUSTRY,
    )

    print(f"\n  ┌─ 行业候选股 (各 Top {C.TOP_N_PER_INDUSTRY}) ────────")
    for ind in ind_picks['industry']:
        sub = stock_picks[stock_picks['industry'] == ind]
        if sub.empty:
            print(f"\n  ⚠️ [{ind}] 无符合过滤的个股")
            continue
        print(f"\n  ▎{ind}")
        for i, r in sub.iterrows():
            mark = "🎯" if i == sub.index[0] else "  "
            print(f"  {mark} {r['name']}({r['code']})  价格={r['price']:.2f}  "
                  f"20日={r['ret_20d']*100:+.1f}%  "
                  f"反转分={r['rev_score']:.2f}  质量分={r['qual_score']:.2f}")

    # 6. 配置
    allocator = PortfolioAllocator()
    targets = allocator.allocate(ind_picks, stock_picks,
                                 regime_scale=regime_scale)

    print(f"\n  ┌─ 推荐目标仓位 (本金 {capital/1e4:.0f}万, "
          f"regime {regime_scale:.2f}) ────")
    print(f"  │ {'股票':<20} {'行业':<22} {'权重%':>6} {'金额万':>8} {'股数':>7}")
    print(f"  │ {'-'*78}")
    total = 0.0
    for t in targets:
        amt = capital * t.weight
        shares = int(amt / t.price / C.MIN_LOT) * C.MIN_LOT
        actual = shares * t.price
        total += actual
        print(f"  │ {t.name[:18]:<20} {t.industry[:20]:<22} "
              f"{t.weight*100:>6.2f} {actual/1e4:>8.2f} {shares:>7}")
    print(f"  │ {'合计':<20} {'':<22} {'':<6} {total/1e4:>8.2f}")
    print(f"  │ 现金保留: {(capital - total)/1e4:.2f} 万")

    print(f"\n✅ 完成。建议次日开盘按以上权重建仓/调仓。")
    print(f"⚠️ 提示：本输出仅供回测结论的实盘对照，不构成投资建议。")
    return {
        'ind_picks': ind_picks,
        'stock_picks': stock_picks,
        'targets': targets,
        'regime_scale': regime_scale,
        'decision_date': today,
    }


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--capital', type=float, default=C.INITIAL_CAPITAL,
                   help='本金（默认 40 万）')
    p.add_argument('--date', type=str, default=None,
                   help='指定决策日（默认最新数据日）')
    args = p.parse_args()
    run_daily_signal(capital=args.capital, date=args.date)


if __name__ == "__main__":
    main()
