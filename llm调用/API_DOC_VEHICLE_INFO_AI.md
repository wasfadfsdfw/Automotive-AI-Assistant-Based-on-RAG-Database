# AI 功能 - 车辆信息入参文档（前端 → 后端请求参数定义）

本文档定义了 AI 诊断功能的请求参数 JSON 结构（前端调用后端 AI 接口时使用）。所有字段统一为 `String` 类型，便于在 AI 端直接使用而无需关心类型解析。**`vehicle` 下所有字段均为选填**（`Optional`），可按需传入；缺值时传 `""`（空字符串）或直接省略该字段均可。

---

## 1. 完整入参示例（多码）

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
          "description": "Random/Multiple Cylinder Misfire Detected"
        },
        {
          "code": "P0171",
          "status": "History",
          "description": "System Too Lean (Bank 1)"
        }
      ]
    },
    {
      "name": "Transmission Control System",
      "faultCodes": [
        {
          "code": "P0730",
          "status": "Active",
          "description": "Incorrect Gear Ratio"
        }
      ]
    }
  ]
}
```
## 2. 单码
---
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
          "description": "Random/Multiple Cylinder Misfire Detected"
        },
        {
          "code": "P0171",
          "status": "History",
          "description": "System Too Lean (Bank 1)"
        }
      ]
    },
    {
      "name": "Transmission Control System",
      "faultCodes": [
        {
          "code": "P0730",
          "status": "Active",
          "description": "Incorrect Gear Ratio"
        }
      ]
    }
  ]
}
```