# DTC 故障码结构化流式接口文档

## 服务地址

- **外网地址**: `https://u879384-y2lv-b36c9aaf.westb.seetacloud.com:8443`

---

## 接口：POST `/query/dtc/json/stream`

结构化流式接口。先推送 header（标题栏 + 导航），再按章节顺序逐个推送 section，最后推送 done 事件。章节并行生成、按定义顺序推送，前端可逐步渲染。

### 请求体

```json
{
  "vehicle": {
    "make": "Toyota",
    "vin": "LFV2A21K5H3123456",
    "model": "Camry",
    "year": "2025",
    "chassis": "XV70",
    "serialNumber": "MFR-2025-CAMRY-001",
    "vehicleConfig": "2.5L 豪华版",
    "marketRegion": "中国大陆",
    "productionRegion": "中国 广州",
    "engine": "A25A-FKS",
    "engineDisplacement": "2.5L",
    "transmissionModel": "K120 (Direct Shift CVT)",
    "steeringPosition": "LHD",
    "fuelType": "汽油",
    "powerType": "混动",
    "mileage": "18650",
    "tirePressureFL": "230.0",
    "tirePressureFR": "232.0",
    "tirePressureRL": "228.0",
    "tirePressureRR": "230.0",
    "oilMaintenanceTime": "1714521600000",
    "oilMaintenanceMileage": "10000",
    "oilMaintenanceRemainingTime": "120",
    "oilMaintenanceRemainingMileage": "5000"
  },
  "systems": [
    {
      "name": "Engine Control System",
      "faultCodes": [
        {
          "code": "P0300",
          "status": "Active",
          "description": "Random/Multiple Cylinder Misfire Detected",
          "supplement": ""
        },
        {
          "code": "P0171",
          "status": "History",
          "description": "System Too Lean (Bank 1)",
          "supplement": ""
        }
      ]
    },
    {
      "name": "Transmission Control System",
      "faultCodes": [
        {
          "code": "P0730",
          "status": "Active",
          "description": "Incorrect Gear Ratio",
          "supplement": ""
        }
      ]
    }
  ],
  "language": "ZH"
}
```

### 参数说明

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `vehicle` | object | 否 | 车辆信息（所有字段均为选填） |
| `systems` | array | 是 | 故障系统列表 |
| `systems[].name` | string | 是 | 系统名称，带入 LLM 作为故障背景 |
| `systems[].faultCodes[].code` | string | 是 | 故障码（如 P0300） |
| `systems[].faultCodes[].status` | string | 是 | `"Active"` 或 `"History"` |
| `systems[].faultCodes[].description` | string | 否 | 故障码描述 |
| `systems[].faultCodes[].supplement` | string | 否 | 故障码补充信息 |
| `language` | string | 否 | 输出语言，默认 `ZH`，支持：`EN` `DE` `ES` `FR` `NL` `CS` `DA` `FI` `HU` `IT` `NO` `PL` `PT` `RU` `SV` `ZH` |

---

## SSE 事件说明

### 事件推送顺序

**单码：**

```
1. event: "header"   ← dtc_header + navigation（立即推送）
2. event: "section"  ← 故障分析
3. event: "section"  ← 故障确认
4. event: "section"  ← 维修建议
5. event: "section"  ← 操作步骤
6. event: "section"  ← 配件信息
7. event: "section"  ← 电路图（media，无需 LLM）
8. event: "section"  ← 维修参考视频（media，无需 LLM）
9. event: "done"     ← 全部完成
```

**多码：**

```
1. event: "header"   ← dtc_header + navigation（立即推送）
2. event: "section"  ← 系统故障分析
3. event: "section"  ← 车辆维修建议
4. event: "section"  ← 车辆保养建议
5. event: "done"     ← 全部完成
```

> 章节并行生成，按定义顺序推送。前端按接收顺序渲染即可。

---

### header 事件

请求到达后立即推送，包含标题栏和导航菜单：

```json
{
  "event": "header",
  "dtc_header": {
    "system": "ECM (发动机控制模块)",
    "code": "P0300",
    "content": "气缸随机性失火",
    "supplement": "冻结帧: RPM=800",
    "status": "当前"
  },
  "navigation": [
    {"id": "fault_analysis",  "label": "故障分析"},
    {"id": "fault_confirm",   "label": "故障确认"},
    {"id": "repair_advice",   "label": "维修建议"},
    {"id": "repair_steps",    "label": "操作步骤"},
    {"id": "parts_info",      "label": "配件信息"},
    {"id": "circuit_diagram", "label": "模块电路图"},
    {"id": "videos",          "label": "维修参考视频"}
  ]
}
```

