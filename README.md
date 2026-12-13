# A-Share Sector Rotation & Quantitative Factor Toolkit

> **English Overview** | [中文完整文档](#a股行业分析工具集)

A **Python quantitative equity research toolkit** covering **337 Shenwan Level-3 industries**, featuring daily momentum/confirmation signal detection, multi-factor Information Coefficient (IC) analysis, strategy backtesting, and Bloomberg-style terminal visualizations.

### Key Modules
- **Dual-Filter Momentum Signal Detection (`C5+A2`)**: Daily cross-sectional scans across 337 L3 industries combining momentum breakouts with confirmation filters.
- **Multi-Factor & Sector Rotation IC Engine**: Iterative factor analyzers (`v1–v3`), rank-IC decay diagnostics, and sector-rotation bump charts.
- **Backtesting & Terminal-Grade Visualization**: Automated portfolio backtesting and high-density "crab chart" / heatmap dashboards to spot leading and lagging sectors at a glance.

---

# A股行业分析工具集

基于申万L3三级行业(337个)的量化分析工具，涵盖信号检测、可视化、策略回测和选股。

## 核心功能

| 模块 | 说明 |
|------|------|
| 🔔 **C5+A2信号检测** | L3三级行业每日信号扫描，动量+确认双重过滤 |
| 🦀 **螃蟹图** | 行业信号分布可视化，一眼识别强/弱行业 |
| 📊 **因子信号分析 v1-v3** | 多因子信号分析器，迭代优化 |
| 🔄 **行业轮动IC** | 行业轮动信息系数分析，Bump Chart展示 |
| 📈 **策略回测** | C5+A2组合策略回测框架 |
| 🎯 **M2选股** | 基于行业信号的个股筛选 |
| 🎨 **Bloomberg风格可视化** | 排名图、四象限、热力图、雷达图、树图 |

## 管线架构

```
signal_today_v2.py          # 每日信号扫描(L3 337个行业)
       ↓
industry_crab_l3.py         # 螃蟹图可视化
       ↓
m2_full_report.py           # M2选股报告
       ↓
ai-hedge-fund 19Agent       # AI深度分析
```

## 策略背景

| 策略 | 年化收益 | 说明 |
|------|----------|------|
| C5 | +61% | 5日动量信号 |
| A2 | +82% | 2日确认信号 |
| **C5+A2组合** | **+78%** | **Sharpe 5.04, 10年9盈** |

## 目录结构

```
astock-industry-analysis/
├── scripts/
│   ├── industry/
│   │   ├── crab/            # 螃蟹图系列(5个脚本)
│   │   ├── ranking/         # 排名图系列(7个脚本)
│   │   ├── quadrant/        # 四象限图(3个脚本)
│   │   ├── heatmap/         # 热力图(2个脚本)
│   │   ├── radar/           # 雷达图(2个脚本)
│   │   ├── treemap/         # 树图(1个脚本)
│   │   └── rotation/        # 行业轮动(2个脚本)
│   ├── signals/             # 信号检测(6个脚本)
│   ├── strategy/            # 策略回测(4个脚本)
│   ├── m2/                  # M2选股(2个脚本)
│   └── chart_style/         # Bloomberg风格图表(2个脚本)
├── analysis/                # 分析包
│   ├── industry_analysis.py
│   ├── drill.py
│   ├── portfolio_tracker.py
│   └── v2/                  # V2分析引擎(12个模块)
├── skills/                  # Hermes Agent技能文档(9个)
├── docs/
├── examples/
├── tests/
├── requirements.txt
├── LICENSE                  # MIT
└── README.md
```

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 数据准备

本项目使用 **DuckDB** 存储行情数据，通过 **akshare** 获取A股数据：

```python
import akshare as ak
import duckdb
```

> ⚠️ 脚本中包含硬编码数据路径（如 `~/Projects/stock/data/`），请根据实际环境修改。

### 3. 运行信号扫描

```bash
python scripts/signals/signal_today_v2.py
```

### 4. 生成可视化

```bash
python scripts/industry/crab/industry_crab_l3.py
python scripts/industry/ranking/industry_ranking_pro.py
python scripts/industry/quadrant/industry_quadrant_pro.py
```

## 图表展示

### 🦀 螃蟹图 (Crab Chart)
展示行业信号分布，横轴动量、纵轴成交量，快速识别强势行业。

### 📊 排名图 (Ranking Chart)
L2/L3行业排名，支持时序排名变化追踪。

### 🔲 四象限图 (Quadrant Chart)
以动量和确认为轴，将行业分为四个象限（强势/弱势/动量/确认）。

### 🔥 热力图 (Heatmap)
行业信号强度热力图，支持L2行业分类。

### 🎯 雷达图 (Radar Chart)
多维度行业对比雷达图。

### 🌳 树图 (Treemap)
L2行业规模/信号树图。

## 相关项目

- [ai-hedge-fund-ashare](https://github.com/wtjjacobj/ai-hedge-fund-ashare) - AI驱动的A股对冲基金分析框架
- [hermes-agent](https://github.com/nousresearch/hermes-agent) - AI Agent框架

## License

MIT License - see [LICENSE](LICENSE)
