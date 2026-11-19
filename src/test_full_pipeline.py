"""
高仿真端到端模拟测试套件
完全模拟校服宝接口返回与 PushPlus 推送，验证全流程在各种现实极端场景下的健壮性与准确性
"""

import os
import pytest
from datetime import datetime
from unittest.mock import MagicMock, patch

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from Model import DBase, ElecRecord, ElecLast, init_db
from api_client import (
    ApiClient,
    TokenExpiredError,
    ApiResponseError,
    ApiNetworkError,
)
from main import (
    run_pipeline,
    fix_pending,
    record_today,
    get_last_baseline,
    get_pending_records,
)


@pytest.fixture
def mock_db():
    """每个测试用例独立的内存 SQLite 数据库"""
    engine = create_engine("sqlite:///:memory:")
    init_db(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()
    yield session
    session.close()


class MockApiClient(ApiClient):
    """用于模拟网页返回数据的 API 客户端"""
    def __init__(self, surplus_value: float = 100.0, usage_rows: list = None):
        super().__init__()
        self.surplus_value = surplus_value
        self.usage_rows = usage_rows or []
        self.pushed_records = []
        self.surplus_call_count = 0
        self.usage_call_count = 0

    def fetch_surplus(self, retries=3, backoff_factor=1.0) -> float:
        self.surplus_call_count += 1
        return self.surplus_value

    def fetch_usage_history(self, page_size=30, page_no=1, retries=3, backoff_factor=1.0):
        self.usage_call_count += 1
        return self.usage_rows

    def push_bill(self, title: str, content_html: str, token=None, topic=None, enable_push=False, retries=3, backoff_factor=1.0):
        self.pushed_records.append({"title": title, "content": content_html, "topic": topic, "enable_push": enable_push})
        return {"code": 200, "msg": "Mock push success", "simulated": not enable_push}


# ============================================================
# 场景测试用例
# ============================================================

def test_first_run_no_baseline(mock_db):
    """
    场景 1: 首次运行 (无历史记录，无 last)
    应建立初始基线，无法推断日用量 (infer_day=None, 累计=0)
    """
    client = MockApiClient(surplus_value=125.50)
    dt = datetime(2026, 11, 1, 8, 0, 0)

    rec = run_pipeline(enable_push=False, target_dt=dt, client=client, session=mock_db)

    assert rec.balance == 125.50
    assert rec.infer_day is None
    assert rec.paid is False
    assert rec.infer_month_total == 0.0
    assert rec.infer_total == 0.0

    last = get_last_baseline(mock_db)
    assert last is not None
    assert last.balance == 125.50
    assert last.month_total == 0.0
    assert last.total == 0.0


def test_normal_daily_run_and_infer(mock_db):
    """
    场景 2: 连续两天正常推断
    第 1 天 100.0 -> 第 2 天 92.5 (推断消耗 7.5 度)
    """
    client1 = MockApiClient(surplus_value=100.0)
    dt1 = datetime(2026, 11, 1, 8, 0, 0)
    run_pipeline(enable_push=False, target_dt=dt1, client=client1, session=mock_db)

    client2 = MockApiClient(surplus_value=92.50)
    dt2 = datetime(2026, 11, 2, 8, 0, 0)
    rec2 = run_pipeline(enable_push=False, target_dt=dt2, client=client2, session=mock_db)

    assert rec2.balance == 92.50
    assert rec2.infer_day == 7.50
    assert rec2.infer_month_total == 7.50
    assert rec2.infer_total == 7.50

    last = get_last_baseline(mock_db)
    assert last.balance == 92.50
    assert last.month_total == 7.50
    assert last.total == 7.50


def test_history_fix_pending_real_data(mock_db):
    """
    场景 3: 第 3 天运行时，接口下发了第 2 天的真实用量 (7.20 度)，并成功修复历史记录
    """
    # Day 1: balance 100.0
    dt1 = datetime(2026, 11, 1, 8, 0, 0)
    run_pipeline(enable_push=False, target_dt=dt1, client=MockApiClient(100.0), session=mock_db)

    # Day 2: balance 92.50 (infer 7.50)
    dt2 = datetime(2026, 11, 2, 8, 0, 0)
    run_pipeline(enable_push=False, target_dt=dt2, client=MockApiClient(92.50), session=mock_db)

    # Day 3: balance 85.00，且历史接口返回了 11-02 真实耗电为 7.20 度
    dt3 = datetime(2026, 11, 3, 8, 0, 0)
    history_rows = [
        {"dateTime": "2026-11-02", "dayUsage": "7.20"},
    ]
    client3 = MockApiClient(surplus_value=85.00, usage_rows=history_rows)
    rec3 = run_pipeline(enable_push=False, target_dt=dt3, client=client3, session=mock_db)

    # 验证 Day 2 的记录已被成功修正
    day2_rec = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 2)).scalar_one()
    assert day2_rec.real_day == 7.20
    assert day2_rec.real_month_total == 7.20
    assert day2_rec.real_total == 7.20

    # 验证 Day 3 的推断是基于修复后的基线 (7.20 + (92.5 - 85.0) = 7.20 + 7.50 = 14.70)
    assert rec3.infer_day == 7.50
    assert rec3.infer_month_total == 14.70
    assert rec3.infer_total == 14.70


