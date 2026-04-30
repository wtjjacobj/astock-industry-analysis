"""
个股选择层 — 多因子加权合成 + 权重重分配
=================================

输入：
  - MarketPanel (行情 + 行业映射 + 换手率 + 流通股本)
  - FundamentalsPanel (ROE / 负债率 / 商誉率 / 销售净利率 / 业绩预亏)
  - RiskPanel (ST / 停牌 / 质押)
  - 日期 t、目标行业列表

输出：每个行业内打分排序后的 Top N 候选 (DataFrame)

打分逻辑 — a9/a10 模式 (_m2_select)：
  反转因子组 (50%):
    - rev_20d_ret      : 20日跌幅，跌得越多得分越高 (30%)
    - rev_5d_ret       : 5日反弹强度 (10%)
    - rev_dd_from_high : 距 60 日高点距离 (10%)

  低换手因子 (25%):
    - turnover_20d_avg : 20日均换手率，越低得分越高

  价值因子 (25%):
    - PB/PE proxy      : 仅在有数据时启用，否则权重重分配

  质量因子 (可选加分):
    - ROE / 负债率 / 商誉率 / 销售净利率
    - 缺失时权重按比例重分配，不默认 0.5

  大盘股过滤：排除行业内流通市值前 20%

风险负面过滤（硬剔除）:
  - ST / 停牌 / 业绩预亏 / 质押>30% / 商誉率>50%
  - 20 日跌幅 < -40% (接刀风险)
  - 日均成交额 < MIN_AMOUNT (流动性，使用 config 阈值)
  - 30 日内有解禁压力
"""
from __future__ import annotations
from dataclasses import dataclass

import numpy as np
import pandas as pd

from .. import config as C
from ..data.loader import MarketPanel, FundamentalsPanel, RiskPanel


def _cs_rank(s: pd.Series) -> pd.Series:
    """横截面分位（NaN 不参与）"""
    return s.rank(pct=True)


@dataclass
class StockCandidate:
    code: str
    industry: str
    score: float
    rev_score: float
    qual_score: float
    price: float
    ret_20d: float
    amount: float
    reasons: dict      # 子因子得分明细


