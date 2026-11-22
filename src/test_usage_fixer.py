"""
测试用例: usage_fixer
验证服务器累计消费量 Bug 处理及重置逻辑
"""

import pytest
from usage_fixer import fix_raw_usage_rows


def test_standard_bug_example():
    """
    测试注意事项中的标准用例:
    2020-01-01: 7.3 (正常)
    2020-01-02: 93.3 (累计 A -> 首个无前序累计，置 None)
    2020-01-03: 8.3 (正常)
    2020-01-04: 10.7 (正常)
    2020-01-05: 120.0 (累计 B -> 120.0 - 93.3 - 8.3 - 10.7 = 7.7)
    2020-01-06: 7.0 (正常)
    """
    rows = [
        {"dateTime": "2020-01-06", "dayUsage": "7.0"},
        {"dateTime": "2020-01-05", "dayUsage": "120.0"},
        {"dateTime": "2020-01-04", "dayUsage": "10.7"},
        {"dateTime": "2020-01-03", "dayUsage": "8.3"},
        {"dateTime": "2020-01-02", "dayUsage": "93.3"},
        {"dateTime": "2020-01-01", "dayUsage": "7.3"},
    ]
    res = fix_raw_usage_rows(rows)
    assert res["2020-01-01"] == 7.3
    assert res["2020-01-02"] is None
    assert res["2020-01-03"] == 8.3
    assert res["2020-01-04"] == 10.7
    assert res["2020-01-05"] == 7.7
    assert res["2020-01-06"] == 7.0


def test_reset_bug_example():
    """
    测试注意事项中的重置用例:
    2020-01-02: 120.0 (累计 A)
    2020-01-05: 93.3 (累计 B -> 93.3 < 120.0 发生重置，置 None)
    """
    rows = [
        {"dateTime": "2020-01-06", "dayUsage": "7.0"},
        {"dateTime": "2020-01-05", "dayUsage": "93.3"},
        {"dateTime": "2020-01-04", "dayUsage": "10.7"},
        {"dateTime": "2020-01-03", "dayUsage": "8.3"},
        {"dateTime": "2020-01-02", "dayUsage": "120.0"},
        {"dateTime": "2020-01-01", "dayUsage": "7.3"},
    ]
    res = fix_raw_usage_rows(rows)
    assert res["2020-01-01"] == 7.3
    assert res["2020-01-02"] is None
    assert res["2020-01-03"] == 8.3
    assert res["2020-01-04"] == 10.7
    assert res["2020-01-05"] is None
    assert res["2020-01-06"] == 7.0


def test_real_school_api_data():
    """
    测试真实校服宝历史数据返回:
    2026-10-28: 221.30 (首个累计 -> None)
    2026-10-29: 7.10 (正常)
    2026-10-30: 238.45 (238.45 - 221.30 - 7.10 = 10.05)
    2026-10-31 ~ 11-06: 连续 7 天正常值，合计 53.80
    2026-11-07: 296.95 (296.95 - 238.45 - 53.80 = 4.70)
    2026-11-08: 303.60 (303.60 - 296.95 = 6.65)
    """
    real_rows = [
        {"dateTime": "2026-11-16", "dayUsage": "6.85"},
        {"dateTime": "2026-11-15", "dayUsage": "9.55"},
        {"dateTime": "2026-11-14", "dayUsage": "9.30"},
        {"dateTime": "2026-11-13", "dayUsage": "7.20"},
        {"dateTime": "2026-11-12", "dayUsage": "6.85"},
        {"dateTime": "2026-11-11", "dayUsage": "5.85"},
        {"dateTime": "2026-11-10", "dayUsage": "6.80"},
        {"dateTime": "2026-11-09", "dayUsage": "7.95"},
        {"dateTime": "2026-11-08", "dayUsage": "303.60"},
        {"dateTime": "2026-11-07", "dayUsage": "296.95"},
        {"dateTime": "2026-11-06", "dayUsage": "6.10"},
        {"dateTime": "2026-11-05", "dayUsage": "6.35"},
        {"dateTime": "2026-11-04", "dayUsage": "7.75"},
        {"dateTime": "2026-11-03", "dayUsage": "8.90"},
        {"dateTime": "2026-11-02", "dayUsage": "7.50"},
        {"dateTime": "2026-11-01", "dayUsage": "9.65"},
        {"dateTime": "2026-10-31", "dayUsage": "7.55"},
        {"dateTime": "2026-10-30", "dayUsage": "238.45"},
        {"dateTime": "2026-10-29", "dayUsage": "7.10"},
        {"dateTime": "2026-10-28", "dayUsage": "221.30"},
    ]
    res = fix_raw_usage_rows(real_rows)
    assert res["2026-10-28"] is None
    assert res["2026-10-29"] == 7.10
    assert res["2026-10-30"] == 10.05
    assert res["2026-11-07"] == 4.70
    assert res["2026-11-08"] == 6.65
    assert res["2026-11-16"] == 6.85