def test_server_cumulative_bug_fixing(mock_db):
    """
    场景 4: 修复服务器累计消费量 Bug
    历史数据包含 93.3 与 120.0，正确解算出 120.0 当天真实值为 7.7 度
    """
    # 插入 2020-01-01 到 2020-01-05 的未确认记录
    for day in range(1, 6):
        rec = ElecRecord(
            year=2020, month=1, day=day, hour=8,
            balance=100.0 - day * 8, paid=False, change=8.0,
            infer_day=8.0, real_day=None,
            infer_month_total=day * 8, infer_total=day * 8,
            record_timestamp=1577836800 + day * 86400,
            update_timestamp=1577836800 + day * 86400,
        )
        mock_db.add(rec)
    last = ElecLast(
        year=2020, month=1, day=5,
        record_timestamp=1577836800 + 5 * 86400,
        balance=60.0, month_total=40.0, total=40.0
    )
    mock_db.add(last)
    mock_db.commit()

    # 模拟接口下发带 Bug 的历史记录
    raw_history = [
        {"dateTime": "2020-01-05", "dayUsage": "120.0"},  # Bug 累计
        {"dateTime": "2020-01-04", "dayUsage": "10.7"},   # 正常
        {"dateTime": "2020-01-03", "dayUsage": "8.3"},    # 正常
        {"dateTime": "2020-01-02", "dayUsage": "93.3"},   # Bug 累计
        {"dateTime": "2020-01-01", "dayUsage": "7.3"},    # 正常
    ]
    client = MockApiClient(surplus_value=53.0, usage_rows=raw_history)
    dt = datetime(2020, 1, 6, 8, 0, 0)

    run_pipeline(enable_push=False, target_dt=dt, client=client, session=mock_db)

    # 验证修复结果
    r1 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 1)).scalar_one()
    r2 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 2)).scalar_one()
    r3 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 3)).scalar_one()
    r4 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 4)).scalar_one()
    r5 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 5)).scalar_one()

    assert r1.real_day == 7.3
    assert r2.real_day is None  # 首个累计无前序，为 None
    assert r3.real_day == 8.3
    assert r4.real_day == 10.7
    assert r5.real_day == 7.7   # 成功修复: 120.0 - 93.3 - 8.3 - 10.7 = 7.7


