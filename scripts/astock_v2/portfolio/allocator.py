"""
组合配置层 — 把行业候选 + 个股候选 → 目标仓位
=============================================

输入：
  - 当日 Top K 行业 + 行业分数
  - 每行业 Top N 个股 + 个股分数
  - regime 系数（决定整体激进度）
  - 当前持仓（用于计算调仓）

输出：
  - List[TargetPosition]: 目标持仓列表（code, weight, industry, l1, score）

权重逻辑：
  1. 总仓位上限 = MAX_POSITIONS × regime_scale
  2. 行业层权重 = 综合分数 / sum(分数)（softmax 平滑后再归一化）
  3. 行业内个股权重 = 行业权重 × (个股分数 / 行业内分数和)
  4. 单股权重 capping：> MAX_WEIGHT_PER_STOCK 的回收到现金/或重新分配
  5. L1 限额：同 L1 行业总权重不超过 max_per_l1 / target × 1.5
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import List, Optional

import numpy as np
import pandas as pd

from .. import config as C


@dataclass
class TargetPosition:
    code: str
    name: str
    industry: str
    l1: str
    weight: float                 # 占总资产的目标比例
    score: float
    rev_score: float
    qual_score: float
    industry_score: float
    price: float


class PortfolioAllocator:
    """目标持仓生成器"""

    def __init__(self,
                 max_positions: int = None,
                 max_per_l1: int = None,
                 max_weight_per_stock: float = None):
        self.max_positions = max_positions or C.MAX_POSITIONS
        self.max_per_l1 = max_per_l1 or C.MAX_PER_L1
        self.max_weight_per_stock = max_weight_per_stock or C.MAX_WEIGHT_PER_STOCK

    def allocate(self,
                 industry_picks: pd.DataFrame,        # cols: industry, score, l1, ...
                 stock_picks: pd.DataFrame,           # cols: code, industry, score, ...
                 regime_scale: float = 1.0,
                 ) -> List[TargetPosition]:
        """
        生成目标持仓（按总资产 1.0 归一）

        参数：
          industry_picks: IndustryScorer.select_top_industries() 的输出
          stock_picks   : StockSelector.select_top_n_per_industry() 的输出
          regime_scale  : RegimeFilter 给出的激进度系数 ∈ [0.5, 1.0]
        """
        if industry_picks.empty or stock_picks.empty:
            return []

        # 1. 总仓位（按 regime 缩放，反转策略允许 >1.0 加码）
        total_weight = min(1.2, regime_scale)  # 最高120%仓位（允许轻微杠杆）
        max_pos = max(1, min(int(self.max_positions * regime_scale), self.max_positions + 2))

        # 2. 行业层 softmax 权重（避免极端集中）
        ind_scores = industry_picks.set_index('industry')['score']
        # softmax with temperature 5（5 越大越平滑，0 越尖锐）
        T = 5.0
        ind_weight = np.exp(ind_scores * T)
        ind_weight = ind_weight / ind_weight.sum()
        # 缩放到 total_weight
        ind_weight = ind_weight * total_weight

        # 3. 行业内个股按分数加权
        positions: List[TargetPosition] = []
        for ind, w_ind in ind_weight.items():
            stocks = stock_picks[stock_picks['industry'] == ind]
            if stocks.empty:
                continue
            sub_scores = stocks['score'].values
            # softmax 内部权重（数值稳定版）
            _sx = (sub_scores - sub_scores.max()) * 5.0
            sub_w = np.exp(_sx)
            sub_w = sub_w / sub_w.sum()

            l1 = industry_picks.set_index('industry').loc[ind].get('l1', '其他')
            ind_score = float(industry_picks.set_index('industry').loc[ind, 'score'])

            for i, row in stocks.reset_index(drop=True).iterrows():
                w = w_ind * sub_w[i]
                positions.append(TargetPosition(
                    code=str(row['code']),
                    name=row.get('name', row['code']),
                    industry=ind,
                    l1=l1,
                    weight=float(w),
                    score=float(row['score']),
                    rev_score=float(row.get('rev_score', np.nan)),
                    qual_score=float(row.get('qual_score', np.nan)),
                    industry_score=ind_score,
                    price=float(row['price']),
                ))

        # 4. 按权重降序，截断到 max_pos
        positions.sort(key=lambda p: p.weight, reverse=True)
        positions = positions[:max_pos]

        # 5. 单股权重 capping
        excess = 0.0
        for p in positions:
            if p.weight > self.max_weight_per_stock:
                excess += p.weight - self.max_weight_per_stock
                p.weight = self.max_weight_per_stock
        # 把多余权重均摊给未达上限的位
        non_cap = [p for p in positions if p.weight < self.max_weight_per_stock]
        if non_cap and excess > 0:
            extra = excess / len(non_cap)
            for p in non_cap:
                add = min(self.max_weight_per_stock - p.weight, extra)
                p.weight += add

        # 6. L1 限额：同 L1 仓位数最多 max_per_l1
        l1_count = {}
        kept = []
        for p in positions:
            if l1_count.get(p.l1, 0) < self.max_per_l1:
                kept.append(p)
                l1_count[p.l1] = l1_count.get(p.l1, 0) + 1
        positions = kept

        # 7. 重新归一化（防止 L1 限额造成的总权重缩水）
        total_w = sum(p.weight for p in positions)
        if total_w > 0:
            for p in positions:
                p.weight = p.weight / total_w * total_weight

        return positions

    @staticmethod
    def to_dataframe(positions: List[TargetPosition]) -> pd.DataFrame:
        if not positions:
            return pd.DataFrame()
        return pd.DataFrame([p.__dict__ for p in positions])
