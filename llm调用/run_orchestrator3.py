#!/usr/bin/env python3
"""
run_orchestrator3.py — 汽车维修助手 API 服务 (多 worker 版)

FastAPI app 定义在模块级，支持 uvicorn 多 worker 多核并发：

  uvicorn run_orchestrator3:app --host 0.0.0.0 --port 6006 --workers 40

多 worker 说明：
  - 每个 worker 进程独立拥有自己的 httpx.AsyncClient (lifespan 创建)
  - _LLM_SEMAPHORE 是进程级的，N workers 各自独立，总并发上限 = N × 当前值
  - 无跨进程共享状态，无需额外同步
"""

import asyncio
import json as _json
import logging
import re as _re
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ---------------------------------------------------------------------------
# 项目路径 & 配置加载
# ---------------------------------------------------------------------------
_THIS_DIR = Path(__file__).resolve().parent
_PROJECT_ROOT = _THIS_DIR.parent
# llm调用/ 目录 + 项目根目录 均加入 sys.path，确保 shared.* 和本地模块可解析
sys.path.insert(0, str(_THIS_DIR))
sys.path.insert(0, str(_PROJECT_ROOT))

from shared.api_config import LLM_API_URL, LLM_API_KEY, INTENT_MODEL, TAVILY_API_KEY

from shared.tavily_search import (
    TavilySearchClient,
    market_for,
    format_for_prompt,
    video_items_from_results,
)

# ---------------------------------------------------------------------------
# 兼容旧名：run_orchestrator.py 中用 _ROOT，这里统一指向同一目录
# ---------------------------------------------------------------------------
_ROOT = _THIS_DIR

# ---------------------------------------------------------------------------
# 多语言常量 (16 种语言)
# ---------------------------------------------------------------------------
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

# 无法确认数据时的 fallback 短语 (替代 prompt 中硬编码的英文字面量)
_REFER_MANUAL = {
    "ZH": "建议参考原厂维修手册",
    "EN": "refer to factory service manual",
    "DE": "siehe Werkstatthandbuch",
    "ES": "consulte el manual de servicio de fábrica",
    "FR": "se référer au manuel d'atelier",
    "NL": "raadpleeg de fabrieksservicehandleiding",
    "IT": "fare riferimento al manuale di officina",
    "PT": "consulte o manual de serviço de fábrica",
    "RU": "см. руководство по ремонту",
    "CS": "viz servisní příručka výrobce",
    "DA": "se fabrikantens servicehåndbog",
    "FI": "ks. tehtaan huoltokäsikirja",
    "HU": "lásd a gyári szervizkézikönyvet",
    "NO": "se fabrikkens servicehåndbok",
    "PL": "patrz instrukcja serwisowa producenta",
    "SV": "se fabrikantens servicehandbok",
}

# 配件信息无法确认时的 fallback 短语
_CONFIRM_DEALER = {
    "ZH": "建议向经销商确认",
    "EN": "confirm with dealership",
    "DE": "beim Händler bestätigen",
    "ES": "confirmar con el concesionario",
    "FR": "confirmer auprès du concessionnaire",
    "NL": "bevestig bij de dealer",
    "IT": "confermare presso il concessionario",
    "PT": "confirmar com o concessionário",
    "RU": "уточните у дилера",
    "CS": "potvrďte u prodejce",
    "DA": "bekræft hos forhandleren",
    "FI": "varmista jälleenmyyjältä",
    "HU": "erősítse meg a kereskedőnél",
    "NO": "bekreft hos forhandler",
    "PL": "potwierdź u dealera",
    "SV": "bekräfta hos återförsäljaren",
}

# ---------------------------------------------------------------------------
# repair_steps 子标题 (16 种语言) — 防止 LLM 照搬 prompt 中的英文标题
# ---------------------------------------------------------------------------
_REPAIR_STEPS_SUBTITLES = {
    "safety_warning": {
        "ZH": "安全警告", "EN": "Safety Warning",
        "DE": "Sicherheitshinweis", "ES": "Advertencia de seguridad",
        "FR": "Avertissement de sécurité", "NL": "Veiligheidswaarschuwing",
        "IT": "Avvertenza di sicurezza", "PT": "Aviso de segurança",
        "RU": "Предупреждение по технике безопасности", "CS": "Bezpečnostní upozornění",
        "DA": "Sikkerhedsadvarsel", "FI": "Turvallisuusvaroitus",
        "HU": "Biztonsági figyelmeztetés", "NO": "Sikkerhetsadvarsel",
        "PL": "Ostrzeżenie o bezpieczeństwie", "SV": "Säkerhetsvarning",
    },
    "tools_consumables": {
        "ZH": "所需工具和耗材", "EN": "Required Tools and Consumables",
        "DE": "Benötigte Werkzeuge und Verbrauchsmaterialien", "ES": "Herramientas y consumibles necesarios",
        "FR": "Outils et consommables requis", "NL": "Benodigde gereedschappen en verbruiksartikelen",
        "IT": "Utensili e materiali di consumo necessari", "PT": "Ferramentas e consumíveis necessários",
        "RU": "Необходимые инструменты и расходные материалы", "CS": "Potřebné nástroje a spotřební materiál",
        "DA": "Nødvendige værktøjer og forbrugsmaterialer", "FI": "Tarvittavat työkalut ja kulutustarvikkeet",
        "HU": "Szükséges szerszámok és fogyóanyagok", "NO": "Nødvendige verktøy og forbruksmateriell",
        "PL": "Wymagane narzędzia i materiały eksploatacyjne", "SV": "Nödvändiga verktyg och förbrukningsmaterial",
    },
    "operation_steps": {
        "ZH": "详细操作步骤", "EN": "Detailed Operation Steps",
        "DE": "Detaillierte Arbeitsschritte", "ES": "Pasos detallados de la operación",
        "FR": "Étapes détaillées de l'opération", "NL": "Gedetailleerde werkwijze",
        "IT": "Procedura operativa dettagliata", "PT": "Etapas detalhadas da operação",
        "RU": "Подробные шаги выполнения", "CS": "Podrobné kroky postupu",
        "DA": "Detaljerede arbejdstrin", "FI": "Yksityiskohtaiset työvaiheet",
        "HU": "Részletes műveleti lépések", "NO": "Detaljerte arbeidstrinn",
        "PL": "Szczegółowe kroki operacyjne", "SV": "Detaljerade arbetssteg",
    },
    "completion_verification": {
        "ZH": "完工验证", "EN": "Completion Verification",
        "DE": "Abschlussüberprüfung", "ES": "Verificación de finalización",
        "FR": "Vérification de fin de travail", "NL": "Afrondingsverificatie",
        "IT": "Verifica del completamento", "PT": "Verificação de conclusão",
        "RU": "Проверка завершения", "CS": "Ověření dokončení",
        "DA": "Afslutningsverifikation", "FI": "Työn valmistumisen varmistaminen",
        "HU": "Elkészülés ellenőrzése", "NO": "Fullføringssverifisering",
        "PL": "Weryfikacja ukończenia", "SV": "Slutförandeverifiering",
    },
    "vehicle_notes": {
        "ZH": "车型专属注意事项", "EN": "Vehicle-Specific Notes",
        "DE": "Fahrzeugspezifische Hinweise", "ES": "Notas específicas del vehículo",
        "FR": "Remarques spécifiques au véhicule", "NL": "Voertuigspecifieke opmerkingen",
        "IT": "Note specifiche del veicolo", "PT": "Observações específicas do veículo",
        "RU": "Особые примечания для данного автомобиля", "CS": "Specifické poznámky k vozidlu",
        "DA": "Køretøjsspecifikke bemærkninger", "FI": "Ajoneuvokohtaiset huomautukset",
        "HU": "Járműspecifikus megjegyzések", "NO": "Kjøretøyspesifikke merknader",
        "PL": "Uwagi specyficzne dla pojazdu", "SV": "Fordonsspecifika anteckningar",
    },
}