def test_consecutive_resets_and_abnormal():
    """
    测试极端连续重置和异常值场景:
    累加值相减出现负数或超常数值 (> 20)
    """
    rows = [
        {"dateTime": "2026-05-01", "dayUsage": "50.0"},
        {"dateTime": "2026-05-02", "dayUsage": "55.0"},   # 55.0 - 50.0 = 5.0 (正常)
        {"dateTime": "2026-05-03", "dayUsage": "52.0"},   # 52 < 55 (重置 -> None)
        {"dateTime": "2026-05-04", "dayUsage": "90.0"},   # 90.0 - 52.0 = 38.0 > 20 (异常超标 -> 判定为重置/跳跃 -> None)
        {"dateTime": "2026-05-05", "dayUsage": "98.0"},   # 98.0 - 90.0 = 8.0 (正常)
    ]
    res = fix_raw_usage_rows(rows)
    assert res["2026-05-01"] is None
    assert res["2026-05-02"] == 5.0
    assert res["2026-05-03"] is None
    assert res["2026-05-04"] is None
    assert res["2026-05-05"] == 8.0


def test_window_shift_preserves_bug_point_with_known_resolved():
    """
    回归测试: 验证窗口滑动时，早期的累计基线滚出视窗不会导致后续已解算或可解算的 Bug 点退化为 None
    场景:
    完整窗口包含:
      2026-10-28: 221.30 (首个基准点 -> None)
      2026-10-29: 7.10 (正常)
      2026-10-30: 238.45 (238.45 - 221.30 - 7.10 = 10.05)
    
    之后校服宝 20 天窗口移动，10-28 滚出视窗，新窗口只有:
      2026-10-29: 7.10
      2026-10-30: 238.45
      2026-10-31: 5.00
      2026-11-01: 250.45 (250.45 - 238.45 - 5.00 = 7.00)

    1. 若无历史继承 (独立计算)，10-30 会变为视窗内首个累计点，退化为 None，进而 11-01 也退化
    2. 引入 known_resolved 后，10-30 保持 10.05，并建立 238.45 为基准，11-01 正确解算为 7.00
    """
    # 模拟视窗已滑动，丢失了 10-28
    shifted_rows = [
        {"dateTime": "2026-10-29", "dayUsage": "7.10"},
        {"dateTime": "2026-10-30", "dayUsage": "238.45"},
        {"dateTime": "2026-10-31", "dayUsage": "5.00"},
        {"dateTime": "2026-11-01", "dayUsage": "250.45"},
    ]

    # 1. 验证没有 known_resolved 时的缺陷复现: 10-30 孤立退化为 None
    isolated_res = fix_raw_usage_rows(shifted_rows)
    assert isolated_res["2026-10-30"] is None  # 无基线，退化

    # 2. 验证传入历史库已知确认数据 known_resolved:
    # 数据库中 10-30 已经被核准确认为 10.05
    known = {"2026-10-30": 10.05}
    fixed_res = fix_raw_usage_rows(shifted_rows, known_resolved=known)

    # 10-30 绝不降级，仍是 10.05
    assert fixed_res["2026-10-30"] == 10.05
    # 10-30 作为累计基点，支撑后续 11-01 顺利解算: 250.45 - 238.45 - 5.00 = 7.00
    assert fixed_res["2026-11-01"] == 7.00


