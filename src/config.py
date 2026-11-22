"""
全局配置文件
包含校服宝接口参数、PushPlus 推送配置、数据库路径及业务阈值
"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 优先按顺序加载 .env 文件（支持 src/.env 或项目根目录下的 .env）
_curr_dir = Path(__file__).resolve().parent
for _env_file in [_curr_dir / ".env", _curr_dir.parent / ".env"]:
    if _env_file.is_file():
        load_dotenv(_env_file)
        break

# ============================================================
# 1. 业务参数与阈值
# ============================================================
# 单日正常耗电上限(度)，超过该值判定为服务器下发了累计消费量 Bug
DAILY_USAGE_BUG_THRESHOLD = 20.0

# 电费单价（元/度），默认不变，可在此统一配置
DEFAULT_ELECTRIC_PRICE = float(os.getenv("DEFAULT_ELECTRIC_PRICE", "0.538"))

# 余额告警阈值(度)，低于该值触发推送告警高亮
BALANCE_ALERT_THRESHOLD = float(os.getenv("BALANCE_ALERT_THRESHOLD", "20.0"))

# 接口重试次数与间隔(秒)
API_MAX_RETRIES = int(os.getenv("API_MAX_RETRIES", "3"))
API_RETRY_BACKOFF_FACTOR = float(os.getenv("API_RETRY_BACKOFF_FACTOR", "1.5"))

# ============================================================
# 2. 校服宝 API 配置
# ============================================================
# 当前余额接口
URL_SURPLUS = os.getenv("URL_SURPLUS", "https://application.xiaofubao.com/app/electric/queryRoomSurplus")

# 历史日用量接口
URL_USAGE = os.getenv("URL_USAGE", "https://application.xiaofubao.com/app/electric/queryUsageRecord")

# 默认请求载荷 (经多轮接口精简测试验证：四大空间层级均为后端强制必填，缺失任一均报错)
DEFAULT_ROOM_PAYLOAD = {
    'areaId': os.getenv("ELEC_AREA_ID"),
    'buildingCode': os.getenv("ELEC_BUILDING_CODE"),
    'floorCode': os.getenv("ELEC_FLOOR_CODE"),
    'roomCode': os.getenv("ELEC_ROOM_CODE"),
    # 'platform': os.getenv("ELEC_PLATFORM", "WECHAT_H5")  # 实测非必需，校服宝服务端不校验此参数，已注释去掉
}

# 默认请求头与鉴权 Cookie (敏感凭据从环境变量读取)
DEFAULT_HEADERS = {
    'User-Agent': os.getenv("ELEC_USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"),
    # 'Accept-Encoding': "gzip, deflate, br, zstd",  # 实测非必需，requests 会自动协商编码，已注释去掉
    'Cookie': os.getenv("ELEC_COOKIE")
}

# ============================================================
# 3. PushPlus 推送配置
# ============================================================
URL_PUSHPLUS = os.getenv("URL_PUSHPLUS", "https://www.pushplus.plus/send")
PUSHPLUS_TOKEN = os.getenv("PUSHPLUS_TOKEN")

# 专门用于电费快用完告警的 PushPlus 群组编码
PUSHPLUS_ALERT_TOPIC = os.getenv("PUSHPLUS_ALERT_TOPIC")

# 是否启用真实推送（测试阶段应设为 False，由命令行或环境变量开关控制）
ENABLE_PUSH = os.getenv("ENABLE_PUSH", "true").lower() in ("true", "1", "yes")

# 展示与提示自定义（可通过环境变量覆盖）
DEFAULT_ROOM_NAME = os.getenv("ELEC_ROOM_NAME", "学生宿舍")
DEFAULT_REMIND_FALLBACK = os.getenv("ELEC_REMIND_FALLBACK", "如需咨询，请联系水电结算中心")
DEFAULT_RECHARGE_GUIDE = os.getenv("ELEC_RECHARGE_GUIDE", "微信关注校内后勤公众号 -> 一卡通 -> 缴纳电费")

# ============================================================
# 4. 数据库配置
# ============================================================
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_FILE = os.path.join(BASE_DIR, "dianfei.db").replace(os.sep, "/")
DB_PATH = os.getenv("DB_PATH", f"sqlite:///{DEFAULT_DB_FILE}")