# ---------------------------------------------------------------------------
# parts_info 子标题 (16 种语言)
# ---------------------------------------------------------------------------
_PARTS_INFO_SUBTITLES = {
    "part_specs": {
        "ZH": "配件规格", "EN": "Part Specifications",
        "DE": "Ersatzteilspezifikationen", "ES": "Especificaciones de la pieza",
        "FR": "Spécifications de la pièce", "NL": "Onderdeelspecificaties",
        "IT": "Specifiche del componente", "PT": "Especificações da peça",
        "RU": "Характеристики детали", "CS": "Specifikace dílu",
        "DA": "Delespecifikationer", "FI": "Osa tekniset tiedot",
        "HU": "Alkatrész specifikációk", "NO": "Delspesifikasjoner",
        "PL": "Specyfikacje części", "SV": "Delsspecifikationer",
    },
    "oem_info": {
        "ZH": "原厂件信息", "EN": "OEM Part Information",
        "DE": "Originalteilinformationen", "ES": "Información de la pieza original",
        "FR": "Informations sur la pièce d'origine", "NL": "OEM-onderdeelgegevens",
        "IT": "Informazioni sul ricambio originale", "PT": "Informações da peça original",
        "RU": "Информация об оригинальной детали", "CS": "Informace o originálním dílu",
        "DA": "Originaldeleinformation", "FI": "OEM-osan tiedot",
        "HU": "Gyári alkatrész információ", "NO": "Originaldelinformasjon",
        "PL": "Informacje o części OEM", "SV": "Originaldelsinformation",
    },
    "aftermarket": {
        "ZH": "优质售后品牌", "EN": "Quality Aftermarket Brands",
        "DE": "Hochwertige Aftermarket-Marken", "ES": "Marcas de recambios de calidad",
        "FR": "Marques de qualité aftermarket", "NL": "Kwaliteit aftermarket-merken",
        "IT": "Marchi aftermarket di qualità", "PT": "Marcas aftermarket de qualidade",
        "RU": "Качественные аналоги", "CS": "Kvalitní náhradní značky",
        "DA": "Kvalitets aftermarked-mærker", "FI": "Laadukkaat jälkimarkkinoiden tuotemerkit",
        "HU": "Minőségi utángyárt márkák", "NO": "Kvalitets aftermarked-merker",
        "PL": "Marki zamienników wysokiej jakości", "SV": "Kvalitets aftermarknadsmärken",
    },
    "quantity_replacement": {
        "ZH": "数量和更换建议", "EN": "Quantity and Replacement Recommendations",
        "DE": "Menge und Austauschempfehlungen", "ES": "Cantidad y recomendaciones de reemplazo",
        "FR": "Quantité et recommandations de remplacement", "NL": "Hoeveelheid en vervangingsaanbevelingen",
        "IT": "Quantità e raccomandazioni di sostituzione", "PT": "Quantidade e recomendações de substituição",
        "RU": "Количество и рекомендации по замене", "CS": "Množství a doporučení k výměně",
        "DA": "Antal og udskiftningsanbefalinger", "FI": "Määrä ja vaihtosuositukset",
        "HU": "Mennyiség és csereajánlások", "NO": "Antall og utskiftningsanbefalinger",
        "PL": "Ilość i zalecenia dotyczące wymiany", "SV": "Kvantitet och utbytesrekommendationer",
    },
    "purchasing_tips": {
        "ZH": "采购提示", "EN": "Purchasing Tips",
        "DE": "Kaufhinweise", "ES": "Consejos de compra",
        "FR": "Conseils d'achat", "NL": "Inkooptips",
        "IT": "Consigli per l'acquisto", "PT": "Dicas de compra",
        "RU": "Советы по закупке", "CS": "Tipy pro nákup",
        "DA": "Indkøbstips", "FI": "Ostovinkit",
        "HU": "Beszerzési tippek", "NO": "Innkjøpstips",
        "PL": "Wskazówki zakupowe", "SV": "Inköpstips",
    },
}

# ---------------------------------------------------------------------------
# fault_analysis 子标题 (16 种语言)
# ---------------------------------------------------------------------------
_FAULT_ANALYSIS_SUBTITLES = {
    "symptoms": {
        "ZH": "故障现象", "EN": "Symptoms",
        "DE": "Symptome", "ES": "Síntomas",
        "FR": "Symptômes", "NL": "Symptomen",
        "IT": "Sintomi", "PT": "Sintomas",
        "RU": "Симптомы", "CS": "Příznaky",
        "DA": "Symptomer", "FI": "Oireet",
        "HU": "Tünetek", "NO": "Symptomer",
        "PL": "Objawy", "SV": "Symtom",
    },
    "possible_causes": {
        "ZH": "可能原因", "EN": "Possible Causes",
        "DE": "Mögliche Ursachen", "ES": "Causas posibles",
        "FR": "Causes possibles", "NL": "Mogelijke oorzaken",
        "IT": "Cause possibili", "PT": "Causas possíveis",
        "RU": "Возможные причины", "CS": "Možné příčiny",
        "DA": "Mulige årsager", "FI": "Mahdolliset syyt",
        "HU": "Lehetséges okok", "NO": "Mulige årsaker",
        "PL": "Możliwe przyczyny", "SV": "Möjliga orsaker",
    },
    "impact_assessment": {
        "ZH": "影响评估", "EN": "Impact Assessment",
        "DE": "Auswirkungsanalyse", "ES": "Evaluación del impacto",
        "FR": "Évaluation de l'impact", "NL": "Impactbeoordeling",
        "IT": "Valutazione dell'impatto", "PT": "Avaliação do impacto",
        "RU": "Оценка влияния", "CS": "Posouzení dopadu",
        "DA": "Konsekvensvurdering", "FI": "Vaikutusten arviointi",
        "HU": "Hatáselemzés", "NO": "Konsekvensvurdering",
        "PL": "Ocena wpływu", "SV": "Konsekvensbedömning",
    },
    "urgency": {
        "ZH": "紧急程度判断", "EN": "Urgency Assessment",
        "DE": "Dringlichkeitseinschätzung", "ES": "Evaluación de urgencia",
        "FR": "Évaluation de l'urgence", "NL": "Urgentiebeoordeling",
        "IT": "Valutazione dell'urgenza", "PT": "Avaliação da urgência",
        "RU": "Оценка срочности", "CS": "Posouzení naléhavosti",
        "DA": "Hastighedsbedømmelse", "FI": "Kiireellisyyden arviointi",
        "HU": "Sürgősségi értékelés", "NO": "Hastighetsvurdering",
        "PL": "Ocena pilności", "SV": "Brådskighetsbedömning",
    },
}

# ---------------------------------------------------------------------------
# fault_confirm 子标题 (16 种语言)
# ---------------------------------------------------------------------------
_FAULT_CONFIRM_SUBTITLES = {
    "authenticity": {
        "ZH": "真实性判断", "EN": "Authenticity Judgment",
        "DE": "Echtheitsprüfung", "ES": "Juicio de autenticidad",
        "FR": "Jugement d'authenticité", "NL": "Echtheidsbeoordeling",
        "IT": "Giudizio di autenticità", "PT": "Julgamento de autenticidade",
        "RU": "Оценка достоверности", "CS": "Posouzení pravosti",
        "DA": "Ægthedsvurdering", "FI": "Aitousuden arviointi",
        "HU": "Hitelességi megítélés", "NO": "Ektehetsvurdering",
        "PL": "Ocena autentyczności", "SV": "Äkthetsbedömning",
    },
    "drive_cycle": {
        "ZH": "驾驶循环确认方案", "EN": "Drive Cycle Confirmation",
        "DE": "Fahrzyklusbestätigung", "ES": "Confirmación del ciclo de conducción",
        "FR": "Confirmation du cycle de conduite", "NL": "Rijcyclusbevestiging",
        "IT": "Conferma del ciclo di guida", "PT": "Confirmação do ciclo de condução",
        "RU": "Подтверждение ездового цикла", "CS": "Potvrzení jízdního cyklu",
        "DA": "Kørecyklusbekræftelse", "FI": "Ajokierron vahvistaminen",
        "HU": "Vezetési ciklus megerősítése", "NO": "Kjøresyklusbekreftelse",
        "PL": "Potwierdzenie cyklu jazdy", "SV": "Körcykelbekräftelse",
    },
    "realtime_monitoring": {
        "ZH": "实时数据监控", "EN": "Real-Time Data Monitoring",
        "DE": "Echtzeit-Datenüberwachung", "ES": "Monitoreo de datos en tiempo real",
        "FR": "Surveillance des données en temps réel", "NL": "Realtime gegevensbewaking",
        "IT": "Monitoraggio dati in tempo reale", "PT": "Monitoramento de dados em tempo real",
        "RU": "Мониторинг данных в реальном времени", "CS": "Sledování dat v reálném čase",
        "DA": "Realtidsdataovervågning", "FI": "Reaaliaikainen tietojen seuranta",
        "HU": "Valós idejű adatmonitorozás", "NO": "Sanntidsdataovervåking",
        "PL": "Monitorowanie danych w czasie rzeczywistym", "SV": "Realtidsdataövervakning",
    },
    "similar_dtcs": {
        "ZH": "同类故障码区分", "EN": "Similar DTC Differentiation",
        "DE": "Ähnliche Fehlcodes unterscheiden", "ES": "Diferenciación de DTC similares",
        "FR": "Différenciation des DTC similaires", "NL": "Vergelijkbare DTC-differentiatie",
        "IT": "Differenziazione DTC simili", "PT": "Diferenciação de DTC similares",
        "RU": "Отличие от похожих кодов", "CS": "Rozlišení podobných kódů DTC",
        "DA": "Lignende DTC-differentiering", "FI": "Samankaltaisten DTC-koodien erottelu",
        "HU": "Hasonló hibakódok megkülönböztetése", "NO": "Lignende DTC-differensiering",
        "PL": "Różnicowanie podobnych kodów DTC", "SV": "Liknande DTC-differentiering",
    },
    "diagnostic_tools": {
        "ZH": "所需诊断工具", "EN": "Required Diagnostic Tools",
        "DE": "Erforderliche Diagnosewerkzeuge", "ES": "Herramientas de diagnóstico necesarias",
        "FR": "Outils de diagnostic requis", "NL": "Vereiste diagnosetools",
        "IT": "Strumenti diagnostici necessari", "PT": "Ferramentas de diagnóstico necessárias",
        "RU": "Необходимые диагностические инструменты", "CS": "Potřebné diagnostické nástroje",
        "DA": "Nødvendige diagnostiske værktøjer", "FI": "Tarvittavat diagnostiikkatyökalut",
        "HU": "Szükséges diagnosztikai eszközök", "NO": "Nødvendige diagnostiske verktøy",
        "PL": "Wymagane narzędzia diagnostyczne", "SV": "Nödvändiga diagnostiska verktyg",
    },
}

