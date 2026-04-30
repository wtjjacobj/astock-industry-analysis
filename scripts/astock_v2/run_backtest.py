#!/usr/bin/env python3
"""
回测主入口
==========

用法：
    python -m astock_v2.run_backtest                  # 默认参数
    python -m astock_v2.run_backtest --start 2017-01-01 --oos 2024-04-30
"""
from __future__ import annotations
import argparse
import os

import pandas as pd

from . import config as C
from .data.loader import DataLoader
from .backtest.engine import BacktestEngine
from .backtest.analytics import plot_equity


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--start', type=str, default=C.BACKTEST_START)
    p.add_argument('--end', type=str, default=None)
    p.add_argument('--oos', type=str, default=C.OOS_START)
    p.add_argument('--capital', type=float, default=C.INITIAL_CAPITAL)
    p.add_argument('--rebalance', type=int, default=5,
                   help='每 N 个交易日 rebalance 一次（默认 5 = 每周）')
    args = p.parse_args()

    # 1. 加载数据
    loader = DataLoader(backtest_start=args.start)
    market = loader.load_market(end_date=args.end)
    fund = loader.load_fundamentals(market)
    risk = loader.load_risk_panel(market)
    names = loader.load_names()
    l1_map = loader.load_industry_hierarchy()
    idx = loader.load_index()
    loader.close()

    # 2. 跑回测
    engine = BacktestEngine(
        market=market, fundamentals=fund, risk=risk,
        names=names, l1_map=l1_map, index_close=idx,
        initial_capital=args.capital,
        rebalance_every=args.rebalance,
    )
    result = engine.run(start=args.start, end=args.end, oos_start=args.oos)

    # 3. 输出
    print("\n" + "═"*70)
    print("  📊 业绩报告")
    print("═"*70)
    print(result.summary().to_string())

    # 保存
    os.makedirs(C.OUTDIR, exist_ok=True)
    nav_path = os.path.join(C.OUTDIR, 'nav.csv')
    trades_path = os.path.join(C.OUTDIR, 'trades.csv')
    fig_path = os.path.join(C.OUTDIR, 'equity.png')

    result.nav.to_csv(nav_path)
    result.trades.to_csv(trades_path, index=False)
    plot_equity(result, save_path=fig_path,
                title=f"v2 策略 {args.start} ~ "
                      f"{args.end or 'latest'}（OOS分界 {args.oos}）")

    print(f"\n  ✅ 净值: {nav_path}")
    print(f"  ✅ 交易: {trades_path}")
    print(f"  ✅ 净值图: {fig_path}")


if __name__ == "__main__":
    main()
