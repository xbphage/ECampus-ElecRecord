# 校付宝电费查询 API 接口文档

基于 `docx/查电费.har` 抓包数据整理。

---

## 公共说明

- **协议与域名**：`https://application.xiaofubao.com`
- **请求方式**：`POST`
- **请求头**：
  - `Content-Type: application/x-www-form-urlencoded;charset=UTF-8`
  - `Origin: https://application.xiaofubao.com`
  - `Referer: https://application.xiaofubao.com/`
- **必需 Cookie**：
  - 所有接口均依赖同一个会话 Cookie：**`shiroJID`**（例如：`shiroJID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`）。
  - 在抓包数据中，所有请求均只携带 `shiroJID` 这一个 Cookie，未出现其他业务 Cookie。

---

## 1. 登录拿凭证 / 获取授权用户信息

> 说明：在已有 `shiroJID` 会话 Cookie 的前提下，用于获取当前登录用户的学校、学号/工号、姓名、OpenID 等基础授权信息。

- **接口地址**：`POST https://application.xiaofubao.com/app/login/getThirdUserAuthorize`
- **必需 Cookie**：`shiroJID`
- **请求参数**（`application/x-www-form-urlencoded`）：
  - `platform`: `WECHAT_H5`
  - `schoolCode`: 学校代码（如 `10000`）

**请求示例**：
```http
POST /app/login/getThirdUserAuthorize HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

platform=WECHAT_H5&schoolCode=10000
```

**响应示例**：
```json
{
  "statusCode": 0,
  "message": "操作成功",
  "data": {
    "id": "1000000000000000001",
    "schoolCode": "10000",
    "schoolName": "示例大学",
    "userName": "张*",
    "userType": "学生",
    "jobNo": "2026000001",
    "userIdcard": "1000000001",
    "platform": "WECHAT_H5",
    "payOpenid": "oXXXXXXXXXXXXXXXXXXXXXXXXXXX",
    "thirdOpenid": "oXXXXXXXXXXXXXXXXXXXXXXXXXXX"
  },
  "success": true
}
```

---

## 2. 获取学校校区 / 区域（前置参数 `areaId`）

> 说明：获取楼栋前需要先拿到 `areaId`。

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryArea`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `type`: `1`
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryArea HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

type=1&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "success": true,
  "rows": [
    {
      "schoolCode": "10000",
      "id": "1000000000000001",
      "areaCode": "1",
      "areaName": "示例大学",
      "isBindAfterRecharge": 1,
      "bindRoomNum": 5
    }
  ],
  "total": 1
}
```

---

## 3. 获取学校楼栋

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryBuilding`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `areaId`: 校区/区域 ID（来自 `queryArea` 返回的 `id`，如 `1000000000000001`）
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryBuilding HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

areaId=1000000000000001&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "success": true,
  "rows": [
    {
      "schoolCode": "10000",
      "areaId": "1000000000000001",
      "areaCode": "1",
      "buildingCode": "2",
      "buildingName": "学生公寓01"
    },
    {
      "schoolCode": "10000",
      "areaId": "1000000000000001",
      "areaCode": "1",
      "buildingCode": "8",
      "buildingName": "学生公寓07"
    }
  ]
}
```

---

## 4. 获取楼层

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryFloor`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `areaId`: 区域 ID（如 `1000000000000001`）
  - `buildingCode`: 楼栋编码（如 `8`）
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryFloor HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

areaId=1000000000000001&buildingCode=8&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "success": true,
  "rows": [
    {
      "schoolCode": "10000",
      "areaId": "1000000000000001",
      "areaCode": "1",
      "buildingCode": "8",
      "floorCode": "1001",
      "floorName": "1层"
    },
    {
      "schoolCode": "10000",
      "areaId": "1000000000000001",
      "areaCode": "1",
      "buildingCode": "8",
      "floorCode": "1003",
      "floorName": "3层"
    }
  ]
}
```

---

## 5. 获取寝室

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryRoom`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `areaId`: 区域 ID（如 `1000000000000001`）
  - `buildingCode`: 楼栋编码（如 `8`）
  - `floorCode`: 楼层编码（如 `1003`）
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryRoom HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

areaId=1000000000000001&buildingCode=8&floorCode=1003&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "success": true,
  "rows": [
    {
      "schoolCode": "10000",
      "areaId": "1000000000000001",
      "areaCode": "1",
      "buildingCode": "8",
      "floorCode": "1003",
      "roomCode": "1001",
      "roomName": "308"
    }
  ]
}
```

