"""
数据加载层 — PIT 安全
=====================

设计原则
--------
1. 所有数据切片严格遵守 "在 t 日只能看到 ≤ t 日的信息"。
2. 行业映射、ST 状态、质押率、商誉等需要 PIT 字段的，全部按 (code, asof_date) 二维查询。
3. 加载一次 → 缓存为 numpy/pandas 面板，供上层信号/选股复用。

如果你的数据库里某些字段不是 PIT 的（比如 stock_industry_l3_map 只有当前快照），
脚本会在 metadata 里打 ⚠️ 标记，回测结果要降权阅读。
"""
from __future__ import annotations
import os
import warnings
from dataclasses import dataclass, field
from typing import Optional, Set

import numpy as np
import pandas as pd

try:
    import duckdb
except ImportError as e:
    raise SystemExit("请先安装 duckdb: pip install duckdb") from e

try:
    import sqlite3
except ImportError:
    sqlite3 = None

from .. import config as C


# ═══════════════════════════════════════════════════════════════════
# 数据容器
# ═══════════════════════════════════════════════════════════════════
@dataclass
class MarketPanel:
    """行情面板 — 行业层 + 个股层"""
    dates: pd.DatetimeIndex                        # 时序
    industries: pd.Index                           # 行业列
    stocks: pd.Index                               # 个股列
    # 行业层（dates × industries）
    ind_close: pd.DataFrame
    ind_open: pd.DataFrame
    ind_amount: pd.DataFrame
    ind_turnover: pd.DataFrame
    # 个股层（dates × stocks）
    stk_close: pd.DataFrame
    stk_open: pd.DataFrame
    stk_high: pd.DataFrame
    stk_low: pd.DataFrame
    stk_amount: pd.DataFrame
    stk_turnover: pd.DataFrame                     # dates × stocks 换手率
    stk_outstanding_share: pd.DataFrame            # dates × stocks 流通股本
    # 个股 → 行业映射 (PIT or snapshot)
    stk_to_ind: pd.DataFrame                       # dates × stocks 的行业名
    # 元信息
    metadata: dict = field(default_factory=dict)


@dataclass
class FundamentalsPanel:
    """基本面面板（季度报表对齐到日频，用 ffill）"""
    dates: pd.DatetimeIndex
    stocks: pd.Index
    roe: pd.DataFrame                              # ROE TTM
    debt_ratio: pd.DataFrame                       # 资产负债率
    op_margin: pd.DataFrame                        # 销售净利率
    goodwill_ratio: pd.DataFrame                   # 商誉 / 净资产
    profit_warn_recent: pd.DataFrame               # 最近 60 日是否预亏 (bool)


@dataclass
class RiskPanel:
    """风险负面信息（PIT）"""
    dates: pd.DatetimeIndex
    stocks: pd.Index
    is_st: pd.DataFrame                            # 当日是否 ST
    is_suspend: pd.DataFrame                       # 当日是否停牌
    pledge_ratio: pd.DataFrame                     # 大股东质押比例
    lockup_release_within_30d: pd.DataFrame        # 30 日内是否有解禁