def test_cumulative_reset_handled_safely(mock_db):
    """
    场景 5: 累计计数器重置场景 (后一个累计值小于前一个累计值)
    120.0 后面出现 93.3，判定为重置，当日真实值设为 None，系统不崩溃且不污染数据
    """
    for day in range(1, 6):
        rec = ElecRecord(
            year=2020, month=1, day=day, hour=8,
            balance=100.0 - day * 8, paid=False, change=8.0,
            infer_day=8.0, real_day=None,
            infer_month_total=day * 8, infer_total=day * 8,
            record_timestamp=1577836800 + day * 86400,
            update_timestamp=1577836800 + day * 86400,
        )
        mock_db.add(rec)
    mock_db.add(ElecLast(
        year=2020, month=1, day=5,
        record_timestamp=1577836800 + 5 * 86400,
        balance=60.0, month_total=40.0, total=40.0
    ))
    mock_db.commit()

    reset_history = [
        {"dateTime": "2020-01-05", "dayUsage": "93.3"},   # 重置
        {"dateTime": "2020-01-04", "dayUsage": "10.7"},
        {"dateTime": "2020-01-03", "dayUsage": "8.3"},
        {"dateTime": "2020-01-02", "dayUsage": "120.0"},  # 较大值
        {"dateTime": "2020-01-01", "dayUsage": "7.3"},
    ]
    client = MockApiClient(surplus_value=53.0, usage_rows=reset_history)
    dt = datetime(2020, 1, 6, 8, 0, 0)

    run_pipeline(enable_push=False, target_dt=dt, client=client, session=mock_db)

    r5 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 5)).scalar_one()
    # 发生重置，不能推算，保持为 None
    assert r5.real_day is None


def test_recharge_paid_handling(mock_db):
    """
    场景 6: 充值（缴费）处理
    余额从 20.0 增加至 120.0，识别为 paid=True，当天 infer_day=None
    """
    # Day 1: 余额 20.0
    dt1 = datetime(2026, 11, 1, 8, 0, 0)
    run_pipeline(enable_push=False, target_dt=dt1, client=MockApiClient(20.0), session=mock_db)

    # Day 2: 充值了 100 度，当前余额为 120.0
    dt2 = datetime(2026, 11, 2, 8, 0, 0)
    rec2 = run_pipeline(enable_push=False, target_dt=dt2, client=MockApiClient(120.0), session=mock_db)

    assert rec2.paid is True
    assert rec2.change == -100.0  # 缴费变化量为负数
    assert rec2.infer_day is None  # 充值当天日耗电不盲目推断
    assert rec2.infer_month_total == 0.0

    last = get_last_baseline(mock_db)
    assert last.balance == 120.0


def test_cross_month_reset(mock_db):
    """
    场景 7: 跨月重置
    10月31日 -> 11月1日，月累计从当日用量重新开始，总累计继续递增
    """
    dt_oct31 = datetime(2026, 10, 31, 8, 0, 0)
    # 预置 10月31日基线 (month_total=80.0, total=200.0, balance=50.0)
    mock_db.add(ElecLast(
        year=2026, month=10, day=31,
        record_timestamp=int(dt_oct31.timestamp()),
        balance=50.0, month_total=80.0, total=200.0
    ))
    mock_db.commit()

    # 11月1日运行，余额 42.0 (消耗 8.0 度)
    dt_nov1 = datetime(2026, 11, 1, 8, 0, 0)
    rec_nov1 = run_pipeline(enable_push=False, target_dt=dt_nov1, client=MockApiClient(42.0), session=mock_db)

    assert rec_nov1.infer_day == 8.0
    assert rec_nov1.infer_month_total == 8.0    # 跨月重置为当日用量
    assert rec_nov1.infer_total == 208.0        # 总累计继续增加 200 + 8 = 208


def test_idempotency_same_day_rerun(mock_db):
    """
    场景 8: 幂等性测试
    同一天运行两次，仅更新最新余额与推算值，不新增冗余记录
    """
    dt = datetime(2026, 11, 10, 8, 0, 0)
    # 第一次运行，余额 100.0
    run_pipeline(enable_push=False, target_dt=dt, client=MockApiClient(100.0), session=mock_db)

    # 同一天下午再次运行，余额更新为 95.0
    dt_afternoon = datetime(2026, 11, 10, 16, 0, 0)
    run_pipeline(enable_push=False, target_dt=dt_afternoon, client=MockApiClient(95.0), session=mock_db)

    # 检查数据库中 11-10 记录数量
    records = mock_db.execute(select(ElecRecord).where(
        ElecRecord.year == 2026, ElecRecord.month == 11, ElecRecord.day == 10
    )).scalars().all()

    assert len(records) == 1
    assert records[0].balance == 95.0


