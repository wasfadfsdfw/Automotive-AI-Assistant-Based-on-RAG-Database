#!/usr/bin/env python3
"""
run_orchestrator.py — 汽车维修助手 API 服务

启动服务：
  python run_orchestrator.py --mode serve
"""

import argparse
import asyncio
import importlib.util
import json
import logging
import os
import re as _re
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).parent

# 确保项目根目录在 sys.path,以便常规 import shared.* 能解析
sys.path.insert(0, str(_ROOT))

# 加载 shared 配置模块
_SHARED_DIR = _ROOT / "shared"


def _load_mod(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


api_config = _load_mod("api_config", _SHARED_DIR / "api_config.py")

LLM_API_URL = api_config.LLM_API_URL
LLM_API_KEY = api_config.LLM_API_KEY
INTENT_MODEL = api_config.INTENT_MODEL
TAVILY_API_KEY = api_config.TAVILY_API_KEY


# --------------------------------------------------------------------------- #
# 多语言常量 (模块级, 避免每次请求重建)
# --------------------------------------------------------------------------- #

_NAV_LABELS = {
    "ZH": {"fault_analysis": "故障分析", "fault_confirm": "故障确认", "repair_advice": "维修建议",
           "repair_steps": "操作步骤", "parts_info": "配件信息",
           "circuit_diagram": "模块电路图", "videos": "维修参考视频",
           "system_fault_analysis": "系统故障分析", "maintenance_advice": "车辆保养建议"},
    "EN": {"fault_analysis": "Fault Analysis", "fault_confirm": "Fault Confirmation", "repair_advice": "Repair Recommendations",
           "repair_steps": "Repair Procedure", "parts_info": "Parts Information",
           "circuit_diagram": "Module Circuit Diagram", "videos": "Repair Reference Videos",
           "system_fault_analysis": "System Fault Analysis", "maintenance_advice": "Maintenance Recommendations"},
    "DE": {"fault_analysis": "Fehleranalyse", "fault_confirm": "Fehlerbestätigung", "repair_advice": "Reparaturempfehlungen",
           "repair_steps": "Reparaturverfahren", "parts_info": "Teileinfo",
           "circuit_diagram": "Modul-Schaltplan", "videos": "Reparatur-Referenzvideos",
           "system_fault_analysis": "Systemfehleranalyse", "maintenance_advice": "Wartungsempfehlungen"},
    "ES": {"fault_analysis": "Análisis de falla", "fault_confirm": "Confirmación de falla", "repair_advice": "Recomendaciones de reparación",
           "repair_steps": "Procedimiento de reparación", "parts_info": "Información de piezas",
           "circuit_diagram": "Diagrama de circuito del módulo", "videos": "Videos de referencia de reparación",
           "system_fault_analysis": "Análisis de fallos del sistema", "maintenance_advice": "Recomendaciones de mantenimiento"},
    "FR": {"fault_analysis": "Analyse du défaut", "fault_confirm": "Confirmation du défaut", "repair_advice": "Recommandations de réparation",
           "repair_steps": "Procédure de réparation", "parts_info": "Informations sur les pièces",
           "circuit_diagram": "Schéma de circuit du module", "videos": "Vidéos de référence de réparation",
           "system_fault_analysis": "Analyse des défauts système", "maintenance_advice": "Recommandations d'entretien"},
    "NL": {"fault_analysis": "Foutanalyse", "fault_confirm": "Foutbevestiging", "repair_advice": "Reparatieaanbevelingen",
           "repair_steps": "Reparatieprocedure", "parts_info": "Onderdeleninfo",
           "circuit_diagram": "Module schakelschema", "videos": "Reparatiereferentievideo's",
           "system_fault_analysis": "Systeemfoutanalyse", "maintenance_advice": "Onderhoudsaanbevelingen"},
    "IT": {"fault_analysis": "Analisi del guasto", "fault_confirm": "Conferma del guasto", "repair_advice": "Raccomandazioni di riparazione",
           "repair_steps": "Procedura di riparazione", "parts_info": "Informazioni sui componenti",
           "circuit_diagram": "Schema elettrico del modulo", "videos": "Video di riferimento per la riparazione",
           "system_fault_analysis": "Analisi guasti di sistema", "maintenance_advice": "Raccomandazioni di manutenzione"},
    "PT": {"fault_analysis": "Análise de falha", "fault_confirm": "Confirmação de falha", "repair_advice": "Recomendações de reparo",
           "repair_steps": "Procedimento de reparo", "parts_info": "Informações de peças",
           "circuit_diagram": "Diagrama de circuito do módulo", "videos": "Vídeos de referência de reparo",
           "system_fault_analysis": "Análise de falhas do sistema", "maintenance_advice": "Recomendações de manutenção"},
    "RU": {"fault_analysis": "Анализ неисправности", "fault_confirm": "Подтверждение неисправности", "repair_advice": "Рекомендации по ремонту",
           "repair_steps": "Процедура ремонта", "parts_info": "Информация о деталях",
           "circuit_diagram": "Схема модуля", "videos": "Справочные видео по ремонту",
           "system_fault_analysis": "Анализ системных неисправностей", "maintenance_advice": "Рекомендации по обслуживанию"},
    "CS": {"fault_analysis": "Analýza závady", "fault_confirm": "Potvrzení závady", "repair_advice": "Doporučení pro opravu",
           "repair_steps": "Postup opravy", "parts_info": "Informace o dílech",
           "circuit_diagram": "Schéma zapojení modulu", "videos": "Referenční videa oprav",
           "system_fault_analysis": "Analýza systémových závad", "maintenance_advice": "Doporučení pro údržbu"},
    "DA": {"fault_analysis": "Fejlanalyse", "fault_confirm": "Fejlbekræftelse", "repair_advice": "Reparationsanbefalinger",
           "repair_steps": "Reparationsprocedure", "parts_info": "Deleinformation",
           "circuit_diagram": "Modul-kredsløbsdiagram", "videos": "Reparationsreferencevideoer",
           "system_fault_analysis": "Systemfejlanalyse", "maintenance_advice": "Vedligeholdelsesanbefalinger"},
    "FI": {"fault_analysis": "Vika-analyysi", "fault_confirm": "Vian vahvistus", "repair_advice": "Korjaussuositukset",
           "repair_steps": "Korjausmenettely", "parts_info": "Osatiedot",
           "circuit_diagram": "Moduulin kytkentäkaavio", "videos": "Korjauksen viitevideoita",
           "system_fault_analysis": "Järjestelmävikojen analyysi", "maintenance_advice": "Huoltosuositukset"},
    "HU": {"fault_analysis": "Hibaelemzés", "fault_confirm": "Hibamegerősítés", "repair_advice": "Javítási ajánlások",
           "repair_steps": "Javítási eljárás", "parts_info": "Alkatrészinformációk",
           "circuit_diagram": "Modul kapcsolási rajz", "videos": "Javítási referencia videók",
           "system_fault_analysis": "Rendszerhibaelemzés", "maintenance_advice": "Karbantartási ajánlások"},
    "NO": {"fault_analysis": "Feilanalyse", "fault_confirm": "Feilbekreftelse", "repair_advice": "Reparasjonsanbefalinger",
           "repair_steps": "Reparasjonsprosedyre", "parts_info": "Deleinfo",
           "circuit_diagram": "Modul kretsdiagram", "videos": "Reparasjonsreferansevideoer",
           "system_fault_analysis": "Systemfeilanalyse", "maintenance_advice": "Vedlikeholdsanbefalinger"},
    "PL": {"fault_analysis": "Analiza usterki", "fault_confirm": "Potwierdzenie usterki", "repair_advice": "Zalecenia naprawy",
           "repair_steps": "Procedura naprawy", "parts_info": "Informacje o częściach",
           "circuit_diagram": "Schemat obwodu modułu", "videos": "Referencyjne filmy naprawcze",
           "system_fault_analysis": "Analiza usterek systemu", "maintenance_advice": "Zalecenia serwisowe"},
    "SV": {"fault_analysis": "Felanalys", "fault_confirm": "Felbekräftelse", "repair_advice": "Reparationsrekommendationer",
           "repair_steps": "Reparationsprocedur", "parts_info": "Delsinformation",
           "circuit_diagram": "Modulkretsschema", "videos": "Reparationsreferensvideor",
           "system_fault_analysis": "Systemfelanalys", "maintenance_advice": "Underhållsrekommendationer"},
}

_UNKNOWN = {
    "ZH": "未知", "EN": "Unknown", "DE": "Unbekannt", "ES": "Desconocido",
    "FR": "Inconnu", "NL": "Onbekend", "IT": "Sconosciuto",
    "PT": "Desconhecido", "RU": "Неизвестно", "CS": "Neznámý",
    "DA": "Ukendt", "FI": "Tuntematon", "HU": "Ismeretlen",
    "NO": "Ukjent", "PL": "Nieznany", "SV": "Okänd",
}

_STATUS_DISPLAY = {
    "Active": {
        "ZH": "当前", "EN": "Active", "DE": "Aktiv", "ES": "Activo",
        "FR": "Actif", "NL": "Actief", "IT": "Attivo", "PT": "Ativo",
        "RU": "Активный", "CS": "Aktivní", "DA": "Aktiv", "FI": "Aktiivinen",
        "HU": "Aktív", "NO": "Aktiv", "PL": "Aktywny", "SV": "Aktiv",
    },
    "History": {
        "ZH": "历史", "EN": "History", "DE": "Verlauf", "ES": "Historial",
        "FR": "Historique", "NL": "Geschiedenis", "IT": "Storico", "PT": "Histórico",
        "RU": "История", "CS": "Historie", "DA": "Historik", "FI": "Historia",
        "HU": "Előzmény", "NO": "Historikk", "PL": "Historia", "SV": "Historik",
    },
}

_FALLBACK_MSG = {
    "ZH": "内容解析异常，请重新查询。",
    "EN": "Content parsing failed, please retry.",
    "DE": "Inhaltsanalyse fehlgeschlagen, bitte erneut versuchen.",
    "ES": "Error al analizar el contenido, por favor vuelva a intentarlo.",
    "FR": "Échec de l'analyse du contenu, veuillez réessayer.",
    "NL": "Inhoudsanalyse mislukt, probeer het opnieuw.",
    "IT": "Analisi del contenuto non riuscita, riprova.",
    "PT": "Falha na análise do conteúdo, por favor tente novamente.",
    "RU": "Ошибка разбора содержимого, повторите запрос.",
    "CS": "Analýza obsahu selhala, zkuste to znovu.",
    "DA": "Indholdsanalyse mislykkedes, prøv venligst igen.",
    "FI": "Sisällön jäsennys epäonnistui, yritä uudelleen.",
    "HU": "A tartalom feldolgozása sikertelen, kérjük próbálja újra.",
    "NO": "Innholdsanalyse mislyktes, vennligst prøv igjen.",
    "PL": "Analiza treści nie powiodła się, spróbuj ponownie.",
    "SV": "Innehållsanalys misslyckades, vänligen försök igen.",
}


# --------------------------------------------------------------------------- #
# FastAPI 服务
# --------------------------------------------------------------------------- #

def _run_serve(args):
    try:
        from fastapi import FastAPI
        from fastapi.responses import StreamingResponse
        from fastapi.staticfiles import StaticFiles
        from pydantic import BaseModel
        import uvicorn
        import httpx
    except ImportError:
        print("请先安装: pip install fastapi uvicorn pydantic httpx")
        sys.exit(1)

    from shared.tavily_search import (
        TavilySearchClient,
        market_for,
        format_for_prompt,
        video_items_from_results,
    )

    logger = logging.getLogger("orchestrator.api")
    logging.basicConfig(level=logging.INFO)

    # ----------------------------------------------------------------------- #
    # DTC 请求数据模型
    # ----------------------------------------------------------------------- #

    class FaultCode(BaseModel):
        code: str
        status: str  # "Active" / "History"
        description: str = ""
        supplement: str = ""

    class SystemFaults(BaseModel):
        name: str
        faultCodes: list[FaultCode]

    class DTCQueryRequest(BaseModel):
        vehicle: dict = {}
        systems: list[SystemFaults] = []
        language: str = "ZH"  # EN/DE/ES/FR/NL/CS/DA/FI/HU/IT/NO/PL/PT/RU/SV/ZH

    # ----------------------------------------------------------------------- #
    # 入参归一化: 前端用 camelCase 传 vehicle 字段, 代码内统一用 snake_case
    # ----------------------------------------------------------------------- #
    def _ts_ms_to_date_str(ts_str) -> str:
        """把毫秒级 Unix 时间戳(13 位数字字符串)转成 'YYYY-MM-DD'。"""
        if not ts_str:
            return None
        try:
            ts_ms = int(ts_str)
        except (ValueError, TypeError):
            return None
        if ts_ms <= 0:
            return None
        try:
            import datetime as _dt
            return _dt.datetime.fromtimestamp(ts_ms / 1000).strftime("%Y-%m-%d")
        except (ValueError, OSError, OverflowError):
            return None

    def _normalize_vehicle(v_in: dict) -> dict:
        """前端 camelCase → 代码 snake_case。"""
        return {
            "make":                              v_in.get("make"),
            "vin":                               v_in.get("vin"),
            "model":                             v_in.get("model"),
            "year":                              v_in.get("year"),
            "chassis":                           v_in.get("chassis"),
            "manufacture_no":                    v_in.get("serialNumber"),
            "config":                            v_in.get("vehicleConfig"),
            "market_region":                     v_in.get("marketRegion"),
            "production_region":                 v_in.get("productionRegion"),
            "engine_model":                      v_in.get("engine"),
            "engine":                            v_in.get("engineDisplacement"),
            "transmission":                      v_in.get("transmissionModel"),
            "steering":                          v_in.get("steeringPosition"),
            "fuel_type":                         v_in.get("fuelType"),
            "power_type":                        v_in.get("powerType"),
            "mileage":                           v_in.get("mileage"),
            "tire_pressure_fl":                  v_in.get("tirePressureFL"),
            "tire_pressure_fr":                  v_in.get("tirePressureFR"),
            "tire_pressure_rl":                  v_in.get("tirePressureRL"),
            "tire_pressure_rr":                  v_in.get("tirePressureRR"),
            "maintenance_oil_date":              _ts_ms_to_date_str(v_in.get("oilMaintenanceTime")),
            "maintenance_oil_mileage":           v_in.get("oilMaintenanceMileage"),
            "maintenance_oil_remaining_days":    v_in.get("oilMaintenanceRemainingTime"),
            "maintenance_oil_remaining_mileage": v_in.get("oilMaintenanceRemainingMileage"),
        }

    app = FastAPI(title="汽车维修助手 API")

    # ----------------------------------------------------------------------- #
    # 共享 httpx.AsyncClient + LLM 并发信号量
    # ----------------------------------------------------------------------- #
    _LLM_SEMAPHORE = asyncio.Semaphore(50)  # 最多 50 个 LLM 请求同时执行

    @app.on_event("startup")
    async def _startup():
        app.state.http_client = httpx.AsyncClient(
            timeout=120,
            limits=httpx.Limits(max_connections=30, max_keepalive_connections=20, keepalive_expiry=30),
        )

    @app.on_event("shutdown")
    async def _shutdown():
        await app.state.http_client.aclose()

    images_dir = _ROOT / "images"
    images_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/images", StaticFiles(directory=str(images_dir)), name="images")

    static_dir = _ROOT / "static"
    static_dir.mkdir(parents=True, exist_ok=True)

    @app.get("/")
    def root():
        from fastapi.responses import RedirectResponse
        return RedirectResponse(url="/static/index.html")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/query/dtc/json/stream")
    async def query_dtc_json_stream(req: DTCQueryRequest):
        """DTC 故障码结构化流式接口：按 section 逐个推送 JSON 事件"""
        import json as _json

        start_time = time.time()
        veh = _normalize_vehicle(req.vehicle)

        active_codes = []
        active_descs = {}
        active_supps = {}
        active_status = {}
        history_codes = []
        history_descs = {}
        system_names = {}
        for system in req.systems:
            for fault in system.faultCodes:
                system_names[fault.code] = system.name
                if fault.status == "Active":
                    active_codes.append(fault.code)
                    active_status[fault.code] = fault.status
                    if fault.description:
                        active_descs[fault.code] = fault.description
                    if fault.supplement:
                        active_supps[fault.code] = fault.supplement
                else:
                    history_codes.append(fault.code)
                    if fault.description:
                        history_descs[fault.code] = fault.description

        if not active_codes:
            # 全部为 History 码时,回退取全部码并填充对应状态/描述
            for f in [fc for s in req.systems for fc in s.faultCodes]:
                active_codes.append(f.code)
                active_status[f.code] = f.status
                if f.description:
                    active_descs[f.code] = f.description
                if f.supplement:
                    active_supps[f.code] = f.supplement

        if not active_codes:
            async def _no_codes():
                yield f"data: {_json.dumps({'event': 'error', 'message': '未提供故障码'}, ensure_ascii=False)}\n\n"
            return StreamingResponse(_no_codes(), media_type="text/event-stream")

        _engine = veh.get('engine') or ''
        _engine_model = veh.get('engine_model') or ''
        _engine_part = ' '.join(p for p in [_engine_model, _engine] if p).strip()
        vehicle_info = f"{veh.get('year') or ''} {veh.get('make') or ''} {veh.get('model') or ''} {_engine_part}".strip()
        brand = veh.get('make') or ''

        _lang_map = {
            "EN": "English", "DE": "German", "ES": "Spanish", "FR": "French",
            "NL": "Dutch", "CS": "Czech", "DA": "Danish", "FI": "Finnish",
            "HU": "Hungarian", "IT": "Italian", "NO": "Norwegian", "PL": "Polish",
            "PT": "Portuguese", "RU": "Russian", "SV": "Swedish", "ZH": "Chinese",
        }
        _lang_code = (req.language or "ZH").upper()
        _lang_name = _lang_map.get(_lang_code, "Chinese")
        _lang_instruction = f"IMPORTANT: You must write the entire report in {_lang_name} only. Do not use any other language."
        # 结尾强化指令 (紧挨生成位置，权重最高)
        _lang_final = f"""【LANGUAGE REQUIREMENT — HIGHEST PRIORITY】
The task framework above is written in Chinese for your comprehension only.
Your output MUST be entirely in {_lang_name}. Do NOT output any Chinese or English text.
All section headings and sub-headings must be translated into {_lang_name}, not copied from the prompt.
Repeat: Write everything in {_lang_name} only.""" if _lang_code != "ZH" else ""

        _lbl = _NAV_LABELS.get(_lang_code, _NAV_LABELS["EN"])

        # ------------------------------------------------------------------ #
        # 多语言兜底词表 (模块级常量引用)
        # ------------------------------------------------------------------ #
        _unknown = _UNKNOWN.get(_lang_code, _UNKNOWN["EN"])
        _fallback_msg = _FALLBACK_MSG.get(_lang_code, _FALLBACK_MSG["EN"])

        def _fmt_codes(codes, descs, snames):
            parts = []
            for c in codes:
                line = c
                if descs.get(c): line += f"({descs[c]})"
                if snames.get(c): line += f" [{snames[c]}]"
                parts.append(line)
            return ", ".join(parts)

        history_info = _fmt_codes(history_codes, history_descs, system_names) if history_codes else ""
        is_multi = len(active_codes) > 1
        _history_line = f" | History DTCs: {history_info}" if history_info else ""

        # ================================================================ #
        # SSE 流式生成器 (Optimization 1: 按章节并行 LLM + 逐个推送)
        # ================================================================ #
        async def _json_stream_generate():
            llm_url = f"{LLM_API_URL}/chat/completions"
            llm_headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}

            # Optimization 5: 共享 httpx client
            client = app.state.http_client

            # --- SSE 辅助 ---
            def _sse(event_type: str, data: dict = None) -> str:
                payload = {"event": event_type}
                if data:
                    payload.update(data)
                return f"data: {_json.dumps(payload, ensure_ascii=False)}\n\n"

            # --- LLM 调用 ---
            async def _call_llm(messages, max_tokens=800, temperature=0.3):
                payload = {"model": INTENT_MODEL, "messages": messages,
                           "max_tokens": max_tokens, "temperature": temperature, "stream": False}
                for attempt in range(4):
                    try:
                        resp = await client.post(llm_url, headers=llm_headers, json=payload)
                        if resp.status_code == 429:
                            wait = 2 ** attempt
                            logger.warning(f"LLM 429 限速，第 {attempt+1} 次重试，等待 {wait}s")
                            await asyncio.sleep(wait)
                            continue
                        resp.raise_for_status()
                        result = resp.json()["choices"][0]["message"]["content"].strip()
                        if not result:
                            logger.warning(f"LLM 返回空内容，第 {attempt+1} 次重试")
                            await asyncio.sleep(1)
                            continue
                        return result
                    except Exception as e:
                        wait = 2 ** attempt
                        logger.warning(f"LLM 调用失败 (attempt {attempt+1}): {e}，等待 {wait}s")
                        if attempt == 3:
                            return ""
                        await asyncio.sleep(wait)
                return ""

            # --- Markdown 清理 (Optimization 6: 使用模块级 _re) ---
            def _strip_md(text: str) -> str:
                text = _re.sub(r'```[\w]*\n?', '', text or "")
                text = _re.sub(r'\*\*(.+?)\*\*', r'\1', text)
                text = _re.sub(r'\*(.+?)\*', r'\1', text)
                text = _re.sub(r'#{1,6}\s+', '', text)
                text = _re.sub(r'^\s*[-*]\s+', '', text, flags=_re.MULTILINE)
                return text.strip()

            # --- 多脚本语言一致性检测 ---
            _SCRIPT_FOREIGN = {
                "cjk":      _re.compile(r'[㐀-䶿一-鿿가-힯]'),
                "cyrillic": _re.compile(r'[Ѐ-ӿ]'),
                "greek":    _re.compile(r'[Ͱ-Ͽ]'),
                "arabic":   _re.compile(r'[؀-ۿ]'),
                "hebrew":   _re.compile(r'[֐-׿]'),
            }
            _LATIN_TARGETS = {"EN", "DE", "ES", "FR", "NL", "IT", "PT", "CS", "DA", "FI", "HU", "NO", "PL", "SV"}
            _CYRILLIC_TARGETS = {"RU"}
            _SCRIPT_LABEL = {
                "cjk":      {"EN": "Chinese",  "DE": "Chinesisch",  "ES": "chino",      "FR": "chinois",    "RU": "китайский"},
                "cyrillic": {"EN": "Cyrillic", "DE": "Kyrillisch",  "ES": "cirílico",   "FR": "cyrillique", "RU": "кириллица"},
                "greek":    {"EN": "Greek",    "DE": "Griechisch",  "ES": "griego",     "FR": "grec",       "RU": "греческий"},
                "arabic":   {"EN": "Arabic",   "DE": "Arabisch",    "ES": "árabe",      "FR": "arabe",      "RU": "арабица"},
                "hebrew":   {"EN": "Hebrew",   "DE": "Hebräisch",   "ES": "hebreo",     "FR": "hébreu",     "RU": "иврит"},
            }

            def _foreign_scripts_in(text: str, target: str) -> list[str]:
                if not text:
                    return []
                if target in _LATIN_TARGETS:
                    return [k for k, pat in _SCRIPT_FOREIGN.items() if pat.search(text)]
                if target in _CYRILLIC_TARGETS:
                    return [k for k in ("cjk", "greek", "arabic", "hebrew") if _SCRIPT_FOREIGN[k].search(text)]
                return []

            async def _ensure_target_language(text: str, max_tokens=1200) -> str:
                text = (text or "").strip()
                if not text or _lang_code == "ZH":
                    return text
                foreign = _foreign_scripts_in(text, _lang_code)
                if not foreign:
                    return text
                labels = [_SCRIPT_LABEL[k].get(_lang_code, _SCRIPT_LABEL[k]["EN"]) for k in foreign]
                script_desc = ", ".join(labels)
                system_prompt = (
                    f"The following text contains characters from non-{_lang_name} scripts: {script_desc}. "
                    f"Translate all such content into {_lang_name}. "
                    f"Keep alphanumeric codes (e.g. C0051, P0300-96), URLs, OEM part numbers, and numbers unchanged. "
                    f"Output only the corrected text in {_lang_name}."
                )
                return await _call_llm([
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": text},
                ], max_tokens=max_tokens, temperature=0) or text

            # --- 维修关键词 ---
            _repair_word = {
                "ZH": "维修", "EN": "repair", "DE": "Reparatur", "ES": "reparación",
                "FR": "réparation", "NL": "reparatie", "IT": "riparazione",
                "PT": "reparo", "RU": "ремонт", "CS": "oprava", "DA": "reparation",
                "FI": "korjaus", "HU": "javítás", "NO": "reparasjon",
                "PL": "naprawa", "SV": "reparation",
            }.get(_lang_code, "repair")

            # --- 公共 prompt 片段 ---
            _fmt_req = "格式要求：纯文本散文，禁止 markdown（**、##、-、*）。段落间用 \\n\\n 分隔。"
            _search_rules = """【搜索结果使用规则 — 内部指令,不要在输出中回显或作为独立区段】
- 搜索数据中的具体数值（OEM件号、价格、力矩值）应被优先采用，不要用通用知识覆盖。
- 若搜索结果与你的专业判断存在冲突，以专业判断为准，并在相应输出中注明差异。
- 若配件搜索无结果，OEM件号标注为"建议向经销商确认"，价格标注为"建议向经销商确认"。
- 若力矩搜索无结果，力矩值标注为"建议参考原厂维修手册"。
- 搜索来源的 URL 不允许出现在面向用户的最终输出中，仅作为内部参考。"""

            # ================================================================ #
            # 公共章节生成函数 (单码/多码共用)
            # ================================================================ #
            async def _gen_section(sec, user_content):
                try:
                    async with _LLM_SEMAPHORE:
                        raw = await _call_llm(
                            [{"role": "system", "content": sec["prompt"]},
                             {"role": "user", "content": user_content}],
                            max_tokens=sec["max_tokens"]
                        )
                    content = _strip_md(raw)
                    content = await _ensure_target_language(content) or _fallback_msg
                except Exception as e:
                    logger.warning(f"Section {sec['id']} failed: {e}")
                    content = _fallback_msg
                return sec["id"], sec["title"], sec["type"], content

            # ================================================================ #
            # 单码分支
            # ================================================================ #
            if not is_multi:
                code = active_codes[0]
                desc_raw = active_descs.get(code, "")
                _supp_raw = active_supps.get(code, "")
                _status_raw = active_status.get(code, "Active")

                # 车辆 + DTC 上下文 (结构化 key:value)
                _ctx = f"""车辆信息:
brand: {brand or _unknown}
vin: {veh.get('vin') or _unknown}
model: {veh.get('model') or _unknown}
year: {veh.get('year') or _unknown}
chassis: {veh.get('chassis') or _unknown}
manufacture_no: {veh.get('manufacture_no') or _unknown}
config: {veh.get('config') or _unknown}
market_region: {veh.get('market_region') or _unknown}
production_region: {veh.get('production_region') or _unknown}
engine_model: {veh.get('engine_model') or _unknown}
engine_displacement: {veh.get('engine') or _unknown}
transmission: {veh.get('transmission') or _unknown}
steering: {veh.get('steering') or _unknown}
fuel_type: {veh.get('fuel_type') or _unknown}
power_type: {veh.get('power_type') or _unknown}
mileage: {veh.get('mileage') or _unknown}
tire_pressure_fl: {veh.get('tire_pressure_fl') or _unknown}
tire_pressure_fr: {veh.get('tire_pressure_fr') or _unknown}
tire_pressure_rl: {veh.get('tire_pressure_rl') or _unknown}
tire_pressure_rr: {veh.get('tire_pressure_rr') or _unknown}
maintenance_oil_date: {veh.get('maintenance_oil_date') or _unknown}
maintenance_oil_mileage: {veh.get('maintenance_oil_mileage') or _unknown}
maintenance_oil_remaining_days: {veh.get('maintenance_oil_remaining_days') or _unknown}
maintenance_oil_remaining_mileage: {veh.get('maintenance_oil_remaining_mileage') or _unknown}

系统信息: {system_names.get(code, "")}
故障码编码: {code}
故障码内容: {desc_raw}
故障码补充: {_supp_raw}
故障码状态: {_status_raw}
冻结帧: 暂无{_history_line}"""

                # --- 联网搜索 (4 路并行) ---
                _tavily_market = market_for(_lang_code)
                _engine_token = ' '.join(p for p in [veh.get('engine_model') or '', veh.get('engine') or ''] if p).strip()
                _vehicle_short = f"{veh.get('year') or ''} {veh.get('make') or ''} {veh.get('model') or ''} {_engine_token}".strip()
                _queries_single = {
                    "parts":   {"type": "web", "q": f"{_vehicle_short} {code} {desc_raw} OEM part number price".strip(), "count": 5, "market": _tavily_market},
                    "torque":  {"type": "web", "q": f"{_vehicle_short} {code} torque specification Nm".strip(), "count": 5, "market": _tavily_market},
                    "circuit": {"type": "web", "q": f"{_vehicle_short} {code} {desc_raw} wiring diagram schematic".strip(), "count": 5, "market": _tavily_market},
                }
                _tavily_client = TavilySearchClient(timeout=5.0)
                _search_results = await _tavily_client.parallel_search(_queries_single, client=client) \
                    if _tavily_client.enabled else {"parts": [], "torque": [], "circuit": []}
                _search_block = format_for_prompt(_search_results, lang=_lang_code)
                _search_suffix = f"\n\n{_search_block}\n\n{_search_rules}" if _search_block else f"\n\n{_search_rules}"

                # --- 立即推送 header ---
                _status_display = _STATUS_DISPLAY.get(_status_raw, {}).get(_lang_code, _status_raw)
                yield _sse("header", {
                    "dtc_header": {
                        k: v for k, v in {
                            "system": system_names.get(code, ""),
                            "code": code,
                            "content": desc_raw,
                            "supplement": _supp_raw,
                            "status": _status_display,
                        }.items() if v not in ("", None)
                    },
                    "navigation": [
                        {"id": "fault_analysis",  "label": _lbl["fault_analysis"]},
                        {"id": "fault_confirm",   "label": _lbl["fault_confirm"]},
                        {"id": "repair_advice",   "label": _lbl["repair_advice"]},
                        {"id": "repair_steps",    "label": _lbl["repair_steps"]},
                        {"id": "parts_info",      "label": _lbl["parts_info"]},
                        {"id": "circuit_diagram", "label": _lbl["circuit_diagram"]},
                        {"id": "videos",          "label": _lbl["videos"]},
                    ],
                })

                # --- 章节定义 (每个章节独立 prompt) ---
                _role = f"""{_lang_instruction}

你是一名持有 ASE Master Technician 认证的汽车维修技师，拥有 20 年欧美日韩主流品牌 OBD-II 故障诊断经验。你的回答服务对象是一线维修技师，要求内容精准、可直接执行。
所有判断必须基于提供的故障码和车辆信息，避免泛泛而谈。
数值必须带单位，无法确认的数据必须明确标注"建议参考原厂维修手册"，禁止编造。"""

                _sections_single = [
                    {
                        "id": "fault_analysis", "title": _lbl["fault_analysis"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role}

{_ctx}

{_fmt_req}

根据以上故障码和车辆信息，对该故障进行专业分析：

1.故障现象
从驾驶员感知角度描述实际驾驶中的具体表现，包括抖动、异响、加速无力、仪表盘警示等，区分怠速和行驶状态下的不同表现。

2.可能原因
按该故障码在此类车型上的实际发生概率从高到低排列，每条原因说明其产生机理及与故障码的关联，不少于4条。

3.影响评估
说明对动力性能、燃油经济性、排放及催化转化器寿命的具体影响，特别说明长期忽视的后果。

4.紧急程度判断
综合故障状态和损坏风险，给出是否可继续行驶的明确建议及依据。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix}""",
                    },
                    {
                        "id": "fault_confirm", "title": _lbl["fault_confirm"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role}

{_ctx}

{_fmt_req}

根据以上信息，制定该故障的确认方案：

1.真实性判断
根据故障状态判断是偶发干扰还是真实故障，说明判断依据和可能触发误报的条件。

2.驾驶循环确认方案
给出具体行驶确认条件：发动机启动状态、水温要求、行驶速度和负载区间、所需时长、判断标准。

3.实时数据监控
列出需重点观察的参数，每项包含：参数名称、正常范围数值、异常判断阈值、异常时指向的故障方向。

4.同类故障码区分
列出容易混淆的相关故障码，说明如何通过数据和症状区分。

5.所需诊断工具
按重要程度列出必须工具和辅助工具。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix}""",
                    },
                    {
                        "id": "repair_advice", "title": _lbl["repair_advice"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role}

{_ctx}

{_fmt_req}

按"先检查后更换、先简单后复杂、先便宜后昂贵"原则，提供维修建议：

1.维修优先级排序
逐条列出建议操作，每条包含：具体操作内容、选择该优先级的理由、是否可车主自行操作、零件费和工时费估算区间、执行该操作后解决问题的概率估计。

2.分步诊断路径
多个可能原因时给出逻辑排查顺序，说明每步检查后如何根据结果决定下一步。

3.不建议的操作
明确指出未经确认前不应直接更换的零件和容易误导的错误做法。

4.连带检查建议
结合里程和故障特点，建议同步检查的其他项目。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix}""",
                    },
                    {
                        "id": "repair_steps", "title": _lbl["repair_steps"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role}

{_ctx}

{_fmt_req}

提供以下内容，步骤类内容使用数字编号，安全警告单独置顶：

安全警告
执行前必须遵守的安全事项，人身安全和车辆保护两类，按风险从高到低排列，不可省略。

所需工具和耗材
区分必须工具（含规格）和推荐工具，列出耗材及用量。

详细操作步骤
每步包含：具体操作描述、使用工具和作用位置、力矩值（无法确认时注明"建议参考原厂维修手册"）、完成后的检验标准、发现异常时的处理指引。

完工验证
清码方式、验证驾驶循环、最终确认标准。

车型专属注意事项
该车型的特殊要求或常见问题。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix}""",
                    },
                    {
                        "id": "parts_info", "title": _lbl["parts_info"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role}

{_ctx}

{_fmt_req}

对每个相关配件提供：

1.配件规格
准确技术规格，型号、参数、等级要求，以及该车型的专用规格限制。

2.原厂件信息
OEM件号（无法确认注明"建议向4S店确认"）及价格区间。

3.优质售后品牌
推荐2个主流售后品牌的具体型号，说明与原厂件的差异和适用场景。

4.数量和更换建议
本次所需数量及是否建议同时更换相关件。

5.采购提示
常见假冒问题和识别正品的方法。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix}""",
                    },
                ]

                # 并行生成所有章节, 按定义顺序逐个推送
                _single_user = f"DTC: {code}，故障状态: {_status_raw}"
                _tasks = [asyncio.create_task(_gen_section(s, _single_user)) for s in _sections_single]
                for task in _tasks:
                    sid, title, stype, content = await task
                    yield _sse("section", {"id": sid, "title": title, "type": stype, "content": content})

                # 电路图 + 视频 (无需 LLM)
                _circuit_items = [
                    {
                        "media_type": "image",
                        "title": (it.get("title") or "").strip(),
                        "description": (it.get("content") or "").strip(),
                        "url": (it.get("url") or "").strip(),
                    }
                    for it in (_search_results.get("circuit") or [])
                    if (it.get("url") or "").strip()
                ]
                yield _sse("section", {"id": "circuit_diagram", "title": _lbl["circuit_diagram"], "type": "media", "items": _circuit_items})
                yield _sse("section", {"id": "videos", "title": _lbl["videos"], "type": "media",
                             "items": video_items_from_results(_search_results, fallback_query=f"{vehicle_info} {code} {_repair_word}")})

            # ================================================================ #
            # 多码分支
            # ================================================================ #
            else:
                # 构造故障码列表字符串
                _dtc_list_parts = []
                for c in active_codes:
                    _desc = active_descs.get(c, "")
                    _sys  = system_names.get(c, "")
                    _dtc_list_parts.append(f"{c} {_desc} / {_sys} 当前" if _desc or _sys else c)
                for c in history_codes:
                    _desc = history_descs.get(c, "")
                    _sys  = system_names.get(c, "")
                    _dtc_list_parts.append(f"{c} {_desc} / {_sys} 历史" if _desc or _sys else f"{c} 历史")
                _dtc_list_str = "；".join(_dtc_list_parts)

                # 车辆上下文
                _engine_model_m = veh.get('engine_model') or ''
                _engine_disp_m  = veh.get('engine') or ''
                _engine_token_m = ' '.join(p for p in [_engine_model_m, _engine_disp_m] if p).strip()

                _ctx_m = f"""车辆信息:
brand: {brand or _unknown}
vin: {veh.get('vin') or _unknown}
model: {veh.get('model') or _unknown}
year: {veh.get('year') or _unknown}
chassis: {veh.get('chassis') or _unknown}
manufacture_no: {veh.get('manufacture_no') or _unknown}
config: {veh.get('config') or _unknown}
market_region: {veh.get('market_region') or _unknown}
production_region: {veh.get('production_region') or _unknown}
engine_model: {_engine_model_m or _unknown}
engine_displacement: {_engine_disp_m or _unknown}
transmission: {veh.get('transmission') or _unknown}
steering: {veh.get('steering') or _unknown}
fuel_type: {veh.get('fuel_type') or _unknown}
power_type: {veh.get('power_type') or _unknown}
mileage: {veh.get('mileage') or _unknown}
tire_pressure_fl: {veh.get('tire_pressure_fl') or _unknown}
tire_pressure_fr: {veh.get('tire_pressure_fr') or _unknown}
tire_pressure_rl: {veh.get('tire_pressure_rl') or _unknown}
tire_pressure_rr: {veh.get('tire_pressure_rr') or _unknown}
maintenance_oil_date: {veh.get('maintenance_oil_date') or _unknown}
maintenance_oil_mileage: {veh.get('maintenance_oil_mileage') or _unknown}
maintenance_oil_remaining_days: {veh.get('maintenance_oil_remaining_days') or _unknown}
maintenance_oil_remaining_mileage: {veh.get('maintenance_oil_remaining_mileage') or _unknown}

