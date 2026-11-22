"""
历史日用量修复与服务器累计消费量 Bug 处理模块

业务逻辑说明:
1. 正常情况下每日耗电量不超过 20 度 (通常在 5~10 度之间)。
2. 若某日下发的 dayUsage > 20 度，判定为服务器 Bug 下发的累计消费量 (Cumulative Counter)。
3. 当出现累计消费量 C_B 时，通过与其前一个累计量 C_A 以及期间已知的正常日耗电量进行解算:
   U_B = C_B - C_A - sum(U_k, k=A+1..B-1)
4. 若出现 C_B < C_A，或者算出的日耗电 U_B < 0 或 U_B > 20，判定为服务器累计计数器重置 (Reset):
   此时 U_B 无法可靠计算，置为 None，并将 C_B 作为重置后的新基准。
5. 最早的边界累计记录由于缺乏前置累计基准，同样置为 None。
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import logging

from config import DAILY_USAGE_BUG_THRESHOLD

logger = logging.getLogger("ElecRecord.UsageFixer")


@dataclass
class DailyUsageItem:
    date_str: str          # 格式: "YYYY-MM-DD"
    raw_value: float       # 原始接口返回值
    is_cumulative: bool    # 是否为服务器累计 Bug 值
    resolved_usage: Optional[float] = None  # 修复后的实际日消费


def parse_raw_usage_rows(rows: List[dict], threshold: float = DAILY_USAGE_BUG_THRESHOLD) -> List[DailyUsageItem]:
    """
    将接口返回的 rows 解析为按日期升序排序的 DailyUsageItem 列表
    """
    items: List[DailyUsageItem] = []
    for r in rows:
        d_str = r.get("dateTime", "").strip()
        val_str = r.get("dayUsage", "0").strip()
        if not d_str:
            continue
        try:
            val = round(float(val_str), 2)
        except ValueError:
            logger.warning(f"无法解析日耗电数值: {val_str} on {d_str}")
            continue

        is_cum = val > threshold
        items.append(DailyUsageItem(date_str=d_str, raw_value=val, is_cumulative=is_cum))

    # 按日期升序排列 (保证历史推断前序依赖)
    items.sort(key=lambda x: x.date_str)
    return items


def resolve_usage_history(
    items: List[DailyUsageItem],
    threshold: float = DAILY_USAGE_BUG_THRESHOLD,
    known_resolved: Optional[Dict[str, Optional[float]]] = None,
    initial_cum_date: Optional[str] = None,
    initial_cum_val: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """
    核心修复算法:
    遍历按日期升序排列的日耗电列表，利用滑动累加窗口消除服务器累计 Bug，还原真实日用量。
    支持传入已确认历史数据字典 known_resolved 与外部初始累计基准，彻底杜绝因 API 窗口移动
    导致更早的累计基线被移出视窗而使可解算的 Bug 点退化为 None 的问题。

    返回字典: { "YYYY-MM-DD": resolved_kwh 或 None }
    """
    resolved_map: Dict[str, Optional[float]] = {}
    known = known_resolved or {}
    
    # 记录前一个有效累计点的 (日期, 累计值)
    last_cum_date: Optional[str] = initial_cum_date
    last_cum_val: Optional[float] = initial_cum_val
    
    # 记录自上一个累计点以来的中间已知日耗电之和，以及是否存在缺失(None)
    intermediate_sum: float = 0.0
    intermediate_has_none: bool = False

    for item in items:
        d = item.date_str
        raw = item.raw_value

        # 优先检查历史库中是否已核准并固化该日真实值 (防止窗口滚动导致已解算的点被重新置为 None)
        if d in known and known[d] is not None:
            confirmed_val = known[d]
            item.resolved_usage = confirmed_val
            resolved_map[d] = confirmed_val
            if item.is_cumulative:
                # 既然是已确认的累计Bug点，直接将其原始累计值建立为新的累计基准！
                logger.info(f"日期 {d} (原始值 {raw:.2f}) 继承历史库已确认真实用量 {confirmed_val:.2f} 度，设立为累计基准")
                last_cum_date = d
                last_cum_val = raw
                intermediate_sum = 0.0
                intermediate_has_none = False
            else:
                intermediate_sum += confirmed_val
            continue

        if not item.is_cumulative:
            # 正常日耗电
            item.resolved_usage = raw
            resolved_map[d] = raw
            intermediate_sum += raw
            logger.debug(f"正常日用量: {d} -> {raw:.2f} 度")
        else:
            # 遇到了服务器累计 Bug (raw > 20)
            if last_cum_val is None:
                # 序列的最前沿，没有更早的累计基准
                logger.info(f"首个累计 Bug 点 {d} (值 {raw:.2f}) 无更早基准，置为 None 并设为基线")
                item.resolved_usage = None
                resolved_map[d] = None
                last_cum_date = d
                last_cum_val = raw
                intermediate_sum = 0.0
                intermediate_has_none = False
            else:
                # 检查是否发生重置:
                # 1. 当前累计值小于前一累计值 raw < last_cum_val
                # 2. 中间存在 None 导致无法准确求和
                if raw < last_cum_val or intermediate_has_none:
                    logger.warning(
                        f"检测到累计计数器重置或数据断层: {last_cum_date}({last_cum_val}) -> {d}({raw}). "
                        f"置为 None，重新建立基准"
                    )
                    item.resolved_usage = None
                    resolved_map[d] = None
                    last_cum_date = d
                    last_cum_val = raw
                    intermediate_sum = 0.0
                    intermediate_has_none = False
                else:
                    # 尝试计算当日实际消耗: U = raw - last_cum_val - intermediate_sum
                    calculated_day = round(raw - last_cum_val - intermediate_sum, 2)
                    
                    # 合理性校验: 正常每日应该在 0 ~ threshold 之间
                    if 0.0 <= calculated_day <= threshold:
                        logger.info(
                            f"成功修复累计 Bug: 日期={d}, 原始累计={raw}, 前累计={last_cum_val}, "
                            f"中间和={intermediate_sum:.2f} -> 实际日耗电={calculated_day:.2f} 度"
                        )
                        item.resolved_usage = calculated_day
                        resolved_map[d] = calculated_day
                        # 成功计算后，当前点成为新的累计基准
                        last_cum_date = d
                        last_cum_val = raw
                        intermediate_sum = 0.0
                        intermediate_has_none = False
                    else:
                        # 计算出的日消耗非法 (如负数或依然大于阈值)，表明发生了隐性重置
                        logger.warning(
                            f"累计 Bug 计算结果异常 ({calculated_day:.2f} 度)，判定为计数器重置. "
                            f"日期={d}, 原始值={raw}"
                        )
                        item.resolved_usage = None
                        resolved_map[d] = None
                        last_cum_date = d
                        last_cum_val = raw
                        intermediate_sum = 0.0
                        intermediate_has_none = False

    return resolved_map


def fix_raw_usage_rows(
    rows: List[dict],
    threshold: float = DAILY_USAGE_BUG_THRESHOLD,
    known_resolved: Optional[Dict[str, Optional[float]]] = None,
    initial_cum_date: Optional[str] = None,
    initial_cum_val: Optional[float] = None,
) -> Dict[str, Optional[float]]:
    """
    快捷入口函数: 输入 queryUsageRecord 的 rows，直接返回 { "YYYY-MM-DD": float | None }
    """
    items = parse_raw_usage_rows(rows, threshold=threshold)
    return resolve_usage_history(
        items,
        threshold=threshold,
        known_resolved=known_resolved,
        initial_cum_date=initial_cum_date,
        initial_cum_val=initial_cum_val,
    )