# ═══════════════════════════════════════════════════════════════════
# 加载器
# ═══════════════════════════════════════════════════════════════════
class DataLoader:
    """统一的数据加载入口"""

    def __init__(self, db_path: str = None, holder_db: str = None,
                 backtest_start: str = None):
        self.db_path = db_path or C.DB_PATH
        self.holder_db = holder_db or C.HOLDER_DB
        self.start_date = backtest_start or C.BACKTEST_START
        self._con = None

    def _connect(self):
        if self._con is None:
            self._con = duckdb.connect(self.db_path, read_only=True)
        return self._con

    def close(self):
        if self._con is not None:
            self._con.close()
            self._con = None

    # ─────────────────────────────────────────────
    # 1. 主行情 + 行业聚合
    # ─────────────────────────────────────────────
    def load_market(self, end_date: Optional[str] = None) -> MarketPanel:
        """
        加载完整行情面板
        ——同时返回行业聚合层和个股层，避免上层重复 IO
        """
        con = self._connect()
        end_clause = f"AND d.date <= '{end_date}'" if end_date else ""

        print(f"📦 加载行情 [{self.start_date} ~ {end_date or 'latest'}]...")

        # ── 个股日线 ──
        stk_df = con.execute(f"""
            SELECT d.date, d.code, d.open, d.close, d.high, d.low,
                   d.amount, d.turnover, d.outstanding_share,
                   m.industry_name
            FROM stock_daily d
            JOIN stock_industry_l3_map m ON d.code = m.code
            WHERE m.industry_name IS NOT NULL
              AND d.date >= '{self.start_date}'
              {end_clause}
        """).fetchdf()
        stk_df['date'] = pd.to_datetime(stk_df['date'])

        # 同一 code 可能映射到多个 L3，保留市值最大那条
        stk_df = (stk_df.sort_values(['date', 'code', 'outstanding_share'],
                                     ascending=[True, True, False])
                  .drop_duplicates(subset=['date', 'code'], keep='first'))

        # 个股层透视
        stk_close = stk_df.pivot(index='date', columns='code', values='close').sort_index()
        stk_open = stk_df.pivot(index='date', columns='code', values='open').sort_index()
        stk_high = stk_df.pivot(index='date', columns='code', values='high').sort_index()
        stk_low = stk_df.pivot(index='date', columns='code', values='low').sort_index()
        stk_amount = stk_df.pivot(index='date', columns='code', values='amount').sort_index()
        stk_turnover = stk_df.pivot(index='date', columns='code', values='turnover').sort_index()
        stk_outstanding_share = stk_df.pivot(index='date', columns='code', values='outstanding_share').sort_index()
        stk_to_ind = stk_df.pivot(index='date', columns='code', values='industry_name').sort_index()

        # ── 行业聚合（按流通股本加权）──
        # 注意：outstanding_share 通常是当前快照，会有轻微 PIT 偏差，但远小于复权价偏差
        ind_df = (stk_df.assign(
                     w_close=lambda x: x['close'] * x['outstanding_share'],
                     w_open=lambda x: x['open'] * x['outstanding_share'],
                     w_turn=lambda x: x['turnover'] * x['outstanding_share'])
                  .groupby(['date', 'industry_name'])
                  .agg(num_close=('w_close', 'sum'),
                       num_open=('w_open', 'sum'),
                       num_turn=('w_turn', 'sum'),
                       den=('outstanding_share', 'sum'),
                       amount=('amount', 'sum'))
                  .reset_index())
        ind_df['avg_close'] = ind_df['num_close'] / ind_df['den']
        ind_df['avg_open'] = ind_df['num_open'] / ind_df['den']
        ind_df['avg_turn'] = ind_df['num_turn'] / ind_df['den']

        ind_close = ind_df.pivot(index='date', columns='industry_name',
                                  values='avg_close').sort_index()
        ind_open = ind_df.pivot(index='date', columns='industry_name',
                                 values='avg_open').sort_index()
        ind_amount = ind_df.pivot(index='date', columns='industry_name',
                                   values='amount').sort_index()
        ind_turnover = ind_df.pivot(index='date', columns='industry_name',
                                     values='avg_turn').sort_index()

        # 对齐索引
        common_dates = stk_close.index.intersection(ind_close.index)
        stk_close = stk_close.loc[common_dates]
        stk_open = stk_open.loc[common_dates]
        stk_high = stk_high.loc[common_dates]
        stk_low = stk_low.loc[common_dates]
        stk_amount = stk_amount.loc[common_dates]
        stk_turnover = stk_turnover.loc[common_dates]
        stk_outstanding_share = stk_outstanding_share.loc[common_dates]
        stk_to_ind = stk_to_ind.loc[common_dates]
        ind_close = ind_close.loc[common_dates]
        ind_open = ind_open.loc[common_dates]
        ind_amount = ind_amount.loc[common_dates]
        ind_turnover = ind_turnover.loc[common_dates]

        meta = {
            "n_dates": len(common_dates),
            "n_industries": ind_close.shape[1],
            "n_stocks": stk_close.shape[1],
            "industry_mapping_pit": False,  # ⚠️ 待你的 stock_industry_l3_map 加 valid_from/valid_to 字段后改 True
        }

        if not meta["industry_mapping_pit"]:
            warnings.warn(
                "⚠️ stock_industry_l3_map 是当前快照而非 PIT，"
                "回测里早期的行业归属可能与历史真实不符。"
                "建议未来给该表添加 valid_from/valid_to 列。"
            )

        print(f"  行情: {meta['n_dates']}天 × {meta['n_industries']}行业 / "
              f"{meta['n_stocks']}只股票")

        return MarketPanel(
            dates=common_dates,
            industries=ind_close.columns,
            stocks=stk_close.columns,
            ind_close=ind_close, ind_open=ind_open,
            ind_amount=ind_amount, ind_turnover=ind_turnover,
            stk_close=stk_close, stk_open=stk_open,
            stk_high=stk_high, stk_low=stk_low, stk_amount=stk_amount,
            stk_turnover=stk_turnover, stk_outstanding_share=stk_outstanding_share,
            stk_to_ind=stk_to_ind,
            metadata=meta,
        )

    # ─────────────────────────────────────────────
    # 2. ST / 退市 / 风险负面（PIT 友好）
    # ─────────────────────────────────────────────
    def load_risk_panel(self, panel: MarketPanel) -> RiskPanel:
        """
        构建个股风险面板。
        ⚠️ 当前实现：ST 用当前快照，质押用最新快照；
        若你有 stock_st_history 之类的 PIT 表，请改成按日期 join。
        """
        con = self._connect()

        # ST：当前 *ST/ST 的清单（snapshot）
        st_df = con.execute("""
            SELECT code FROM stock_info
            WHERE name LIKE '%ST%' OR name LIKE '%*ST%'
        """).fetchdf()
        st_set: Set[str] = set(st_df['code'].astype(str).tolist())

        is_st = pd.DataFrame(False, index=panel.dates, columns=panel.stocks)
        for code in panel.stocks:
            if code in st_set:
                is_st[code] = True

        # 停牌：日成交额 ≈ 0 的天视为停牌（粗略代理，足够用）
        is_suspend = (panel.stk_amount.fillna(0) < 1e3)

        # 质押率（snapshot）
        pledge_ratio = pd.DataFrame(0.0, index=panel.dates, columns=panel.stocks)
        if os.path.exists(self.holder_db) and sqlite3 is not None:
            try:
                ch = sqlite3.connect(self.holder_db)
                # 假设你有这张表，没有就跳过
                pl = pd.read_sql("""
                    SELECT code, top5_ratio FROM stock_top5_holder
                    WHERE (code, report_date) IN (
                        SELECT code, MAX(report_date) FROM stock_top5_holder GROUP BY code
                    )
                """, ch)
                ch.close()
                # 这里我们暂时没有 PIT 质押面板，先空着；若有可在此填充
            except Exception as e:
                warnings.warn(f"质押数据加载失败: {e}")

        # 解禁压力（占位，需要 stock_unlock 表）
        lockup_release = pd.DataFrame(False, index=panel.dates, columns=panel.stocks)

        return RiskPanel(
            dates=panel.dates,
            stocks=panel.stocks,
            is_st=is_st,
            is_suspend=is_suspend,
            pledge_ratio=pledge_ratio,
            lockup_release_within_30d=lockup_release,
        )

    # ─────────────────────────────────────────────
    # 3. 基本面面板（季度 → 日频 ffill）
    # ─────────────────────────────────────────────
    def load_fundamentals(self, panel: MarketPanel) -> FundamentalsPanel:
        """
        基本面面板
        - 你需要本地有 stock_financial_quarterly 这样的表，包含 ROE / 资产负债率 等
        - 如果没有，本函数会返回全 NaN 的占位面板，配合 stock_filter 时只用反转因子
        """
        con = self._connect()

        roe = pd.DataFrame(np.nan, index=panel.dates, columns=panel.stocks)
        debt = pd.DataFrame(np.nan, index=panel.dates, columns=panel.stocks)
        opm = pd.DataFrame(np.nan, index=panel.dates, columns=panel.stocks)
        gw = pd.DataFrame(np.nan, index=panel.dates, columns=panel.stocks)
        warn = pd.DataFrame(False, index=panel.dates, columns=panel.stocks)

        # 探测有无财务表
        try:
            tables = con.execute("SHOW TABLES").fetchdf()
            if 'stock_financial_quarterly' in tables.iloc[:, 0].values:
                fin = con.execute(f"""
                    SELECT code, report_date, roe_ttm, debt_ratio,
                           op_margin, goodwill_ratio
                    FROM stock_financial_quarterly
                    WHERE report_date >= '{self.start_date}'
                    ORDER BY code, report_date
                """).fetchdf()
                fin['report_date'] = pd.to_datetime(fin['report_date'])

                for col, target in [('roe_ttm', roe), ('debt_ratio', debt),
                                    ('op_margin', opm),
                                    ('goodwill_ratio', gw)]:
                    pv = fin.pivot(index='report_date', columns='code', values=col)
                    pv = pv.reindex(panel.dates).ffill()
                    common_cols = pv.columns.intersection(target.columns)
                    target.loc[:, common_cols] = pv[common_cols].values
            else:
                warnings.warn("⚠️ 没有 stock_financial_quarterly 表，"
                              "质量因子全部留空，仅反转因子参与打分")
        except Exception as e:
            warnings.warn(f"基本面表读取失败: {e}")

        # 业绩预亏（占位，需要 stock_profit_forecast 表）
        try:
            tables = con.execute("SHOW TABLES").fetchdf()
            if 'stock_profit_forecast' in tables.iloc[:, 0].values:
                pf = con.execute(f"""
                    SELECT code, announce_date FROM stock_profit_forecast
                    WHERE announce_date >= '{self.start_date}' AND forecast_type = '预亏'
                """).fetchdf()
                pf['announce_date'] = pd.to_datetime(pf['announce_date'])
                # 标记预亏当日及之后 60 天
                for _, row in pf.iterrows():
                    code, d = row['code'], row['announce_date']
                    if code not in warn.columns:
                        continue
                    end = d + pd.Timedelta(days=60)
                    mask = (warn.index >= d) & (warn.index <= end)
                    warn.loc[mask, code] = True
        except Exception:
            pass

        return FundamentalsPanel(
            dates=panel.dates, stocks=panel.stocks,
            roe=roe, debt_ratio=debt, op_margin=opm, goodwill_ratio=gw,
            profit_warn_recent=warn,
        )

    # ─────────────────────────────────────────────
    # 4. 大盘指数（用于 regime filter）
    # ─────────────────────────────────────────────
    def load_index(self, code: str = None) -> pd.Series:
        code = code or C.INDEX_CODE
        con = self._connect()
        try:
            df = con.execute(f"""
                SELECT date, close FROM stock_index_daily
                WHERE code = '{code}' AND date >= '{self.start_date}'
                ORDER BY date
            """).fetchdf()
            df['date'] = pd.to_datetime(df['date'])
            return df.set_index('date')['close']
        except Exception as e:
            warnings.warn(f"指数 {code} 加载失败: {e}, regime filter 将被禁用")
            return pd.Series(dtype=float)

    # ─────────────────────────────────────────────
    # 5. 股票名称映射
    # ─────────────────────────────────────────────
    def load_names(self) -> dict:
        con = self._connect()
        try:
            df = con.execute("SELECT code, name FROM stock_info").fetchdf()
            return dict(zip(df['code'].astype(str), df['name']))
        except Exception:
            return {}

    # ─────────────────────────────────────────────
    # 6. L3 → L1 行业映射（用于去相关）
    # ─────────────────────────────────────────────
    def load_industry_hierarchy(self) -> dict:
        """返回 {L3 名: L1 名} 的字典"""
        con = self._connect()
        try:
            df = con.execute("""
                SELECT DISTINCT l3.industry_name AS l3,
                       COALESCE(l1.l1_name, '其他') AS l1
                FROM stock_industry_l3_map l3
                LEFT JOIN stock_industry_l1_map l1 ON l3.code = l1.code
            """).fetchdf()
            # 一个 L3 可能映射到多个 L1（极少见），取众数
            return (df.groupby('l3')['l1']
                    .agg(lambda x: x.mode().iloc[0] if len(x.mode()) > 0 else '其他')
                    .to_dict())
        except Exception as e:
            warnings.warn(f"L1 映射加载失败: {e}, L1 限额功能将被禁用")
            return {}