故障码列表：{_dtc_list_str}"""

                # Optimization 4: 合并配件查询 (N 次 → 1 次)
                _tavily_market_m = market_for(_lang_code)
                _vehicle_short_m = f"{veh.get('year') or ''} {veh.get('make') or ''} {veh.get('model') or ''} {_engine_token_m}".strip()
                _main_code = active_codes[0]
                _main_desc = active_descs.get(_main_code, "")
                _all_codes_str = " ".join(active_codes)

                _tavily_client_m = TavilySearchClient(timeout=5.0)
                _multi_queries = {
                    "parts": {"type": "web", "count": 8, "market": _tavily_market_m,
                              "q": f"{_vehicle_short_m} {_all_codes_str} OEM part number price".strip()},
                    "torque": {"type": "web", "count": 5, "market": _tavily_market_m,
                               "q": f"{_vehicle_short_m} {_main_code} {_main_desc} torque specification Nm".strip()},
                }

                if _tavily_client_m.enabled:
                    _search_results_m = await _tavily_client_m.parallel_search(_multi_queries, client=client)
                else:
                    _search_results_m = {"parts": [], "torque": []}

                _search_block_m = format_for_prompt(_search_results_m, lang=_lang_code)
                _search_suffix_m = f"\n\n{_search_block_m}\n\n{_search_rules}" if _search_block_m else f"\n\n{_search_rules}"

                # --- 立即推送 header ---
                _ml = _lbl  # 多码与单码共用 _NAV_LABELS

                yield _sse("header", {
                    "dtc_header": {
                        k: v for k, v in {
                            "brand": brand,
                            "vin": veh.get("vin") or "",
                            "model": veh.get("model") or "",
                            "year": str(veh.get("year") or ""),
                            "chassis": veh.get("chassis") or "",
                            "manufacture_no": veh.get("manufacture_no") or "",
                            "config": veh.get("config") or "",
                            "market_region": veh.get("market_region") or "",
                            "production_region": veh.get("production_region") or "",
                            "engine_model": _engine_model_m,
                            "engine_displacement": _engine_disp_m,
                            "transmission": veh.get("transmission") or "",
                            "steering": veh.get("steering") or "",
                            "fuel_type": veh.get("fuel_type") or "",
                            "power_type": veh.get("power_type") or "",
                            "mileage": veh.get("mileage") or _unknown,
                            "tire_pressure_fl": veh.get("tire_pressure_fl") or _unknown,
                            "tire_pressure_fr": veh.get("tire_pressure_fr") or _unknown,
                            "tire_pressure_rl": veh.get("tire_pressure_rl") or _unknown,
                            "tire_pressure_rr": veh.get("tire_pressure_rr") or _unknown,
                            "maintenance_oil_date": veh.get("maintenance_oil_date") or _unknown,
                            "maintenance_oil_mileage": veh.get("maintenance_oil_mileage") or _unknown,
                            "maintenance_oil_remaining_days": veh.get("maintenance_oil_remaining_days") or _unknown,
                            "maintenance_oil_remaining_mileage": veh.get("maintenance_oil_remaining_mileage") or _unknown,
                        }.items() if v not in ("", None)
                    },
                    "navigation": [
                        {"id": "system_fault_analysis", "label": _ml["system_fault_analysis"]},
                        {"id": "repair_advice",         "label": _ml["repair_advice"]},
                        {"id": "maintenance_advice",    "label": _ml["maintenance_advice"]},
                    ],
                })

                # --- 多码章节定义 (3 个并行) ---
                _role_m = f"""{_lang_instruction}

