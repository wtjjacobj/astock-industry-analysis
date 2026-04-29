#!/usr/bin/env python3
"""
Portfolio Tracker v2 - 数据驱动，支持买卖变动
数据库: ~/Projects/stock/data/stock_enhanced.db (DuckDB，全市场+持仓统一库)

用法:
  python portfolio_tracker.py init                    # 初始化建表
  python portfolio_tracker.py importxlsx <file>       # 从Excel导入持仓
  python portfolio_tracker.py buy <account> <code> <qty> <price> [--name 名称]
  python portfolio_tracker.py sell <account> <code> <qty> <price> [--name 名称]
  python portfolio_tracker.py update                  # 更新行情+计算持仓
  python portfolio_tracker.py report                  # 显示今日报告
  python portfolio_tracker.py history <code>          # 查看个股交易历史
"""
import duckdb
import os
import sys
import time
import argparse
import re
from datetime import datetime, timedelta

DB_PATH = os.path.expanduser("~/Projects/stock/data/stock_enhanced.db")
os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)

def get_conn():
    return duckdb.connect(DB_PATH)

def init_db():
    conn = get_conn()
    conn.execute("""
        CREATE TABLE IF NOT EXISTS accounts (
            account_id VARCHAR PRIMARY KEY,
            name VARCHAR, broker VARCHAR, branch VARCHAR,
            account_type VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE SEQUENCE IF NOT EXISTS tx_seq START 1
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER DEFAULT nextval('tx_seq'),
            date DATE, account_id VARCHAR, code VARCHAR, name VARCHAR,
            side VARCHAR,
            qty INTEGER, price DOUBLE, amount DOUBLE,
            fee DOUBLE DEFAULT 0, note VARCHAR,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS portfolio_quotes (
            date DATE, code VARCHAR, name VARCHAR,
            open DOUBLE, high DOUBLE, low DOUBLE, close DOUBLE,
            volume DOUBLE, source VARCHAR
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS portfolio_summary (
            date DATE, account_id VARCHAR,
            total_mv DOUBLE, total_cost DOUBLE, total_pnl DOUBLE,
            pnl_pct DOUBLE, position_count INTEGER, cash DOUBLE DEFAULT 0
        )
    """)
    conn.execute("""
        INSERT OR IGNORE INTO accounts VALUES 
        ('72050335', '王堂杰-普通', '国泰海通', '深圳海田路', 'normal', CURRENT_TIMESTAMP),
        ('72055856', '王堂杰-两融', '国泰海通', '深圳海田路', 'margin', CURRENT_TIMESTAMP)
    """)
    conn.close()
    print("OK: 数据库初始化完成 " + DB_PATH)


def import_xlsx(filepath, account_id=None):
    import pandas as pd
    conn = get_conn()
    df = pd.read_excel(filepath, header=None)
    
    if account_id is None:
        text = df.to_string()
        if '72050335' in text:
            account_id = '72050335'
        elif '72055856' in text:
            account_id = '72055856'
        else:
            print("ERROR: 无法自动识别账户")
            conn.close()
            return
    
    account = conn.execute(f"SELECT name FROM accounts WHERE account_id='{account_id}'").fetchone()
    print(f"导入到: {account[0]} ({account_id})")
    
    data_rows = []
    for idx, row in df.iterrows():
        cell = str(row.iloc[0]).strip().replace('\t', '')
        if re.match(r'^\d{5,6}$', cell):
            data_rows.append(row)
    
    if not data_rows:
        print("WARNING: 未找到持仓数据")
        conn.close()
        return
    
    imported = 0
    import_date = '2026-04-19'
    
    for row in data_rows:
        code = str(row.iloc[0]).strip().replace('\t', '')
        name = str(row.iloc[1]).strip()
        qty = int(float(str(row.iloc[2]).replace(',', '')))
        
        cost_price = None
        for i in [5, 6]:
            try:
                v = float(str(row.iloc[i]).replace(',', ''))
                if v > 0 and v < 100000:
                    cost_price = v
                    break
            except:
                pass
        
        if cost_price is None:
            print(f"  SKIP {code} {name}: 无法解析成本价")
            continue
        
        existing = conn.execute(f"""
            SELECT COUNT(*) FROM transactions 
            WHERE account_id='{account_id}' AND code='{code}' AND note='initial_import'
        """).fetchone()[0]
        
        if existing > 0:
            print(f"  SKIP {code} {name}: 已导入")
            continue
        
        conn.execute("""
            INSERT INTO transactions (date, account_id, code, name, side, qty, price, amount, note)
            VALUES (?, ?, ?, ?, 'buy', ?, ?, ?, 'initial_import')
        """, [import_date, account_id, code, name, qty, cost_price, qty * cost_price])
        
        imported += 1
        print(f"  OK {code} {name}: {qty}股 @ ¥{cost_price}")
    
    conn.close()
    print(f"导入完成: {imported}只")


