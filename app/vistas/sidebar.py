"""Barra lateral: alertas, cola de investigacion, caso elegido y estilos aprendidos."""

from __future__ import annotations

from typing import Any

import duckdb
import streamlit as st

from app.estado import reset_case_state
from src.config import (
    APRENDIZAJE_CADA_PREGUNTAS,
    DUCKDB_PATH,
    MAX_NCL_RATE_PCT,
    MAX_OVER30_RATE_PCT,
    MIN_MATURE_MOB,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
    OLLAMA_REASONING,
    VALID_CHANNELS,
)
from src.skills.prompt_contract_generator import list_approved_prompt_contracts
from src.skills.recuerdame import aprendizaje


@st.cache_data(ttl=300)
def load_parametric_alerts(
    channel_filter: str | None = None, limit: int = 25
) -> list[dict[str, Any]]:
    """Consulta segmentos maduros (MOB >= 6) que exceden umbrales de apetito de riesgo."""
    if not DUCKDB_PATH.exists():
        return []

    where_extra = "AND CHANNEL = ?" if channel_filter and channel_filter != "Todos" else ""
    params: list[Any] = [channel_filter, limit] if where_extra else [limit]

    con = duckdb.connect(str(DUCKDB_PATH), read_only=True)
    try:
        rows = con.execute(
            f"""
            SELECT
                CHANNEL,
                AGE_TAG,
                SCORE_TAG,
                COUNT(DISTINCT COHORT_ID) AS cohortes,
                ROUND((SUM(NCLAMTS) / NULLIF(SUM(ENRAMTS), 0)) * 100.0, 2) AS ncl_rate_pct,
                ROUND((SUM(OVER30AMTS) / NULLIF(SUM(ENRAMTS), 0)) * 100.0, 2) AS over30_rate_pct,
                ROUND(SUM(REVENUE) - SUM(NCLAMTS) - SUM(EXPENSES_TOTAL), 2) AS utilidad_neta,
                ROUND(SUM(ENRAMTS), 2) AS enr_total
            FROM v_cubo_metricas
            WHERE MOB >= {MIN_MATURE_MOB} {where_extra}
            GROUP BY CHANNEL, AGE_TAG, SCORE_TAG
            HAVING (SUM(NCLAMTS) / NULLIF(SUM(ENRAMTS), 0)) * 100.0 > {MAX_NCL_RATE_PCT}
                OR (SUM(OVER30AMTS) / NULLIF(SUM(ENRAMTS), 0)) * 100.0 > {MAX_OVER30_RATE_PCT}
            ORDER BY ncl_rate_pct DESC, enr_total DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
    finally:
        con.close()

    return [
        {
            "case_id": f"CASO-2026-{idx:04d}",
            "channel": r[0],
            "age_tag": r[1],
            "score_tag": r[2],
            "cohortes": r[3],
            "ncl_rate_pct": r[4],
            "over30_rate_pct": r[5],
            "utilidad_neta": r[6],
            "enr_total": r[7],
        }
        for idx, r in enumerate(rows, start=1)
    ]


def render_sidebar() -> dict[str, Any] | None:
    with st.sidebar:
        st.markdown("### :material/account_balance: Banamex Risk Agent")
        st.caption("Consola Local de Portafolio de Tarjetas")
        st.divider()

        channel_filter = st.selectbox(
            "Filtrar alertas por canal",
            options=["Todos", *VALID_CHANNELS],
            index=0,
        )
        alerts = load_parametric_alerts(channel_filter=channel_filter)

        st.markdown(f"#### :material/warning: Alertas Activas ({len(alerts)})")
        st.caption(
            f"Cohortes MOB ≥ {MIN_MATURE_MOB} | "
            f"NCL > {MAX_NCL_RATE_PCT}% u Over30 > {MAX_OVER30_RATE_PCT}%"
        )

        if not alerts:
            st.info("Sin segmentos fuera de umbral para este canal.")
            return None

        labels = [
            f"{a['case_id']} · {a['channel']} · {a['score_tag']} ({a['ncl_rate_pct']}%)"
            for a in alerts
        ]
        selected_idx = st.radio(
            "Cola de investigación",
            options=range(len(alerts)),
            format_func=lambda i: labels[i],
            label_visibility="collapsed",
        )
        case = alerts[selected_idx]
        case_key = f"{case['channel']}|{case['age_tag']}|{case['score_tag']}"
        if st.session_state["selected_case_key"] != case_key:
            reset_case_state(case_key)

        st.divider()
        with st.container(border=True):
            st.markdown(f"**{case['case_id']}**")
            st.caption(
                f"Canal: **{case['channel']}**  \n"
                f"Edad: **{case['age_tag']}**  \n"
                f"Score: **{case['score_tag']}**  \n"
                f"Cohortes: **{case['cohortes']}**"
            )

        st.divider()
        # mostramos como va aprendiendo la politica el estilo que le gusta al usuario
        with st.container(border=True):
            st.markdown("**:material/psychology: Lo que el agente ha aprendido de ti**")
            tabla_estilos = aprendizaje.leer_json(aprendizaje.ruta_politica, {}).get("agente", {})
            probabilidades = tabla_estilos.get("probabilidades", {})
            if set(probabilidades) != set(aprendizaje.acciones):
                probabilidades = aprendizaje.softmax({a: 0.0 for a in aprendizaje.acciones})
            for estilo, probabilidad in probabilidades.items():
                nombre = aprendizaje.nombres_acciones.get(estilo, estilo)
                st.progress(probabilidad, text=f"{nombre} {probabilidad:.0%}")
            st.caption(
                f"Aprendido de {tabla_estilos.get('n', 0)} respuestas "
                f"(se actualiza cada {APRENDIZAJE_CADA_PREGUNTAS} preguntas)."
            )

        st.divider()
        with st.container(border=True):
            st.markdown("**:material/contract: Perfil de Agente Activo**")
            approved_contracts = list_approved_prompt_contracts()
            contract_options = ["__default__", *[c["contract_id"] for c in approved_contracts]]
            contract_labels = {
                "__default__": "Analista General Banamex (Default)",
                **{c["contract_id"]: c["agent_name_es"] for c in approved_contracts},
            }
            current_cid = st.session_state.get("active_contract_id", "__default__")
            if current_cid not in contract_options:
                current_cid = "__default__"
            chosen_cid = st.selectbox(
                "Perfil de agente (Prompt Contract)",
                options=contract_options,
                index=contract_options.index(current_cid),
                format_func=lambda cid: contract_labels[cid],
                label_visibility="collapsed",
                key="sidebar_contract_selector",
            )
            st.session_state["active_contract_id"] = chosen_cid
            if chosen_cid != "__default__":
                st.caption("Perfil personalizado activo (reglas de seguridad intactas).")

        st.divider()
        think_tag = "ON" if OLLAMA_REASONING else "OFF"
        st.caption(
            f":material/memory: `{OLLAMA_MODEL}` · think `{think_tag}` · ctx `{OLLAMA_NUM_CTX:,}`"
        )
        return case
