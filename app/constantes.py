"""Constantes compartidas por las vistas. No importa nada de las vistas para evitar ciclos."""

from __future__ import annotations

from pathlib import Path

from src.skills.viz_tools import ChartType

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# secciones del menu lateral, la barra lateral muestra cosas distintas en cada una
SECCION_FINANCIERO = "Análisis financiero"
SECCION_COPILOTO = "Copiloto"

CHART_LABELS: dict[ChartType, str] = {
    "curva_maduracion_s": "Cómo maduran las cuentas",
    "curva_j_roa": "Rentabilidad en el tiempo",
    "puente_pnl_waterfall": "De ingresos a utilidad",
    "heatmap_severidad": "Mapa de riesgo",
    "matriz_cuadrantes": "Riesgo vs. rentabilidad",
    "embudo_cobranza": "Cobranza: qué se recupera",
}

# nombre tecnico de cada grafica, el agente y los reportes lo siguen usando
CHART_TECNICOS: dict[ChartType, str] = {
    "curva_maduracion_s": "Curva S",
    "curva_j_roa": "Curva J",
    "puente_pnl_waterfall": "Puente P&L",
    "heatmap_severidad": "Heatmap Severidad",
    "matriz_cuadrantes": "Matriz Cuadrantes",
    "embudo_cobranza": "Embudo Cobranza",
}

# como leer cada grafica, se muestra debajo de ella
CHART_AYUDA: dict[ChartType, str] = {
    "curva_maduracion_s": (
        "Muestra cómo crecen la morosidad (Over30) y la pérdida neta (NCL) conforme las "
        "cuentas cumplen meses de vida (MOB). Cuando la curva se aplana, el riesgo del "
        "segmento ya se estabilizó."
    ),
    "curva_j_roa": (
        "Rentabilidad (ROA neto) por mes de vida y por score. Al inicio suele ser negativa "
        "por el costo de abrir la cuenta; interesa ver en qué mes se vuelve positiva."
    ),
    "puente_pnl_waterfall": (
        "Cómo se llega de los ingresos a la utilidad neta: cada barra suma o resta "
        "(pérdidas, recuperación de cobranza y gastos)."
    ),
    "heatmap_severidad": (
        "Pérdida neta sobre saldo (NCL %) por canal y edad (filas) contra score (columnas). "
        "Más rojo = más pérdida."
    ),
    "matriz_cuadrantes": (
        "Cada punto es un segmento (canal, producto y score): a la derecha pierde más, "
        "arriba rinde más. Lo ideal es arriba a la izquierda."
    ),
    "embudo_cobranza": (
        "Cuántas cuentas siguen activas y cuánto dinero se recupera de lo que cayó en pérdida."
    ),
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

# la pregunta de negocio que responde cada grafica, se muestra arriba de ella
CHART_PREGUNTA: dict[ChartType, str] = {
    "curva_maduracion_s": "¿Qué tan rápido se deteriora este segmento conforme pasan los meses?",
    "curva_j_roa": "¿En qué mes empieza a ser rentable y cómo cambia según el score?",
    "puente_pnl_waterfall": (
        "¿Cuánto de lo que ingresa se queda como utilidad y cuánto se llevan pérdidas y gastos?"
    ),
    "heatmap_severidad": "¿Qué combinaciones de canal, edad y score pierden más?",
    "matriz_cuadrantes": "¿Qué segmentos maduros conviene expandir y cuáles restringir?",
    "embudo_cobranza": "¿Qué parte del dinero que cae en pérdida se logra recuperar?",
}

# estas graficas no dependen del segmento elegido, comparan todo el portafolio
CHART_ALCANCE_PORTAFOLIO: dict[ChartType, str] = {
    "heatmap_severidad": "Todo el portafolio, cuentas con 6+ meses de vida",
    "matriz_cuadrantes": "Todo el portafolio, cuentas con 12+ meses de vida",
}

# aviso para las curvas por mes de vida, al final casi no quedan cohortes
NOTA_COLA_MOB = (
    "Cada mes de vida promedia solo las cohortes que ya llegaron a esa edad. Hacia el final "
    "quedan muy pocas, a veces una sola, por eso la línea puede subir o caer de golpe. "
    "No es una mejora ni un deterioro real."
)
CHART_CON_NOTA_COLA: set[ChartType] = {"curva_maduracion_s", "curva_j_roa"}