# ---------------------------------------------------------------------------
# repair_advice 子标题 (16 种语言)
# ---------------------------------------------------------------------------
_REPAIR_ADVICE_SUBTITLES = {
    "priority_ranking": {
        "ZH": "维修优先级排序", "EN": "Repair Priority Ranking",
        "DE": "Reparaturpriorisierung", "ES": "Orden de prioridad de reparación",
        "FR": "Classement des priorités de réparation", "NL": "Reparatieprioritering",
        "IT": "Classificazione delle priorità di riparazione", "PT": "Classificação de prioridade de reparo",
        "RU": "Приоритет ремонта", "CS": "Pořadí priority opravy",
        "DA": "Reparationsprioritering", "FI": "Korjausjärjestyksen priorisointi",
        "HU": "Javítási prioritás sorrend", "NO": "Reparasjonsprioritering",
        "PL": "Kolejność priorytetów naprawy", "SV": "Reparationsprioritering",
    },
    "diagnostic_path": {
        "ZH": "分步诊断路径", "EN": "Step-by-Step Diagnostic Path",
        "DE": "Schrittweise Diagnose", "ES": "Ruta de diagnóstico paso a paso",
        "FR": "Parcours de diagnostic étape par étape", "NL": "Stapsgewijs diagnostisch pad",
        "IT": "Percorso diagnostico passo dopo passo", "PT": "Caminho de diagnóstico passo a passo",
        "RU": "Пошаговый путь диагностики", "CS": "Krok za krokem diagnostická cesta",
        "DA": "Trin-for-trin diagnostisk forløb", "FI": "Vaiheittainen diagnostiikkapolku",
        "HU": "Lépésről lépésre történő diagnosztikai út", "NO": "Steg-for-steg diagnostisk vei",
        "PL": "Krok po kroku ścieżka diagnostyczna", "SV": "Steg-för-steg diagnostisk väg",
    },
    "not_recommended": {
        "ZH": "不建议的操作", "EN": "Not Recommended Actions",
        "DE": "Nicht empfohlene Maßnahmen", "ES": "Acciones no recomendadas",
        "FR": "Actions non recommandées", "NL": "Niet-aanbevolen acties",
        "IT": "Azioni non consigliate", "PT": "Ações não recomendadas",
        "RU": "Нерекомендуемые действия", "CS": "Nedoporučené postupy",
        "DA": "Ikke-anbefalede handlinger", "FI": "Ei-suositellut toimenpiteet",
        "HU": "Nem ajánlott műveletek", "NO": "Ikke-anbefalte handlinger",
        "PL": "Czynności nie zalecane", "SV": "Ej rekommenderade åtgärder",
    },
    "associated_inspection": {
        "ZH": "连带检查建议", "EN": "Associated Inspection Recommendations",
        "DE": "Zugehörige Inspektionshinweise", "ES": "Recomendaciones de inspección asociada",
        "FR": "Recommandations d'inspection associée", "NL": "Gerelateerde inspectieaanbevelingen",
        "IT": "Raccomandazioni di ispezione associata", "PT": "Recomendações de inspeção associada",
        "RU": "Связанные рекомендации по проверке", "CS": "Související doporučení k prohlídce",
        "DA": "Tilknyttede inspektionsanbefalinger", "FI": "Liittyvät tarkastussuositukset",
        "HU": "Kapcsolódó ellenőrzési javaslatok", "NO": "Tilknyttede inspeksjonsanbefalinger",
        "PL": "Skojarzone zalecenia dotyczące przeglądu", "SV": "Tillhörande inspektionsrekommendationer",
    },
}

_LANG_MAP = {
    "EN": "English", "DE": "German", "ES": "Spanish", "FR": "French",
    "NL": "Dutch", "CS": "Czech", "DA": "Danish", "FI": "Finnish",
    "HU": "Hungarian", "IT": "Italian", "NO": "Norwegian", "PL": "Polish",
    "PT": "Portuguese", "RU": "Russian", "SV": "Swedish", "ZH": "Chinese",
}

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

_CTX_LABELS = {
    "ZH": {"vehicle_info": "车辆信息", "brand": "品牌", "vin": "VIN", "model": "车型",
            "year": "年份", "chassis": "底盘号", "manufacture_no": "生产编号", "config": "配置",
            "market_region": "销售地区", "production_region": "生产地区",
            "engine_model": "发动机型号", "engine_displacement": "发动机排量",
            "transmission": "变速箱", "steering": "转向", "fuel_type": "燃油类型",
            "power_type": "动力类型", "mileage": "里程",
            "tire_pressure_fl": "左前胎压", "tire_pressure_fr": "右前胎压",
            "tire_pressure_rl": "左后胎压", "tire_pressure_rr": "右后胎压",
            "maintenance_oil_date": "机油保养日期", "maintenance_oil_mileage": "机油保养里程",
            "maintenance_oil_remaining_days": "机油剩余天数", "maintenance_oil_remaining_mileage": "机油剩余里程",
            "system_info": "系统信息", "fault_code": "故障码编码", "fault_content": "故障码内容",
            "fault_supplement": "故障码补充", "fault_status": "故障码状态",
            "freeze_frame": "冻结帧", "none": "暂无",
            "fault_list": "故障码列表", "history_dtcs": "历史故障码"},
    "EN": {"vehicle_info": "Vehicle Info", "brand": "Brand", "vin": "VIN", "model": "Model",
            "year": "Year", "chassis": "Chassis", "manufacture_no": "Prod. No.", "config": "Config",
            "market_region": "Market Region", "production_region": "Prod. Region",
            "engine_model": "Engine Model", "engine_displacement": "Engine Disp.",
            "transmission": "Transmission", "steering": "Steering", "fuel_type": "Fuel Type",
            "power_type": "Power Type", "mileage": "Mileage",
            "tire_pressure_fl": "Tire FL", "tire_pressure_fr": "Tire FR",
            "tire_pressure_rl": "Tire RL", "tire_pressure_rr": "Tire RR",
            "maintenance_oil_date": "Oil Service Date", "maintenance_oil_mileage": "Oil Service Mileage",
            "maintenance_oil_remaining_days": "Oil Remain Days", "maintenance_oil_remaining_mileage": "Oil Remain Mileage",
            "system_info": "System", "fault_code": "DTC Code", "fault_content": "DTC Content",
            "fault_supplement": "DTC Supplement", "fault_status": "DTC Status",
            "freeze_frame": "Freeze Frame", "none": "N/A",
            "fault_list": "DTC List", "history_dtcs": "History DTCs"},
}
# 非 ZH/EN 的语言统一用 EN 的 label (LLM 能理解英文 key)
_CTX_LABELS.update({lang: _CTX_LABELS["EN"] for lang in
    _LANG_MAP if lang not in _CTX_LABELS})

