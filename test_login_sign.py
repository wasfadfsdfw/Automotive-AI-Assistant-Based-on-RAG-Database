#!/usr/bin/env python3
"""
登录接口签名算法调试脚本
独立于主服务运行，不影响线上代码。

目的：
  1. 用真实测试账号调用 /bn-api/login，验证签名算法
  2. 分两种排序方式各发一次请求，确认哪种正确
  3. 登录成功后继续调用 /bn-api/check/login 验证校验接口

用法：
  python test_login_sign.py
"""

import base64
import hashlib
import json
import time

import httpx

# ============================================================================ #
# 配置
# ============================================================================ #
BASE_URL = "http://www.bonortech.com:8081"
LOGIN_PATH = "/bn-api/login"
CHECK_PATH = "/bn-api/check/login"

APP_KEY = "bnApp"
APP_VER = "1.0.0"
SECRET = "bn123456"

# 测试账号
USER_NAME = "user_PD806021100022"
PASSWORD = "3775"

# 请求体 JSON（固定字段顺序，方便复现）
REQUEST_BODY = json.dumps(
    {"userName": USER_NAME, "password": PASSWORD},
    ensure_ascii=False,
    separators=(",", ":"),  # 紧凑格式，无多余空格
)


# ============================================================================ #
# 工具函数
# ============================================================================ #
def get_timestamp() -> str:
    """13 位毫秒级时间戳"""
    return str(int(time.time() * 1000))


def calc_sign_a(params: list[str]) -> str:
    """
    方式 A：按文档 3.3 节示例的实际顺序拼接
    列表顺序：
      1. secret
      2. 请求 JSON 字符串
      3. wf-app-key=...
      4. wf-app-ver=...
      5. wf-timestamp=...
    """
    raw = "".join(params)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest().lower()


def calc_sign_b(params: list[str]) -> str:
    """
    方式 B：按严格 ASCII 码升序排序后拼接
    排序规则：sorted(params)
    """
    sorted_params = sorted(params)
    raw = "".join(sorted_params)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest().lower()


def build_header_params(timestamp: str) -> list[str]:
    """构建参与签名的 header 参数列表（key=value 格式）"""
    return [
        f"wf-app-key={APP_KEY}",
        f"wf-app-ver={APP_VER}",
        f"wf-timestamp={timestamp}",
    ]


def encode_body(json_str: str) -> str:
    """JSON 字符串 → UTF-8 字节 → Base64 编码"""
    return base64.b64encode(json_str.encode("utf-8")).decode("utf-8")


def decode_response(raw_text: str) -> dict:
    """响应体 Base64 解码 → JSON 解析"""
    try:
        raw_text = raw_text.strip()  # 去除首尾空白，防止换行/空格导致解码失败
        decoded = base64.b64decode(raw_text).decode("utf-8")
        return json.loads(decoded)
    except Exception as e:
        print(f"  ⚠ 响应 Base64 解码失败: {e}")
        print(f"  原始内容: {raw_text[:500]}")
        return {"raw": raw_text}


def print_separator(title: str):
    print("\n" + "=" * 70)
    print(f"  {title}")
    print("=" * 70)


# ============================================================================ #
# 发起登录请求
# ============================================================================ #
def do_login(sign_value: str, timestamp: str, label: str) -> dict | None:
    """
    发起一次登录请求，返回解析后的响应 dict，失败返回 None。
    """
    headers = {
        "wf-app-key": APP_KEY,
        "wf-app-ver": APP_VER,
        "wf-timestamp": timestamp,
        "wf-sign": sign_value,
        "Content-Type": "application/json",  # body 实际是 Base64 字符串，但文档未明确要求，先保留；遇 400 可尝试去掉或改 text/plain
    }
    body = encode_body(REQUEST_BODY)

    print(f"\n--- {label} ---")
    print(f"  时间戳:     {timestamp}")
    print(f"  签名值:     {sign_value}")
    print(f"  请求体(B64): {body[:80]}...")

    try:
        resp = httpx.post(
            f"{BASE_URL}{LOGIN_PATH}",
            headers=headers,
            content=body,
            timeout=15,
        )
        print(f"  HTTP 状态码: {resp.status_code}")
        print(f"  原始响应:    {resp.text[:500]}")

        if resp.status_code != 200:
            print(f"  ⚠ HTTP 非 200，跳过解析")
            return None

        result = decode_response(resp.text)
        print(f"  解码后 JSON:")
        print(f"    code:   {result.get('code')}")
        print(f"    msg:    {result.get('msg')}")
        print(f"    rsType: {result.get('rsType')}")

        data_field = result.get("data", "")
        if isinstance(data_field, str) and data_field:
            try:
                data_obj = json.loads(data_field)
                print(f"    data:   {json.dumps(data_obj, ensure_ascii=False, indent=2)}")
                result["_parsed_data"] = data_obj
            except json.JSONDecodeError:
                print(f"    data (原始): {data_field[:300]}")
        elif isinstance(data_field, dict):
            print(f"    data:   {json.dumps(data_field, ensure_ascii=False, indent=2)}")
            result["_parsed_data"] = data_field

        return result

    except httpx.ConnectError as e:
        print(f"  ✖ 连接失败: {e}")
        return None
    except httpx.TimeoutException:
        print(f"  ✖ 请求超时")
        return None
    except Exception as e:
        print(f"  ✖ 请求异常: {e}")
        return None


