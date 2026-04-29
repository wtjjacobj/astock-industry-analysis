#!/usr/bin/env python3
"""
负面信号增强检测 - 解决LLM评分偏正面的问题
不依赖LLM重新评分, 而是从文本本身提取"管理层回避/模糊"信号

核心思路:
- 不只看"说了什么"(正面内容), 还看"没说什么"(回避的内容)
- 模糊化语言 = "较大"、"一定"、"稳步" 等空洞修饰
- 数值回避 = 只给定性描述不给具体数字
- 前瞻性缺失 = 不提未来计划
"""
import os, sys, re, json
sys.stdout.reconfigure(line_buffering=True)

import pandas as pd
import numpy as np

DATA_DIR = os.path.expanduser('~/Projects/stock/data')
MDA_CSV = os.path.join(DATA_DIR, 'mda_dataset_v2.csv')
OUT_CSV = os.path.join(DATA_DIR, 'negative_signals.csv')

# ============================
# 模糊语言模式
# ============================
VAGUE_PHRASES = [
    '较大', '一定', '稳步', '持续', '良好', '积极', '有效', '合理',
    '稳步增长', '平稳发展', '健康发展', '有序推进', '扎实推进',
    '不断优化', '全面提升', '显著增强', '深入开展',
    '积极应对', '妥善处理', '高度重视', '认真落实',
    '基本完成', '总体平稳', '稳中有进', '稳中向好',
    '进一步加强', '持续改善', '逐步完善', '有效提升',
    '全面提升', '全面加强', '全面推进', '全面推进',
]

# 负面关键词 (出现在MD&A中的风险披露)
RISK_PHRASES = [
    '风险', '下降', '减少', '亏损', '压力', '困难', '不确定',
    '波动', '下滑', '萎缩', '恶化', '疲软', '低迷', '过剩',
    '违约', '坏账', '损失', '减值', '计提', '担保', '诉讼',
    '行政处罚', '监管', '处罚', '整改', '警示',
]

# 前瞻性语句关键词
FORWARD_PHRASES = [
    '将', '预计', '计划', '目标', '预期', '未来', '展望', '力争',
    '拟', '旨在', '致力于', '力争', '争取',
]

# 量化指标 (数字+单位 的模式)
NUMERIC_PATTERN = re.compile(r'\d+\.?\d*\s*[%万亿千百元吨件台套客条]')

def extract_negative_signals(text):
    """从MD&A文本提取负面/回避信号"""
    if not text or len(text) < 200:
        return {}
    
    total_chars = len(text)
    sentences = re.split(r'[。！？；\n]', text)
    sentences = [s.strip() for s in sentences if len(s.strip()) > 5]
    n_sents = len(sentences)
    
    if n_sents == 0:
        return {}
    
    # 1. 模糊语言密度 (越高 = 越空洞)
    vague_count = sum(1 for p in VAGUE_PHRASES if p in text)
    vague_density = vague_count / (total_chars / 1000)  # per 1000 chars
    
    # 2. 负面词汇频率
    risk_count = sum(text.count(p) for p in RISK_PHRASES)
    risk_density = risk_count / n_sents  # per sentence
    
    # 3. 前瞻性语句比例 (越低 = 管理层越不愿意谈未来)
    fwd_count = sum(1 for s in sentences if any(p in s for p in FORWARD_PHRASES))
    fwd_ratio = fwd_count / n_sents
    
    # 4. 数值密度 (越低 = 越回避量化)
    nums = NUMERIC_PATTERN.findall(text)
    numeric_density = len(nums) / (total_chars / 1000)
    
    # 5. 句子长度方差 (越高 = 文本越不一致/不连贯)
    sent_lens = [len(s) for s in sentences]
    sent_len_std = np.std(sent_lens) if len(sent_lens) > 1 else 0
    
    # 6. 自我引用比例 ("公司"、"本集团"、"我司" — 越多越自我标榜)
    self_ref = len(re.findall(r'公司|本集团|我司|本公司|我行|本行', text))
    self_ref_density = self_ref / n_sents
    
    # 7. 感叹/肯定语气 (过度肯定 = 补偿性信号)
    affirmative = len(re.findall(r'显著|大幅|强劲|迅猛|突出|优异|卓越|领先', text))
    affirmative_density = affirmative / n_sents
    
    # 8. 条件/免责语言 ("可能"、"存在"、"取决于" — 越多越谨慎)
    conditional = len(re.findall(r'可能|存在|取决于|不确定|尚需|有待|仍需|仍将面临', text))
    conditional_density = conditional / n_sents
    
    # 9. 综合负面信号 (risk高 + 模糊高 + 前瞻低 = 负面回避)
    # 标准化后组合
    signals = {
        'vague_density': round(vague_density, 4),
        'risk_freq': round(risk_density, 4),
        'forward_ratio': round(fwd_ratio, 4),
        'numeric_density': round(numeric_density, 4),
        'sent_len_std': round(sent_len_std, 2),
        'self_ref_density': round(self_ref_density, 4),
        'affirmative_density': round(affirmative_density, 4),
        'conditional_density': round(conditional_density, 4),
    }
    
    return signals

def main():
    print("=== Negative Signal Extraction ===")
    
    df = pd.read_csv(MDA_CSV)
    df['code'] = df['code'].astype(str).str.zfill(6)
    print(f"MDA data: {len(df)} rows")
    
    results = []
    for i, (_, row) in enumerate(df.iterrows()):
        sigs = extract_negative_signals(str(row['mda_text']))
        if sigs:
            sigs['code'] = row['code']
            sigs['year'] = row['year']
            results.append(sigs)
        
        if (i + 1) % 50 == 0:
            print(f"  [{i+1}/{len(df)}]")
    
    out_df = pd.DataFrame(results)
    out_df.to_csv(OUT_CSV, index=False)
    print(f"\nDone! {len(out_df)} rows saved to {OUT_CSV}")
    
    # 统计
    print("\nFeature statistics:")
    feat_cols = [c for c in out_df.columns if c not in ['code', 'year']]
    for c in feat_cols:
        vals = out_df[c]
        print(f"  {c}: mean={vals.mean():.4f}, std={vals.std():.4f}, range=[{vals.min():.4f}, {vals.max():.4f}]")

if __name__ == '__main__':
    main()