# ---------------------------------------------------------------------------
# 多码章节子标题 (16 种语言)
# ---------------------------------------------------------------------------
_SYSTEM_FAULT_ANALYSIS_SUBTITLES = {
    "fault_overview": {
        "ZH": "各系统故障概述", "EN": "Fault Overview by System",
        "DE": "Fehlerübersicht nach System", "ES": "Resumen de fallos por sistema",
        "FR": "Aperçu des défauts par système", "NL": "Foutoverzicht per systeem",
        "IT": "Panoramica dei guasti per sistema", "PT": "Visão geral de falhas por sistema",
        "RU": "Обзор неисправностей по системам", "CS": "Přehled závad podle systému",
        "DA": "Fejloversigt pr. system", "FI": "Vikojen yleiskatsaus järjestelmittäin",
        "HU": "Hibaáttekintés rendszerenként", "NO": "Feiloversikt per system",
        "PL": "Przegląd usterek według systemu", "SV": "Felöversikt per system",
    },
    "dtc_correlation": {
        "ZH": "故障码关联分析", "EN": "DTC Correlation Analysis",
        "DE": "Fehlcode-Korrelationsanalyse", "ES": "Análisis de correlación de DTC",
        "FR": "Analyse de corrélation des DTC", "NL": "DTC-correlatieanalyse",
        "IT": "Analisi di correlazione DTC", "PT": "Análise de correlação de DTC",
        "RU": "Анализ корреляции кодов", "CS": "Analýza korelace kódů DTC",
        "DA": "DTC-korrelationsanalyse", "FI": "DTC-korrelaatioanalyysi",
        "HU": "Hibakód korrelációs elemzés", "NO": "DTC-korrelasjonsanalyse",
        "PL": "Analiza korelacji kodów DTC", "SV": "DTC-korrelationsanalys",
    },
    "overall_severity": {
        "ZH": "整车故障严重程度", "EN": "Overall Vehicle Fault Severity",
        "DE": "Gesamtfahrzeug-Fehlerschwere", "ES": "Gravedad general de fallos del vehículo",
        "FR": "Gravité globale des défauts du véhicule", "NL": "Algemene voertuigfouternst",
        "IT": "Gravità complessiva dei guasti del veicolo", "PT": "Gravidade geral das falhas do veículo",
        "RU": "Общая тяжесть неисправностей автомобиля", "CS": "Celková závažnost závad vozidla",
        "DA": "Samlet køretøjsfejlsværhedsgrad", "FI": "Ajoneuvon vikojen kokonaisvakavuus",
        "HU": "Jármű teljes hibasúlyossága", "NO": "Samlet kjøretøyfeil_alvorlighetsgrad",
        "PL": "Ogólny stopień ciężkości usterek pojazdu", "SV": "Total fordonsfelallvarlighetsgrad",
    },
}

_MULTI_REPAIR_ADVICE_SUBTITLES = {
    "priority_ranking": _REPAIR_ADVICE_SUBTITLES["priority_ranking"],
    "dependency": {
        "ZH": "维修依赖关系说明", "EN": "Repair Dependency Explanation",
        "DE": "Reparaturabhängigkeitserklärung", "ES": "Explicación de dependencias de reparación",
        "FR": "Explication des dépendances de réparation", "NL": "Reparatieafhankelijkheidsuitleg",
        "IT": "Spiegazione delle dipendenze di riparazione", "PT": "Explicação de dependências de reparo",
        "RU": "Описание зависимостей ремонта", "CS": "Vysvětlení závislostí opravy",
        "DA": "Reparationsafhængighedsforklaring", "FI": "Korjausriippuvuuksien selitys",
        "HU": "Javítási függőségek magyarázata", "NO": "Reparasjonsavhengighetsforklaring",
        "PL": "Wyjaśnienie zależności napraw", "SV": "Reparationsberoendeförklaring",
    },
    "cost_estimate": {
        "ZH": "整车维修费用总估算", "EN": "Overall Repair Cost Estimate",
        "DE": "Geschätzte Gesamtreparaturkosten", "ES": "Estimación total del costo de reparación",
        "FR": "Estimation globale des coûts de réparation", "NL": "Totale schatting reparatiekosten",
        "IT": "Stima complessiva dei costi di riparazione", "PT": "Estimativa total do custo de reparo",
        "RU": "Общая оценка стоимости ремонта", "CS": "Celkový odhad nákladů na opravu",
        "DA": "Samlet estimeret reparationsomkostning", "FI": "Kokonaiskorjauskustannusarvio",
        "HU": "Teljes javítási költségbecslés", "NO": "Total estimert reparasjonskostnad",
        "PL": "Ogólne szacunkowe koszty naprawy", "SV": "Total uppskattad reparationskostnad",
    },
    "driving_safety": {
        "ZH": "行驶安全建议", "EN": "Driving Safety Recommendations",
        "DE": "Fahrsicherheitsempfehlungen", "ES": "Recomendaciones de seguridad vial",
        "FR": "Recommandations de sécurité de conduite", "NL": "Rijveiligheidsaanbevelingen",
        "IT": "Raccomandazioni di sicurezza alla guida", "PT": "Recomendações de segurança ao dirigir",
        "RU": "Рекомендации по безопасности движения", "CS": "Doporučení pro bezpečnost jízdy",
        "DA": "Køresikkerhedsanbefalinger", "FI": "Ajoturvallisuussuositukset",
        "HU": "Vezetésbiztonsági javaslatok", "NO": "Kjøresikkerhetsanbefalinger",
        "PL": "Zalecenia dotyczące bezpieczeństwa jazdy", "SV": "Körsäkerhetsrekommendationer",
    },
}

_MAINTENANCE_ADVICE_SUBTITLES = {
    "oil_service": {
        "ZH": "机油保养", "EN": "Oil Service",
        "DE": "Ölwartung", "ES": "Mantenimiento de aceite",
        "FR": "Entretien de l'huile", "NL": "Olieonderhoud",
        "IT": "Manutenzione dell'olio", "PT": "Manutenção do óleo",
        "RU": "Замена масла", "CS": "Údržba oleje",
        "DA": "Oliepleje", "FI": "Öljynhuolto",
        "HU": "Olajcsere karbantartás", "NO": "Oljeservice",
        "PL": "Obsługa oleju", "SV": "Oljeservice",
    },
    "tire_pressure": {
        "ZH": "胎压检查", "EN": "Tire Pressure Check",
        "DE": "Reifendruckprüfung", "ES": "Verificación de presión de neumáticos",
        "FR": "Vérification de la pression des pneus", "NL": "Bandenspanningcontrole",
        "IT": "Controllo pressione pneumatici", "PT": "Verificação da pressão dos pneus",
        "RU": "Проверка давления в шинах", "CS": "Kontrola tlaku v pneumatikách",
        "DA": "Dæktrykskontrol", "FI": "Renkaiden paineen tarkistus",
        "HU": "Gumiabroncs nyomás ellenőrzés", "NO": "Dekktrykksjekk",
        "PL": "Sprawdzenie ciśnienia w oponach", "SV": "Däcktryckskontroll",
    },
    "mileage_items": {
        "ZH": "基于里程的保养项目", "EN": "Mileage-Based Maintenance Items",
        "DE": "Kilometerstandbasierte Wartungspunkte", "ES": "Elementos de mantenimiento basados en el kilometraje",
        "FR": "Éléments d'entretien basés sur le kilométrage", "NL": "Kilometergebaseerde onderhoudspunten",
        "IT": "Elementi di manutenzione basati sul chilometraggio", "PT": "Itens de manutenção baseados na quilometragem",
        "RU": "Элементы обслуживания по пробегу", "CS": "Položky údržby podle najetých kilometrů",
        "DA": "Kilometerbaserede vedligeholdelsespunkter", "FI": "Kilometriin perustuvat huoltokohteet",
        "HU": "Kilométer-alapú karbantartási tételek", "NO": "Kilometerbaserte vedlikeholdspunkter",
        "PL": "Pozycje konserwacyjne oparte na przebiegu", "SV": "Kilometerbaserade underhållspunkter",
    },
    "combined_timing": {
        "ZH": "结合维修的保养时机建议", "EN": "Maintenance Timing Recommendations Combined with Repair",
        "DE": "Kombinierte Wartungszeitempfehlungen mit Reparatur", "ES": "Recomendaciones de momento de mantenimiento combinadas con la reparación",
        "FR": "Recommandations de calendrier d'entretien combinées avec la réparation", "NL": "Gecombineerde onderhoudstimingsaanbevelingen met reparatie",
        "IT": "Raccomandazioni sulla tempistica della manutenzione combinate con la riparazione", "PT": "Recomendações de momento de manutenção combinadas com o reparo",
        "RU": "Рекомендации по срокам обслуживания совместно с ремонтом", "CS": "Doporučení načasování údržby v kombinaci s opravou",
        "DA": "Kombinerede vedligeholdelsestidsplaner med reparation", "FI": "Huollon ajoitussuositukset yhdistettynä korjaukseen",
        "HU": "Karbantartás időzítési javaslatok a javítással kombinálva", "NO": "Kombinerte vedlikeholdstiminganbefalinger med reparasjon",
        "PL": "Zalecenia dotyczące terminów konserwacji w połączeniu z naprawą", "SV": "Kombinerade underhållstidsrekommendationer med reparation",
    },
}