# ============================================================================ #
# 发起校验请求
# ============================================================================ #
def do_check(access_token: str, sign_value: str, timestamp: str, label: str) -> dict | None:
    """
    用 accessToken 调用 /bn-api/check/login 校验接口。
    """
    headers = {
        "wf-app-key": APP_KEY,
        "wf-app-ver": APP_VER,
        "wf-timestamp": timestamp,
        "wf-sign": sign_value,
        "Content-Type": "application/json",  # body 实际是 Base64 字符串，先保留；遇 400 可尝试去掉或改 text/plain
    }
    # 校验接口的请求体：需要 userName + accessToken
    check_body_dict = {"userName": USER_NAME, "accessToken": access_token}
    check_body_json = json.dumps(check_body_dict, ensure_ascii=False, separators=(",", ":"))
    body = encode_body(check_body_json)

    print(f"\n--- 校验接口 ({label}) ---")
    print(f"  accessToken: {access_token[:40]}...")
    print(f"  时间戳:      {timestamp}")
    print(f"  签名值:      {sign_value}")

    try:
        resp = httpx.post(
            f"{BASE_URL}{CHECK_PATH}",
            headers=headers,
            content=body,
            timeout=15,
        )
        print(f"  HTTP 状态码: {resp.status_code}")
        print(f"  原始响应:    {resp.text[:500]}")

        if resp.status_code != 200:
            print(f"  ⚠ HTTP 非 200，跳过解析")
            return None

        result = decode_response(resp.text)
        print(f"  解码后 JSON:")
        print(f"    code:   {result.get('code')}")
        print(f"    msg:    {result.get('msg')}")
        print(f"    rsType: {result.get('rsType')}")

        data_field = result.get("data", "")
        if isinstance(data_field, str) and data_field:
            try:
                data_obj = json.loads(data_field)
                print(f"    data:   {json.dumps(data_obj, ensure_ascii=False, indent=2)}")
                result["_parsed_data"] = data_obj
            except json.JSONDecodeError:
                print(f"    data (原始): {data_field[:300]}")
        elif isinstance(data_field, dict):
            print(f"    data:   {json.dumps(data_field, ensure_ascii=False, indent=2)}")
            result["_parsed_data"] = data_field

        return result

    except Exception as e:
        print(f"  ✖ 请求异常: {e}")
        return None


