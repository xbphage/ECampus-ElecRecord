import os
from pathlib import Path
import requests
from dotenv import load_dotenv

# 支持加载 .env 环境变量
for _p in [Path(__file__).resolve().parent / ".env", Path(__file__).resolve().parent.parent / "src" / ".env"]:
    if _p.is_file():
        load_dotenv(_p)
        break

url = os.getenv("URL_USAGE", "https://application.xiaofubao.com/app/electric/queryUsageRecord")

payload = {
    'pageSize': "20",
    'type': "1",
    'areaId': os.getenv("ELEC_AREA_ID", "YOUR_AREA_ID"),
    'buildingCode': os.getenv("ELEC_BUILDING_CODE", "YOUR_BUILDING_CODE"),
    'floorCode': os.getenv("ELEC_FLOOR_CODE", "YOUR_FLOOR_CODE"),
    'roomCode': os.getenv("ELEC_ROOM_CODE", "YOUR_ROOM_CODE"),
    'pageNo': "1",
    'platform': os.getenv("ELEC_PLATFORM", "WECHAT_H5")
}

headers = {
    'User-Agent': os.getenv("ELEC_USER_AGENT", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"),
    'Accept-Encoding': "gzip, deflate, br, zstd",
    'Cookie': os.getenv("ELEC_COOKIE", "shiroJID=YOUR_COOKIE_HERE")
}

response = requests.post(url, data=payload, headers=headers)
print(response.text)
'''
返回示例结构:
{"statusCode":0,"success":true,"rows":[{"dateTime":"2026-11-16","dayUsage":"6.85"},{"dateTime":"2026-11-15","dayUsage":"9.55"}],"total":2}
'''
