#!/usr/bin/env python3
"""
行业多维分析v2 - 多级下钻入口
用法:
  python3 drill.py                    # 一级31行业总览
  python3 drill.py --level 2          # 二级131行业全扫描
  python3 drill.py --level 3          # 三级336行业全扫描
  python3 drill.py --level 2 --parent 电子    # 电子行业下的二级行业
  python3 drill.py --level 3 --parent 半导体   # 半导体下的三级行业
"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from v2.multi_level import get_conn, get_trade_dates, multi_level_analysis, print_level_results
from v2.scorer import score_all


def run(level=1, parent=None):
    conn = get_conn(read_only=True)
    dates = get_trade_dates(conn, 10)
    latest = dates[0]
    prev_date = dates[1]
    date_5d = dates[min(4, len(dates)-1)]

    level_name = {1: '一级(31)', 2: '二级(131)', 3: '三级(336)'}
    print(f"申万{level_name.get(level, '')}行业分析 | 数据截止: {latest}")
    if parent:
        print(f"父行业: {parent}")

    print(f"拉取数据...")
    df_mom, df_lhb, df_tech, df_vol = multi_level_analysis(
        conn, level=level, parent=parent,
        latest=latest, prev_date=prev_date, date_5d=date_5d
    )
    print(f"  有效行业: {len(df_mom)}")

    if len(df_mom) == 0:
        print("无数据! 检查行业映射表是否存在或父行业名是否正确")
        conn.close()
        return

    print(f"计算评分...")
    df_scored = score_all(df_mom, df_lhb, df_tech, df_vol)
    df_scored['date'] = latest

    print_level_results(df_scored, level, parent)

    conn.close()
    return df_scored


if __name__ == '__main__':
    level = 1
    parent = None

    args = sys.argv[1:]
    i = 0
    while i < len(args):
        if args[i] == '--level':
            level = int(args[i+1])
            i += 2
        elif args[i] == '--parent':
            parent = args[i+1]
            i += 2
        else:
            i += 1

    result = run(level=level, parent=parent)
