"""
业绩分析与画图
==============
"""
from __future__ import annotations
from typing import Optional

import numpy as np
import pandas as pd

try:
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    import matplotlib.dates as mdates
    HAS_MPL = True
except ImportError:
    HAS_MPL = False


def compute_stats(nav: pd.Series) -> dict:
    """从净值序列计算关键指标"""
    if len(nav) < 2:
        return {}

    rets = nav.pct_change().dropna()
    n = len(rets)
    cagr = (nav.iloc[-1] / nav.iloc[0]) ** (252 / n) - 1
    vol = rets.std() * np.sqrt(252)
    sharpe = rets.mean() / rets.std() * np.sqrt(252) if rets.std() > 0 else 0
    sortino_dn = rets[rets < 0].std() * np.sqrt(252) if (rets < 0).any() else 0
    sortino = rets.mean() / sortino_dn * np.sqrt(252) if sortino_dn > 0 else 0
    peak = nav.cummax()
    dd = nav / peak - 1
    max_dd = dd.min()
    calmar = cagr / abs(max_dd) if max_dd < 0 else np.inf
    win_rate = (rets > 0).sum() / n * 100

    # 最长水下天数
    underwater = (nav < peak).astype(int)
    streak_max, streak_cur = 0, 0
    for u in underwater:
        if u:
            streak_cur += 1
            streak_max = max(streak_max, streak_cur)
        else:
            streak_cur = 0

    return {
        'cagr': cagr,
        'vol': vol,
        'sharpe': sharpe,
        'sortino': sortino,
        'max_dd': max_dd,
        'calmar': calmar,
        'win_rate_daily': win_rate,
        'max_underwater_days': streak_max,
        'final_nav': nav.iloc[-1],
        'n_days': n,
    }


def summary_table(result) -> pd.DataFrame:
    """生成样本内/样本外/全程对比表"""
    nav = result.nav
    meta = result.metadata
    oos_start = meta.get('oos_start')

    rows = []
    full = compute_stats(nav)
    full['period'] = '全程'
    rows.append(full)

    if oos_start is not None and oos_start in nav.index:
        is_nav = nav[nav.index < oos_start]
        oos_nav = nav[nav.index >= oos_start]
        # 重新归一化 OOS（让其从 1.0 起跳，便于直观比较）
        if len(is_nav) > 1:
            s = compute_stats(is_nav)
            s['period'] = f'样本内 (~{oos_start.date()})'
            rows.append(s)
        if len(oos_nav) > 1:
            oos_norm = oos_nav / oos_nav.iloc[0]
            s = compute_stats(oos_norm)
            s['period'] = f'样本外 ({oos_start.date()}~)'
            rows.append(s)

    df = pd.DataFrame(rows).set_index('period')
    # 美化
    df['cagr'] = df['cagr'] * 100
    df['vol'] = df['vol'] * 100
    df['max_dd'] = df['max_dd'] * 100
    df = df[['cagr', 'vol', 'sharpe', 'sortino', 'max_dd',
             'calmar', 'win_rate_daily', 'max_underwater_days', 'n_days']]
    df.columns = ['年化%', '波动%', 'Sharpe', 'Sortino', '回撤%',
                  'Calmar', '日胜率%', '最长水下', '天数']
    return df.round(2)


def plot_equity(result, save_path: Optional[str] = None,
                title: str = "策略净值") -> Optional[str]:
    if not HAS_MPL:
        return None
    nav = result.nav
    meta = result.metadata
    oos_start = meta.get('oos_start')

    plt.style.use('default')
    fig, axes = plt.subplots(3, 1, figsize=(14, 10),
                             gridspec_kw={'height_ratios': [3, 1, 1]})
    fig.suptitle(title, fontsize=13, fontweight='bold')

    # 净值
    ax = axes[0]
    ax.plot(nav.index, nav.values, color='#1f77b4', lw=1.5)
    if oos_start is not None and oos_start in nav.index:
        ax.axvline(oos_start, color='red', ls='--', lw=1, alpha=0.7,
                   label=f'OOS分界 {oos_start.date()}')
        ax.legend(loc='upper left')
    ax.set_ylabel('净值（基数 1.0）')
    ax.grid(True, alpha=0.3)
    ax.xaxis.set_major_formatter(mdates.DateFormatter('%Y'))
    ax.xaxis.set_major_locator(mdates.YearLocator())

    # 回撤
    ax = axes[1]
    peak = nav.cummax()
    dd = (nav / peak - 1) * 100
    ax.fill_between(nav.index, dd.values, 0, color='#d62728', alpha=0.3)
    ax.plot(nav.index, dd.values, color='#d62728', lw=0.8)
    ax.set_ylabel('回撤 %')
    ax.grid(True, alpha=0.3)

    # 持仓数
    ax = axes[2]
    ax.plot(result.n_positions.index, result.n_positions.values,
            color='#2ca02c', lw=0.8)
    ax.set_ylabel('持仓数')
    ax.grid(True, alpha=0.3)

    plt.tight_layout()
    if save_path:
        plt.savefig(save_path, dpi=120, bbox_inches='tight')
        plt.close()
        return save_path
    return None
