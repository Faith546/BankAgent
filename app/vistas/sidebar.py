"""Barra lateral: el menu lo pone st.navigation, aqui va lo que cambia segun la seccion."""

from __future__ import annotations

import streamlit as st
from PIL import Image

from app.constantes import PROJECT_ROOT, SECCION_COPILOTO
from src.config import (
    APRENDIZAJE_CADA_PREGUNTAS,
    OLLAMA_MODEL,
    OLLAMA_NUM_CTX,
    OLLAMA_REASONING,
)
from src.skills.prompt_contract_generator import list_approved_prompt_contracts
from src.skills.recuerdame import aprendizaje


@st.cache_data
def _recortar(ruta: str) -> Image.Image:
    # quitamos el margen transparente para que el logo ocupe todo el alto que deja streamlit
    imagen = Image.open(ruta).convert("RGBA")
    return imagen.crop(imagen.getchannel("A").getbbox())


def render_logo() -> None:
    """Logo arriba del menu lateral, con la barra escondida solo se ve el icono."""
    estaticos = PROJECT_ROOT / "app" / "static"
    st.logo(
        _recortar(str(estaticos / "logo_banamex_oficial.png")),
        icon_image=_recortar(str(estaticos / "icono_banamex_oficial.png")),
        size="large",
    )


def render_sidebar(seccion: str) -> None:
    with st.sidebar:
        if seccion == SECCION_COPILOTO:
            # mostramos como va aprendiendo la politica el estilo que le gusta al usuario
            with st.container(border=True):
                st.markdown("**:material/psychology: Lo que el agente ha aprendido de ti**")
                tabla_estilos = aprendizaje.leer_json(aprendizaje.ruta_politica, {}).get(
                    "agente", {}
                )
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
        modelo_mostrar = (
            st.session_state.get("modelo_ollama_activo", OLLAMA_MODEL)
            if seccion == SECCION_COPILOTO
            else OLLAMA_MODEL
        )
        st.caption(
            f":material/memory: `{modelo_mostrar}` · think `{think_tag}` "
            f"· ctx `{OLLAMA_NUM_CTX:,}`"
        )
