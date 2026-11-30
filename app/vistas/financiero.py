"""Lado financiero: encabezado, tarjetas KPI, graficas y resumen contable del segmento."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pandas as pd
import streamlit as st

from app.constantes import CHART_LABELS
from app.figuras import resumir_figura
from src.config import MAX_NCL_RATE_PCT, MAX_OVER30_RATE_PCT, MIN_MATURE_MOB
from src.skills.cubo_sql_tools import obtener_resumen_portafolio
from src.skills.viz_tools import ChartType, build_plotly_figure


def render_encabezado(case: dict[str, Any]) -> None:
    """Titulo del caso y badges de estado."""
    header_l, header_r = st.columns([3, 1.4], vertical_alignment="bottom")
    with header_l:
        st.markdown(
            f"## :material/analytics: {case['case_id']} — {case['channel']} · {case['score_tag']}"
        )
        st.caption(
            f"Segmento de edad `{case['age_tag']}` · "
            f"{case['cohortes']} cohortes monitoreadas en DuckDB"
        )
    with header_r:
        with st.container(horizontal=True, horizontal_alignment="right"):
            if case["ncl_rate_pct"] > MAX_NCL_RATE_PCT:
                st.badge("Fuera de Apetito", icon=":material/gpp_bad:", color="red")
            elif case["ncl_rate_pct"] >= 12.0:
                st.badge("Vigilancia", icon=":material/visibility:", color="orange")
            else:
                st.badge("En Apetito", icon=":material/verified_user:", color="green")
            st.badge(f"MOB ≥ {MIN_MATURE_MOB}", color="blue")


def cargar_resumen(case: dict[str, Any]) -> dict[str, Any]:
    """Resumen del segmento desde DuckDB, lo comparten KPI, graficas y dictamen."""
    resumen = json.loads(
        obtener_resumen_portafolio.invoke(
            {
                "channel": case["channel"],
                "age_tag": case["age_tag"],
                "score_tag": case["score_tag"],
            }
        )
    )["data"]
    return resumen


def render_kpis(resumen: dict[str, Any]) -> None:
    """Tarjetas KPI con deltas contra los limites de la politica."""
    ncl_val = float(resumen["ncl_rate_pct"] or 0.0)
    over30_val = float(resumen["over30_rate_pct"] or 0.0)
    roa_val = float(resumen["net_roa_pct"] or 0.0)

    k1, k2, k3, k4 = st.columns(4, gap="small")
    k1.metric(
        "Cuentas Iniciales (MOB 0)",
        f"{resumen['cuentas_iniciales_mob0']:,}",
        delta=f"Líneas: ${resumen['lineas_credito_iniciales_mob0'] / 1e6:,.1f}M",
        delta_color="off",
        border=True,
    )
    k2.metric(
        "Severidad NCL / ENR",
        f"{ncl_val:.2f}%",
        delta=f"{ncl_val - MAX_NCL_RATE_PCT:+.2f} pp vs límite {MAX_NCL_RATE_PCT}%",
        delta_color="inverse",
        border=True,
    )
    k3.metric(
        "Morosidad Over30 / ENR",
        f"{over30_val:.2f}%",
        delta=f"{over30_val - MAX_OVER30_RATE_PCT:+.2f} pp vs límite {MAX_OVER30_RATE_PCT}%",
        delta_color="inverse",
        border=True,
    )
    k4.metric(
        "Utilidad Neta Acumulada",
        f"${resumen['utilidad_neta'] / 1e6:,.2f}M",
        delta=f"ROA Neto: {roa_val:.2f}%",
        delta_color="normal" if roa_val >= 0 else "inverse",
        border=True,
    )


def render_graficas(
    case: dict[str, Any],
    resumen: dict[str, Any],
    filtros: dict[str, Any],
    on_analizar: Callable[..., None],
) -> ChartType:
    """Pestaña de graficas financieras. Regresa la grafica elegida, el dictamen la exporta."""
    with st.container(border=True):
        chart_type: ChartType = (
            st.pills(
                "Selecciona visualización",
                options=list(CHART_LABELS.keys()),
                format_func=lambda k: CHART_LABELS[k],
                default="curva_maduracion_s",
                selection_mode="single",
                label_visibility="collapsed",
            )
            or "curva_maduracion_s"
        )

        fig = build_plotly_figure(tipo_grafica=chart_type, filtros=filtros)
        st.plotly_chart(fig, use_container_width=True)
        # Guardamos la grafica actual para cuando el usuario pregunte por ella en chat
        st.session_state["grafica_actual"] = {
            "titulo": CHART_LABELS[chart_type],
            "datos": resumir_figura(fig),
            "segmento": (
                f"canal {case['channel']}, edad {case['age_tag']}, score {case['score_tag']}"
            ),
        }

        # el copiloto analiza la grafica con sus datos, no con una captura
        if st.button(
            "Analizar esta gráfica con el Copiloto",
            icon=":material/insights:",
            key=f"analizar_grafica_{chart_type}",
        ):
            with st.spinner("El Copiloto está analizando la gráfica..."):
                on_analizar(
                    f"Analiza la gráfica {CHART_LABELS[chart_type]}",
                    case["case_id"],
                    datos_grafica=st.session_state["grafica_actual"],
                )
            st.session_state["aviso_resultados"] = (
                "El análisis de la gráfica está en el chat del Copiloto"
            )
            st.rerun()

    with st.expander(
        ":material/table_view: Resumen Contable del Segmento (DuckDB)", expanded=False
    ):
        summary_df = pd.DataFrame(
            [
                (
                    "Ingresos acumulados (REVENUE)",
                    f"${resumen['ingresos_acumulados']:,.2f}",
                ),
                ("Pérdida bruta (GCLAMTS)", f"${resumen['perdida_bruta_gcl']:,.2f}"),
                (
                    "Recuperación cobranza (RECOVERYAMTS)",
                    f"${resumen['recuperacion_cobranza']:,.2f}",
                ),
                ("Eficiencia recuperación (%)", f"{resumen['recovery_rate_pct']}%"),
                ("Pérdida neta (NCLAMTS)", f"${resumen['perdida_neta_ncl']:,.2f}"),
                ("Gastos totales (EXPENSES_TOTAL)", f"${resumen['gastos_totales']:,.2f}"),
                ("Utilidad neta (NET_PROFIT)", f"${resumen['utilidad_neta']:,.2f}"),
            ],
            columns=["Métrica", "Valor Verificado"],
        )
        st.dataframe(summary_df, use_container_width=True, hide_index=True)
    return chart_type