def test_consecutive_cumulative_values(mock_db):
    """
    场景 9: 连续两天服务器下发累计 Bug
    如真实接口中的 2026-11-07(296.95) 与 2026-11-08(303.60)
    相邻无间隔天数，当日实际消耗直接为 303.60 - 296.95 = 6.65
    """
    # 预置 11-06 记录
    rec6 = ElecRecord(
        year=2026, month=11, day=6, hour=8,
        balance=50.0, paid=False, change=6.10,
        infer_day=6.10, real_day=6.10,
        infer_month_total=30.0, infer_total=100.0,
        real_month_total=30.0, real_total=100.0,
        record_timestamp=1762387200, update_timestamp=1762387200
    )
    # 待补全的 11-07 和 11-08
    rec7 = ElecRecord(
        year=2026, month=11, day=7, hour=8,
        balance=45.0, paid=False, change=5.0,
        infer_day=5.0, real_day=None,
        infer_month_total=35.0, infer_total=105.0,
        record_timestamp=1762473600, update_timestamp=1762473600
    )
    rec8 = ElecRecord(
        year=2026, month=11, day=8, hour=8,
        balance=38.0, paid=False, change=7.0,
        infer_day=7.0, real_day=None,
        infer_month_total=42.0, infer_total=112.0,
        record_timestamp=1762560000, update_timestamp=1762560000
    )
    mock_db.add_all([rec6, rec7, rec8])
    mock_db.add(ElecLast(
        year=2026, month=11, day=8, record_timestamp=1762560000,
        balance=38.0, month_total=42.0, total=112.0
    ))
    mock_db.commit()

    consecutive_history = [
        {"dateTime": "2026-11-08", "dayUsage": "303.60"},
        {"dateTime": "2026-11-07", "dayUsage": "296.95"},
    ]
    client = MockApiClient(surplus_value=30.0, usage_rows=consecutive_history)
    dt = datetime(2026, 11, 9, 8, 0, 0)

    run_pipeline(enable_push=False, target_dt=dt, client=client, session=mock_db)

    r8 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 8)).scalar_one()
    # 303.60 - 296.95 = 6.65
    assert r8.real_day == 6.65


def test_token_expired_error_handling(mock_db):
    """
    场景 10: 校服宝凭证 (Cookie) 204 过期处理
    """
    class ExpiredClient(ApiClient):
        def fetch_surplus(self, retries=1, backoff_factor=1.0):
            raise TokenExpiredError("校服宝 Cookie/令牌已过期失效 (statusCode 204)")

    client = ExpiredClient()
    dt = datetime(2026, 11, 1, 8, 0, 0)

    with pytest.raises(TokenExpiredError):
        run_pipeline(enable_push=False, target_dt=dt, client=client, session=mock_db)


