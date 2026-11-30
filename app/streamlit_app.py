"""Consola Híbrida Ejecutiva en Streamlit — Asistente de Portafolio Banamex (MVP).

Sigue las mejores prácticas de diseño y tematización de Streamlit:
- Tema corporativo nativo en `.streamlit/config.toml` (light/dark + sidebar navy).
- Jerarquía visual con `st.sidebar`, tarjetas `st.container(border=True)`,
  `st.metric(..., border=True)`, `st.badge`, `st.tabs`, `st.pills` e íconos Material.

Este archivo solo arma la pantalla. Cada zona vive en `app/vistas/`:
sidebar, financiero (KPI y gráficas), dictamen (dictamen y auditoría),
chat, resultados, políticas y contratos (perfiles de agente).
"""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.constantes import PESTANAS  # noqa: E402
from app.estado import init_session_state  # noqa: E402
from app.vistas.chat import render_chat, send_copilot_message  # noqa: E402
from app.vistas.contratos import render_contratos  # noqa: E402
from app.vistas.dictamen import render_auditoria, render_dictamen  # noqa: E402
from app.vistas.financiero import (  # noqa: E402
    cargar_resumen,
    render_encabezado,
    render_graficas,
    render_kpis,
)
from app.vistas.politicas import render_politicas  # noqa: E402
from app.vistas.resultados import render_resultados  # noqa: E402
from app.vistas.sidebar import render_sidebar  # noqa: E402
from src.config import DUCKDB_PATH  # noqa: E402


def main() -> None:
    st.set_page_config(
        page_title="Banamex Risk Agent — Consola Ejecutiva",
        page_icon=":material/account_balance:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    init_session_state()

    if not DUCKDB_PATH.exists():
        st.error(
            f"No se encontró la base DuckDB en `{DUCKDB_PATH}`. "
            "Ejecuta primero `uv run python -m src.data.init_db`."
        )
        return

    case = render_sidebar()
    if case is None:
        return

    render_encabezado(case)
    resumen = cargar_resumen(case)
    render_kpis(resumen)

    st.divider()

    # ------------------------------------------------------------------
    # LIENZO PRINCIPAL (IZQ: EVIDENCIA Y DICTAMEN | DER: COPILOTO)
    # ------------------------------------------------------------------
    col_main, col_chat = st.columns([1.75, 1.0], gap="medium")

    with col_main:
        # La llave indica que pestaña esta abierta para contextualizar la grafica visible
        (
            tab_viz,
            tab_dictamen,
            tab_audit,
            tab_resultados,
            tab_politicas,
            tab_contratos,
        ) = st.tabs(PESTANAS, key="pestana_activa", on_change="rerun")

        # Aviso de nuevo contenido en Resultados (Streamlit no cambia de pestaña solo)
        aviso_resultados = st.session_state.pop("aviso_resultados", None)
        if aviso_resultados:
            st.toast(aviso_resultados, icon=":material/inventory_2:")

        filtros = {
            "channel": case["channel"],
            "age_tag": case["age_tag"],
            "score_tag": case["score_tag"],
        }

        with tab_viz:
            chart_type = render_graficas(case, resumen, filtros, on_analizar=send_copilot_message)

        with tab_dictamen:
            render_dictamen(case, resumen, filtros, chart_type)

        with tab_audit:
            render_auditoria()

        with tab_resultados:
            render_resultados()

        with tab_politicas:
            render_politicas()

        with tab_contratos:
            render_contratos()

    with col_chat:
        render_chat(case)


if __name__ == "__main__":
    main()
