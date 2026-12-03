"""Consola Híbrida Ejecutiva en Streamlit — Asistente de Portafolio Banamex (MVP).

Sigue las mejores prácticas de diseño y tematización de Streamlit:
- Tema corporativo nativo en `.streamlit/config.toml` (light/dark + sidebar navy).
- Jerarquía visual con `st.sidebar`, tarjetas `st.container(border=True)`,
  `st.badge`, `st.navigation`, `st.pills` e íconos Material.

Este archivo solo arma la navegación. El menú lateral tiene dos secciones y cada
página vive en `app/vistas/`:
- Análisis financiero: Gráficas, Dictamen y Auditoría (con el selector de caso arriba).
- Copiloto: Chat (con su panel de Resultados), Políticas de riesgo y Contratos.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.constantes import SECCION_COPILOTO, SECCION_FINANCIERO  # noqa: E402
from app.estado import init_session_state  # noqa: E402
from app.vistas.chat import render_chat, send_copilot_message  # noqa: E402
from app.vistas.contratos import render_contratos  # noqa: E402
from app.vistas.dictamen import render_auditoria, render_dictamen  # noqa: E402
from app.vistas.financiero import (  # noqa: E402
    cargar_resumen,
    render_encabezado,
    render_graficas,
)
from app.vistas.observabilidad import render_observabilidad  # noqa: E402
from app.vistas.politicas import render_politicas  # noqa: E402
from app.vistas.selector_caso import caso_activo, render_selector_caso  # noqa: E402
from app.vistas.sidebar import render_logo, render_sidebar  # noqa: E402
from src.config import DUCKDB_PATH  # noqa: E402

# las paginas se crean en main(), aqui se guardan para poder saltar de una a otra
_PAGINAS: dict[str, Any] = {}


def _filtros(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "channel": case["channel"],
        "age_tag": case["age_tag"],
        "score_tag": case["score_tag"],
    }


def _caso_con_encabezado() -> dict[str, Any] | None:
    """Selector de caso y titulo del caso, arriba de las tres paginas financieras."""
    case = render_selector_caso()
    if case is None:
        return None
    render_encabezado(case)
    return case


def _analizar_y_abrir_chat(*args: Any, **kwargs: Any) -> None:
    """Manda la grafica al Copiloto y salta a su chat para ver la respuesta."""
    send_copilot_message(*args, **kwargs)
    st.switch_page(_PAGINAS["chat"])


def pagina_graficas() -> None:
    case = _caso_con_encabezado()
    if case is None:
        return
    resumen = cargar_resumen(case)
    render_graficas(case, resumen, _filtros(case), on_analizar=_analizar_y_abrir_chat)


def pagina_dictamen() -> None:
    case = _caso_con_encabezado()
    if case is None:
        return
    resumen = cargar_resumen(case)
    # el dictamen exporta la grafica que se eligio por ultima vez en Gráficas
    chart_type = st.session_state.get("grafica_elegida", "curva_maduracion_s")
    render_dictamen(case, resumen, _filtros(case), chart_type)


def pagina_auditoria() -> None:
    if _caso_con_encabezado() is None:
        return
    render_auditoria()


def pagina_chat() -> None:
    case = caso_activo()
    if case is None:
        st.info("No hay casos en alerta para consultar. Revisa la base de datos.")
        return
    render_chat(case)


def _botones_rojos() -> None:
    # pintamos los botones secundarios con el color principal del tema
    rojo = st.get_option("theme.primaryColor")
    st.markdown(
        f"""
        <style>
        button[kind="secondary"], button[kind="secondaryFormSubmit"] {{
            background-color: {rojo};
            border-color: {rojo};
            color: #FFFFFF;
        }}
        button[kind="secondary"]:hover, button[kind="secondaryFormSubmit"]:hover {{
            filter: brightness(0.9);
            color: #FFFFFF;
            border-color: {rojo};
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def main() -> None:
    st.set_page_config(
        page_title="Banamex Risk Agent — Consola Ejecutiva",
        page_icon=":material/account_balance:",
        layout="wide",
        initial_sidebar_state="expanded",
    )
    init_session_state()
    render_logo()
    _botones_rojos()

    if not DUCKDB_PATH.exists():
        st.error(
            f"No se encontró la base DuckDB en `{DUCKDB_PATH}`. "
            "Ejecuta primero `uv run python -m src.data.init_db`."
        )
        return

    _PAGINAS.update(
        graficas=st.Page(
            pagina_graficas,
            title="Gráficas",
            icon=":material/show_chart:",
            default=True,
        ),
        dictamen=st.Page(
            pagina_dictamen,
            title="Dictamen",
            icon=":material/edit_document:",
            url_path="dictamen",
        ),
        auditoria=st.Page(
            pagina_auditoria,
            title="Auditoría",
            icon=":material/database:",
            url_path="auditoria",
        ),
        chat=st.Page(pagina_chat, title="Chat", icon=":material/forum:", url_path="chat"),
        politicas=st.Page(
            render_politicas,
            title="Políticas de riesgo",
            icon=":material/policy:",
            url_path="politicas",
        ),
        contratos=st.Page(
            render_contratos,
            title="Contratos",
            icon=":material/contract:",
            url_path="contratos",
        ),
        observabilidad=st.Page(
            render_observabilidad,
            title="Métricas y DevOps",
            icon=":material/monitoring:",
            url_path="metricas",
        ),
    )
    pagina = st.navigation(
        {
            SECCION_FINANCIERO: [
                _PAGINAS[k] for k in ("graficas", "dictamen", "auditoria", "observabilidad")
            ],
            SECCION_COPILOTO: [_PAGINAS[k] for k in ("chat", "politicas", "contratos")],
        }
    )
    titulos_copiloto = {_PAGINAS[k].title for k in ("chat", "politicas", "contratos")}
    render_sidebar(SECCION_COPILOTO if pagina.title in titulos_copiloto else SECCION_FINANCIERO)

    # Aviso de nuevo contenido (Streamlit no cambia de pagina solo)
    aviso_resultados = st.session_state.pop("aviso_resultados", None)
    if aviso_resultados:
        st.toast(aviso_resultados, icon=":material/inventory_2:")

    pagina.run()


if __name__ == "__main__":
    main()
