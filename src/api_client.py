"""
网络通信模块: 校服宝 API 与 PushPlus 推送客户端
封装失败重试机制（指数退避）、Cookie 204 令牌失效检测与异常体系
"""

import time
import logging
from typing import Dict, List, Optional, Any
import requests

from config import (
    URL_SURPLUS,
    URL_USAGE,
    URL_PUSHPLUS,
    DEFAULT_ROOM_PAYLOAD,
    DEFAULT_HEADERS,
    PUSHPLUS_TOKEN,
    ENABLE_PUSH,
    API_MAX_RETRIES,
    API_RETRY_BACKOFF_FACTOR,
)

logger = logging.getLogger("ElecRecord.ApiClient")


# ============================================================
# 自定义异常类
# ============================================================
class ElecRecordError(Exception):
    """ElecRecord 基础异常"""
    pass


class TokenExpiredError(ElecRecordError):
    """校服宝凭证 (Cookie/shiroJID) 过期 (statusCode 204)"""
    pass


class ApiResponseError(ElecRecordError):
    """校服宝或第三方接口业务异常 (statusCode != 0 或 code != 200)"""
    def __init__(self, message: str, code: Optional[int] = None):
        super().__init__(message)
        self.code = code


class ApiNetworkError(ElecRecordError):
    """网络或超时异常，重试耗尽"""
    pass


