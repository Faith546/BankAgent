"""Lado financiero: encabezado del caso, graficas y resumen contable del segmento."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import pandas as pd
import streamlit as st

from app.constantes import (
    CHART_ALCANCE_PORTAFOLIO,
    CHART_AYUDA,
    CHART_CON_NOTA_COLA,
    CHART_LABELS,
    CHART_PREGUNTA,
    CHART_TECNICOS,
    NOTA_COLA_MOB,
)
from app.figuras import resumir_figura
from app.textos import edad_legible, frase_segmento
from src.config import MAX_NCL_RATE_PCT, MAX_OVER30_RATE_PCT
from src.skills.cubo_sql_tools import obtener_resumen_portafolio
from src.skills.viz_tools import ChartType, build_plotly_figure


def render_encabezado(case: dict[str, Any]) -> None:
    """Titulo del caso, con su descripcion y por que esta en alerta."""
    st.markdown(f"## :material/analytics: {case['channel']}")
    st.caption(
        f"Caso {case['case_id']} · Edad: {edad_legible(case['age_tag'])} · "
        f"{case['cohortes']} cohortes (grupos de cuentas abiertas el mismo mes)"
    )
    st.caption(frase_segmento(case, MAX_NCL_RATE_PCT, MAX_OVER30_RATE_PCT))


def cargar_resumen(case: dict[str, Any]) -> dict[str, Any]:
    """Resumen del segmento desde DuckDB, lo comparten graficas y dictamen."""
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


def render_graficas(
    case: dict[str, Any],
    resumen: dict[str, Any],
    filtros: dict[str, Any],
    on_analizar: Callable[..., None],
) -> ChartType:
    """Pestaña de graficas financieras. Regresa la grafica elegida, el dictamen la exporta."""
    with st.expander(":material/help: ¿Cómo leer esta pantalla?"):
        st.markdown(
            "- **MOB**: meses de vida de la cuenta. MOB 0 es el mes en que se abre.\n"
            "- **NCL**: pérdida neta (lo que se pierde después de cobranza) sobre el saldo.\n"
            "- **Over30**: porcentaje del saldo con más de 30 días de atraso.\n"
            f"- **Límites**: NCL máximo {MAX_NCL_RATE_PCT}% y Over30 máximo "
            f"{MAX_OVER30_RATE_PCT}%. Pasarse pone el segmento en alerta.\n"
            "- La tabla *Resumen contable* de abajo sale directo de la base de datos."
        )
    # la grafica elegida se guarda aparte para que el dictamen exporte la misma
    inicial = st.session_state.get("grafica_elegida", "curva_maduracion_s")
    # con key fija y sin default el widget no se duplica y cambia al primer clic
    if "pills_grafica" not in st.session_state:
        st.session_state["pills_grafica"] = inicial
    with st.container(border=True):
        chart_type: ChartType = (
            st.pills(
                "¿Qué quieres ver?",
                options=list(CHART_LABELS.keys()),
                format_func=lambda k: CHART_LABELS[k],
                selection_mode="single",
                label_visibility="collapsed",
                key="pills_grafica",
            )
            or inicial
        )
        st.session_state["grafica_elegida"] = chart_type

        # el mapa de riesgo y la matriz comparan segmentos, por eso no se filtran por el caso
        alcance_portafolio = CHART_ALCANCE_PORTAFOLIO.get(chart_type)
        segmento = (
            f"{case['channel']} · Score {case['score_tag']} · {edad_legible(case['age_tag'])}"
        )
        st.markdown(f"**{CHART_PREGUNTA[chart_type]}**")
        st.caption(f"Alcance: {alcance_portafolio or segmento}")
        st.caption(f":material/help: **Cómo leerla.** {CHART_AYUDA[chart_type]}")

        fig = build_plotly_figure(
            tipo_grafica=chart_type, filtros={} if alcance_portafolio else filtros
        )
        st.plotly_chart(fig, use_container_width=True)
        if chart_type in CHART_CON_NOTA_COLA:
            st.caption(f":material/info: {NOTA_COLA_MOB}")
        # Guardamos la grafica actual para cuando el usuario pregunte por ella en chat
        st.session_state["grafica_actual"] = {
            "titulo": f"{CHART_TECNICOS[chart_type]} ({CHART_LABELS[chart_type]})",
            "datos": resumir_figura(fig),
            "segmento": (
                f"{alcance_portafolio}, no depende del segmento elegido"
                if alcance_portafolio
                else f"canal {case['channel']}, edad {case['age_tag']}, score {case['score_tag']}"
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
                    f"Analiza la gráfica {CHART_TECNICOS[chart_type]} "
                    f"({CHART_LABELS[chart_type]})",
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
            columns=["Concepto", "Valor"],
        )
        st.dataframe(summary_df, use_container_width=True, hide_index=True)
    return chart_type
