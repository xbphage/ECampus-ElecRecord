"""
ElecRecord 电费监控与自动核算系统 - 主运行模块
支持单次定时任务触发（非后台死循环常驻服务），秒级执行后干净退出。

核心执行流程:
1. fix_pending: 批量拉取历史日耗电，解算服务器累计 Bug 并按升序修正未确认历史
2. record_today: 获取今日当前余额，推算今日用量/月累计/总累计/均值，处理充值与幂等更新
3. generate_bill: 生成响应式 HTML 账单
4. push_bill: 条件推送至 PushPlus (带安全保护)
"""

import os
import sys
import argparse
import logging
from datetime import datetime, date, timedelta
from typing import Optional, List, Tuple

from sqlalchemy import select, and_, or_, func
from sqlalchemy.orm import Session

from config import (
    DEFAULT_ELECTRIC_PRICE,
    BALANCE_ALERT_THRESHOLD,
    ENABLE_PUSH,
    PUSHPLUS_TOKEN,
    PUSHPLUS_ALERT_TOPIC,
    DEFAULT_ROOM_NAME,
    DEFAULT_REMIND_FALLBACK,
    DEFAULT_RECHARGE_GUIDE,
)
from Model import (
    SessionLocal,
    ElecRecord,
    ElecLast,
    init_db,
    get_current_timestamp,
)
from usage_fixer import fix_raw_usage_rows
from api_client import (
    ApiClient,
    TokenExpiredError,
    ApiResponseError,
    ApiNetworkError,
)

# 配置日志格式
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [%(levelname)s] [%(name)s]: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
logger = logging.getLogger("ElecRecord.Main")


# ============================================================
# 数据库辅助操作函数
# ============================================================

def get_last_baseline(session: Session) -> Optional[ElecLast]:
    """
    获取基线记录: 按 record_timestamp 倒序第一条，避免软删除/重建导致 id 乱序
    """
    stmt = select(ElecLast).order_by(ElecLast.record_timestamp.desc(), ElecLast.id.desc()).limit(1)
    return session.execute(stmt).scalar_one_or_none()


def get_pending_records(session: Session, today_y: int, today_m: int, today_d: int) -> List[ElecRecord]:
    """
    获取 real_day 为空且日期严格早于今天的历史记录，按时间升序排列 (年/月/日三元组严格比较)
    """
    # 构造三元组早于今天的条件:
    # year < today_y OR (year == today_y AND month < today_m) OR (year == today_y AND month == today_m AND day < today_d)
    is_earlier = or_(
        ElecRecord.year < today_y,
        and_(ElecRecord.year == today_y, ElecRecord.month < today_m),
        and_(ElecRecord.year == today_y, ElecRecord.month == today_m, ElecRecord.day < today_d)
    )

    stmt = (
        select(ElecRecord)
        .where(ElecRecord.real_day.is_(None), is_earlier)
        .order_by(ElecRecord.year.asc(), ElecRecord.month.asc(), ElecRecord.day.asc(), ElecRecord.id.asc())
    )
    return list(session.execute(stmt).scalars().all())