def test_missed_days_auto_backfill(mock_db):
    """
    场景 11: 停机/漏跑数天后的历史数据全自动补齐与当天推算对齐
    11-10 正常运行 (余额 100.0, 月累计 50.0, 总累计 100.0)
    11-11, 11-12, 11-13 停机漏跑 (数据库中无这 3 天记录)
    11-14 开机运行 (余额 75.0 度)
    接口下发 11-11 为 6.0 度，11-12 为 7.0 度，11-13 为 5.5 度
    预期:
    1. 数据库自动插入 11-11, 11-12, 11-13 三条完整记录
    2. 11-14 当天日推算消耗为 81.5 - 75.0 = 6.5 度 (而不是把 4 天累积的 25 度全算在今天)
    3. 11-14 当天月累计为 75.0 度
    """
    dt10 = datetime(2026, 11, 10, 8, 0, 0)
    rec10 = ElecRecord(
        year=2026, month=11, day=10, hour=8,
        balance=100.0, paid=False, change=6.0,
        infer_day=6.0, real_day=6.0,
        infer_month_total=50.0, infer_total=100.0,
        real_month_total=50.0, real_total=100.0,
        record_timestamp=int(dt10.timestamp()), update_timestamp=int(dt10.timestamp())
    )
    last10 = ElecLast(
        year=2026, month=11, day=10,
        record_timestamp=int(dt10.timestamp()),
        balance=100.0, month_total=50.0, total=100.0
    )
    mock_db.add(rec10)
    mock_db.add(last10)
    mock_db.commit()

    # 11-14 开机运行，提供中间 3 天的历史消耗
    history_rows = [
        {"dateTime": "2026-11-13", "dayUsage": "5.50"},
        {"dateTime": "2026-11-12", "dayUsage": "7.00"},
        {"dateTime": "2026-11-11", "dayUsage": "6.00"},
        {"dateTime": "2026-11-10", "dayUsage": "6.00"},
    ]
    client = MockApiClient(surplus_value=75.0, usage_rows=history_rows)
    dt14 = datetime(2026, 11, 14, 8, 0, 0)

    rec14 = run_pipeline(enable_push=False, target_dt=dt14, client=client, session=mock_db)

    # 验证 11-11 记录被自动创建
    r11 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 11)).scalar_one()
    assert r11.real_day == 6.00
    assert r11.real_month_total == 56.00
    assert r11.real_total == 106.00
    assert r11.balance == 94.00

    # 验证 11-12 记录被自动创建
    r12 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 12)).scalar_one()
    assert r12.real_day == 7.00
    assert r12.real_month_total == 63.00
    assert r12.real_total == 113.00
    assert r12.balance == 87.00

    # 验证 11-13 记录被自动创建
    r13 = mock_db.execute(select(ElecRecord).where(ElecRecord.day == 13)).scalar_one()
    assert r13.real_day == 5.50
    assert r13.real_month_total == 68.50
    assert r13.real_total == 118.50
    assert r13.balance == 81.50

    # 验证 11-14 (今日) 推算正常对齐
    assert rec14.infer_day == 6.50   # 81.50 - 75.0 = 6.50，完美对齐！
    assert rec14.infer_month_total == 75.00
    assert rec14.infer_total == 125.00


def test_low_balance_alert_group_2291(mock_db):
    """
    场景 12: 电费快用完时，触发专属 2291 群组告警推送
    当余额低于 20 度 (如 12.5 度) 时，自动向 PushPlus topic=2291 发送专属警报
    """
    client = MockApiClient(surplus_value=12.50)
    dt = datetime(2026, 11, 1, 8, 0, 0)

    # 启用推送测试
    run_pipeline(enable_push=True, target_dt=dt, client=client, session=mock_db)

    # 验证是否发送了两条推送：一条常规账单，一条 2291 专属告警
    assert len(client.pushed_records) == 2

    # 检查常规账单
    normal_push = client.pushed_records[0]
    assert normal_push["topic"] is None

    # 检查 2291 告警群组推送
    alert_push = client.pushed_records[1]
    assert alert_push["topic"] == "2291"
    assert "229" in alert_push["title"]
    assert "12.50" in alert_push["content"]
    assert "充值途径指引" in alert_push["content"]


def test_pushplus_server_verification_error_handling():
    """
    场景 13: PushPlus 返回 HTTP 200 但业务状态码为 600 (服务端验证错误)
    验证系统正确将其识别为推送失败，而不是误判为‘推送成功: 服务端验证错误’
    """
    client = ApiClient()
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"code": 600, "msg": "服务端验证错误"}

    with patch.object(client.session, "post", return_value=mock_resp):
        res = client.push_bill(
            title="测试标题",
            content_html="<p>测试</p>",
            token="dummy_token",
            enable_push=True,
            retries=2,
            backoff_factor=1.0
        )
        assert res["code"] == 600
        assert "服务端验证错误" in res["msg"]
        assert res["simulated"] is False



