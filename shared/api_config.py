"""
shared/api_config.py
统一 API 配置加载入口。所有模块从此处 import，不直接读 os.getenv。

加载顺序：
  1. 读取 config/api.env（项目根目录）
  2. 环境变量可覆盖 api.env 中的同名配置（用于 CI / 容器部署）
"""

import os
from pathlib import Path

_ENV_PATH = Path(__file__).resolve().parent.parent / "config" / "api.env"


def _load_env_file(path: Path) -> None:
    if not path.exists():
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" not in line:
                continue
            key, _, value = line.partition("=")
            key = key.strip()
            value = value.strip()
            # 环境变量已有值时不覆盖（允许外部 override）
            if key and key not in os.environ:
                os.environ[key] = value


_load_env_file(_ENV_PATH)


def _get(key: str, default: str = "") -> str:
    return os.environ.get(key, default)


# --------------------------------------------------------------------------- #
# LLM API（兼容任何 OpenAI /chat/completions 端点）
# 可填入 DeepSeek / SiliconFlow / Azure OpenAI / OpenAI / 自建 vLLM 等
# --------------------------------------------------------------------------- #
LLM_API_URL: str = _get("LLM_API_URL", "https://api.siliconflow.cn/v1")
LLM_API_KEY: str = _get("LLM_API_KEY", "")

# --------------------------------------------------------------------------- #
# 对话生成模型（用于 /query/dtc/json/stream）
# --------------------------------------------------------------------------- #
INTENT_MODEL: str = _get("INTENT_MODEL", "Qwen/Qwen2.5-7B-Instruct")
INTENT_TIMEOUT: int = int(_get("INTENT_TIMEOUT", "60"))

# --------------------------------------------------------------------------- #
# Tavily Search API（Orchestrator 联网搜索）
# KEY 留空时,客户端自动降级为纯 LLM 模式
# --------------------------------------------------------------------------- #
TAVILY_API_KEY: str = _get("TAVILY_API_KEY", "")