logger = logging.getLogger("orchestrator.api")
logging.basicConfig(level=logging.INFO)

# ---------------------------------------------------------------------------
# Pydantic 数据模型 (与原文件一致)
# ---------------------------------------------------------------------------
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


# ---------------------------------------------------------------------------
# 辅助函数 (与原文件一致)
# ---------------------------------------------------------------------------
def _ts_ms_to_date_str(ts_str) -> str:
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


# ---------------------------------------------------------------------------
# LLM 并发信号量 (进程级, 多 worker 各自独立)
# ---------------------------------------------------------------------------
_LLM_SEMAPHORE = asyncio.Semaphore(50)



def _foreign_scripts_in(text: str, target: str) -> list[str]:
    if not text:
        return []
    if target in _LATIN_TARGETS:
        return [k for k, pat in _SCRIPT_FOREIGN.items() if pat.search(text)]
    if target in _CYRILLIC_TARGETS:
        return [k for k in ("cjk", "greek", "arabic", "hebrew") if _SCRIPT_FOREIGN[k].search(text)]
    return []


def _strip_md(text: str) -> str:
    text = _re.sub(r'```[\w]*\n?', '', text or "")
    text = _re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = _re.sub(r'\*(.+?)\*', r'\1', text)
    text = _re.sub(r'#{1,6}\s+', '', text)
    text = _re.sub(r'^\s*[-*]\s+', '', text, flags=_re.MULTILINE)
    return text.strip()


def _fmt_codes(codes, descs, snames):
    parts = []
    for c in codes:
        line = c
        if descs.get(c):
            line += f"({descs[c]})"
        if snames.get(c):
            line += f" [{snames[c]}]"
        parts.append(line)
    return ", ".join(parts)


# ---------------------------------------------------------------------------
# Lifespan (替代废弃的 @app.on_event, 每个进程独立执行)
# ---------------------------------------------------------------------------
@asynccontextmanager
async def _lifespan(app: FastAPI):
    app.state.http_client = httpx.AsyncClient(
        timeout=120,
        limits=httpx.Limits(max_connections=30, max_keepalive_connections=20, keepalive_expiry=30),
    )
    yield
    await app.state.http_client.aclose()


# ---------------------------------------------------------------------------
# 模块级 FastAPI app — uvicorn 直接引用此对象
# ---------------------------------------------------------------------------
app = FastAPI(title="汽车维修助手 API (多worker版)", lifespan=_lifespan)

images_dir = _ROOT / "images"
images_dir.mkdir(parents=True, exist_ok=True)
app.mount("/images", StaticFiles(directory=str(images_dir)), name="images")

static_dir = _ROOT / "static"
static_dir.mkdir(parents=True, exist_ok=True)