---

## 6. 获取当前电费（剩余电量/金额）

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryRoomSurplus`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `areaId`: 区域 ID（如 `1000000000000001`）
  - `buildingCode`: 楼栋编码（如 `8`）
  - `floorCode`: 楼层编码（如 `1003`）
  - `roomCode`: 寝室编码（如 `1001`）
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryRoomSurplus HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

areaId=1000000000000001&buildingCode=8&floorCode=1003&roomCode=1001&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "message": "操作成功",
  "data": {
    "surplus": 84.76,
    "amount": 0.0,
    "isShowSurplus": 0,
    "isShowMoney": 1,
    "displayRoomName": "示例大学学生公寓073层301",
    "canBuy": 0
  },
  "success": true
}
```

---

## 7. 获取历史耗电量

- **接口地址**：`POST https://application.xiaofubao.com/app/electric/queryUsageRecord`
- **必需 Cookie**：`shiroJID`
- **请求参数**：
  - `pageSize`: 每页条数（如 `20`）
  - `pageNo`: 页码（如 `1`）
  - `type`: `1`
  - `areaId`: 区域 ID（如 `1000000000000001`）
  - `buildingCode`: 楼栋编码（如 `8`）
  - `floorCode`: 楼层编码（如 `1003`）
  - `roomCode`: 寝室编码（如 `1001`）
  - `platform`: `WECHAT_H5`

**请求示例**：
```http
POST /app/electric/queryUsageRecord HTTP/1.1
Host: application.xiaofubao.com
Content-Type: application/x-www-form-urlencoded;charset=UTF-8
Cookie: shiroJID=<your_shiroJID>

pageSize=20&type=1&areaId=1000000000000001&buildingCode=8&floorCode=1003&roomCode=1001&pageNo=1&platform=WECHAT_H5
```

**响应示例**：
```json
{
  "statusCode": 0,
  "success": true,
  "rows": [
    {
      "dateTime": "2026-12-24",
      "dayUsage": "16377.74"
    },
    {
      "dateTime": "2026-12-23",
      "dayUsage": "16371.41"
    },
    {
      "dateTime": "2026-12-22",
      "dayUsage": "8.24"
    }
  ]
}
```

---

## 8. 抓包中发现的其他非微信接口

以下接口同样使用 `shiroJID` Cookie，方法均为 `POST`：

| 接口地址 | 用途说明 | 主要参数 |
| :--- | :--- | :--- |
| `https://application.xiaofubao.com/app/electric/queryBind` | 查询当前用户已绑定的电费寝室列表 | `bindType=1&platform=WECHAT_H5` |
| `https://application.xiaofubao.com/app/electric/getCoutomConfig` | 获取电费充值自定义配置（预设金额、限额等） | `customType=1&platform=WECHAT_H5` |
| `https://application.xiaofubao.com/app/order/bussisdw/queryListData` | 查询电费充值订单历史记录 | `pageSize=20&subType=100302&currentPage=1&platform=WECHAT_H5` |
| `https://application.xiaofubao.com/routewool/route/smart/push/getPushConfig` | 获取智能推送/弹窗提示配置 | `busType=2&busParam={...}&platform=WECHAT_H5` |
| `https://webapp.xiaofubao.com/user/getUserExt` | 获取用户扩展配置（弹窗、广告开关等） | `platform=WECHAT_H5` |
| `https://webapp.xiaofubao.com/user/getUserById` | 根据 `authUserId` 和 `token` 获取用户详细信息 | `platform=WECHAT_H5&authUserId=...&token=...` |
| `https://webapp.xiaofubao.com/school/getSchoolInfo` | 获取学校基本信息（校徽、名称等） | `platform=WECHAT_H5` |
| `https://webapp.xiaofubao.com/announcement/getAnnouncement` | 获取系统公告 | `platform=WECHAT_H5` |
| `https://webapp.xiaofubao.com/application/getHomeAppList` | 获取首页应用列表 | `limit=100&platform=WECHAT_H5` |
| `https://webapp.xiaofubao.com/routeauth/auth/route/dn/org/base/param/query` | 查询组织基础参数（如 `h5NowVersion`） | `paramCodes=h5NowVersion&platform=WECHAT_H5&schoolCode=10000` |