# ============================================================
# API 客户端实现
# ============================================================
class ApiClient:
    def __init__(
        self,
        headers: Optional[Dict[str, str]] = None,
        payload: Optional[Dict[str, Any]] = None,
        session: Optional[requests.Session] = None,
        timeout: int = 10,
    ):
        self.headers = headers or DEFAULT_HEADERS.copy()
        self.payload = payload or DEFAULT_ROOM_PAYLOAD.copy()
        self.session = session or requests.Session()
        self.timeout = timeout
        self.last_remind: Optional[str] = None
        self.last_display_name: Optional[str] = None

    def fetch_surplus(
        self,
        retries: int = API_MAX_RETRIES,
        backoff_factor: float = API_RETRY_BACKOFF_FACTOR
    ) -> float:
        """
        获取当前剩余余额(度)
        包含 3 次指数退避重试，并检测 statusCode == 204 (Cookie 过期)
        """
        last_exception = None
        for attempt in range(1, retries + 1):
            try:
                logger.info(f"正在查询当前余额 (尝试 {attempt}/{retries})...")
                resp = self.session.post(
                    URL_SURPLUS,
                    data=self.payload,
                    headers=self.headers,
                    timeout=self.timeout
                )
                if resp.status_code != 200:
                    raise ApiNetworkError(f"HTTP 状态码异常: {resp.status_code}")

                data = resp.json()
                code = data.get("statusCode")
                if code == 0:
                    surplus = float(data["data"]["surplus"])
                    self.last_remind = data["data"].get("remind")
                    self.last_display_name = data["data"].get("displayRoomName")
                    logger.info(f"成功获取余额: {surplus:.2f} 度")
                    return surplus
                elif code == 204:
                    msg = "校服宝 Cookie/令牌已过期失效 (statusCode 204)，请更新 Cookie！"
                    logger.error(msg)
                    raise TokenExpiredError(msg)
                else:
                    msg = f"校服宝接口返回业务错误: code={code}, msg={data.get('message', '未知错误')}"
                    logger.warning(msg)
                    raise ApiResponseError(msg)

            except (TokenExpiredError, ApiResponseError):
                # 业务错误或凭证失效不属于临时网络抖动，直接抛出
                raise
            except Exception as e:
                last_exception = e
                logger.warning(f"查询余额第 {attempt} 次失败: {e}")
                if attempt < retries:
                    sleep_time = backoff_factor ** (attempt - 1)
                    logger.info(f"等待 {sleep_time:.1f} 秒后重试...")
                    time.sleep(sleep_time)

        raise ApiNetworkError(f"查询当前余额重试 {retries} 次后仍失败") from last_exception

    def fetch_usage_history(
        self,
        page_size: int = 30,
        page_no: int = 1,
        retries: int = API_MAX_RETRIES,
        backoff_factor: float = API_RETRY_BACKOFF_FACTOR
    ) -> List[Dict[str, str]]:
        """
        一次性拉取前 N 天的历史日用量列表
        返回原始 rows 数组: [{"dateTime": "YYYY-MM-DD", "dayUsage": "6.85"}, ...]
        """
        body = self.payload.copy()
        # 经多轮实测验证：queryUsageRecord 接口最少仅需四大空间层级编码即可正常返回全部历史记录
        # pageSize、pageNo、type 经测试均为冗余可选参数，服务端默认固定返回全部最近 20 条记录，用注释形式去掉
        # body['pageSize'] = str(page_size)  # 实测非必需，不传默认固定返回全部20条
        # body['pageNo'] = str(page_no)      # 实测非必需，默认为第1页
        # body['type'] = "1"                 # 实测非必需，不传也正常下发各日耗电


        last_exception = None
        for attempt in range(1, retries + 1):
            try:
                logger.info(f"正在批量查询历史日用量 (条数={page_size}, 尝试 {attempt}/{retries})...")
                resp = self.session.post(
                    URL_USAGE,
                    data=body,
                    headers=self.headers,
                    timeout=self.timeout
                )
                if resp.status_code != 200:
                    raise ApiNetworkError(f"HTTP 状态码异常: {resp.status_code}")

                data = resp.json()
                code = data.get("statusCode")
                if code == 0:
                    rows = data.get("rows", [])
                    logger.info(f"成功拉取历史日用量: 共 {len(rows)} 条")
                    return rows
                elif code == 204:
                    msg = "校服宝 Cookie/令牌已过期失效 (statusCode 204)，请更新 Cookie！"
                    logger.error(msg)
                    raise TokenExpiredError(msg)
                else:
                    msg = f"校服宝历史接口业务错误: code={code}, msg={data.get('message', '未知错误')}"
                    logger.warning(msg)
                    raise ApiResponseError(msg)

            except (TokenExpiredError, ApiResponseError):
                raise
            except Exception as e:
                last_exception = e
                logger.warning(f"查询历史日用量第 {attempt} 次失败: {e}")
                if attempt < retries:
                    sleep_time = backoff_factor ** (attempt - 1)
                    time.sleep(sleep_time)

        raise ApiNetworkError(f"查询历史用量重试 {retries} 次后仍失败") from last_exception

    def push_bill(
        self,
        title: str,
        content_html: str,
        token: Optional[str] = None,
        topic: Optional[str] = None,
        enable_push: bool = ENABLE_PUSH,
        retries: int = API_MAX_RETRIES,
        backoff_factor: float = API_RETRY_BACKOFF_FACTOR
    ) -> Dict[str, Any]:
        """
        推送账单通知至 PushPlus
        默认开启安全保护 (enable_push=False 时仅模拟打印，不发送网络请求)
        支持传入 topic 推送至指定群组 (例如 2291 告警群组)
        """
        if not enable_push:
            topic_str = f" [群组: {topic}]" if topic else ""
            logger.info(f"【推送安全保护】enable_push=False，跳过向微信发送真实推送{topic_str}。")
            return {
                "code": 200,
                "msg": "推送已被配置拦截 (开发/测试免打扰模式)",
                "data": {"title": title, "topic": topic, "length": len(content_html)},
                "simulated": True
            }

        target_token = token or PUSHPLUS_TOKEN
        if not target_token:
            logger.warning("未配置 PushPlus Token，跳过推送")
            return {"code": 400, "msg": "No pushplus token provided", "simulated": True}

        payload = {
            "token": target_token,
            "title": title,
            "content": content_html,
            "template": "html",
        }
        if topic:
            payload["topic"] = topic

        last_exception = None
        for attempt in range(1, retries + 1):
            try:
                logger.info(f"正在发送 PushPlus 推送通知 (尝试 {attempt}/{retries})...")
                resp = self.session.post(
                    URL_PUSHPLUS,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                    timeout=self.timeout
                )
                if resp.status_code == 200:
                    res_json = resp.json()
                    res_code = res_json.get("code")
                    if res_code == 200:
                        logger.info(f"PushPlus 推送成功: {res_json.get('msg', 'OK')} (sendId: {res_json.get('data')})")
                        return res_json
                    else:
                        err_msg = res_json.get("msg", "未知业务错误")
                        logger.warning(f"PushPlus 接口业务拒绝 (code={res_code}): {err_msg}")
                        raise ApiResponseError(f"PushPlus 推送失败 (code={res_code}): {err_msg}", code=res_code)
                else:
                    raise ApiNetworkError(f"PushPlus HTTP 状态码异常: {resp.status_code}")
            except Exception as e:
                last_exception = e
                logger.warning(f"PushPlus 推送第 {attempt} 次失败: {e}")
                if attempt < retries:
                    time.sleep(backoff_factor ** (attempt - 1))

        logger.error(f"PushPlus 推送全部重试失败: {last_exception}")
        err_code = last_exception.code if isinstance(last_exception, ApiResponseError) and last_exception.code else 500
        return {"code": err_code, "msg": str(last_exception), "simulated": False}

