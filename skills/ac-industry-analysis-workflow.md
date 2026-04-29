---
name: ac-industry-analysis-workflow
description: >-
  A股选股分析正确管线：C5+A2扫337个L3行业找信号→螃蟹图→M2全量初筛→对冲基金agent团19投资大师评价。
  行业分析就是C5+A2信号检测，不是L1行业评分。
  严禁临时拼SQL。M2过几只就跑几只对冲基金，不能只跑TOP3。每只股票每个Agent都要出详细报告。
triggers:
  - 行业分析
  - 行业机会
  - 行业排名
  - 板块机会
  - 本周机会
version: 2.0.0
---

# A股行业分析 → 个股深度分析 完整流程

## ⛔ 核心铁律

1. **行业分析 = C5+A2扫全部337个L3三级行业找交易信号。** signal_today_v2.py就是行业分析。v2/main.py(31行业L1)和IC轮动是另外的事情，不要混入选股管线。
2. **M2初筛所有通过的股票都要跑对冲基金agent团。** 过了几只就跑几只，不能只跑TOP3。
3. **个股深度分析交给对冲基金agent团（19投资大师）。** M2选股只是候选池筛选，不是最终分析。
4. **绝不临时拼SQL做野分析。** 已有脚本覆盖全部需求。

## 📐 正确管线（2026-04-29用户最终确认）

```
Step 1: 行业分析 — C5+A2扫337个L3行业找信号
  └─ signal_today_v2.py → 当日信号行业列表

Step 2: 螃蟹图 — 对每个信号行业出图
  └─ industry_crab_l3.py <行业名> → 成交额+换手率排名图 + 趋势指标图 × 3窗口(1y/2y/5y)

Step 3: M2初筛 — 对信号行业内个股过滤
  └─ m2_full_report.py <行业名> → 全部通过M2的候选股（不是只TOP3）

Step 4: 对冲基金agent团 — 所有M2通过股全量评价
  └─ ai-hedge-fund run.py → 19投资大师逐只打分 → 完整报告
```

⚠️ **2026-04-29教训合集**：
- 用户："你针对的是一类行业，这个逻辑很混乱" — 我把行业分析和选股混在一起
- 用户："你个弱智，行业分析是用a2 c5对全部行业进行分析，找到有交易信号的行业" — 行业分析不是31行业L1评分
- 用户："m2入选了7只股票为什么只分析了3只" — M2过几只就要跑几只
- 用户："前三只的详细报告你也没有发给我" — 每只股票每个Agent的完整输出都要给

## 报告交付（2026-04-29确认）

完整报告内容极长（7只股票 × ~10有效Agent × 双文翻译 ≈ 10万+字符），**不能直接在飞书消息中发送**。

交付方式：
1. 生成完整markdown报告文件 → `/tmp/glass_manufacturing_full_report.md`
2. 通过飞书API发送文件：`feishu-file-send` skill — 上传→发`msg_type=file`
3. 消息中只放汇总摘要，详细内容看文件

报告格式要求：
- **中英双文** — 每个Agent的英文点评 + 中文翻译对照
- 每个Agent的信号、信心、完整推理都要包含
- 附模型对比（M2.7 vs GLM-5.1）、系统问题列表
- **⚠️ Batch1数据分析Agent输出原始JSON，不是散文** — Technical/Sentiment等Agent的reasoning是JSON格式指标数据，不能原样贴在报告里。必须解析成可读的中文表格（如：趋势跟踪：偏空ADX 32.1 / 均值回归：看多RSI 21.1 / 动量：偏空1月跌11.3%）
- **⚠️ 中文翻译不能用关键词匹配糊弄** — 用户明确骂了关键词匹配出来的垃圾翻译。必须做完整翻译（GLM-5.1 API翻译或手动逐句翻译），保留所有数据点
- 翻译量大时（19+Agent × 长文），可分批调GLM-5.1 API翻译，每批5-10条