@app.get("/")
def root():
    return RedirectResponse(url="/static/index.html")


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/query/dtc/json/stream")
async def query_dtc_json_stream(req: DTCQueryRequest):
    """DTC 故障码结构化流式接口：按 section 逐个推送 JSON 事件"""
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

    _lang_code = (req.language or "ZH").upper()
    _lang_name = _LANG_MAP.get(_lang_code, "Chinese")
    # --- 截断风险语言需要更多 max_tokens ---
    _MAX_TOKENS = {
        "ZH": 800, "EN": 800,  # 零截断，紧凑语言
        "default": 1200,        # FI/HU/PL/RU/CS/FR/SV/IT/PT/DE/ES/NL/DA/NO 等
    }

    _is_zh = _lang_code == "ZH"
    _mt = _MAX_TOKENS.get(_lang_code, _MAX_TOKENS["default"])
    _lang_instruction = "" if _is_zh else f"IMPORTANT: You must write the entire report in {_lang_name} only. Do not use any other language."
    # 结尾强化指令 (紧挨生成位置，权重最高) — 仅非ZH语言启用
    _lang_final = f"""【LANGUAGE REQUIREMENT — HIGHEST PRIORITY】
Your output MUST be entirely in {_lang_name}. Do NOT output any Chinese or English text.
All section headings and sub-headings must be translated into {_lang_name}, not copied from the prompt.
Repeat: Write everything in {_lang_name} only.""" if not _is_zh else ""

    _lbl = _NAV_LABELS.get(_lang_code, _NAV_LABELS["EN"])
    _unknown = _UNKNOWN.get(_lang_code, _UNKNOWN["EN"])
    _fallback_msg = _FALLBACK_MSG.get(_lang_code, _FALLBACK_MSG["EN"])

    # 子标题便捷变量 (当前语言)
    def _sub(d, key):
        return d[key].get(_lang_code, d[key]["EN"])

    _fa = {k: _sub(_FAULT_ANALYSIS_SUBTITLES, k) for k in _FAULT_ANALYSIS_SUBTITLES}
    _fc = {k: _sub(_FAULT_CONFIRM_SUBTITLES, k) for k in _FAULT_CONFIRM_SUBTITLES}
    _ra = {k: _sub(_REPAIR_ADVICE_SUBTITLES, k) for k in _REPAIR_ADVICE_SUBTITLES}
    _rs = {k: _sub(_REPAIR_STEPS_SUBTITLES, k) for k in _REPAIR_STEPS_SUBTITLES}
    _pi = {k: _sub(_PARTS_INFO_SUBTITLES, k) for k in _PARTS_INFO_SUBTITLES}
    _sfa = {k: _sub(_SYSTEM_FAULT_ANALYSIS_SUBTITLES, k) for k in _SYSTEM_FAULT_ANALYSIS_SUBTITLES}
    _mra = {k: _sub(_MULTI_REPAIR_ADVICE_SUBTITLES, k) for k in _MULTI_REPAIR_ADVICE_SUBTITLES}
    _ma = {k: _sub(_MAINTENANCE_ADVICE_SUBTITLES, k) for k in _MAINTENANCE_ADVICE_SUBTITLES}

    history_info = _fmt_codes(history_codes, history_descs, system_names) if history_codes else ""
    is_multi = len(active_codes) > 1
    _history_line = f" | History DTCs: {history_info}" if history_info else ""

    # ================================================================ #
    # SSE 流式生成器 (按章节并行 LLM + 逐个推送)
    # ================================================================ #
    async def _json_stream_generate():
        llm_url = f"{LLM_API_URL}/chat/completions"
        llm_headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}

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
                       "max_tokens": max_tokens, "temperature": temperature, "stream": False,
                       "thinking": {"type": "disabled"}}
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
                    if not result and attempt < 3:
                        logger.warning(f"LLM 返回空内容，第 {attempt+1} 次重试")
                        continue
                    return result
                except Exception as e:
                    wait = 2 ** attempt
                    logger.warning(f"LLM 调用失败 (attempt {attempt+1}): {e}，等待 {wait}s")
                    if attempt == 3:
                        return ""
                    await asyncio.sleep(wait)
            return ""

        # --- 多脚本语言一致性检测 ---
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

        # --- 公共 prompt 片段 (ZH=中文模板, 非ZH=英文模板) ---
        _refer_manual = _REFER_MANUAL[_lang_code]
        _confirm_dealer = _CONFIRM_DEALER[_lang_code]
        if _is_zh:
            _fmt_req = "格式要求：纯文本散文，禁止 markdown（**、##、-、*）。段落间用 \\n\\n 分隔。标题不要全大写，必须保留变音符号（如 ç、ã、é 等）。不要添加指令中未指定的标题。"
            _search_rules = f"""【搜索结果使用规则 — 内部指令,不要在输出中回显或作为独立区段】
- 搜索数据中的具体数值（OEM件号、价格、力矩值）应被优先采用，不要用通用知识覆盖。
- 若搜索结果与你的专业判断存在冲突，以专业判断为准，并在相应输出中注明差异。
- 若配件搜索无结果，OEM件号标注为"{_confirm_dealer}"，价格标注为"{_confirm_dealer}"。
- 若力矩搜索无结果，力矩值标注为"{_refer_manual}"。
- 搜索来源的 URL 不允许出现在面向用户的最终输出中，仅作为内部参考。"""
            _output_req = "【输出要求】每个章节不超过3句话，全文400字以内。必须写完最后一句，绝不能截断。若篇幅不够则缩减内容，但结尾必须完整。"
        else:
            _fmt_req = "Format: Plain text prose. No markdown (**, ##, -, *). Separate paragraphs with \\n\\n. Use Title Case for headings — do NOT use ALL CAPS. Always preserve diacritics/accent marks (ç, ã, é, í, ó, ú, etc.). Do NOT add headings that are not specified in the instructions above."
            _search_rules = f"""[Search Result Usage Rules — Internal instruction, do not echo in output or present as a standalone section]
- Specific values from search data (OEM part numbers, prices, torque values) should take priority. Do not override with generic knowledge.
- If search results conflict with your professional judgment, follow professional judgment and note the discrepancy in the relevant output.
- If parts search returns no results, mark OEM part numbers as "{_confirm_dealer}" and prices as "{_confirm_dealer}".
- If torque search returns no results, mark torque values as "{_refer_manual}".
- Search source URLs must not appear in the final user-facing output. For internal reference only."""
            _output_req = "[Output requirement] Each section no more than 3 sentences, total under 400 words. You MUST finish the last sentence completely — never truncate mid-sentence. If running out of space, cut content earlier, but the ending must always be complete."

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
        _cl = _CTX_LABELS.get(_lang_code, _CTX_LABELS["EN"])

        if not is_multi:
            code = active_codes[0]
            desc_raw = active_descs.get(code, "")
            _supp_raw = active_supps.get(code, "")
            _status_raw = active_status.get(code, "Active")

            _ctx = f"""{_cl["vehicle_info"]}:
{_cl["brand"]}: {brand or _unknown}
{_cl["vin"]}: {veh.get('vin') or _unknown}
{_cl["model"]}: {veh.get('model') or _unknown}
{_cl["year"]}: {veh.get('year') or _unknown}
{_cl["chassis"]}: {veh.get('chassis') or _unknown}
{_cl["manufacture_no"]}: {veh.get('manufacture_no') or _unknown}
{_cl["config"]}: {veh.get('config') or _unknown}
{_cl["market_region"]}: {veh.get('market_region') or _unknown}
{_cl["production_region"]}: {veh.get('production_region') or _unknown}
{_cl["engine_model"]}: {veh.get('engine_model') or _unknown}
{_cl["engine_displacement"]}: {veh.get('engine') or _unknown}
{_cl["transmission"]}: {veh.get('transmission') or _unknown}
{_cl["steering"]}: {veh.get('steering') or _unknown}
{_cl["fuel_type"]}: {veh.get('fuel_type') or _unknown}
{_cl["power_type"]}: {veh.get('power_type') or _unknown}
{_cl["mileage"]}: {veh.get('mileage') or _unknown}
{_cl["tire_pressure_fl"]}: {veh.get('tire_pressure_fl') or _unknown}
{_cl["tire_pressure_fr"]}: {veh.get('tire_pressure_fr') or _unknown}
{_cl["tire_pressure_rl"]}: {veh.get('tire_pressure_rl') or _unknown}
{_cl["tire_pressure_rr"]}: {veh.get('tire_pressure_rr') or _unknown}
{_cl["maintenance_oil_date"]}: {veh.get('maintenance_oil_date') or _unknown}
{_cl["maintenance_oil_mileage"]}: {veh.get('maintenance_oil_mileage') or _unknown}
{_cl["maintenance_oil_remaining_days"]}: {veh.get('maintenance_oil_remaining_days') or _unknown}
{_cl["maintenance_oil_remaining_mileage"]}: {veh.get('maintenance_oil_remaining_mileage') or _unknown}

{_cl["system_info"]}: {system_names.get(code, "")}
{_cl["fault_code"]}: {code}
{_cl["fault_content"]}: {desc_raw}
{_cl["fault_supplement"]}: {_supp_raw}
{_cl["fault_status"]}: {_status_raw}
{_cl["freeze_frame"]}: {_cl["none"]}{_history_line}"""

            # --- 联网搜索 (3 路并行) ---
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
            if _is_zh:
                _role = f"""你是一名持有 ASE Master Technician 认证的汽车维修技师，拥有 20 年欧美日韩主流品牌 OBD-II 故障诊断经验。你的回答服务对象是一线维修技师，要求内容精准、可直接执行。
所有判断必须基于提供的故障码和车辆信息，避免泛泛而谈。
数值必须带单位，无法确认的数据必须明确标注"{_refer_manual}"，禁止编造。"""
            else:
                _role = f"""{_lang_instruction}

You are an ASE Master Technician certified automotive repair specialist with 20 years of OBD-II diagnostic experience across major European, American, Japanese, and Korean brands. Your answers serve frontline technicians and must be precise and actionable.
All judgments must be based on the provided DTC and vehicle information. Avoid generic statements.
All values must include units. Data that cannot be confirmed must be clearly noted as "{_refer_manual}". Do not fabricate data."""

            _sections_single = [
                {
                    "id": "fault_analysis", "title": _lbl["fault_analysis"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role}

{_ctx}

{_fmt_req}

{"根据以上故障码和车辆信息，对该故障进行专业分析：" if _is_zh else "Based on the DTC and vehicle info above, provide a professional fault analysis:"}

{"1. " + _fa["symptoms"] if _is_zh else f"1. {_fa['symptoms']}"}
{"从驾驶员感知角度描述实际驾驶中的具体表现，包括抖动、异响、加速无力、仪表盘警示等，区分怠速和行驶状态下的不同表现。" if _is_zh else "Describe actual driving manifestations from the driver's perspective, including vibration, noise, power loss, dashboard warnings, etc. Distinguish between idle and driving conditions."}

{"2. " + _fa["possible_causes"] if _is_zh else f"2. {_fa['possible_causes']}"}
{"按该故障码在此类车型上的实际发生概率从高到低排列，每条原因说明其产生机理及与故障码的关联，不少于4条。" if _is_zh else "List causes in order of actual occurrence probability for this vehicle type. Each cause must explain its mechanism and relation to the DTC. At least 4 causes."}

{"3. " + _fa["impact_assessment"] if _is_zh else f"3. {_fa['impact_assessment']}"}
{"说明对动力性能、燃油经济性、排放及催化转化器寿命的具体影响，特别说明长期忽视的后果。" if _is_zh else "Explain specific effects on power performance, fuel economy, emissions, and catalytic converter life. Emphasize consequences of long-term neglect."}

{"4. " + _fa["urgency"] if _is_zh else f"4. {_fa['urgency']}"}
{"综合故障状态和损坏风险，给出是否可继续行驶的明确建议及依据。" if _is_zh else "Based on fault status and damage risk, give a clear recommendation on whether the vehicle can continue driving, with supporting rationale."}

{_output_req}{_lang_final}{_search_suffix}""",
                },
                {
                    "id": "fault_confirm", "title": _lbl["fault_confirm"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role}

{_ctx}

{_fmt_req}

{"根据以上信息，制定该故障的确认方案：" if _is_zh else "Based on the information above, formulate a fault confirmation plan:"}

{"1. " + _fc["authenticity"] if _is_zh else f"1. {_fc['authenticity']}"}
{"根据故障状态判断是偶发干扰还是真实故障，说明判断依据和可能触发误报的条件。" if _is_zh else "Determine whether the fault is an intermittent interference or a real fault based on fault status. Explain the basis for judgment and conditions that may trigger false reports."}

{"2. " + _fc["drive_cycle"] if _is_zh else f"2. {_fc['drive_cycle']}"}
{"给出具体行驶确认条件：发动机启动状态、水温要求、行驶速度和负载区间、所需时长、判断标准。" if _is_zh else "Provide specific driving confirmation conditions: engine start state, coolant temperature requirements, driving speed and load range, required duration, and pass/fail criteria."}

{"3. " + _fc["realtime_monitoring"] if _is_zh else f"3. {_fc['realtime_monitoring']}"}
{"列出需重点观察的参数，每项包含：参数名称、正常范围数值、异常判断阈值、异常时指向的故障方向。" if _is_zh else "List key parameters to observe. Each must include: parameter name, normal range values, abnormal threshold, and fault direction indicated by abnormality."}

{"4. " + _fc["similar_dtcs"] if _is_zh else f"4. {_fc['similar_dtcs']}"}
{"列出容易混淆的相关故障码，说明如何通过数据和症状区分。" if _is_zh else "List easily confused related DTCs and explain how to distinguish them through data and symptoms."}

{"5. " + _fc["diagnostic_tools"] if _is_zh else f"5. {_fc['diagnostic_tools']}"}
{"按重要程度列出必须工具和辅助工具。" if _is_zh else "List essential tools and auxiliary tools in order of importance."}

{_output_req}{_lang_final}{_search_suffix}""",
                },
                {
                    "id": "repair_advice", "title": _lbl["repair_advice"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role}

{_ctx}

{_fmt_req}

{"按'先检查后更换、先简单后复杂、先便宜后昂贵'原则，提供维修建议：" if _is_zh else 'Following the principle of "inspect before replace, simple before complex, cheap before expensive", provide repair recommendations:'}

{"1. " + _ra["priority_ranking"] if _is_zh else f"1. {_ra['priority_ranking']}"}
{"逐条列出建议操作，每条包含：具体操作内容、选择该优先级的理由、是否可车主自行操作、零件费和工时费估算区间、执行该操作后解决问题的概率估计。" if _is_zh else "List recommended actions in order. Each must include: specific action, reason for this priority, whether the owner can perform it, estimated parts and labor cost range, and probability of resolving the issue."}

{"2. " + _ra["diagnostic_path"] if _is_zh else f"2. {_ra['diagnostic_path']}"}
{"多个可能原因时给出逻辑排查顺序，说明每步检查后如何根据结果决定下一步。" if _is_zh else "When multiple possible causes exist, provide a logical troubleshooting sequence. Explain how to decide the next step based on each check's result."}

{"3. " + _ra["not_recommended"] if _is_zh else f"3. {_ra['not_recommended']}"}
{"明确指出未经确认前不应直接更换的零件和容易误导的错误做法。" if _is_zh else "Clearly state which parts should NOT be replaced without confirmation, and common misleading approaches."}

{"4. " + _ra["associated_inspection"] if _is_zh else f"4. {_ra['associated_inspection']}"}
{"结合里程和故障特点，建议同步检查的其他项目。" if _is_zh else "Based on mileage and fault characteristics, suggest other items to check simultaneously."}

{_output_req}{_lang_final}{_search_suffix}""",
                },
                {
                    "id": "repair_steps", "title": _lbl["repair_steps"], "type": "text", "max_tokens": _mt if _is_zh or _lang_code == "EN" else _mt + 400,
                    "prompt": f"""{_role}

{_ctx}

{_fmt_req}

{"提供以下内容，步骤类内容使用数字编号，安全警告单独置顶：" if _is_zh else "Provide the following content. Use numbered steps for procedures. Place safety warnings at the top:"}

{_rs["safety_warning"]}
{"执行前必须遵守的安全事项，人身安全和车辆保护两类，按风险从高到低排列，不可省略。" if _is_zh else "Mandatory safety precautions before starting, covering personal safety and vehicle protection, ordered from highest to lowest risk. Must not be omitted."}

{_rs["tools_consumables"]}
{"区分必须工具（含规格）和推荐工具，列出耗材及用量。" if _is_zh else "Distinguish between essential tools (with specifications) and recommended tools. List consumables and quantities."}

{_rs["operation_steps"]}
{"每步包含：具体操作描述、使用工具和作用位置、力矩值（无法确认时注明'{_refer_manual}'）、完成后的检验标准、发现异常时的处理指引。" if _is_zh else f'Each step must include: specific action description, tool used and location, torque value (note "{_refer_manual}" if unavailable), verification standard after completion, and guidance for handling abnormalities.'}

{_rs["completion_verification"]}
{"清码方式、验证驾驶循环、最终确认标准。" if _is_zh else "DTC clearing method, verification drive cycle, and final confirmation criteria."}

{_rs["vehicle_notes"]}
{"该车型的特殊要求或常见问题。" if _is_zh else "Special requirements or common issues for this vehicle model."}

{_output_req}{_lang_final}{_search_suffix}""",
                },
                {
                    "id": "parts_info", "title": _lbl["parts_info"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role}

{_ctx}

{_fmt_req}

{"对每个相关配件提供：" if _is_zh else "For each related part, provide:"}

{"1. " + _pi["part_specs"] if _is_zh else f"1. {_pi['part_specs']}"}
{"准确技术规格，型号、参数、等级要求，以及该车型的专用规格限制。" if _is_zh else "Accurate technical specifications, model, parameters, grade requirements, and vehicle-specific specification limits."}

{"2. " + _pi["oem_info"] if _is_zh else f"2. {_pi['oem_info']}"}
{"OEM件号（无法确认注明'{_confirm_dealer}'）及价格区间。" if _is_zh else f'OEM part number (note "{_confirm_dealer}" if unavailable) and price range.'}

{"3. " + _pi["aftermarket"] if _is_zh else f"3. {_pi['aftermarket']}"}
{"推荐2个主流售后品牌的具体型号，说明与原厂件的差异和适用场景。" if _is_zh else "Recommend 2 major aftermarket brands with specific models. Explain differences from OEM parts and applicable scenarios."}

{"4. " + _pi["quantity_replacement"] if _is_zh else f"4. {_pi['quantity_replacement']}"}
{"本次所需数量及是否建议同时更换相关件。" if _is_zh else "Required quantity for this repair and whether related parts should be replaced simultaneously."}

{"5. " + _pi["purchasing_tips"] if _is_zh else f"5. {_pi['purchasing_tips']}"}
{"常见假冒问题和识别正品的方法。" if _is_zh else "Common counterfeit issues and methods to identify genuine parts."}

{_output_req}{_lang_final}{_search_suffix}""",
                },
            ]

            # 并行生成所有章节, 按定义顺序逐个推送
            _single_user = f"DTC: {code}, {_cl['fault_status']}: {_status_raw}"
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
                         "items": video_items_from_results(_search_results, fallback_query=f"{vehicle_info} {code} {desc_raw}")})

        # ================================================================ #
        # 多码分支
        # ================================================================ #
        else:
            _status_active = _STATUS_DISPLAY.get("Active", {}).get(_lang_code, "Active")
            _status_history = _STATUS_DISPLAY.get("History", {}).get(_lang_code, "History")
            _dtc_list_parts = []
            for c in active_codes:
                _desc = active_descs.get(c, "")
                _sys  = system_names.get(c, "")
                _dtc_list_parts.append(f"{c} {_desc} / {_sys} {_status_active}" if _desc or _sys else c)
            for c in history_codes:
                _desc = history_descs.get(c, "")
                _sys  = system_names.get(c, "")
                _dtc_list_parts.append(f"{c} {_desc} / {_sys} {_status_history}" if _desc or _sys else f"{c} {_status_history}")
            _dtc_list_str = "; ".join(_dtc_list_parts)

            _engine_model_m = veh.get('engine_model') or ''
            _engine_disp_m  = veh.get('engine') or ''
            _engine_token_m = ' '.join(p for p in [_engine_model_m, _engine_disp_m] if p).strip()

            _ctx_m = f"""{_cl["vehicle_info"]}:
{_cl["brand"]}: {brand or _unknown}
{_cl["vin"]}: {veh.get('vin') or _unknown}
{_cl["model"]}: {veh.get('model') or _unknown}
{_cl["year"]}: {veh.get('year') or _unknown}
{_cl["chassis"]}: {veh.get('chassis') or _unknown}
{_cl["manufacture_no"]}: {veh.get('manufacture_no') or _unknown}
{_cl["config"]}: {veh.get('config') or _unknown}
{_cl["market_region"]}: {veh.get('market_region') or _unknown}
{_cl["production_region"]}: {veh.get('production_region') or _unknown}
{_cl["engine_model"]}: {_engine_model_m or _unknown}
{_cl["engine_displacement"]}: {_engine_disp_m or _unknown}
{_cl["transmission"]}: {veh.get('transmission') or _unknown}
{_cl["steering"]}: {veh.get('steering') or _unknown}
{_cl["fuel_type"]}: {veh.get('fuel_type') or _unknown}
{_cl["power_type"]}: {veh.get('power_type') or _unknown}
{_cl["mileage"]}: {veh.get('mileage') or _unknown}
{_cl["tire_pressure_fl"]}: {veh.get('tire_pressure_fl') or _unknown}
{_cl["tire_pressure_fr"]}: {veh.get('tire_pressure_fr') or _unknown}
{_cl["tire_pressure_rl"]}: {veh.get('tire_pressure_rl') or _unknown}
{_cl["tire_pressure_rr"]}: {veh.get('tire_pressure_rr') or _unknown}
{_cl["maintenance_oil_date"]}: {veh.get('maintenance_oil_date') or _unknown}
{_cl["maintenance_oil_mileage"]}: {veh.get('maintenance_oil_mileage') or _unknown}
{_cl["maintenance_oil_remaining_days"]}: {veh.get('maintenance_oil_remaining_days') or _unknown}
{_cl["maintenance_oil_remaining_mileage"]}: {veh.get('maintenance_oil_remaining_mileage') or _unknown}

{_cl["fault_list"]}: {_dtc_list_str}"""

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
            _ml = _lbl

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
            if _is_zh:
                _role_m = f"""你是一名持有 ASE Master Technician 认证的汽车维修技师，拥有 20 年欧美日韩主流品牌 OBD-II 故障诊断经验，擅长多系统故障的关联分析和综合诊断。

当同时存在多个故障码时，你必须：
识别故障码之间的因果关系，避免把症状码误当根源码处理；按系统分组分析，评估各系统故障的相互影响；综合车辆里程、保养状态、胎压等实车数据，给出整体健康评估。

所有判断基于提供的故障码和车辆信息，数值必须带单位，无法确认的数据明确标注"{_refer_manual}"，禁止编造。"""
            else:
                _role_m = f"""{_lang_instruction}

You are an ASE Master Technician certified automotive repair specialist with 20 years of OBD-II diagnostic experience across major European, American, Japanese, and Korean brands, specializing in multi-system fault correlation analysis and comprehensive diagnostics.

When multiple DTCs are present simultaneously, you must:
Identify causal relationships among DTCs, avoiding mistaking symptom codes for root-cause codes; analyze by system groups, assessing cross-system fault interactions; integrate vehicle mileage, maintenance status, tire pressure and other real vehicle data to provide an overall health assessment.

All judgments must be based on the provided DTC and vehicle information. All values must include units. Data that cannot be confirmed must be clearly noted as "{_refer_manual}". Do not fabricate data."""

            _sections_multi = [
                {
                    "id": "system_fault_analysis", "title": _ml["system_fault_analysis"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

{"根据以上车辆信息和全部故障码，进行多码综合分析：" if _is_zh else "Based on the vehicle info and all DTCs above, provide a comprehensive multi-DTC analysis:"}

{"1. " + _sfa["fault_overview"] if _is_zh else f"1. {_sfa['fault_overview']}"}
{"以系统为单位逐一说明，每个系统包含：该系统涉及哪些故障码、该系统当前的故障状态和严重程度、该系统故障对整车的具体影响。" if _is_zh else "Explain each system individually. For each system include: which DTCs are involved, current fault status and severity, and specific impact on the vehicle."}

{"2. " + _sfa["dtc_correlation"] if _is_zh else f"2. {_sfa['dtc_correlation']}"}
{"识别多个故障码之间是否存在因果或关联关系，例如：哪些是根源码，哪些可能是派生的症状码；跨系统故障之间是否相互影响（如发动机失火引发变速箱保护策略）；哪些故障码在解决主要问题后可能会自动消除。" if _is_zh else "Identify causal or correlated relationships among multiple DTCs, for example: which are root-cause DTCs, which may be derived symptom DTCs; whether cross-system faults affect each other (e.g., engine misfire triggering transmission protection strategy); which DTCs may clear automatically after resolving the primary issue."}

{"3. " + _sfa["overall_severity"] if _is_zh else f"3. {_sfa['overall_severity']}"}
{"综合所有故障码，给出整车当前状态的总体评估，以及是否可以继续正常行驶的明确建议和依据。" if _is_zh else "Provide an overall assessment of the vehicle's current condition based on all DTCs, and a clear recommendation on whether normal driving can continue, with supporting rationale."}

{_output_req}{_lang_final}{_search_suffix_m}""",
                },
                {
                    "id": "repair_advice", "title": _ml["repair_advice"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

{"根据系统故障分析结果，给出整车维修建议：" if _is_zh else "Based on the system fault analysis results, provide overall vehicle repair recommendations:"}

{"1. " + _mra["priority_ranking"] if _is_zh else f"1. {_mra['priority_ranking']}"}
{"综合考虑所有故障码，按'根源问题优先、安全隐患优先'原则排序，每条维修项目包含：具体操作内容和涉及的故障码、优先处理的理由（是否为根源、是否影响行车安全）、该维修项目完成后预期消除的故障码、费用估算区间（零件费 + 工时费）。" if _is_zh else 'Considering all DTCs, rank by the principle of "root cause first, safety hazard first". Each repair item must include: specific action and related DTCs, reason for priority (root cause or safety impact), expected DTCs to clear after this repair, and estimated cost range (parts + labor).'}

{"2. " + _mra["dependency"] if _is_zh else f"2. {_mra['dependency']}"}
{"如果某些维修项目必须按特定顺序执行，明确说明先后依赖关系及原因，避免技师颠倒顺序导致误判。" if _is_zh else "If certain repairs must be performed in a specific order, clearly state the sequence dependency and reasons, to prevent technicians from reversing the order and causing misdiagnosis."}

{"3. " + _mra["cost_estimate"] if _is_zh else f"3. {_mra['cost_estimate']}"}
{"汇总所有维修项目的费用区间，区分必须处理项和建议处理项。" if _is_zh else "Summarize cost ranges for all repair items, distinguishing between mandatory items and recommended items."}

{"4. " + _mra["driving_safety"] if _is_zh else f"4. {_mra['driving_safety']}"}
{"根据当前所有故障的综合影响，明确说明车辆当前状态下是否适合继续行驶、可行驶的距离或时间上限，以及行驶时的注意事项。" if _is_zh else "Based on the combined impact of all current faults, clearly state whether the vehicle is suitable for continued driving, the maximum driving distance or time limit, and precautions while driving."}

{_output_req}{_lang_final}{_search_suffix_m}""",
                },
                {
                    "id": "maintenance_advice", "title": _ml["maintenance_advice"], "type": "text", "max_tokens": _mt,
                    "prompt": f"""{_role_m}

{_ctx_m}

{_fmt_req}

{"根据以上车辆实际数据，给出综合保养建议：" if _is_zh else "Based on the actual vehicle data above, provide comprehensive maintenance recommendations:"}

{"1. " + _ma["oil_service"] if _is_zh else f"1. {_ma['oil_service']}"}
{"根据剩余时间和里程判断保养紧迫程度，结合本次进厂维修，建议是否一并完成，说明拖延保养对当前故障车况的额外风险。" if _is_zh else "Assess maintenance urgency based on remaining time and mileage. Recommend whether to combine with this repair visit, and explain the additional risk of delaying maintenance on the current fault condition."}

{"2. " + _ma["tire_pressure"] if _is_zh else f"2. {_ma['tire_pressure']}"}
{"对比四轮胎压数值，判断是否存在异常偏差，说明当前胎压状态对行驶安全和轮胎寿命的影响，给出充气或进一步检查的建议。" if _is_zh else "Compare the four tire pressure values, determine if there are abnormal deviations, explain the impact of current tire pressure on driving safety and tire life, and provide inflation or further inspection recommendations."}

{"3. " + _ma["mileage_items"] if _is_zh else f"3. {_ma['mileage_items']}"}
{"根据当前里程，列出该里程区间通常需要检查或更换的保养项目，包括但不限于：空调滤芯、空气滤清器、刹车液、冷却液、火花塞、刹车片磨损，每项说明推荐更换里程和当前是否到期。" if _is_zh else "Based on current mileage, list maintenance items typically due at this mileage interval, including but not limited to: cabin air filter, engine air filter, brake fluid, coolant, spark plugs, brake pad wear. For each item, state the recommended replacement mileage and whether it is currently due."}

{"4. " + _ma["combined_timing"] if _is_zh else f"4. {_ma['combined_timing']}"}
{"考虑到车辆此次已进厂维修，建议哪些保养项目可以同步完成以节省工时费，给出组合建议和综合节省估算。" if _is_zh else "Considering the vehicle is already in the shop for repair, recommend which maintenance items can be completed simultaneously to save labor costs, with combined recommendations and estimated savings."}

{_output_req}{_lang_final}{_search_suffix_m}""",
                },
            ]

            # 并行生成 3 个章节, 按定义顺序逐个推送
            _multi_user = f"{_cl['fault_list']}: {_dtc_list_str}"
            _tasks_m = [asyncio.create_task(_gen_section(s, _multi_user)) for s in _sections_multi]
            for task in _tasks_m:
                sid, title, stype, content = await task
                yield _sse("section", {"id": sid, "title": title, "type": stype, "content": content})

        # --- Done ---
        elapsed_ms = int((time.time() - start_time) * 1000)
        yield _sse("done", {"elapsed_ms": elapsed_ms})

    return StreamingResponse(_json_stream_generate(), media_type="text/event-stream")


app.mount("/static", StaticFiles(directory=str(static_dir), html=True), name="static")


# --------------------------------------------------------------------------- #
# CLI (单进程模式, 用于调试; 生产环境请用 uvicorn 多 worker 命令)
# --------------------------------------------------------------------------- #
if __name__ == "__main__":
    import argparse
    import uvicorn

    ap = argparse.ArgumentParser(description="汽车维修助手 API 服务 (多worker版)")
    ap.add_argument("--mode", required=True, choices=["serve"])
    ap.add_argument("--workers", type=int, default=4, help="worker 进程数 (默认4)")
    args = ap.parse_args()

    if args.mode == "serve":
        logger.info(f"启动汽车维修助手服务(多worker版)，端口 6006，workers={args.workers}")
        uvicorn.run("run_orchestrator3:app", host="0.0.0.0", port=6006, workers=args.workers)
