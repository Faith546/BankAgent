"""Constantes compartidas por las vistas. No importa nada de las vistas para evitar ciclos."""

from __future__ import annotations

from pathlib import Path

from src.skills.viz_tools import ChartType

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# nombres de las pestañas, los usamos para pintarlas y para saber cual esta abierta
PESTANA_RESULTADOS = ":material/inventory_2: Resultados"
PESTANAS = [
    ":material/monitoring: Gráficas Financieras",
    ":material/edit_document: Dictamen & Human-in-the-Loop",
    ":material/database: Auditoría SQL & Telemetría",
    PESTANA_RESULTADOS,
    ":material/policy: Políticas",
    ":material/contract: Contratos de Agente",
]

CHART_LABELS: dict[ChartType, str] = {
    "curva_maduracion_s": "Curva S (Maduración)",
    "curva_j_roa": "Curva J (ROA Neto)",
    "puente_pnl_waterfall": "Puente P&L",
    "heatmap_severidad": "Heatmap Severidad",
    "matriz_cuadrantes": "Matriz Cuadrantes",
    "embudo_cobranza": "Embudo Cobranza",
}

TOOL_FRIENDLY_LABELS: dict[str, str] = {
    "obtener_resumen_portafolio": "Resumen de KPIs del portafolio",
    "obtener_curva_maduracion": "Curvas de maduración (MOB)",
    "ejecutar_sql_select_seguro": "Consultas analíticas avanzadas",
    "consultar_politica_riesgo": "Consulta de políticas de riesgo",
    "generar_grafica_portafolio": "Generación de gráficas financieras",
    "compilar_entregables_ejecutivos": "Entregables ejecutivos (Word/PPTX/PDF)",
    "perfil_estadistico_segmento": "Perfil estadístico y dispersión",
    "comparar_periodos_tendencia": "Comparación de periodos y tendencia",
    "descomponer_variacion": "Descomposición de variación (mix vs tasa)",
    "calcular_payback_adquisicion": "Cálculo de payback de adquisición",
}

DOMAIN_CATEGORY_LABELS: dict[str, str] = {
    "risk_analytics": "Análisis de riesgo",
    "collections": "Cobranza y recuperación",
    "profitability": "Rentabilidad y payback",
    "policy_compliance": "Políticas y cumplimiento",
    "executive_audit": "Auditoría de comité",
    "portfolio_monitoring": "Monitoreo de portafolio",
    "portfolio_reporting": "Reportes y presentaciones",
}