> - `navigation` 的 `label` 随 `language` 参数变化
> - **`dtc_header` 字段缺值过滤**：`system` / `content` / `supplement` 等字段，值为 `""` 或 `null` 时，该字段会从响应中**整个省略**（不返回键）。前端应通过 `if (field !== undefined)` 判断字段是否存在。`code` 与 `status` 是必出字段，始终存在。

---

### section 事件（text 类型）

每个文本章节生成完毕后按定义顺序推送：

```json
{
  "event": "section",
  "id": "fault_analysis",
  "title": "故障分析",
  "type": "text",
  "content": "故障代码 P0300 表示发动机控制系统检测到随机或多缸失火..."
}
```

单码 text 章节 id 列表：

| id | 说明 |
|----|------|
| `fault_analysis` | 故障分析 |
| `fault_confirm` | 故障确认 |
| `repair_advice` | 维修建议 |
| `repair_steps` | 操作步骤 |
| `parts_info` | 配件信息 |

多码 text 章节 id 列表：

| id | 说明 |
|----|------|
| `system_fault_analysis` | 系统故障分析 |
| `repair_advice` | 车辆维修建议 |
| `maintenance_advice` | 车辆保养建议 |

---

### section 事件（media 类型）

电路图和视频固定在所有 text section 之后推送：

```json
{
  "event": "section",
  "id": "circuit_diagram",
  "title": "模块电路图",
  "type": "media",
  "items": [
    {
      "media_type": "image",
      "title": "传感器位置图",
      "description": "所在步骤的文字内容",
      "url": "https://..."
    }
  ]
}
```

```json
{
  "event": "section",
  "id": "videos",
  "title": "维修参考视频",
  "type": "media",
  "items": [
    {
      "media_type": "video",
      "title": "Toyota Camry P0300 repair",
      "description": "",
      "url": "https://www.youtube.com/results?search_query=...",
      "thumbnail": ""
    }
  ]
}
```

> - `circuit_diagram.items` 来自联网搜索，无结果时为空数组
> - `videos.items` 为 YouTube 搜索链接，固定有 1 条

---

### done 事件

所有章节处理完毕后推送：

```json
{
  "event": "done",
  "elapsed_ms": 35000
}
```

---

### error 事件

未提供故障码时推送：

```json
{
  "event": "error",
  "message": "未提供故障码"
}
```

---

## 多码 dtc_header

多码时 `dtc_header` 包含完整车辆信息：

```json
{
  "event": "header",
  "dtc_header": {
    "brand": "Toyota",
    "vin": "JTDBZ3EU0MJ123456",
    "model": "Camry",
    "year": "2025",
    "chassis": "XV70",
    "manufacture_no": "123456",
    "config": "豪华版",
    "market_region": "中国",
    "production_region": "日本",
    "engine_model": "A25A-FKS",
    "engine_displacement": "2.5L",
    "transmission": "8AT",
    "steering": "左舵",
    "fuel_type": "汽油",
    "power_type": "传统燃油",
    "mileage": "32500 km",
    "tire_pressure_fl": "2.4 bar",
    "tire_pressure_fr": "2.4 bar",
    "tire_pressure_rl": "2.3 bar",
    "tire_pressure_rr": "2.3 bar",
    "maintenance_oil_date": "2024-08-01",
    "maintenance_oil_mileage": "30000 km",
    "maintenance_oil_remaining_days": "60 天",
    "maintenance_oil_remaining_mileage": "7500 km"
  },
  "navigation": [
    {"id": "system_fault_analysis", "label": "系统故障分析"},
    {"id": "repair_advice",         "label": "车辆维修建议"},
    {"id": "maintenance_advice",    "label": "车辆保养建议"}
  ]
}

```

> - 多码时 `navigation` 和 `sections` 的 id/label 与单码不同
> - History 故障码不单独推送，仅作为背景信息带入 LLM prompt
> - **`dtc_header` 字段缺值过滤**：`vehicle` 中未提供的字段，值为 `""` 或 `null` 时该字段会从响应中**整个省略**。前端应通过 `if (field !== undefined)` 判断字段是否存在。`brand` / `model` / `year` / `mileage` 是必出字段，始终存在。

---
