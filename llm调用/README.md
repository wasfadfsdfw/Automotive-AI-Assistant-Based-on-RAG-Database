# 汽车维修助手 API — 版本说明

本目录包含汽车维修助手 API 的三个版本，功能逐代演进。

---

## 版本对比

| 特性 | run_orchestrator.py (v1) | run_orchestrator3.py (v3) | run_orchestrator4.py (v4) |
|------|:---:|:---:|:---:|
| **进程模式** | 单进程 | 多 worker | 多 worker |
| **FastAPI app 定义** | 函数内 `_run_serve()` | 模块级 `app` | 模块级 `app` |
| **Lifespan** | `@app.on_event`（已废弃） | `asynccontextmanager` | `asynccontextmanager` |
| **配置加载** | 手动 `importlib` | 正常 `from shared.* import` | 正常 `from shared.* import` |
| **模块电路图板块** | ✅ 有 | ✅ 有 | ❌ 无 |
| **联网搜索路数** | 单码 3 路（parts/torque/circuit） | 单码 3 路（parts/torque/circuit） | 单码 2 路（parts/torque） |
| **导航栏项目（单码）** | 7 项（含电路图） | 7 项（含电路图） | 6 项（无电路图） |
| **Prompt 模板** | 硬编码中文字面量 | 中/英双语模板 | 中/英双语模板 |
| **子标题多语言** | 无 | 有（6 组子标题字典） | 有（6 组子标题字典） |
| **上下文标签** | 固定中文 key | `_CTX_LABELS` 多语言 | `_CTX_LABELS` 多语言 |
| **max_tokens** | 固定 800 | 按语言动态调整 | 按语言动态调整 |
| **Fallback 短语** | 硬编码在 prompt 中 | `_REFER_MANUAL` / `_CONFIRM_DEALER` 字典 | `_REFER_MANUAL` / `_CONFIRM_DEALER` 字典 |
| **DeepSeek thinking** | 未禁用 | `"thinking": {"type": "disabled"}` | `"thinking": {"type": "disabled"}` |

---

## 各版本详细说明

### run_orchestrator.py (v1)

初版单进程服务，用于开发调试。

- FastAPI app 定义在 `_run_serve()` 函数内部，无法被 uvicorn 多 worker 引用
- 使用已废弃的 `@app.on_event("startup"/"shutdown")` 生命周期钩子
- 通过 `importlib.util` 手动加载 `shared/api_config.py`
- 所有 prompt 中的子标题、fallback 短语硬编码为中文字面量
- 包含模块电路图板块（Tavily 搜索 + SSE media 推送）

**启动方式：**
```bash
python run_orchestrator.py --mode serve
```

---

### run_orchestrator3.py (v3)

生产版本，多 worker 多核并发。

- FastAPI app 定义在模块级，uvicorn 可直接引用
- 使用 `asynccontextmanager` lifespan 替代废弃的 `@app.on_event`
- 正常 `from shared.* import` 加载配置
- Prompt 支持中/英双语模板，非中文语言使用英文模板避免 LLM 照搬中文标题
- 新增 6 组子标题多语言字典（fault_analysis / fault_confirm / repair_advice / repair_steps / parts_info / 多码章节）
- 上下文字段标签使用 `_CTX_LABELS` 多语言映射
- `max_tokens` 按语言动态调整：中文/英文 800，其他语言 1200
- `_REFER_MANUAL` / `_CONFIRM_DEALER` 多语言 fallback 短语字典
- 禁用 DeepSeek thinking（`"thinking": {"type": "disabled"}`）
- 包含模块电路图板块（Tavily 搜索 + SSE media 推送）

**启动方式：**
```bash
uvicorn run_orchestrator3:app --host 0.0.0.0 --port 6006 --workers 40
```

---

### run_orchestrator4.py (v4) — 当前生产推荐

基于 v3，移除模块电路图板块。

原因：Tavily 通用网页搜索无法返回专业维修电路图，搜索结果均为包含关键词的无关网页（故障码说明页、论坛帖子等），展示给用户反而造成误导。

与 v3 相比 **仅移除电路图相关逻辑**，其他功能完全一致：

- `_NAV_LABELS`：16 种语言删除 `"circuit_diagram"` 条目
- 联网搜索：从 3 路并行（parts/torque/circuit）减少为 2 路（parts/torque）
- SSE header navigation：删除 `circuit_diagram` 导航项
- SSE section：删除 `_circuit_items` 构造和 `circuit_diagram` section 推送
- 搜索 fallback dict：删除 `"circuit": []`

**启动方式：**
```bash
uvicorn run_orchestrator4:app --host 0.0.0.0 --port 6006 --workers 40
```

---

## 部署

systemd 服务文件：`car-repair-assistant.service`

当前已配置为使用 v4：

```ini
ExecStart=/home/ecs-user/.local/bin/uvicorn run_orchestrator4:app --host 0.0.0.0 --port 6006 --workers 40
```

部署步骤：
```bash
# 1. 将 run_orchestrator4.py 复制到服务器
scp run_orchestrator4.py ecs-user@server:/data/new-task/

# 2. 更新 systemd 服务文件
sudo cp car-repair-assistant.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl restart car-repair-assistant

# 3. 验证
sudo systemctl status car-repair-assistant
curl http://localhost:6006/health
```
