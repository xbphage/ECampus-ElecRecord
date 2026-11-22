"""
SQLAlchemy 2.0 ORM 数据库模型
提供 ElecRecord (每日记录) 与 ElecLast (上次记录基准) 模型
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import (
    String, Integer, Float, Boolean, DateTime, ForeignKey, Text,
    select, func, or_, and_, create_engine, event,
)
from sqlalchemy.orm import (
    DeclarativeBase, Mapped, mapped_column, relationship,
    Session, sessionmaker, selectinload, joinedload,
    with_loader_criteria,
)

from config import DB_PATH

# ============================================================
# 1. 引擎 & 会话工厂
# ============================================================

engine = create_engine(
    DB_PATH,
    connect_args={"check_same_thread": False} if "sqlite" in DB_PATH else {},
)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


# ── 1. 定义一个 Mixin 作为软删除契约 ──────────────────────────
class SoftDeleteMixin:
    """所有需要软删除的模型继承它。"""
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False, index=True)

    def soft_delete(self) -> None:
        """软删除标记"""
        self.is_deleted = True


# ── 2. 全局过滤器 ───────────────────────────────────────────
@event.listens_for(Session, "do_orm_execute")
def _filter_soft_deleted(execute_state):
    # 只处理 SELECT
    if not execute_state.is_select:
        return

    # 允许通过 execution_options 临时关闭（后台、回收站、审计等场景）
    if execute_state.execution_options.get("include_deleted", False):
        return

    execute_state.statement = execute_state.statement.options(
        with_loader_criteria(
            SoftDeleteMixin,
            lambda cls: cls.is_deleted.is_(False),
            include_aliases=True,   # 兼容 aliased() / 自连接
        )
    )


@event.listens_for(Session, "before_flush")
def _prevent_hard_delete(session, flush_context, instances):
    for obj in session.deleted:
        if isinstance(obj, SoftDeleteMixin):
            raise RuntimeError(
                f"{type(obj).__name__} 是软删除模型，"
                f"请用 obj.soft_delete() 而不是 session.delete()"
            )


# ============================================================
# 2. 模型定义
# ============================================================

class DBase(DeclarativeBase):
    pass


def get_current_timestamp() -> int:
    """获取当前 UNIX 整数时间戳"""
    return int(datetime.now().timestamp())


class ElecRecord(SoftDeleteMixin, DBase):
    __tablename__ = "ELEC_RECORD"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="递增id")
    year: Mapped[int] = mapped_column(Integer, index=True, comment="年")
    month: Mapped[int] = mapped_column(Integer, index=True, comment="月")
    day: Mapped[int] = mapped_column(Integer, index=True, comment="日")
    hour: Mapped[int] = mapped_column(Integer, default=0, comment="时")
    balance: Mapped[float] = mapped_column(Float, comment="当前余额(度)")
    price: Mapped[float] = mapped_column(Float, default=0.60, comment="电费价格 元/度")
    paid: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否缴费(电费增加)")
    change: Mapped[float] = mapped_column(Float, default=0.0, comment="电费变化量(缴费则为负数)")

    infer_day: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="infer的电费日用量(若缴费)")
    real_day: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="系统记录的电费日用量(真实)")

    infer_month_average_day: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="月平均日耗电infer(推断)")
    infer_month_total: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="月累计耗电infer(推断)")
    infer_total: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="累计耗电量infer(推断)")

    real_month_average_day: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="月平均日耗电real(真实)")
    real_month_total: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="月累计耗电real(真实)")
    real_total: Mapped[Optional[float]] = mapped_column(Float, default=None, nullable=True, comment="累计耗电量real(真实)")

    gap: Mapped[Optional[int]] = mapped_column(Integer, default=None, nullable=True, comment="距离上一次记录间隔了多久(天)")
    wechat_number: Mapped[Optional[str]] = mapped_column(String(64), default=None, nullable=True, comment="微信推送编号")
    record_timestamp: Mapped[int] = mapped_column(Integer, default=get_current_timestamp, index=True, comment="时间戳")
    update_timestamp: Mapped[int] = mapped_column(Integer, default=get_current_timestamp, onupdate=get_current_timestamp, comment="更新时间戳")

    def __repr__(self):
        return f"<ElecRecord {self.year}-{self.month:02d}-{self.day:02d} balance={self.balance} infer_day={self.infer_day} real_day={self.real_day}>"


class ElecLast(DBase):
    __tablename__ = "ELEC_LAST"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="递增id")
    year: Mapped[int] = mapped_column(Integer, index=True, comment="上一次执行的年")
    month: Mapped[int] = mapped_column(Integer, index=True, comment="上一次执行的月")
    day: Mapped[int] = mapped_column(Integer, index=True, comment="上一次执行的日")
    record_timestamp: Mapped[int] = mapped_column(Integer, default=get_current_timestamp, index=True, comment="上一次执行的时间戳")
    balance: Mapped[float] = mapped_column(Float, comment="剩余余额(度)")
    month_total: Mapped[float] = mapped_column(Float, default=0.0, comment="月累计耗电量")
    total: Mapped[float] = mapped_column(Float, default=0.0, comment="累计耗电量")

    def __repr__(self):
        return f"<ElecLast {self.year}-{self.month:02d}-{self.day:02d} balance={self.balance} month_total={self.month_total} total={self.total}>"


class ElecRawUsage(DBase):
    """
    校服宝接口历史原始日用量持久化表
    作用：长期累积存储校服宝返回的所有原始日用量记录（含 >20 度的累计 Bug 原始值）
    防止因窗口移动导致早期累计基准点滚出 20 天窗口而使后续可解算的 Bug 点退化为 None
    """
    __tablename__ = "ELEC_RAW_USAGE"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True, comment="递增id")
    date_str: Mapped[str] = mapped_column(String(16), unique=True, index=True, comment="日期 YYYY-MM-DD")
    raw_value: Mapped[float] = mapped_column(Float, comment="原始接口返回的 dayUsage 数值")
    record_timestamp: Mapped[int] = mapped_column(Integer, default=get_current_timestamp, comment="入库时间戳")

    def __repr__(self):
        return f"<ElecRawUsage {self.date_str} raw={self.raw_value}>"



def init_db(target_engine=None):
    """建表：只创建不存在的表，不会改已存在的表结构"""
    eng = target_engine or engine
    DBase.metadata.create_all(eng)
