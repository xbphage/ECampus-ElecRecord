"""
数据库历史虚假负余额与充值增量校准迁移脚本
作用：
1. 修复 2026-10-29 至 2026-11-17 期间因冷启动默认 balance=0.0 而导致的错误负余额，
   以 11-18 日充值前真实余额 -11.43 为基点逆向倒推还原真实余额曲线。
2. 修复 2026-11-18 的充值变化量 change，由错误的 -269.87 修正为真实的 -139.75 (充值增加 +139.75 度)。
3. 补全 2026-10-30 的真实耗电量 real_day=10.05 度，并同步校正累计总耗电。
4. 补齐 ElecRawUsage 中 10-28 至 11-01 的原始接口记录。
"""

import sys
from pathlib import Path
from datetime import datetime

# 保证能正确导入 Model 和 config
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sqlalchemy import select
from Model import SessionLocal, ElecRecord, ElecLast, ElecRawUsage, get_current_timestamp

def calibrate_database():
    session = SessionLocal()
    print("开始执行历史数据校准迁移...")

    # 1. 补齐 ElecRawUsage 早期历史原始记录
    older_raws = [
        ("2026-10-28", 221.30),
        ("2026-10-29", 7.10),
        ("2026-10-30", 238.45),
        ("2026-10-31", 7.55),
        ("2026-11-01", 9.65),
    ]
    for d_str, raw_val in older_raws:
        stmt = select(ElecRawUsage).where(ElecRawUsage.date_str == d_str)
        existing = session.execute(stmt).scalar_one_or_none()
        if existing is None:
            session.add(ElecRawUsage(date_str=d_str, raw_value=raw_val))
            print(f"已补入 ElecRawUsage 原始记录: {d_str} = {raw_val}")
        else:
            existing.raw_value = raw_val

    session.flush()

    # 2. 映射每日真实修正参数
    # 格式: (month, day): {bal, real, infer, chg, paid, m_tot, tot, avg}
    corrections = {
        (10, 29): {"bal": 133.07, "real": 7.10, "infer": 7.10, "chg": 7.10, "paid": False, "m_tot": 7.10, "tot": 7.10, "avg": 7.10},
        (10, 30): {"bal": 123.02, "real": 10.05, "infer": 10.05, "chg": 10.05, "paid": False, "m_tot": 17.15, "tot": 17.15, "avg": 8.58},
        (10, 31): {"bal": 115.47, "real": 7.55, "infer": 7.55, "chg": 7.55, "paid": False, "m_tot": 24.70, "tot": 24.70, "avg": 8.23},
        (11, 1):  {"bal": 105.82, "tot": 34.35},
        (11, 2):  {"bal": 98.32,  "tot": 41.85},
        (11, 3):  {"bal": 89.42,  "tot": 50.75},
        (11, 4):  {"bal": 81.67,  "tot": 58.50},
        (11, 5):  {"bal": 75.32,  "tot": 64.85},
        (11, 6):  {"bal": 69.22,  "tot": 70.95},
        (11, 7):  {"bal": 64.52,  "tot": 75.65},
        (11, 8):  {"bal": 57.87,  "tot": 82.30},
        (11, 9):  {"bal": 49.92,  "tot": 90.25},
        (11, 10): {"bal": 43.12,  "tot": 97.05},
        (11, 11): {"bal": 37.27,  "tot": 102.90},
        (11, 12): {"bal": 30.42,  "tot": 109.75},
        (11, 13): {"bal": 23.22,  "tot": 116.95},
        (11, 14): {"bal": 13.92,  "tot": 126.25},
        (11, 15): {"bal": 4.37,   "tot": 135.80},
        (11, 16): {"bal": -2.48,  "tot": 142.65},
        (11, 17): {"bal": -11.43, "tot": 151.60},
        (11, 18): {"bal": 128.32, "chg": -139.75, "paid": True, "tot": 160.20},
        (11, 19): {"tot": 167.75},
        (11, 20): {"tot": 179.00},
        (11, 21): {"tot": 191.60},
        (11, 22): {"tot": 199.15},
    }

    all_records = session.execute(
        select(ElecRecord).order_by(ElecRecord.year, ElecRecord.month, ElecRecord.day)
    ).scalars().all()

    now_ts = get_current_timestamp()

    for rec in all_records:
        key = (rec.month, rec.day)
        if key in corrections:
            info = corrections[key]
            if "bal" in info:
                rec.balance = info["bal"]
            if "real" in info:
                rec.real_day = info["real"]
            if "infer" in info:
                rec.infer_day = info["infer"]
            if "chg" in info:
                rec.change = info["chg"]
            if "paid" in info:
                rec.paid = info["paid"]
            if "m_tot" in info:
                rec.real_month_total = info["m_tot"]
                rec.infer_month_total = info["m_tot"]
            if "tot" in info:
                if rec.real_day is not None or key > (11, 1):
                    rec.real_total = info["tot"]
                rec.infer_total = info["tot"]
            if "avg" in info:
                rec.real_month_average_day = info["avg"]
                rec.infer_month_average_day = info["avg"]
            rec.update_timestamp = now_ts
            print(f"已校准记录: 2026-{rec.month:02d}-{rec.day:02d} -> 余额={rec.balance:.2f}, 耗电={rec.real_day}, 变化={rec.change:.2f}")

    # 3. 校准 ElecLast 基准
    last = session.execute(select(ElecLast)).scalar_one_or_none()
    if last is not None:
        last.total = 199.15
        print(f"已校准 ElecLast 基线: total = {last.total}")

    session.commit()
    session.close()
    print("数据库历史数据校准迁移全部成功完成！")

if __name__ == "__main__":
    calibrate_database()
