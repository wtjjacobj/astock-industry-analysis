"""
行业发现层 — 连续打分
=====================

把原版的二值信号（C5: S2→S0 跳变；A2: 回撤>15% & ≥5因子<10%）
改成 **连续综合分数**，避免离散阈值的过拟合。

每日为每个行业生成两个分数：
- A_score (反转分): 衡量 "这个行业是否在合理超跌 + 冷门共振区间"
- C_score (动量分): 衡量 "这个行业是否刚从冷门转向温和反弹"

最终 industry_score = 0.7 * A_score + 0.3 * C_score
                                    (可在 config 调整)

输出：industries × dates 的得分矩阵 ∈ [0, 1]
"""
from __future__ import annotations
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import config as C
from ..data.loader import MarketPanel


def _rolling_zscore(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """对每列做 rolling z-score（时序标准化，避免数据 snooping）"""
    mu = df.rolling(window).mean()
    sd = df.rolling(window).std()
    return (df - mu) / sd.replace(0, np.nan)


def _cross_sectional_rank(df: pd.DataFrame) -> pd.DataFrame:
    """对每行做横截面分位 ∈ [0, 1]"""
    return df.rank(axis=1, pct=True)


@dataclass
class IndustryScores:
    """逐日 × 逐行业的综合得分"""
    a_score: pd.DataFrame                 # 反转分
    c_score: pd.DataFrame                 # 动量分
    blend: pd.DataFrame                   # 综合分
    factor_panel: dict                    # 各原始因子（调试用）


class IndustryScorer:
    """行业发现器 — 输出连续打分"""

    def __init__(self, panel: MarketPanel):
        self.panel = panel
        self.dates = panel.dates
        self.industries = panel.industries

    # ─────────────────────────────────────────────
    # 因子计算（在行业层面）
    # ─────────────────────────────────────────────
    def _compute_factors(self) -> dict:
        ind_close = self.panel.ind_close
        ind_open = self.panel.ind_open
        ind_amt = self.panel.ind_amount
        ind_turn = self.panel.ind_turnover

        # 1. 价格动量 / 反转
        log_ret = np.log(ind_close / ind_close.shift(1))
        ret_5d = ind_close.pct_change(5) * 100
        ret_20d = ind_close.pct_change(20) * 100

        # 2. 均线偏离（向量化，比原版 for loop 快十倍以上）
        ma20 = ind_close.rolling(20).mean()
        ma60 = ind_close.rolling(60).mean()
        bias20 = (ind_close - ma20) / ma20.replace(0, np.nan) * 100
        bias60 = (ind_close - ma60) / ma60.replace(0, np.nan) * 100

        # 3. 回撤
        high_20d = ind_close.rolling(20).max()
        high_60d = ind_close.rolling(60).max()
        dd_20d = (ind_close - high_20d) / high_20d.replace(0, np.nan) * 100
        dd_60d = (ind_close - high_60d) / high_60d.replace(0, np.nan) * 100

        # 4. 波动率偏斜
        dn = log_ret.where(log_ret < 0, 0.0)
        up = log_ret.where(log_ret > 0, 0.0)
        dn_std = dn.rolling(20).std()
        up_std = up.rolling(20).std()
        skew = dn_std / up_std.replace(0, np.nan)

        # 5. 多空力量（20 日累积 close-open）
        bull = (ind_close - ind_open).rolling(20).sum()

        # 6. 量能衰减
        amt_ma5 = ind_amt.rolling(5).mean()
        amt_ma20 = ind_amt.rolling(20).mean()
        amt_decay = (amt_ma5 - amt_ma20) / amt_ma20.replace(0, np.nan) * 100

        return dict(
            ret_5d=ret_5d, ret_20d=ret_20d,
            bias20=bias20, bias60=bias60,
            dd_20d=dd_20d, dd_60d=dd_60d,
            skew=skew, bull=bull,
            turnover=ind_turn, amt_decay=amt_decay,
            log_ret=log_ret,
        )

    # ─────────────────────────────────────────────
    # A 类（反转）— 连续化
    # ─────────────────────────────────────────────
    def _compute_a_score(self, F: dict) -> pd.DataFrame:
        """
        反转分：
        a = 0.4 * (回撤连续衰减) + 0.4 * (冷因子共振强度) + 0.2 * (波动率偏斜分位)

        所有子项都做横截面 rank → [0,1]，避免不同时期阈值漂移。
        """
        # 子项 1：回撤强度（越深越大）
        # 用 sigmoid 把连续回撤映射到 [0,1]：dd=-15% → 0.5，dd=-25% → 0.73
        dd_strength = 1 / (1 + np.exp(F['dd_20d'] / 5))  # dd 越负，分越大
        # 转横截面 rank 让信号在 332 个行业里相对可比
        dd_rank = _cross_sectional_rank(dd_strength)

        # 子项 2：冷因子共振强度（连续版，不再用阈值计数）
        # 5 个独立因子做横截面 rank，越冷 (rank 越低) 越好
        # 冷因子：bias60/ret_20d/turnover/amt_decay/skew（5因子，skew虽有独立项但冷共振中仍需保留）
        cold_factors = ['bias60', 'ret_20d', 'turnover',
                        'amt_decay', 'skew']
        cold_panel = []
        for k in cold_factors:
            r = _cross_sectional_rank(F[k])
            # 反转：0.0 (最冷) → 1.0；1.0 (最热) → 0.0
            cold_panel.append(1.0 - r)
        # 取均值作为冷度共振分
        cold_score = sum(cold_panel) / len(cold_panel)

        # 子项 3：波动率偏斜分位（下行波动 / 上行波动 越大越超卖）
        skew_rank = _cross_sectional_rank(F['skew'])

        # 加权合成
        a = 0.4 * dd_rank + 0.4 * cold_score + 0.2 * skew_rank
        return a.clip(0, 1)

    # ─────────────────────────────────────────────
    # C 类（动量）— 连续化
    # ─────────────────────────────────────────────
    def _compute_c_score(self, F: dict) -> pd.DataFrame:
        """
        动量分（去离散桶版）：
        c = 0.5 * (MA60 偏离从冷区单日上跳的 z-score)
          + 0.3 * (5日反弹强度横截面分位)
          + 0.2 * (量能 5日 vs 20日 抬头)

        关键改进：用 z-score 替代 "S2→S0" 的离散桶跳变。
        """
        # MA60 偏离的 z-score（时序标准化，窗口从 config 读取）
        c_zscore_window = getattr(C, 'C_ZSCORE_WINDOW', 120)
        bias60_z = _rolling_zscore(F['bias60'], c_zscore_window)
        # 单日上跳幅度（z-score 一阶差分）
        bias60_jump = bias60_z - bias60_z.shift(1)
        # 触发条件：当前在冷区 + 单日上跳明显
        bias60_pct = _cross_sectional_rank(F['bias60'])
        c_ma60_pct_max = getattr(C, 'C_MA60_PERCENTILE_MAX', 0.20)
        in_cold = (bias60_pct < c_ma60_pct_max).astype(float)  # 使用 config 阈值
        # 把 jump 映射到 [0, 1]：jump=0 → 0.5，jump=2 → 0.88
        jump_score = 1 / (1 + np.exp(-bias60_jump))
        c1 = in_cold * jump_score  # 只在冷区内才看 jump 强度

        # 5 日反弹强度（横截面）
        c2 = _cross_sectional_rank(F['ret_5d'])

        # 量能抬头（5 日均量 / 20 日均量 - 1）
        ind_amt = self.panel.ind_amount
        amt_ma5 = ind_amt.rolling(5).mean()
        amt_ma20 = ind_amt.rolling(20).mean()
        amt_pickup = amt_ma5 / amt_ma20.replace(0, np.nan)
        c3 = _cross_sectional_rank(amt_pickup)

        c = 0.5 * c1 + 0.3 * c2 + 0.2 * c3
        return c.clip(0, 1)

    # ─────────────────────────────────────────────
    # 主入口
    # ─────────────────────────────────────────────
    def score(self) -> IndustryScores:
        print("🔧 计算行业因子...")
        F = self._compute_factors()
        
        mode = getattr(C, 'STRATEGY_MODE', 'blend')
        
        if mode == 'a10':
            print("📊 A10 策略模式：60日MA偏离 < -20%")
            a_score = self._compute_a_score(F)
            # A10：bias60 < -20% → 1.0，否则按连续分
            bias60 = F['bias60']
            threshold = getattr(C, 'SIGNAL_TOP_A_THRESHOLD', -20)
            # 连续化：sigmoid映射，偏离越低分数越高
            a10_raw = 1 / (1 + np.exp((bias60 - threshold) / 5))
            a10_score = _cross_sectional_rank(a10_raw)
            c_score = self._compute_c_score(F)
            blend = 0.85 * a10_score + 0.15 * a_score  # A10为主，少量反转作辅助
        elif mode == 'a9':
            print("📊 A9 策略模式：连续横截面排名（回撤深度 + 冷因子共振）")
            a_score = self._compute_a_score(F)
            # A9 子项 1：回撤深度排名（连续，无硬阈值）
            # dd_20d 越负 → -dd_20d 越大 → rank 越高
            a9_dd_rank = _cross_sectional_rank(-F['dd_20d'])
            # A9 子项 2：冷因子共振（5 因子，底部排名 = 最冷 = 最高分）
            a9_cold_factors = ['bias60', 'ret_20d', 'turnover', 'skew']
            a9_cold_panel = []
            for k in a9_cold_factors:
                a9_cold_panel.append(1.0 - _cross_sectional_rank(F[k]))
            a9_cold_rank = sum(a9_cold_panel) / len(a9_cold_panel)
            # A9 合成：0.6 × 回撤深度 + 0.4 × 冷度共振
            a9_score = 0.6 * a9_dd_rank + 0.4 * a9_cold_rank
            a9_score = _cross_sectional_rank(a9_score)
            c_score = self._compute_c_score(F)
            blend = 0.7 * a9_score + 0.3 * a_score
        else:
            print("📊 合成 A / C 综合分数...")
            a_score = self._compute_a_score(F)
            c_score = self._compute_c_score(F)
            blend = (C.SIGNAL_BLEND_A * a_score
                     + C.SIGNAL_BLEND_C * c_score)
        
        return IndustryScores(
            a_score=a_score, c_score=c_score, blend=blend,
            factor_panel=F,
        )

    # ─────────────────────────────────────────────
    # 行业 Top N（带 L1 去相关）
    # ─────────────────────────────────────────────
    def select_top_industries(self, scores: IndustryScores,
                              date: pd.Timestamp,
                              top_n: int,
                              max_per_l1: int = None,
                              l1_map: dict = None) -> pd.DataFrame:
        """
        给定一日 → 返回 Top N 行业 (含分数和 L1 归属)
        在同一 L1 内最多取 max_per_l1 个，用于去相关
        """
        if date not in scores.blend.index:
            return pd.DataFrame()

        row = scores.blend.loc[date].dropna()
        if len(row) == 0:
            return pd.DataFrame()

        ranked = row.sort_values(ascending=False)
        l1_map = l1_map or {}
        max_per_l1 = max_per_l1 or C.MAX_PER_L1

        picked = []
        l1_counts = {}
        for ind, score in ranked.items():
            l1 = l1_map.get(ind, '其他')
            if l1_counts.get(l1, 0) >= max_per_l1:
                continue
            picked.append({
                'industry': ind,
                'score': score,
                'a_score': scores.a_score.loc[date, ind],
                'c_score': scores.c_score.loc[date, ind],
                'l1': l1,
            })
            l1_counts[l1] = l1_counts.get(l1, 0) + 1
            if len(picked) >= top_n:
                break

        return pd.DataFrame(picked)