## 对冲基金模型选择（2026-04-29实测结论）

| 模型 | 结论 | 速度 | 评价 |
|------|------|------|------|
| **MiniMax M2.7** ✅ | 有区分度（6/7 SHORT） | 慢（~3min/只） | 可能过度偏空，PM空JSON Bug 60% |
| **GLM-5.1 (不传--model)** ❌ | 无区分度（7/7 HOLD） | 快（~30s/只） | 没真正跑分析！run.py默认MiniMax |
| **GLM-5.1 (传--model glm-5.1)** ✅ | 有区分度（3/3 SHORT） | 快（~1min/只） | 需传--model参数才有信号 |

### ⚠️ GLM-5.1 的致命配置陷阱（2026-04-29血泪教训）
run.py 第30行 `default="MiniMax-M2.7"` 写死了默认模型。改.env的API key不够！
- ❌ 只改.env → run.py仍用MiniMax-M2.7（但API endpoint已改，导致模型名不匹配→全NEUTRAL）
- ✅ 改.env + 传 `--model glm-5.1 --provider OpenAI` → 真正用GLM-5.1分析

```bash
# .env 改为智谱
OPENAI_API_KEY=智谱key
OPENAI_API_BASE=https://open.bigmodel.cn/api/coding/paas/v4

# run.py 必须传 --model
.venv/bin/python run.py --tickers $CODE --model glm-5.1 --provider OpenAI \
  --start-date 2025-01-01 --end-date $END_DATE --analysts ...
```

**验证方法**：输出第3行 `Model: OpenAI/glm-5.1` → 正确。`Model: OpenAI/MiniMax-M2.7` → 配置错了！

需修复的bug：
1. PM空JSON — `call_llm.py` 正则提取thinking→JSON（M2.7为主，GLM-5.1偶尔）
2. ~~cathie_wood TypeError~~ — ✅ 已修复（2026-04-29，加complex number guard）
3. 中文翻译 — 后处理Agent英文点评→中文对照（所有模型都需要）

### ⚠️ MiniMax M2.7 批量401限频（2026-04-29发现）
MiniMax M2.7在连续调用约42次后（7只股票 × batch1的6个agent）开始返回401 auth error，导致batch2/batch3全部失败（全NEUTRAL 0%）。
- **症状**：batch1正常出信号，batch2/batch3全401 → "Error in LLM call after 3 attempts: Error code: 401"
- **原因**：MiniMax对频繁调用有保护机制，不是API Key失效而是rate limit触发后升级为401
- **解决方案**：
  - 方案A：batch间加更长sleep（60s以上）
  - 方案B：改用GLM-5.1跑batch2/batch3（`--model glm-5.1 --provider OpenAI`，需同时改.env的API_BASE）
  - 方案C：减少单次运行股票数（2-3只一批，分多批跑）

## 标准执行流程

### Step 1: C5+A2信号检测（= 行业分析）
```bash
cd ~/Projects/stock && python3 -u scripts/signal_today_v2.py
```
- **扫描337个L3三级行业**，输出当日C5/A2信号触发行业
- 内置M2快速筛选（四重过滤：ST + 成交额>1000万 + 前5大股东≥25% + 质押率<30%）
- 如果今日无信号：输出近5天趋势，告知用户今日无开仓机会

### Step 2: 信号行业出螃蟹图
```bash
cd ~/Projects/stock && python3 scripts/industry_crab_l3.py <行业名>
```
- 图1：成交额排名(金) + 换手率排名(橙) — 资金面
- 图2：MA20偏离(青) + 波动率偏斜(紫) + 多空力量(金) — 技术面
- 3个窗口(1y/2y/5y) × 2张图 = 6张

### Step 3: M2全量初筛（不是只TOP3）
```bash
cd ~/Projects/stock && python3 -u scripts/m2_full_report.py <行业名1> <行业名2> ...
```
- 输出：全部通过M2的候选股（包含被过滤掉的明细）
- **过几只就标记几只，全部进入Step 4**

