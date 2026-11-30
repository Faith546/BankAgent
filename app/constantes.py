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
]

CHART_LABELS: dict[ChartType, str] = {
    "curva_maduracion_s": "Curva S (Maduración)",
    "curva_j_roa": "Curva J (ROA Neto)",
    "puente_pnl_waterfall": "Puente P&L",
    "heatmap_severidad": "Heatmap Severidad",
    "matriz_cuadrantes": "Matriz Cuadrantes",
    "embudo_cobranza": "Embudo Cobranza",
}