# ============================================================================ #
# 主流程
# ============================================================================ #
def main():
    print_separator("登录接口签名算法调试")
    print(f"  接口地址:  {BASE_URL}{LOGIN_PATH}")
    print(f"  测试账号:  {USER_NAME}")
    print(f"  请求JSON:  {REQUEST_BODY}")
    print(f"  APP_KEY:   {APP_KEY}")
    print(f"  APP_VER:   {APP_VER}")
    print(f"  SECRET:    {SECRET}")

    # ------------------------------------------------------------------ #
    # 方式 A：按文档示例顺序
    # ------------------------------------------------------------------ #
    print_separator("方式 A — 按文档 3.3 示例顺序拼接")
    ts_a = get_timestamp()
    header_params_a = build_header_params(ts_a)

    # 文档示例顺序: secret → JSON → wf-app-key → wf-app-ver → wf-timestamp
    sign_params_a = [SECRET, REQUEST_BODY] + header_params_a
    print(f"  拼接顺序:")
    for i, p in enumerate(sign_params_a, 1):
        display = p if len(p) <= 80 else p[:77] + "..."
        print(f"    {i}. {display}")
    concat_a = "".join(sign_params_a)
    print(f"  拼接结果: {concat_a[:120]}...")
    sign_a = calc_sign_a(sign_params_a)
    print(f"  SHA-256:  {sign_a}")

    result_a = do_login(sign_a, ts_a, "方式A")

    # ------------------------------------------------------------------ #
    # 方式 B：严格 ASCII 升序排序
    # ------------------------------------------------------------------ #
    print_separator("方式 B — 严格 ASCII 升序排序")
    ts_b = get_timestamp()
    header_params_b = build_header_params(ts_b)

    # 所有参数放一起排序
    sign_params_b = [SECRET, REQUEST_BODY] + header_params_b
    sorted_b = sorted(sign_params_b)
    print(f"  排序前:")
    for i, p in enumerate(sign_params_b, 1):
        display = p if len(p) <= 80 else p[:77] + "..."
        print(f"    {i}. {display}")
    print(f"  排序后:")
    for i, p in enumerate(sorted_b, 1):
        display = p if len(p) <= 80 else p[:77] + "..."
        print(f"    {i}. {display}")
    concat_b = "".join(sorted_b)
    print(f"  拼接结果: {concat_b[:120]}...")
    sign_b = calc_sign_b(sign_params_b)
    print(f"  SHA-256:  {sign_b}")

    result_b = do_login(sign_b, ts_b, "方式B")

    # ------------------------------------------------------------------ #
    # 结果判定
    # ------------------------------------------------------------------ #
    print_separator("结果判定")

    code_a = result_a.get("code") if result_a else None
    code_b = result_b.get("code") if result_b else None
    msg_a = result_a.get("msg", "") if result_a else "请求失败"
    msg_b = result_b.get("msg", "") if result_b else "请求失败"

    print(f"  方式A: code={code_a}, msg={msg_a}")
    print(f"  方式B: code={code_b}, msg={msg_b}")

    winner = None
    access_token = None

    if code_a == 0:
        print(f"\n  ✅ 方式A 签名正确！排序按文档示例顺序是对的。")
        winner = "A"
        access_token = (result_a.get("_parsed_data") or {}).get("accessToken")
    elif code_b == 0:
        print(f"\n  ✅ 方式B 签名正确！排序按严格 ASCII 规则是对的。")
        winner = "B"
        access_token = (result_b.get("_parsed_data") or {}).get("accessToken")
    else:
        # 检查是否是业务错误（用户名密码错误）而非签名错误
        sign_error_keywords = ["签名", "sign", "验签", "签名错误", "sign error", "invalid sign"]
        is_sign_err_a = any(kw in str(msg_a).lower() for kw in sign_error_keywords)
        is_sign_err_b = any(kw in str(msg_b).lower() for kw in sign_error_keywords)

        if not is_sign_err_a and not is_sign_err_b:
            print(f"\n  ⚠ 两种方式都返回业务错误（非签名错误），说明签名算法本身可能没问题，")
            print(f"    但测试账号信息可能需要核实。")
            print(f"    方式A msg: {msg_a}")
            print(f"    方式B msg: {msg_b}")
        else:
            print(f"\n  ❌ 两种方式都签名失败！")
            print(f"    方式A: sign_err={is_sign_err_a}, msg={msg_a}")
            print(f"    方式B: sign_err={is_sign_err_b}, msg={msg_b}")
            print(f"    需要把两次请求的详细报错内容发给外包确认。")

    # ------------------------------------------------------------------ #
    # 下一步：用 accessToken 调校验接口
    # ------------------------------------------------------------------ #
    if access_token and winner:
        print_separator(f"下一步 — 用方式{winner}的签名逻辑调校验接口")

        ts_c = get_timestamp()
        header_params_c = build_header_params(ts_c)

        # 校验接口请求体（需要 userName + accessToken）
        check_body_dict = {"userName": USER_NAME, "accessToken": access_token}
        check_body_json = json.dumps(check_body_dict, ensure_ascii=False, separators=(",", ":"))

        # 用验证过的排序方式计算签名
        if winner == "A":
            sign_params_c = [SECRET, check_body_json] + header_params_c
            sign_c = calc_sign_a(sign_params_c)
        else:
            sign_params_c = [SECRET, check_body_json] + header_params_c
            sign_c = calc_sign_b(sign_params_c)

        print(f"  签名参数拼接顺序 ({'文档示例' if winner == 'A' else 'ASCII排序'}):")
        if winner == "A":
            ordered = sign_params_c
        else:
            ordered = sorted(sign_params_c)
        for i, p in enumerate(ordered, 1):
            display = p if len(p) <= 80 else p[:77] + "..."
            print(f"    {i}. {display}")

        do_check(access_token, sign_c, ts_c, f"方式{winner}")
    elif not access_token and winner:
        print(f"\n  ⚠ 登录成功但未获取到 accessToken，跳过校验接口测试。")

    print_separator("调试完成")


if __name__ == "__main__":
    main()