### Step 4: 对冲基金agent团全量评价
```bash
# 对Step 3的每一只候选股，分批跑19个投资大师Agent
# 详细命令见 skill: ai-hedge-fund-eval
```
- 工具：`~/Projects/ai-hedge-fund/.venv/bin/python run.py`
- 19Agent分3批：Batch1分析类(6) → Batch2价值大师(6) → Batch3特色大师(7)
- 每只股票约3.5分钟
- **关键：每只股票每个Agent的信号都要呈现在报告中**

## 脚本清单

| 脚本 | 用途 | 在管线中位置 |
|------|------|:--:|
| `scripts/signal_today_v2.py` | C5+A2日频信号 + M2快速筛选 | **Step 1** |
| `scripts/industry_crab_l3.py` | 螃蟹图+趋势指标排名(L3) | **Step 2** |
| `scripts/m2_full_report.py` | M2全量初筛（含被过滤明细） | **Step 3** |
| `scripts/industry_crab_universal.py` | 螃蟹图(L1/L2/THS) | L1/L2备用 |
| **ai-hedge-fund agent团** | 19投资大师个股深度评价 | **Step 4** |

**以下脚本不属于选股管线**，不要混入：
| 脚本 | 用途 | 说明 |
|------|------|------|
| `scripts/analysis/v2/main.py` | 31行业L1全景评分 | 独立的大环境分析，不是选股管线 |
| `scripts/analysis/v2/drill.py` | 多级下钻 | 对L1行业的L2/L3子行业分析 |
| `scripts/industry_rotation_ic.py` | IC轮动引擎 | 月频方向判断，不是日频信号 |

## 关键教训（按时间倒序）

### 2026-04-29 今日三次被骂的教训
1. **行业分析 = C5+A2扫337个L3行业** — 不是v2/main.py的31个L1行业评分。用户："你个弱智，行业分析是用a2 c5对全部行业进行分析"
2. **M2过几只就跑几只** — 今天M2过了7只我只跑了3只，用户："m2入选了7只股票为什么只分析了3只"
3. **每只股票每个Agent的详细信号都要呈现** — 用户："前三只的详细报告你也没有发给我"
4. **管线不要混入无关的东西** — v2/main.py(L1)、IC轮动是独立分析，不要塞进选股管线

### 1. 不能用野路子SQL替代策略系统
有完整的C5+A2+M2系统，绝不能自己写临时SQL做"成交额异动""换手率偏离"分析。
已有的策略经过10年回测验证（年化+78%，Sharpe 5.04），野路子没有回测支撑。

### 2. industry_crab_l3.py vs industry_crab_universal.py
- `industry_crab_universal.py`不支持L3排名（只有L1/L2分支），L3行业会画出直线(fallback=65)
- `industry_crab_l3.py`是另存修复版，加了L3排名分支(336行业截面)
- L1/L2/THS行业仍用原版universal

### 3. L3行业在两个图表系统中的位置
- L3在`stock_industry_l3_map`(336行业, 5182只)
- `v2/main.py`只分析L1(31行业)，不直接出L3
- `drill.py --level 3 --parent XX` 可下钻L3
- 螃蟹图用`industry_crab_l3.py`

### 4. 宠物食品等行业成分股少
部分L3行业通过四重过滤后只剩2-3只，M2选股结果可能不足TOP3。

## 策略背景
- C5: MA60偏离S2→S0早期反转，年化+61%，Sharpe 3.79，均仓3个
- A2: 回撤>15%+≥5因子<10%极端超卖，年化+82%，Sharpe 4.23，均仓10个
- 组合C5(30%)+A2(70%)：年化+78%，Sharpe 5.04，10年9盈1微亏
- gbrain: [[strategy-c5a2-combo]], [[strategy-1-optimized-results]], [[ac-industry-strategy]]