def get_prev_record(session: Session, rec: ElecRecord) -> Optional[ElecRecord]:
    """
    获取指定记录在时间序列上最临近的前一条记录
    """
    is_earlier = or_(
        ElecRecord.year < rec.year,
        and_(ElecRecord.year == rec.year, ElecRecord.month < rec.month),
        and_(ElecRecord.year == rec.year, ElecRecord.month == rec.month, ElecRecord.day < rec.day)
    )
    stmt = (
        select(ElecRecord)
        .where(is_earlier)
        .order_by(ElecRecord.year.desc(), ElecRecord.month.desc(), ElecRecord.day.desc(), ElecRecord.id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()


def get_month_valid_days_count(session: Session, year: int, month: int, up_to_day: int) -> int:
    """
    统计当月截至指定日期有效（存在非 None 日耗电）的天数
    真实日耗电优先；没有真实则用推断
    """
    stmt = select(ElecRecord).where(
        ElecRecord.year == year,
        ElecRecord.month == month,
        ElecRecord.day <= up_to_day
    )
    records = session.execute(stmt).scalars().all()
    count = 0
    for r in records:
        if r.real_day is not None or r.infer_day is not None:
            count += 1
    return max(1, count)


def base_of(session: Session, rec: ElecRecord) -> Tuple[float, float]:
    """
    取 rec 前一条记录的累计作为基准，真实累计优先，没有则用推断累计
    跨月时月累计重置为 0.0
    """
    prev = get_prev_record(session, rec)
    if prev is None:
        return 0.0, 0.0

    base_total = prev.real_total if prev.real_total is not None else (prev.infer_total or 0.0)
    if prev.month != rec.month:
        # 跨月，月累计重置
        return 0.0, base_total

    base_month = prev.real_month_total if prev.real_month_total is not None else (prev.infer_month_total or 0.0)
    return base_month, base_total


def get_prev_record_by_date(session: Session, cur_date: date) -> Optional[ElecRecord]:
    """
    根据给定的具体日期，获取时间序列上最临近的前一条记录
    """
    is_earlier = or_(
        ElecRecord.year < cur_date.year,
        and_(ElecRecord.year == cur_date.year, ElecRecord.month < cur_date.month),
        and_(ElecRecord.year == cur_date.year, ElecRecord.month == cur_date.month, ElecRecord.day < cur_date.day)
    )
    stmt = (
        select(ElecRecord)
        .where(is_earlier)
        .order_by(ElecRecord.year.desc(), ElecRecord.month.desc(), ElecRecord.day.desc(), ElecRecord.id.desc())
        .limit(1)
    )
    return session.execute(stmt).scalar_one_or_none()


# ============================================================
# 核心流水线阶段
# ============================================================

def backfill_and_fix_history(session: Session, client: ApiClient, today_dt: datetime) -> Tuple[int, int]:
    """
    全自动历史数据同步、自愈补齐与待确认修复 (彻底解决因停机或几天没运行导致前几天数据没有记录的问题):
    1. 一次性批量拉取前 N 天的历史日消费 (覆盖近期 30~50 天)
    2. 运用核心算法 fix_raw_usage_rows 解算服务器累计 Bug 与重置判定
    3. 找出所有早于今天的历史日期 (包括接口已下发的所有历史日，以及距离上次运行期间漏跑的所有日期):
       - 若数据库中完全没有记录，自动创建并插入 ElecRecord (补齐漏跑断档)
       - 若数据库中已有记录但 real_day 为空，自动更新并修正为真实日耗电
    4. 按日期升序严谨核算 real_month_total、real_total、月均日耗与估算余额
    5. 将基准 ElecLast 自动推进至昨天 (或最近确认的历史日)，确保今日推算平滑无突增
    返回 (新增补齐天数, 修复更新天数)
    """
    today_date = date(today_dt.year, today_dt.month, today_dt.day)

    # 1. 一次性批量拉取前 50 天的历史记录
    try:
        raw_rows = client.fetch_usage_history(page_size=50)
    except Exception as e:
        logger.warning(f"拉取历史日消费接口失败，跳过本次历史补齐与修正: {e}")
        return 0, 0

    resolved_map = fix_raw_usage_rows(raw_rows)
    if not resolved_map:
        logger.info("历史日消费接口未返回有效数据")
        return 0, 0

    # 2. 收集所有需要处理的候选日期 (必须严格早于今天)
    candidate_dates = set()
    for d_str in resolved_map.keys():
        try:
            d_obj = date.fromisoformat(d_str)
            if d_obj < today_date:
                candidate_dates.add(d_obj)
        except Exception:
            continue

    # 如果有上次运行基线，且上次运行到今天之间有间隙，也加入候选日期
    last = get_last_baseline(session)
    if last is not None:
        try:
            last_date = date(last.year, last.month, last.day)
            gap = (today_date - last_date).days
            if gap > 1:
                logger.info(f"检测到系统曾停机/漏跑: 上次记录为 {last_date}, 距离今天相隔 {gap} 天")
                for i in range(1, gap):
                    candidate_dates.add(last_date + timedelta(days=i))
        except Exception:
            pass

    # 数据库中已存在且 real_day is None 的早于今天的所有记录也加入候选
    pending_db_records = get_pending_records(session, today_dt.year, today_dt.month, today_dt.day)
    for r in pending_db_records:
        candidate_dates.add(date(r.year, r.month, r.day))

    if not candidate_dates:
        logger.info("未发现需要补齐或修复的历史日期")
        return 0, 0

    sorted_dates = sorted(list(candidate_dates))
    logger.info(f"历史数据自愈队列: 共 {len(sorted_dates)} 个历史日期待校验与补齐 ({sorted_dates[0]} 至 {sorted_dates[-1]})")

    backfilled_count = 0
    fixed_count = 0
    latest_confirmed_rec: Optional[ElecRecord] = None

    for cur_date in sorted_dates:
        d_str = cur_date.strftime("%Y-%m-%d")
        real_kwh = resolved_map.get(d_str)

        # 检查数据库中当天是否已有记录
        stmt = select(ElecRecord).where(
            ElecRecord.year == cur_date.year,
            ElecRecord.month == cur_date.month,
            ElecRecord.day == cur_date.day
        )
        existing_rec = session.execute(stmt).scalar_one_or_none()

        # 获取前一天的记录作为累计基准
        prev = get_prev_record_by_date(session, cur_date)
        if prev is not None:
            prev_total = prev.real_total if prev.real_total is not None else (prev.infer_total or 0.0)
            if prev.month != cur_date.month:
                prev_month = 0.0  # 跨月重置
            else:
                prev_month = prev.real_month_total if prev.real_month_total is not None else (prev.infer_month_total or 0.0)
            prev_balance = prev.balance
        elif last is not None and date(last.year, last.month, last.day) < cur_date:
            prev_total = last.total
            prev_month = 0.0 if cur_date.month != last.month else last.month_total
            prev_balance = last.balance
        else:
            prev_total = 0.0
            prev_month = 0.0
            prev_balance = 0.0

        if existing_rec is None:
            # === 分支 A: 数据库中彻底缺失 (漏跑/停机断档)，新建记录 ===
            if real_kwh is not None:
                month_total = round(prev_month + real_kwh, 2)
                total = round(prev_total + real_kwh, 2)
                est_balance = round(prev_balance - real_kwh, 2)
                infer_day = real_kwh
                real_day = real_kwh
                change = real_kwh
            else:
                # 真实数据未出账或缺失，根据注意事项不加入该月平均
                month_total = prev_month
                total = prev_total
                est_balance = prev_balance
                infer_day = None
                real_day = None
                change = 0.0

            ts = int(datetime(cur_date.year, cur_date.month, cur_date.day, 8, 0, 0).timestamp())
            target_rec = ElecRecord(
                year=cur_date.year,
                month=cur_date.month,
                day=cur_date.day,
                hour=0,
                balance=est_balance,
                price=DEFAULT_ELECTRIC_PRICE,
                paid=False,
                change=change,
                infer_day=infer_day,
                real_day=real_day,
                infer_month_total=month_total,
                infer_total=total,
                real_month_total=month_total if real_day is not None else None,
                real_total=total if real_day is not None else None,
                gap=1,
                record_timestamp=ts,
                update_timestamp=get_current_timestamp(),
            )
            session.add(target_rec)
            session.flush()

            valid_days = get_month_valid_days_count(session, cur_date.year, cur_date.month, cur_date.day)
            if month_total is not None and valid_days > 0:
                avg_val = round(month_total / valid_days, 2)
                target_rec.infer_month_average_day = avg_val
                if real_day is not None:
                    target_rec.real_month_average_day = avg_val
                session.flush()

            backfilled_count += 1
            latest_confirmed_rec = target_rec
            logger.info(f"已自动补齐缺失记录: {d_str}, 真实用量={real_kwh} 度, 累计={total} 度")

        else:
            # === 分支 B: 数据库中已有记录，更新补全 real_day ===
            target_rec = existing_rec
            if existing_rec.real_day is None and real_kwh is not None:
                month_total = round(prev_month + real_kwh, 2)
                total = round(prev_total + real_kwh, 2)
                existing_rec.real_day = real_kwh
                existing_rec.real_month_total = month_total
                existing_rec.real_total = total
                valid_days = get_month_valid_days_count(session, cur_date.year, cur_date.month, cur_date.day)
                if valid_days > 0:
                    existing_rec.real_month_average_day = round(month_total / valid_days, 2)
                session.flush()
                fixed_count += 1
                latest_confirmed_rec = existing_rec
                logger.info(f"已修正待确认记录: {d_str}, 真实用量={real_kwh} 度, 累计={total} 度")
            elif existing_rec.real_day is not None:
                latest_confirmed_rec = existing_rec

    # 4. 更新基线 ElecLast 至最近确认的历史日
    if latest_confirmed_rec is not None:
        last = get_last_baseline(session)
        target_month_total = latest_confirmed_rec.real_month_total if latest_confirmed_rec.real_month_total is not None else latest_confirmed_rec.infer_month_total
        target_total = latest_confirmed_rec.real_total if latest_confirmed_rec.real_total is not None else latest_confirmed_rec.infer_total
        if last is None:
            last = ElecLast(
                year=latest_confirmed_rec.year,
                month=latest_confirmed_rec.month,
                day=latest_confirmed_rec.day,
                record_timestamp=latest_confirmed_rec.record_timestamp,
                balance=latest_confirmed_rec.balance,
                month_total=target_month_total or 0.0,
                total=target_total or 0.0,
            )
            session.add(last)
        else:
            last.year = latest_confirmed_rec.year
            last.month = latest_confirmed_rec.month
            last.day = latest_confirmed_rec.day
            last.balance = latest_confirmed_rec.balance
            last.month_total = target_month_total or last.month_total
            last.total = target_total or last.total
            last.record_timestamp = latest_confirmed_rec.record_timestamp
        session.flush()

    session.commit()
    logger.info(f"历史数据自愈同步完毕: 补齐缺失记录 {backfilled_count} 条, 修正待确认记录 {fixed_count} 条")
    return backfilled_count, fixed_count


def fix_pending(session: Session, client: ApiClient, today_dt: datetime) -> int:
    """兼容旧接口"""
    _, fixed = backfill_and_fix_history(session, client, today_dt)
    return fixed


def backfill_missing_days(session: Session, client: ApiClient, today_dt: datetime) -> int:
    """兼容旧接口"""
    backfilled, _ = backfill_and_fix_history(session, client, today_dt)
    return backfilled
    """
    阶段 1: 批量拉取历史用量，解算服务器累计 Bug，按时间升序回填修正 pending 记录
    返回成功修正的记录条数
    """
    y, m, d = today_dt.year, today_dt.month, today_dt.day
    pending_records = get_pending_records(session, y, m, d)
    if not pending_records:
        logger.info("未发现待补全的历史记录 (所有早于今天的记录均已完成真实数据确认)")
        return 0

    logger.info(f"发现 {len(pending_records)} 条待补全历史记录，准备批量查询实际日消费...")

    # 一次性批量拉取前 N 天的历史记录 (覆盖待处理区间并预留缓冲)
    fetch_size = max(30, len(pending_records) + 15)
    try:
        raw_rows = client.fetch_usage_history(page_size=fetch_size)
    except Exception as e:
        logger.warning(f"拉取历史日消费接口失败，跳过本次历史修复: {e}")
        return 0

    # 运用核心算法解算服务器累计 Bug
    resolved_map = fix_raw_usage_rows(raw_rows)

    fixed_count = 0
    last_fixed_rec: Optional[ElecRecord] = None

    for rec in pending_records:
        d_str = f"{rec.year:04d}-{rec.month:02d}-{rec.day:02d}"
        if d_str not in resolved_map:
            logger.debug(f"接口尚未下发 {d_str} 的实际日消费，保持待补状态")
            continue

        real_val = resolved_map[d_str]
        if real_val is None:
            # 因发生重置或无法计算，根据业务约束保持为 None，不污染统计
            logger.info(f"{d_str} 经解算为 None (可能发生计数器重置或数据断层)")
            continue

        base_month, base_total = base_of(session, rec)
        rec.real_day = real_val
        rec.real_month_total = round(base_month + real_val, 2)
        rec.real_total = round(base_total + real_val, 2)

        # 计算并更新当天记录的真实月日均耗电
        valid_days = get_month_valid_days_count(session, rec.year, rec.month, rec.day)
        rec.real_month_average_day = round(rec.real_month_total / valid_days, 2)

        session.flush()
        last_fixed_rec = rec
        fixed_count += 1
        logger.info(
            f"已修正 {d_str}: 真实日用量={real_val:.2f} 度, "
            f"月累计={rec.real_month_total:.2f} 度, 总累计={rec.real_total:.2f} 度"
        )

    # 若有成功修正的历史记录，同步将最新真实累计刷新至 ElecLast 基线
    if last_fixed_rec is not None:
        last = get_last_baseline(session)
        if last is not None:
            logger.info(
                f"更新 ElecLast 基线: month_total {last.month_total} -> {last_fixed_rec.real_month_total}, "
                f"total {last.total} -> {last_fixed_rec.real_total}"
            )
            last.month_total = last_fixed_rec.real_month_total
            last.total = last_fixed_rec.real_total
            session.flush()

    session.commit()
    logger.info(f"历史记录修正完毕，本次共成功修复 {fixed_count} 条记录")
    return fixed_count


def record_today(session: Session, client: ApiClient, today_dt: datetime) -> ElecRecord:
    """
    阶段 2: 获取当前余额，执行充值判定、日耗电推断、跨月与均值计算，并幂等持久化
    """
    y, m, d = today_dt.year, today_dt.month, today_dt.day
    hour = today_dt.hour
    ts = int(today_dt.timestamp())

    # 获取当前剩余余额 (带重试与 204 检测)
    balance = client.fetch_surplus()

    last = get_last_baseline(session)

    # 幂等性检测: 检查今天是否已有记录
    stmt_existing = select(ElecRecord).where(
        ElecRecord.year == y,
        ElecRecord.month == m,
        ElecRecord.day == d
    )
    existing_rec = session.execute(stmt_existing).scalar_one_or_none()

    if last is None:
        # 首次运行: 无法推断昨日消耗，只建立初始基线
        logger.info("首次运行: 系统无历史基准，建立初始基准记录")
        day_usage = None
        paid = False
        change = 0.0
        month_total = 0.0
        total = 0.0
        gap = 0
    else:
        # 计算距离上次执行间隔天数
        try:
            last_date = date(last.year, last.month, last.day)
            cur_date = date(y, m, d)
            gap = (cur_date - last_date).days
        except Exception:
            gap = 1

        # 充值判定: 若当前余额大于上次余额，说明发生了缴费
        if balance > last.balance:
            paid = True
            change = round(last.balance - balance, 2)  # 负数，代表充值增加量
            day_usage = None  # 充值当天无法直接通过余额差推算日耗电，等待真实值回补
            logger.info(f"检测到电费充值 (缴费): 上次余额={last.balance:.2f}, 当前余额={balance:.2f}, 增加={-change:.2f} 度")
            month_total = 0.0 if m != last.month else last.month_total
            total = last.total
        else:
            paid = False
            raw_diff = last.balance - balance
            day_usage = round(raw_diff, 2)
            change = day_usage
            if m != last.month:
                # 跨月重置月累计
                month_total = day_usage
                logger.info(f"跨月首日: 月累计重新开始计算={month_total:.2f} 度")
            else:
                month_total = round(last.month_total + day_usage, 2)
            total = round(last.total + day_usage, 2)

    # 计算均值
    valid_days = get_month_valid_days_count(session, y, m, d)
    month_avg = round(month_total / valid_days, 2) if valid_days > 0 else 0.0

    # 持久化逻辑 (支持幂等更新)
    if existing_rec:
        logger.info(f"今日 ({y}-{m:02d}-{d:02d}) 记录已存在，执行幂等更新最新余额与推算值")
        existing_rec.balance = balance
        existing_rec.paid = paid
        existing_rec.change = change
        existing_rec.infer_day = day_usage
        existing_rec.infer_month_total = month_total
        existing_rec.infer_total = total
        existing_rec.infer_month_average_day = month_avg
        existing_rec.update_timestamp = ts
        target_rec = existing_rec
    else:
        target_rec = ElecRecord(
            year=y,
            month=m,
            day=d,
            hour=hour,
            balance=balance,
            price=DEFAULT_ELECTRIC_PRICE,
            paid=paid,
            change=change,
            infer_day=day_usage,
            real_day=None,
            infer_month_total=month_total,
            infer_total=total,
            infer_month_average_day=month_avg,
            gap=gap,
            record_timestamp=ts,
            update_timestamp=ts,
        )
        session.add(target_rec)

    # 刷新或插入 ElecLast 基线
    if last is None:
        new_last = ElecLast(
            year=y,
            month=m,
            day=d,
            record_timestamp=ts,
            balance=balance,
            month_total=month_total,
            total=total,
        )
        session.add(new_last)
    else:
        last.year = y
        last.month = m
        last.day = d
        last.record_timestamp = ts
        last.balance = balance
        last.month_total = month_total
        last.total = total

    session.commit()
    logger.info(
        f"今日记录保存完成: 余额={balance:.2f} 度, 推断日耗={day_usage}, "
        f"月累计={month_total:.2f} 度, 总累计={total:.2f} 度"
    )
    return target_rec


def generate_bill_html(rec: ElecRecord, remind: Optional[str] = None) -> Tuple[str, str]:
    """
    阶段 3: 生成响应式 HTML 账单与标题 (包含校服宝官方服务提醒 remind)
    """
    alert = rec.balance < BALANCE_ALERT_THRESHOLD
    title = f"⚠️ 电费余额不足告警: {rec.balance:.2f}度" if alert else f"📊 电费每日账单 ({rec.month}月{rec.day}日)"

    balance_color = "#e74c3c" if alert else "#27ae60"
    alert_banner = (
        '<div style="background:#fde8e8;color:#c81e1e;padding:10px 14px;border-radius:6px;'
        'margin-bottom:14px;font-weight:bold;font-size:14px;">⚠️ 余额已低于阈值，请及时充值以免断电！</div>'
        if alert else ""
    )

    day_usage_display = f"{rec.infer_day:.2f}" if rec.infer_day is not None else ("充值中" if rec.paid else "初次建立")
    month_usage_display = f"{rec.infer_month_total:.2f}" if rec.infer_month_total is not None else "--"
    month_avg_display = f"{rec.infer_month_average_day:.2f}" if rec.infer_month_average_day is not None else "--"
    total_usage_display = f"{rec.infer_total:.2f}" if rec.infer_total is not None else "--"

    remind_text = remind or DEFAULT_REMIND_FALLBACK

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:520px;margin:0 auto;padding:16px;background:#ffffff;border:1px solid #e1e4e8;border-radius:10px;">
      <h3 style="margin:0 0 6px;color:#1f2937;font-size:18px;">📊 宿舍电费监控账单</h3>
      <p style="margin:0 0 14px;color:#6b7280;font-size:12px;">记录时间: {rec.year}-{rec.month:02d}-{rec.day:02d} | 结算单价: {rec.price:.2f} 元/度</p>
      
      {alert_banner}

      <table style="width:100%;border-collapse:collapse;font-size:14px;">
        <tr style="background:#f9fafb;">
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">当前剩余余额</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:{balance_color};font-weight:bold;font-size:16px;">{rec.balance:.2f} 度</td>
        </tr>
        <tr>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">今日推算日耗电</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;font-weight:500;">{day_usage_display} 度</td>
        </tr>
        <tr style="background:#f9fafb;">
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">本月累计耗电</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;font-weight:500;">{month_usage_display} 度</td>
        </tr>
        <tr>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">本月日均耗电</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;font-weight:500;">{month_avg_display} 度</td>
        </tr>
        <tr style="background:#f9fafb;">
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">系统累计总耗电</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;font-weight:500;">{total_usage_display} 度</td>
        </tr>
      </table>

      <!-- 官方服务与结算中心提醒 -->
      <div style="margin-top:14px;padding:10px 12px;background:#eef2ff;border:1px solid #e0e7ff;border-radius:6px;font-size:12px;color:#3730a3;line-height:1.5;">
        📢 <strong>服务提醒：</strong>{remind_text}
      </div>

      <div style="margin-top:10px;padding:8px 12px;background:#f3f4f6;border-radius:6px;font-size:12px;color:#6b7280;line-height:1.5;">
        💡 提示：今日日耗电由前后余额差推算；历史真实日用量与服务器累计 Bug 纠偏将在次日任务自动回填对齐。
        💡 注意: 本通知并非官方, 数据依据校福宝的数据, 该数据可能存在延迟, 已经缴费请忽略.
      </div>
    </div>
    """
    return title, html


def generate_low_balance_alert_html(rec: ElecRecord, remind: Optional[str] = None) -> Tuple[str, str]:
    """
    专门为专属群组定制的电费快用完专属告警通知
    采用醒目的警示卡片设计，突出显示剩余电量、预估可用天数及充值提醒
    """
    room_title = os.getenv("ELEC_ROOM_TITLE", "229")
    room_name = DEFAULT_ROOM_NAME
    remind_text = remind or DEFAULT_REMIND_FALLBACK
    recharge_guide = DEFAULT_RECHARGE_GUIDE

    title = f"🚨【电费告急预警】宿舍 {room_title} 电费仅剩 {rec.balance:.2f} 度！"

    # 预估可用天数
    avg = rec.infer_month_average_day or 7.0
    if rec.balance <= 0:
        days_left_text = '<span style="color:#e02424;font-weight:bold;">已欠费断电</span>'
        status_desc = "当前宿舍已处于欠费状态，请立即充值以免影响正常生活！"
    else:
        days = round(rec.balance / avg, 1) if avg > 0 else 1.0
        days_left_text = f'<span style="color:#d97706;font-weight:bold;">约 {days} 天</span>'
        status_desc = f"当前电费已低于 {BALANCE_ALERT_THRESHOLD} 度安全线，预计仅够维持 {days} 天！"

    html = f"""
    <div style="font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;max-width:520px;margin:0 auto;padding:18px;background:#ffffff;border:2px solid #ef4444;border-radius:12px;box-shadow:0 4px 12px rgba(239,68,68,0.12);">
      
      <!-- 警报顶部栏 -->
      <div style="display:flex;align-items:center;margin-bottom:12px;">
        <span style="font-size:24px;margin-right:8px;">⚡</span>
        <h3 style="margin:0;color:#b91c1c;font-size:18px;font-weight:bold;">宿舍 {room_title} 电费快用完提醒</h3>
      </div>

      <!-- 核心告警大卡片 -->
      <div style="background:#fef2f2;border:1px solid #fee2e2;border-radius:8px;padding:14px;text-align:center;margin-bottom:16px;">
        <p style="margin:0 0 6px;color:#7f1d1d;font-size:13px;font-weight:500;">当前剩余电量</p>
        <div style="font-size:32px;color:#dc2626;font-weight:bold;line-height:1.2;">
          {rec.balance:.2f} <span style="font-size:16px;color:#991b1b;font-weight:normal;">度</span>
        </div>
        <p style="margin:8px 0 0;color:#991b1b;font-size:13px;">{status_desc}</p>
      </div>

      <!-- 明细表格 -->
      <table style="width:100%;border-collapse:collapse;font-size:14px;margin-bottom:16px;">
        <tr style="background:#f9fafb;">
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">宿舍房号</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#111827;font-weight:600;">{room_name}</td>
        </tr>
        <tr>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">预估可用时长</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;">{days_left_text}</td>
        </tr>
        <tr style="background:#f9fafb;">
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">近期日均耗电</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#111827;">{avg:.2f} 度/天</td>
        </tr>
        <tr>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#4b5563;">电费单价</td>
          <td style="padding:10px 12px;border:1px solid #e5e7eb;color:#111827;">{rec.price:.3f} 元/度</td>
        </tr>
      </table>

      <!-- 充值指引卡片 -->
      <div style="background:#fffbeb;border:1px solid #fef3c7;border-radius:8px;padding:12px;font-size:13px;color:#92400e;line-height:1.6;">
        <div style="font-weight:bold;margin-bottom:4px;">💳 充值途径指引：</div>
        1. {recharge_guide}；<br>
        2. 官方服务提醒：<strong>{remind_text}</strong>。<br>
        💡 注意: 本通知并非官方, 数据依据校服宝系统, 该数据可能存在延迟, 已经缴费请忽略.
      </div>

      <div style="margin-top:14px;text-align:right;font-size:11px;color:#9ca3af;">
        告警时间: {rec.year}-{rec.month:02d}-{rec.day:02d} | 专属群组: {PUSHPLUS_ALERT_TOPIC or "2291"}
      </div>
    </div>
    """
    return title, html


def run_pipeline(
    enable_push: bool = ENABLE_PUSH,
    dry_run: bool = False,
    target_dt: Optional[datetime] = None,
    client: Optional[ApiClient] = None,
    session: Optional[Session] = None,
) -> ElecRecord:
    """
    运行全流程任务
    单次轻量级执行，完成历史修复、当日推算、数据持久化与账单推送，执行完毕即返回
    """
    init_db()
    db_session = session or SessionLocal()
    api_client = client or ApiClient()
    now_dt = target_dt or datetime.now()

    logger.info("=" * 60)
    logger.info(f"ElecRecord 每日自动化作业启动 [目标时间: {now_dt.strftime('%Y-%m-%d %H:%M:%S')}]")
    logger.info("=" * 60)

    try:
        # 1. 自动同步历史数据 (补齐因几天未运行而断档的记录，并修正待确认记录)
        backfilled_count, fixed_count = backfill_and_fix_history(db_session, api_client, now_dt)

        # 2. 采集今日余额并记录 (此时基准已与昨天对齐)
        today_rec = record_today(db_session, api_client, now_dt)

        # 3. 生成常规账单 (包含校服宝官方服务提醒)
        remind_msg = getattr(api_client, "last_remind", None)
        title, html = generate_bill_html(today_rec, remind=remind_msg)

        # 4. 执行常规账单推送 (受 enable_push 与 dry_run 双重保护)
        if dry_run:
            logger.info("【Dry-Run 模式】仅模拟执行，不产生实际网络推送")
        else:
            api_client.push_bill(title=title, content_html=html, enable_push=enable_push)

        # 5. 专门针对电费快用完场景，向群组 2291 发送专属警报
        if today_rec.balance < BALANCE_ALERT_THRESHOLD:
            logger.warning(
                f"当前电费余额仅剩 {today_rec.balance:.2f} 度 (低于阈值 {BALANCE_ALERT_THRESHOLD} 度)，"
                f"触发群组 [{PUSHPLUS_ALERT_TOPIC}] 专属预警！"
            )
            alert_title, alert_html = generate_low_balance_alert_html(today_rec, remind=remind_msg)
            if dry_run:
                logger.info(f"【Dry-Run 模式】模拟向群组 {PUSHPLUS_ALERT_TOPIC} 发送低电量告警: {alert_title}")
            else:
                api_client.push_bill(
                    title=alert_title,
                    content_html=alert_html,
                    topic=PUSHPLUS_ALERT_TOPIC,
                    enable_push=enable_push
                )

        logger.info("=" * 60)
        logger.info("ElecRecord 每日作业全流程顺利完成，正常退出。")
        logger.info("=" * 60)
        return today_rec

    except TokenExpiredError as e:
        logger.critical(f"FATAL: {e}")
        # 令牌过期严重事件，如允许推送可发送紧急告警
        if enable_push and not dry_run:
            api_client.push_bill(
                title="🚨【重要】校服宝登录态凭证已失效",
                content_html=f"<p>您的校服宝 Cookie 已过期，无法获取电费数据，请尽快重新抓取 Cookie 并更新配置！</p><p>时间: {now_dt}</p>",
                enable_push=True
            )
        raise
    except Exception as e:
        logger.error(f"作业执行发生异常: {e}", exc_info=True)
        raise
    finally:
        if session is None:
            db_session.close()


def main():
    """
    命令行入口
    """
    parser = argparse.ArgumentParser(description="ElecRecord 自动化电费核算与推送程序")
    parser.add_argument("--push", action="store_true", help="显式开启真实微信 PushPlus 推送")
    parser.add_argument("--no-push", action="store_true", help="强制关闭微信推送 (默认)")
    parser.add_argument("--dry-run", action="store_true", help="试运行模式 (仅打印，不推送)")
    args = parser.parse_args()

    enable_push = False
    if args.push:
        enable_push = True
    elif args.no_push:
        enable_push = False
    else:
        enable_push = ENABLE_PUSH

    try:
        run_pipeline(enable_push=enable_push, dry_run=args.dry_run)
        sys.exit(0)
    except Exception:
        sys.exit(1)


if __name__ == "__main__":
    main()
