# 后台 API 接口规范文档 — 登录接口

> 本文档供后端工程师参考，描述 App 端调用登录接口时的请求规范、签名算法及接口定义。

---

## 一、接口基本信息

| 项目 | 内容 |
|------|------|
| **接口路径** | `/bn-api/login` |
| **完整 URL** | `http://www.bonortech.com:8081/bn-api/login` |
| **请求方式** | POST |
| **超时设置** | 连接超时 15 秒，读取超时 20 秒 |

---

## 二、请求头（Headers）

每个请求必须包含以下 Header 字段：

| Header 字段 | 类型 | 必填 | 说明 |
|-------------|------|------|------|
| `wf-app-key` | String | 是 | 应用标识 Key（当前值：`bnApp`） |
| `wf-app-ver` | String | 是 | 应用版本号（如 `4.0.0`） |
| `wf-timestamp` | String | 是 | 当前时间戳（毫秒，13位数字） |
| `wf-sign` | String | 是 | 签名（SHA-256 哈希值，小写十六进制） |

---

## 三、签名算法（wf-sign）

### 3.1 参与签名的参数

以下参数参与签名计算：
1. `wf-app-key` 的值
2. `wf-app-ver` 的值
3. `wf-timestamp` 的值
4. 请求 JSON 字符串（即请求体的原始 JSON，非 Base64 编码后）
5. 应用密钥 `secret`

### 3.2 签名计算步骤

```
步骤 1：将 Header 参数按 "key=value" 格式放入列表
        例如：
        - "wf-app-key=bnApp"
        - "wf-app-ver=4.0.0"
        - "wf-timestamp=1700000000000"

步骤 2：将请求 JSON 字符串原样加入列表
        例如：
        - {"userName":"admin","password":"123456"}

步骤 3：将 secret 值加入列表
        例如：
        - "bn123456"

步骤 4：对整个列表按字典序（ASCII 升序）排序

步骤 5：将排序后的列表元素直接拼接成一个字符串（无分隔符）

步骤 6：对拼接后的字符串进行 SHA-256 哈希计算

步骤 7：将哈希结果转为小写十六进制字符串，即为 wf-sign
```

### 3.3 签名示例

**假设条件：**
- `wf-app-key` = `bnApp`
- `wf-app-ver` = `4.0.0`
- `wf-timestamp` = `1700000000000`
- 请求 JSON = `{"password":"123456","userName":"admin"}`
- `secret` = `bn123456`

**签名过程：**

1. 构建列表：
   ```
   "wf-app-key=bnApp"
   "wf-app-ver=4.0.0"
   "wf-timestamp=1700000000000"
   "{\"password\":\"123456\",\"userName\":\"admin\"}"
   "bn123456"
   ```

2. 字典序排序后：
   ```
   "bn123456"
   "{\"password\":\"123456\",\"userName\":\"admin\"}"
   "wf-app-key=bnApp"
   "wf-app-ver=4.0.0"
   "wf-timestamp=1700000000000"
   ```

3. 拼接结果：
   ```
   bn123456{"password":"123456","userName":"admin"}wf-app-key=bnAppwf-app-ver=4.0.0wf-timestamp=1700000000000
   ```

4. SHA-256 计算后得到 `wf-sign` 值

---

## 四、请求体格式

### 4.1 编码方式

请求体为 JSON 字符串经 Base64 编码后的字符串。

**编码流程：**
```
业务参数 → JSON 序列化 → UTF-8 字节流 → Base64 编码 → 请求体
```

### 4.2 请求参数

| 参数名 | 类型 | 必填 | 说明 |
|--------|------|------|------|
| `userName` | String | 是 | 用户名 |
| `password` | String | 是 | 密码 |

### 4.3 请求示例

**原始 JSON：**
```json
{
  "userName": "admin",
  "password": "123456"
}
```

**请求体内容（Base64 编码后）：**
```
eyJ1c2VyTmFtZSI6ImFkbWluIiwicGFzc3dvcmQiOiIxMjM0NTYifQ==
```

---

## 五、响应格式

### 5.1 响应体结构

响应体同样为 Base64 编码的 JSON 字符串，解码后结构如下：

```json
{
  "code": 0,
  "msg": "success",
  "rsType": 1,
  "data": ""
}
```

### 5.2 响应字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `code` | int | 状态码：`0` 表示成功，其他表示失败 |
| `msg` | String | 响应消息描述 |
| `rsType` | int | 响应类型（业务相关） |
| `data` | String | 响应数据（JSON 字符串格式，需要二次解析） |

### 5.3 成功响应示例

**Base64 解码后的 JSON：**
```json
{
  "code": 0,
  "msg": "success",
  "rsType": 1,
  "data": "{\"accessToken\":\"xxx-xxx-xxx-xxx\",\"userName\":\"admin\"}"
}
```

**data 字段解析后：**
```json
{
  "accessToken": "xxx-xxx-xxx-xxx",
  "userName": "admin"
}
```

---

## 六、完整请求流程

```
1. 构建请求参数 Map（userName, password）
         ↓
2. 将参数序列化为 JSON 字符串（使用 Jackson 库）
         ↓
3. 生成签名 Header（wf-app-key, wf-app-ver, wf-timestamp, wf-sign）
   - 将 header 参数、请求 JSON、secret 按字典序排序
   - 拼接后进行 SHA-256 哈希
         ↓
4. 将请求 JSON 进行 Base64 编码作为请求体
         ↓
5. 发送 HTTP POST 请求
         ↓
6. 读取响应流，进行 Base64 解码
         ↓
7. 解析 JSON 响应，获取 code、msg、data 等字段
         ↓
8. 回调通知调用方
```

---

## 七、注意事项

1. **时间戳校验**：`wf-timestamp` 为 13 位毫秒级时间戳，请确保服务端对时间戳进行有效性校验以防重放攻击
2. **签名密钥**：请确保 `appKey`（当前 `bnApp`）和 `secret`（当前 `bn123456`）在服务端和客户端保持一致
3. **编码规范**：所有 JSON 序列化使用 UTF-8 编码
4. **响应数据格式**：`data` 字段为 JSON 字符串类型，即使内容为对象，也需要序列化为字符串后放入 `data` 字段
5. **Base64 编码**：请求和响应均采用标准 Base64 编码（非 URL Safe 模式）
6. **成功状态码**：`code == 0` 表示请求成功