class StockSelector:
    def __init__(self,
                 market: MarketPanel,
                 fundamentals: FundamentalsPanel = None,
                 risk: RiskPanel = None,
                 names: dict = None):
        self.market = market
        self.fund = fundamentals
        self.risk = risk
        self.names = names or {}
        self._cache = {}
        self._ensure_factors()

    # ─────────────────────────────────────────────
    # 因子矩阵预计算（dates × stocks）
    # ─────────────────────────────────────────────
    def _ensure_factors(self):
        if 'ret_20d' in self._cache:
            return

        m = self.market

        # 反转因子
        ret_20d = m.stk_close.pct_change(20)
        ret_5d = m.stk_close.pct_change(5)
        high_60d = m.stk_close.rolling(60).max()
        dd_from_high = (m.stk_close - high_60d) / high_60d.replace(0, np.nan)

        # 流动性
        amt_ma20 = m.stk_amount.rolling(C.MIN_AMOUNT_LOOKBACK).mean()

        # 低换手因子（20日均换手率）
        turnover_20d_avg = m.stk_turnover.rolling(20).mean()

        # 流通市值
        mkt_cap = m.stk_close * m.stk_outstanding_share

        self._cache.update(dict(
            ret_20d=ret_20d, ret_5d=ret_5d,
            dd_from_high=dd_from_high,
            amt_ma20=amt_ma20,
            turnover_20d_avg=turnover_20d_avg,
            mkt_cap=mkt_cap,
        ))

    # ─────────────────────────────────────────────
    # 给定 (日期, 行业) → 候选股 + 综合得分
    # ─────────────────────────────────────────────
    def score_industry(self, date: pd.Timestamp, industry: str) -> pd.DataFrame:
        """对指定行业内的所有股票打分"""
        self._ensure_factors()

        m = self.market
        if date not in m.dates:
            return pd.DataFrame()

        # 1. 找出该行业当日的成员股
        ind_row = m.stk_to_ind.loc[date]
        codes = ind_row[ind_row == industry].index.tolist()
        if not codes:
            return pd.DataFrame()

        # 2. 风险负面过滤（硬剔除）
        excl = self._build_exclusion_set(date, codes)

        # 3. 反转因子（行业内横截面排序）
        ret_20d = self._cache['ret_20d'].loc[date, codes]
        ret_5d = self._cache['ret_5d'].loc[date, codes]
        dd_from_high = self._cache['dd_from_high'].loc[date, codes]

        # 反转打分：跌得越多越好（取负后做 rank）
        rev_20d_score = _cs_rank(-ret_20d)
        # 5日反弹：反弹幅度适中得分高（用绝对值距 0 不远 + 中等正向）
        rev_5d_score = _cs_rank(ret_5d)  # 5日有反弹的得高分
        # 离高点距离：离得越远（dd 越负）得分越高
        rev_dd_score = _cs_rank(-dd_from_high)

        # 4. 质量因子（如果有基本面数据且非全 NaN）
        _fund_ok = (self.fund is not None
                     and date in self.fund.roe.index
                     and self.fund.roe.loc[date, codes].notna().any())
        if _fund_ok:
            roe = self.fund.roe.loc[date, codes].fillna(0)
            debt = self.fund.debt_ratio.loc[date, codes].fillna(0)
            gw = self.fund.goodwill_ratio.loc[date, codes].fillna(0)
            opm = self.fund.op_margin.loc[date, codes].fillna(0)

            roe_score = _cs_rank(roe)                    # 越高越好
            debt_score = _cs_rank(-debt)                 # 越低越好
            gw_score = _cs_rank(-gw)                     # 越低越好
            opm_score = _cs_rank(opm)                    # 越高越好
        else:
            # 没有基本面或全 NaN → 质量分给 0.5（中性）
            roe_score = pd.Series(0.5, index=codes)
            debt_score = pd.Series(0.5, index=codes)
            gw_score = pd.Series(0.5, index=codes)
            opm_score = pd.Series(0.5, index=codes)

        # 5. 加权合成
        w = C.FACTOR_WEIGHTS
        scores = pd.DataFrame({
            'rev_20d_ret': rev_20d_score,
            'rev_5d_ret': rev_5d_score,
            'rev_dd_from_high': rev_dd_score,
            'qual_roe': roe_score,
            'qual_debt_ratio': debt_score,
            'qual_goodwill_ratio': gw_score,
            'qual_op_margin': opm_score,
        })

        rev_total = (scores['rev_20d_ret'] * w['rev_20d_ret']
                     + scores['rev_5d_ret'] * w['rev_5d_ret']
                     + scores['rev_dd_from_high'] * w['rev_dd_from_high'])
        qual_total = (scores['qual_roe'] * w['qual_roe']
                      + scores['qual_debt_ratio'] * w['qual_debt_ratio']
                      + scores['qual_goodwill_ratio'] * w['qual_goodwill_ratio']
                      + scores['qual_op_margin'] * w['qual_op_margin'])
        composite = rev_total + qual_total

        # 6. 应用排除集 → 设为 NaN
        composite[composite.index.isin(excl)] = np.nan

        # 7. 输出
        out = pd.DataFrame({
            'code': composite.index,
            'industry': industry,
            'score': composite.values,
            'rev_score': rev_total.values,
            'qual_score': qual_total.values,
            'price': m.stk_close.loc[date, composite.index].values,
            'ret_20d': ret_20d.values,
            'amount': m.stk_amount.loc[date, composite.index].values,
            'name': [self.names.get(c, c) for c in composite.index],
        }).dropna(subset=['score', 'price']).sort_values('score', ascending=False)

        return out.reset_index(drop=True)

    # ─────────────────────────────────────────────
    # 风险负面过滤集
    # ─────────────────────────────────────────────
    def _build_exclusion_set(self, date: pd.Timestamp, codes: list) -> set:
        excl = set()
        m = self.market

        # 1) 流动性
        if self._cache.get('amt_ma20') is not None:
            amt = self._cache['amt_ma20'].loc[date, codes]
            for c in codes:
                if pd.isna(amt[c]) or amt[c] < C.MIN_AMOUNT:
                    excl.add(c)

        # 2) ST / 停牌
        if self.risk is not None:
            for c in codes:
                if c not in self.risk.is_st.columns:
                    continue
                if C.EXCLUDE_ST and self.risk.is_st.loc[date, c]:
                    excl.add(c)
                if C.EXCLUDE_SUSPEND and self.risk.is_suspend.loc[date, c]:
                    excl.add(c)
                if (self.risk.pledge_ratio.loc[date, c]
                        > C.MAX_PLEDGE_RATIO):
                    excl.add(c)
                if (C.EXCLUDE_LOCKUP_RELEASE_DAYS > 0
                        and self.risk.lockup_release_within_30d.loc[date, c]):
                    excl.add(c)

        # 3) 业绩预亏 / 商誉过高
        if self.fund is not None:
            for c in codes:
                if c not in self.fund.profit_warn_recent.columns:
                    continue
                if (C.EXCLUDE_PROFIT_WARN
                        and self.fund.profit_warn_recent.loc[date, c]):
                    excl.add(c)
                gw = self.fund.goodwill_ratio.loc[date, c]
                if not pd.isna(gw) and gw > C.MAX_GOODWILL_RATIO:
                    excl.add(c)

        # 4) 接刀过滤：20日跌幅过大直接剔除
        ret_20d = self._cache['ret_20d'].loc[date, codes]
        for c in codes:
            r = ret_20d[c]
            if not pd.isna(r) and r < C.MAX_RECENT_DECLINE:
                excl.add(c)

        return excl

    # ─────────────────────────────────────────────
    # 一次性给一组行业打分，返回每行业 Top N
    # ─────────────────────────────────────────────
    def select_top_n_per_industry(self, date: pd.Timestamp,
                                  industries: list,
                                  top_n: int = None) -> pd.DataFrame:
        """行业信号确定后，M2选股：每个信号行业内选超跌最深+四重过滤通过的股票"""
        top_n = top_n or C.TOP_N_PER_INDUSTRY
        
        mode = getattr(C, 'STRATEGY_MODE', 'blend')
        if mode in ('a10', 'a9'):
            return self._m2_select(date, industries, top_n)
        
        # blend模式用多因子打分
        rows = []
        for ind in industries:
            df = self.score_industry(date, ind)
            if df.empty:
                continue
            rows.append(df.head(top_n))
        if not rows:
            return pd.DataFrame()
        return pd.concat(rows, ignore_index=True)

    def _m2_select(self, date: pd.Timestamp, industries: list, top_n: int) -> pd.DataFrame:
        """
        M2选股逻辑（v2 多因子打分）：
        每个信号行业 → 找行业内所有股票 → 风险过滤 + 流动性过滤 →
        多因子打分（反转50% + 低换手25% + 价值25% + 质量可选）→
        大盘股剔除 → Top N

        因子组：
          反转 (50%): rank(-ret_20d)*0.30 + rank(ret_5d)*0.10 + rank(-dd_from_high)*0.10
          价值 (25%): rank(low PB) + rank(low PE) — 仅在有数据时启用
          低换手 (25%): rank(-turnover_20d_avg)
          质量: 仅在有基本面数据时参与打分，缺失时权重按比例重分配
        """
        self._ensure_factors()
        m = self.market
        rows = []

        # ── 质量因子可用性检测（全局一次性）──
        fund_ok = (self.fund is not None
                   and date in self.fund.roe.index)
        # 价值因子：当前 FundamentalsPanel 不含 PB/PE，暂不可用
        # 当未来添加 PB/PE 后改为 True
        value_ok = False

        # ── 基础权重定义 ──
        W_REVERSAL = 0.50
        W_VALUE    = 0.25
        W_TURNOVER = 0.25
        W_QUALITY  = 0.00   # 质量作为可选加分项

        # 反转子权重
        W_REV_20D = 0.30
        W_REV_5D  = 0.10
        W_REV_DD  = 0.10

        for ind in industries:
            # 找该行业当日成员股
            if date not in m.stk_to_ind.index:
                continue
            ind_row = m.stk_to_ind.loc[date]
            codes = ind_row[ind_row == ind].index.tolist()
            if not codes:
                continue

            # ── 风险负面过滤 ──
            excl = self._build_exclusion_set(date, codes)

            # ── 收集有效候选（含因子数据）──
            candidates = []

            # 预提取因子向量
            ret_20d_ser = self._cache['ret_20d'].loc[date, codes]
            ret_5d_ser = self._cache['ret_5d'].loc[date, codes]
            dd_ser = self._cache['dd_from_high'].loc[date, codes]
            turnover_avg_ser = self._cache['turnover_20d_avg'].loc[date, codes]
            amt_ma20_ser = self._cache.get('amt_ma20')
            mkt_cap_ser = self._cache['mkt_cap'].loc[date, codes]

            # 质量因子向量
            if fund_ok:
                roe_ser = self.fund.roe.loc[date, codes]
                debt_ser = self.fund.debt_ratio.loc[date, codes]
                gw_ser = self.fund.goodwill_ratio.loc[date, codes]
                opm_ser = self.fund.op_margin.loc[date, codes]
            else:
                roe_ser = debt_ser = gw_ser = opm_ser = None

            for c in codes:
                if c in excl:
                    continue

                # 流动性过滤：使用 config 的 MIN_AMOUNT
                if amt_ma20_ser is not None and c in amt_ma20_ser.columns:
                    avg_amt = amt_ma20_ser.loc[date, c]
                    if pd.isna(avg_amt) or avg_amt < C.MIN_AMOUNT:
                        continue
                else:
                    # fallback 用当日成交额
                    if c in m.stk_amount.columns:
                        amt = m.stk_amount.loc[date, c]
                        if pd.isna(amt) or amt < C.MIN_AMOUNT:
                            continue

                # 必需因子数据检查
                ret_20d = ret_20d_ser[c] if c in ret_20d_ser.index else np.nan
                ret_5d = ret_5d_ser[c] if c in ret_5d_ser.index else np.nan
                dd = dd_ser[c] if c in dd_ser.index else np.nan
                turn_avg = turnover_avg_ser[c] if c in turnover_avg_ser.index else np.nan
                cap = mkt_cap_ser[c] if c in mkt_cap_ser.index else np.nan

                if pd.isna(ret_20d) or pd.isna(ret_5d) or pd.isna(dd):
                    continue

                # 排除极端跌幅（接刀风险）
                if ret_20d < C.MAX_RECENT_DECLINE:
                    continue

                # 价格
                price = m.stk_close.loc[date, c] if c in m.stk_close.columns else np.nan
                if pd.isna(price) or price <= 0:
                    continue

                # 质量因子可用性（逐股）
                quality_valid = False
                if fund_ok and roe_ser is not None:
                    _roe = roe_ser[c] if c in roe_ser.index else np.nan
                    _debt = debt_ser[c] if c in debt_ser.index else np.nan
                    _gw = gw_ser[c] if c in gw_ser.index else np.nan
                    _opm = opm_ser[c] if c in opm_ser.index else np.nan
                    quality_valid = not (pd.isna(_roe) and pd.isna(_debt)
                                        and pd.isna(_gw) and pd.isna(_opm))

                candidates.append({
                    'code': c,
                    'name': self.names.get(c, c),
                    'industry': ind,
                    'ret_20d': ret_20d,
                    'ret_5d': ret_5d,
                    'dd_from_high': dd,
                    'turnover_avg': turn_avg,
                    'mkt_cap': cap,
                    'price': price,
                    'amount': m.stk_amount.loc[date, c] if c in m.stk_amount.columns else 0,
                    'quality_valid': quality_valid,
                })

            if len(candidates) < 2:
                if candidates:
                    rows.append(pd.DataFrame(candidates))
                continue

            # ── 行业内横截面排名打分 ──
            df = pd.DataFrame(candidates)
            df = df.set_index('code')

            # 反转因子排名
            df['s_rev_20d'] = _cs_rank(-df['ret_20d'])
            df['s_rev_5d']  = _cs_rank(df['ret_5d'])
            df['s_rev_dd']  = _cs_rank(-df['dd_from_high'])

            # 低换手排名（缺失时给 NaN）
            if df['turnover_avg'].notna().sum() >= 2:
                df['s_turnover'] = _cs_rank(-df['turnover_avg'])
            else:
                df['s_turnover'] = np.nan

            # ── 质量因子排名 ──
            if fund_ok and roe_ser is not None:
                qc = df.index.tolist()
                _roe_v = roe_ser[qc].values if all(c in roe_ser.index for c in qc) else [np.nan]*len(qc)
                _debt_v = debt_ser[qc].values if all(c in debt_ser.index for c in qc) else [np.nan]*len(qc)
                _gw_v = gw_ser[qc].values if all(c in gw_ser.index for c in qc) else [np.nan]*len(qc)
                _opm_v = opm_ser[qc].values if all(c in opm_ser.index for c in qc) else [np.nan]*len(qc)

                df['s_roe']  = _cs_rank(pd.Series(_roe_v, index=qc))
                df['s_debt'] = _cs_rank(-pd.Series(_debt_v, index=qc))
                df['s_gw']   = _cs_rank(-pd.Series(_gw_v, index=qc))
                df['s_opm']  = _cs_rank(pd.Series(_opm_v, index=qc))
            else:
                df['s_roe'] = np.nan
                df['s_debt'] = np.nan
                df['s_gw'] = np.nan
                df['s_opm'] = np.nan

            # ── 权重重分配 + 合成得分 ──
            # 对每只股票，检查哪些因子有效，按比例分配缺失因子的权重
            scores = []
            for idx, row in df.iterrows():
                w_rev = W_REVERSAL
                w_val = W_VALUE if value_ok else 0.0
                w_turn = W_TURNOVER
                w_qual = W_QUALITY

                # 反转子因子
                rev_score = (row['s_rev_20d'] * W_REV_20D
                             + row['s_rev_5d'] * W_REV_5D
                             + row['s_rev_dd'] * W_REV_DD)

                # 检查换手因子有效性
                turn_valid = not pd.isna(row.get('s_turnover', np.nan))
                if not turn_valid:
                    w_turn = 0.0

                # 检查质量因子有效性
                qual_valid = row.get('quality_valid', False)
                if qual_valid and not pd.isna(row.get('s_roe', np.nan)):
                    w_qual = 0.10  # 质量权重（从总权重中额外分配）
                else:
                    w_qual = 0.0

                # 重分配缺失权重
                total_assigned = w_rev + w_val + w_turn + w_qual
                missing = 1.0 - total_assigned
                if missing > 0 and total_assigned > 0:
                    # 按比例分配缺失权重
                    scale = 1.0 / total_assigned
                    w_rev_adj = w_rev * scale
                    w_turn_adj = w_turn * scale
                    w_val_adj = w_val * scale
                    w_qual_adj = w_qual * scale
                else:
                    w_rev_adj = w_rev
                    w_turn_adj = w_turn
                    w_val_adj = w_val
                    w_qual_adj = w_qual

                # 合成
                composite = rev_score * w_rev_adj

                if turn_valid:
                    composite += row['s_turnover'] * w_turn_adj

                # 价值（暂不可用，权重已重分配到其他因子）
                # if value_ok: composite += val_score * w_val_adj

                if qual_valid and w_qual_adj > 0:
                    composite += (row['s_roe'] * 0.025
                                  + row['s_debt'] * 0.025
                                  + row['s_gw'] * 0.025
                                  + row['s_opm'] * 0.025) * (w_qual_adj / 0.10)

                scores.append(composite)

            df['score'] = scores

            # ── 大盘股过滤：排除行业内流通市值前 20% ──
            cap_valid = df['mkt_cap'].notna()
            if cap_valid.sum() >= 5:
                cap_threshold = df.loc[cap_valid, 'mkt_cap'].quantile(0.80)
                mega_mask = df['mkt_cap'] >= cap_threshold
                df.loc[mega_mask, 'score'] = np.nan

            # ── 排序取 Top N ──
            df = df.dropna(subset=['score']).sort_values('score', ascending=False)
            df = df.head(top_n)
            df = df.reset_index()

            # 保留输出列
            out_cols = ['code', 'name', 'industry', 'score',
                        'ret_20d', 'price', 'amount']
            out_cols = [c for c in out_cols if c in df.columns]
            rows.append(df[out_cols])

        if not rows:
            return pd.DataFrame()
        return pd.concat(rows, ignore_index=True)