def record_trade(account_id, code, name, side, qty, price, note=''):
    conn = get_conn()
    today = datetime.now().strftime('%Y-%m-%d')
    amount = qty * price
    
    acc = conn.execute(f"SELECT name FROM accounts WHERE account_id='{account_id}'").fetchone()
    if not acc:
        print(f"ERROR: 账户 {account_id} 不存在")
        conn.close()
        return
    
    if not name:
        prev = conn.execute(f"SELECT name FROM transactions WHERE code='{code}' LIMIT 1").fetchone()
        name = prev[0] if prev else code
    
    conn.execute("""
        INSERT INTO transactions (date, account_id, code, name, side, qty, price, amount, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, [today, account_id, code, name, side, qty, price, amount, note])
    
    conn.close()
    action = "买入" if side == 'buy' else "卖出"
    print(f"OK: {action} {code} {name} {qty}股 @ ¥{price} | 账户:{account_id}")


def get_current_holdings(conn, account_id=None):
    where = f"WHERE account_id='{account_id}'" if account_id else ""
    return conn.execute(f"""
        SELECT account_id, code, name,
            SUM(CASE WHEN side='buy' THEN qty ELSE -qty END) as qty,
            SUM(CASE WHEN side='buy' THEN qty*price ELSE 0 END) as total_cost
        FROM transactions {where}
        GROUP BY account_id, code, name
        HAVING qty > 0
        ORDER BY total_cost DESC
    """).fetchall()


def fetch_prices(codes):
    import akshare as ak
    import requests
    
    prices = {}
    errors = []
    
    for code in codes:
        price = None
        
        if re.match(r'^[0-9]{5}$', code) and not code.startswith(('0', '3', '6')):
            try:
                url = f"https://hq.sinajs.cn/list=rt_hk{code}"
                headers = {"Referer": "https://finance.sina.com.cn", "User-Agent": "Mozilla/5.0"}
                r = requests.get(url, headers=headers, timeout=10)
                if r.text and '="' in r.text:
                    parts = r.text.split('="')[1].rstrip('";\n').split(',')
                    if len(parts) > 6:
                        price = float(parts[6])
            except:
                pass
            if not price:
                errors.append(code)
        
        elif len(code) == 6 and code.startswith(('5', '15', '18')):
            try:
                prefix = 'sh' if code.startswith('5') else 'sz'
                df = ak.fund_etf_hist_sina(symbol=f'{prefix}{code}')
                if len(df) > 0:
                    price = float(df.iloc[-1]['close'])
            except:
                pass
            if not price:
                errors.append(code)
        
        elif len(code) == 6:
            try:
                prefix = 'sh' if code.startswith(('6', '68')) else 'sz'
                today = datetime.now().strftime('%Y%m%d')
                start = (datetime.now() - timedelta(days=7)).strftime('%Y%m%d')
                df = ak.stock_zh_a_daily(symbol=f'{prefix}{code}', start_date=start, end_date=today, adjust='qfq')
                if len(df) > 0:
                    price = float(df.iloc[-1]['close'])
            except:
                pass
            if not price:
                errors.append(code)
        
        if price:
            prices[code] = price
            sys.stdout.write(f"  {code}:¥{price} ")
            sys.stdout.flush()
        
        time.sleep(0.3)
    
    print()
    return prices, errors


def update_quotes():
    conn = get_conn()
    today = datetime.now().strftime('%Y-%m-%d')
    
    cnt = conn.execute(f"SELECT COUNT(*) FROM portfolio_quotes WHERE date='{today}'").fetchone()[0]
    if cnt > 50:
        print(f"今日({today})已更新{cnt}条行情，强制更新...")
    
    holdings = get_current_holdings(conn)
    if not holdings:
        print("无持仓")
        conn.close()
        return
    
    codes = list(set(h[1] for h in holdings))
    print(f"获取{len(codes)}只股票行情...")
    
    prices, errors = fetch_prices(codes)
    
    for code, price in prices.items():
        name = next((h[2] for h in holdings if h[1] == code), code)
        conn.execute(f"""
            INSERT INTO portfolio_quotes (date, code, name, close, source)
            VALUES ('{today}', '{code}', '{name}', {price}, 'sina')
        """)
    
    for account_id in ['72050335', '72055856']:
        acc_holdings = [h for h in holdings if h[0] == account_id]
        total_mv = total_cost = 0.0
        pos_count = 0
        for h in acc_holdings:
            _, code, name, qty, cost_total = h
            if code in prices:
                total_mv += prices[code] * qty
                total_cost += cost_total
                pos_count += 1
        
        if pos_count > 0:
            pnl = total_mv - total_cost
            pnl_pct = (pnl / total_cost * 100) if total_cost else 0
            conn.execute(f"""
                INSERT INTO portfolio_summary 
                (date, account_id, total_mv, total_cost, total_pnl, pnl_pct, position_count)
                VALUES ('{today}', '{account_id}', {total_mv}, {total_cost}, {pnl}, {pnl_pct}, {pos_count})
            """)
    
    conn.close()
    print(f"完成: {len(prices)}只成功, {len(errors)}只失败")
    if errors:
        print(f"失败: {', '.join(errors)}")


def show_report():
    conn = get_conn()
    holdings = get_current_holdings(conn)
    if not holdings:
        print("无持仓数据")
        conn.close()
        return
    
    quote_date = conn.execute("SELECT MAX(date) FROM portfolio_quotes").fetchone()[0]
    quotes = {q[0]: q[1] for q in conn.execute(f"SELECT code, close FROM portfolio_quotes WHERE date='{quote_date}'").fetchall()}
    
    print(f"\n{'='*70}")
    print(f"  持仓日报  (行情截至 {quote_date})")
    print(f"{'='*70}")
    
    grand_mv = grand_cost = grand_pnl = 0.0
    
    for account_id in ['72050335', '72055856']:
        acc_info = conn.execute(f"SELECT name, account_type FROM accounts WHERE account_id='{account_id}'").fetchone()
        if not acc_info:
            continue
        
        acc_holdings = [h for h in holdings if h[0] == account_id]
        if not acc_holdings:
            continue
        
        details = []
        acc_mv = acc_cost = 0.0
        
        for h in acc_holdings:
            _, code, name, qty, cost_total = h
            avg_cost = cost_total / qty if qty > 0 else 0
            price = quotes.get(code)
            
            if price:
                mv = price * qty
                pnl = mv - cost_total
                pnl_pct = (price / avg_cost - 1) * 100 if avg_cost else 0
                acc_mv += mv
                acc_cost += cost_total
                details.append((code, name, qty, avg_cost, price, mv, pnl, pnl_pct))
            else:
                details.append((code, name, qty, avg_cost, None, 0, 0, 0))
        
        acc_pnl = acc_mv - acc_cost
        acc_pnl_pct = (acc_pnl / acc_cost * 100) if acc_cost else 0
        grand_mv += acc_mv
        grand_cost += acc_cost
        grand_pnl += acc_pnl
        
        print(f"\n  {acc_info[0]} ({acc_info[1]})")
        print(f"  市值:¥{acc_mv:,.0f} | 成本:¥{acc_cost:,.0f} | 盈亏:¥{acc_pnl:+,.0f} ({acc_pnl_pct:+.2f}%)")
        print(f"  {'-'*66}")
        print(f"  {'代码':<8}{'名称':<8}{'数量':>6}{'成本':>9}{'现价':>9}{'市值':>11}{'盈亏':>11}{'盈亏%':>8}")
        print(f"  {'-'*66}")
        
        details.sort(key=lambda x: x[6] if x[4] else 0, reverse=True)
        for d in details:
            code, name, qty, cost, price, mv, pnl, pnl_pct = d
            if price:
                print(f"  {code:<8}{name:<8}{qty:>6}{cost:>9.2f}{price:>9.2f}{mv:>11,.0f}{pnl:>+11,.0f}{pnl_pct:>+7.1f}%")
            else:
                print(f"  {code:<8}{name:<8}{qty:>6}{cost:>9.2f}{'N/A':>9}{'--':>11}{'--':>11}{'--':>8}")
    
    gp = (grand_pnl / grand_cost * 100) if grand_cost else 0
    print(f"\n{'='*70}")
    print(f"  合计 | 市值:¥{grand_mv:,.0f} | 成本:¥{grand_cost:,.0f} | 盈亏:¥{grand_pnl:+,.0f} ({gp:+.2f}%)")
    print(f"{'='*70}")
    conn.close()


def show_history(code):
    conn = get_conn()
    rows = conn.execute(f"""
        SELECT date, account_id, side, qty, price, amount, note
        FROM transactions WHERE code='{code}' ORDER BY date
    """).fetchall()
    if not rows:
        print(f"无 {code} 的交易记录")
        conn.close()
        return
    
    name = conn.execute(f"SELECT name FROM transactions WHERE code='{code}' LIMIT 1").fetchone()[0]
    print(f"\n{code} {name} 交易历史:")
    for r in rows:
        side = "买入" if r[2] == 'buy' else "卖出"
        print(f"  {r[0]} {r[1]} {side} {r[3]}股 @¥{r[4]:.2f} =¥{r[5]:,.0f} {r[6] or ''}")
    conn.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Portfolio Tracker')
    parser.add_argument('cmd', choices=['init', 'importxlsx', 'buy', 'sell', 'update', 'report', 'history'])
    parser.add_argument('args', nargs='*')
    parser.add_argument('--account', '-a', default=None)
    parser.add_argument('--name', '-n', default='')
    parser.add_argument('--note', default='')
    
    args = parser.parse_args()
    
    if args.cmd == 'init':
        init_db()
    elif args.cmd == 'importxlsx':
        import_xlsx(args.args[0], args.account) if args.args else print("Usage: importxlsx <file>")
    elif args.cmd == 'buy':
        record_trade(args.args[0], args.args[1], args.name, 'buy', int(args.args[2]), float(args.args[3]), args.note) if len(args.args) >= 4 else print("Usage: buy <account> <code> <qty> <price>")
    elif args.cmd == 'sell':
        record_trade(args.args[0], args.args[1], args.name, 'sell', int(args.args[2]), float(args.args[3]), args.note) if len(args.args) >= 4 else print("Usage: sell <account> <code> <qty> <price>")
    elif args.cmd == 'update':
        update_quotes()
    elif args.cmd == 'report':
        show_report()
    elif args.cmd == 'history':
        show_history(args.args[0]) if args.args else print("Usage: history <code>")
