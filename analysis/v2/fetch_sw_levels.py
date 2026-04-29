#!/usr/bin/env python3
"""
补全申万行业分类映射：二级131 + 三级336
拉取每个行业的成分股，写入stock_industry_map表
"""
import akshare as ak
import duckdb
import time
import sys
import pandas as pd

# 强制刷新输出
import functools
print = functools.partial(print, flush=True)

DB = '/Users/wangtangjie/Projects/stock/data/stock_enhanced.db'

def get_conn():
    return duckdb.connect(DB, read_only=False)

def fetch_level_list(level):
    """获取行业列表"""
    if level == 2:
        return ak.sw_index_second_info()
    elif level == 3:
        return ak.sw_index_third_info()
    else:
        return ak.sw_index_first_info()

def fetch_components(industry_code, max_retries=3):
    """拉取单个行业成分股"""
    for attempt in range(max_retries):
        try:
            df = ak.index_component_sw(symbol=industry_code)
            return df
        except Exception as e:
            if attempt < max_retries - 1:
                time.sleep(2)
            else:
                print(f"  ✗ {industry_code} 失败: {e}")
                return pd.DataFrame()

def build_level_mapping(level):
    """构建指定级别的行业映射"""
    print(f"\n{'='*60}")
    print(f"  申万{'二' if level==2 else '三'}级行业成分股拉取")
    print(f"{'='*60}")
    
    # 行业列表
    df_list = fetch_level_list(level)
    total = len(df_list)
    print(f"  行业总数: {total}")
    print(f"  列名: {df_list.columns.tolist()}")
    
    # 解析列名
    code_col = '行业代码'
    name_col = '行业名称'
    parent_col = '上级行业'
    
    all_records = []
    success = 0
    fail = 0
    
    for idx, row in df_list.iterrows():
        raw_code = row[code_col]
        ind_name = row[name_col]
        parent_name = row[parent_col]
        
        # industry_code去掉.SI后缀用于API
        api_code = raw_code.replace('.SI', '')
        
        # 拉取成分股
        df_comp = fetch_components(api_code)
        
        if len(df_comp) == 0:
            fail += 1
            continue
        
        # 解析成分股列名（可能不同行业列名不同）
        cols = df_comp.columns.tolist()
        # 常见列名: 证券代码/证券名称
        code_candidates = ['证券代码', '股票代码', 'code']
        name_candidates = ['证券名称', '股票名称', 'name']
        
        stock_code_col = None
        for c in code_candidates:
            if c in cols:
                stock_code_col = c
                break
        if stock_code_col is None:
            print(f"  ✗ {ind_name}: 找不到股票代码列 {cols}")
            fail += 1
            continue
        
        for _, comp_row in df_comp.iterrows():
            stock_code = str(comp_row[stock_code_col]).strip()
            all_records.append({
                'code': stock_code,
                'level': level,
                'industry_code': api_code,
                'industry_name': ind_name,
                'parent_industry': parent_name,
            })
        
        success += 1
        if (success + fail) % 10 == 0 or success + fail == total:
            print(f"  进度: {success+fail}/{total} (成功{success} 失败{fail}) 已收集{len(all_records)}条")
        
        time.sleep(0.5)  # 控制请求频率
    
    print(f"\n  完成: 成功{success}/{total}, 失败{fail}, 总记录{len(all_records)}")
    return pd.DataFrame(all_records)

def write_to_db(df, level, conn):
    """写入数据库"""
    if len(df) == 0:
        print(f"  Level {level}: 无数据可写入")
        return
    
    table_name = f'stock_industry_l{level}_map'
    
    # 创建表
    conn.execute(f"""
        CREATE TABLE IF NOT EXISTS {table_name} (
            code VARCHAR,
            level INTEGER,
            industry_code VARCHAR,
            industry_name VARCHAR,
            parent_industry VARCHAR
        )
    """)
    
    # 清空旧数据
    conn.execute(f"DELETE FROM {table_name}")
    
    # 写入
    for _, row in df.iterrows():
        conn.execute(
            f"INSERT INTO {table_name} VALUES (?,?,?,?,?)",
            [row['code'], row['level'], row['industry_code'], 
             row['industry_name'], row['parent_industry']]
        )
    
    # 验证
    cnt = conn.execute(f"SELECT COUNT(*) FROM {table_name}").fetchone()[0]
    industries = conn.execute(f"SELECT COUNT(DISTINCT industry_name) FROM {table_name}").fetchone()[0]
    print(f"  {table_name}: {cnt}条记录, {industries}个行业")

def main():
    conn = get_conn()
    
    # 先看一级现有数据
    l1_cnt = conn.execute("SELECT COUNT(*) FROM stock_industry_map").fetchone()[0]
    print(f"现有stock_industry_map(一级): {l1_cnt}条")
    
    # 二级
    df_l2 = build_level_mapping(2)
    write_to_db(df_l2, 2, conn)
    
    # 三级
    df_l3 = build_level_mapping(3)
    write_to_db(df_l3, 3, conn)
    
    # 汇总
    print(f"\n{'='*60}")
    print(f"  汇总")
    print(f"{'='*60}")
    
    for tbl in ['stock_industry_map', 'stock_industry_l2_map', 'stock_industry_l3_map']:
        try:
            cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
            inds = conn.execute(f"SELECT COUNT(DISTINCT industry_name) FROM {tbl}").fetchone()[0]
            print(f"  {tbl}: {cnt}条 / {inds}个行业")
        except:
            print(f"  {tbl}: 不存在")
    
    conn.close()
    print("\nDone!")

if __name__ == '__main__':
    main()
