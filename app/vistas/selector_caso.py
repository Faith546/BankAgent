"""Selector de caso: filtro de canal y casos en alerta. Va arriba de las paginas financieras."""

from __future__ import annotations

from typing import Any

import duckdb
import streamlit as st

from app.estado import reset_case_state
from src.config import (
    DUCKDB_PATH,
    MAX_NCL_RATE_PCT,
    MAX_OVER30_RATE_PCT,
    MIN_MATURE_MOB,
    VALID_CHANNELS,
)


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


def _clave(caso: dict[str, Any]) -> str:
    return f"{caso['channel']}|{caso['age_tag']}|{caso['score_tag']}"


def _etiqueta(caso: dict[str, Any]) -> str:
    return (
        f"{caso['channel']} · Score {caso['score_tag']} · NCL {caso['ncl_rate_pct']}% "
        f"({caso['case_id']})"
    )


def caso_activo() -> dict[str, Any] | None:
    """Caso para las paginas sin selector (Copiloto): el ultimo elegido o el primero."""
    alertas = load_parametric_alerts(channel_filter=st.session_state.get("canal_filtro", "Todos"))
    if not alertas:
        return None
    guardada = st.session_state.get("selected_case_key", "")
    for caso in alertas:
        if _clave(caso) == guardada:
            return caso
    return alertas[0]


def render_selector_caso() -> dict[str, Any] | None:
    """Barra de arriba: canal a la izquierda, casos en alerta a la derecha. Regresa el caso."""
    previo = st.session_state.get("canal_filtro", "Todos")
    # con key fija y sin default el widget no se reinicia y no hay que dar dos clics
    if "pills_canal" not in st.session_state:
        st.session_state["pills_canal"] = previo
    col_canal, col_caso = st.columns([3, 2], vertical_alignment="bottom")
    with col_canal:
        st.caption("Canal")
        canal = (
            st.pills(
                "Canal",
                options=["Todos", *VALID_CHANNELS],
                selection_mode="single",
                label_visibility="collapsed",
                key="pills_canal",
            )
            or previo
        )
    # se guarda aparte porque Streamlit borra los widgets de las paginas que no se muestran
    st.session_state["canal_filtro"] = canal
    alertas = load_parametric_alerts(channel_filter=canal)

    with col_caso:
        if not alertas:
            st.info("Ningún segmento supera los límites en este canal.")
            return None
        claves = [_clave(a) for a in alertas]
        por_clave = dict(zip(claves, alertas))
        # si el caso guardado no esta en este canal, empezamos por el primero
        if st.session_state.get("selector_caso") not in claves:
            guardada = st.session_state.get("selected_case_key", "")
            st.session_state["selector_caso"] = guardada if guardada in claves else claves[0]
        elegida = st.selectbox(
            f"Casos en alerta ({len(alertas)})",
            options=claves,
            format_func=lambda c: _etiqueta(por_clave[c]),
            key="selector_caso",
            help=(
                f"Segmentos con cuentas de {MIN_MATURE_MOB}+ meses cuya pérdida neta (NCL) "
                f"pasa de {MAX_NCL_RATE_PCT}% o cuya cartera con más de 30 días de atraso "
                f"(Over30) pasa de {MAX_OVER30_RATE_PCT}%."
            ),
        )

    caso = por_clave[elegida]
    if st.session_state["selected_case_key"] != _clave(caso):
        reset_case_state(_clave(caso))
    return caso