你是一名持有 ASE Master Technician 认证的汽车维修技师，拥有 20 年欧美日韩主流品牌 OBD-II 故障诊断经验，擅长多系统故障的关联分析和综合诊断。

当同时存在多个故障码时，你必须：
识别故障码之间的因果关系，避免把症状码误当根源码处理；按系统分组分析，评估各系统故障的相互影响；综合车辆里程、保养状态、胎压等实车数据，给出整体健康评估。

所有判断基于提供的故障码和车辆信息，数值必须带单位，无法确认的数据明确标注"建议参考原厂维修手册"，禁止编造。"""

                _sections_multi = [
                    {
                        "id": "system_fault_analysis", "title": _ml["system_fault_analysis"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

根据以上车辆信息和全部故障码，进行多码综合分析：

1.各系统故障概述
以系统为单位逐一说明，每个系统包含：该系统涉及哪些故障码、该系统当前的故障状态和严重程度、该系统故障对整车的具体影响。

2.故障码关联分析
识别多个故障码之间是否存在因果或关联关系，例如：哪些是根源码，哪些可能是派生的症状码；跨系统故障之间是否相互影响（如发动机失火引发变速箱保护策略）；哪些故障码在解决主要问题后可能会自动消除。

3.整车故障严重程度
综合所有故障码，给出整车当前状态的总体评估，以及是否可以继续正常行驶的明确建议和依据。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_search_suffix_m}""",
                    },
                    {
                        "id": "repair_advice", "title": _ml["repair_advice"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

根据系统故障分析结果，给出整车维修建议：

1.维修优先级排序
综合考虑所有故障码，按"根源问题优先、安全隐患优先"原则排序，每条维修项目包含：具体操作内容和涉及的故障码、优先处理的理由（是否为根源、是否影响行车安全）、该维修项目完成后预期消除的故障码、费用估算区间（零件费 + 工时费）。

2.维修依赖关系说明
如果某些维修项目必须按特定顺序执行，明确说明先后依赖关系及原因，避免技师颠倒顺序导致误判。

3.整车维修费用总估算
汇总所有维修项目的费用区间，区分必须处理项和建议处理项。

4.行驶安全建议
根据当前所有故障的综合影响，明确说明车辆当前状态下是否适合继续行驶、可行驶的距离或时间上限，以及行驶时的注意事项。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_search_suffix_m}""",
                    },
                    {
                        "id": "maintenance_advice", "title": _ml["maintenance_advice"], "type": "text", "max_tokens": 800,
                        "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

根据以上车辆实际数据，给出综合保养建议：

1.机油保养
根据剩余时间和里程判断保养紧迫程度，结合本次进厂维修，建议是否一并完成，说明拖延保养对当前故障车况的额外风险。

2.胎压检查
对比四轮胎压数值，判断是否存在异常偏差，说明当前胎压状态对行驶安全和轮胎寿命的影响，给出充气或进一步检查的建议。

3.基于里程的保养项目
根据当前里程，列出该里程区间通常需要检查或更换的保养项目，包括但不限于：空调滤芯、空气滤清器、刹车液、冷却液、火花塞、刹车片磨损，每项说明推荐更换里程和当前是否到期。

4.结合维修的保养时机建议
考虑到车辆此次已进厂维修，建议哪些保养项目可以同步完成以节省工时费，给出组合建议和综合节省估算。

【输出要求】每个章节不超过3句话，全文400字以内，必须有完整结尾，不得截断。{_lang_final}{_search_suffix_m}""",
                    },
                ]

                # 并行生成 3 个章节, 按定义顺序逐个推送
                _multi_user = f"故障码列表：{_dtc_list_str}"
                _tasks_m = [asyncio.create_task(_gen_section(s, _multi_user)) for s in _sections_multi]
                for task in _tasks_m:
                    sid, title, stype, content = await task
                    yield _sse("section", {"id": sid, "title": title, "type": stype, "content": content})

            # --- Done ---
            elapsed_ms = int((time.time() - start_time) * 1000)
            yield _sse("done", {"elapsed_ms": elapsed_ms})

        return StreamingResponse(_json_stream_generate(), media_type="text/event-stream")

    app.mount("/static", StaticFiles(directory=str(static_dir), html=True), name="static")

    logger.info(f"启动汽车维修助手服务，端口 6006")
    uvicorn.run(app, host="0.0.0.0", port=6006)


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #

def main():
    ap = argparse.ArgumentParser(description="汽车维修助手 API 服务")
    ap.add_argument("--mode", required=True, choices=["serve"])
    args = ap.parse_args()

    if args.mode == "serve":
        _run_serve(args)


if __name__ == "__main__":
    main()
