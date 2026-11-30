"""Estado de sesion de Streamlit: valores iniciales y reinicio al cambiar de caso.

Claves de `st.session_state` y quien las usa:
- caso y dictamen: selected_case_key, draft_dictamen, evidence, git_diff_text,
  guardrail_issues, last_outputs (las escriben la barra lateral y el dictamen)
- chat: chat_activo, chat_history, modelo_elegido, preguntas_sesion, last_quick_prompt
- graficas: grafica_actual (la escribe la pestaña de graficas y la lee el chat)
- compartidas: sql_queries y token_usage (las escriben el dictamen y el chat, las lee
  Auditoria) y aviso_resultados (lo escriben las graficas y el chat, lo lee main)
"""

from __future__ import annotations

from typing import Any

import streamlit as st

from src.skills.recuerdame import chats as memoria


def init_session_state() -> None:
    defaults: dict[str, Any] = {
        "selected_case_key": "",
        "draft_dictamen": "",
        "sql_queries": [],
        "evidence": [],
        "guardrail_issues": [],
        "chat_history": [],
        "last_outputs": {},
        "git_diff_text": "",
        "token_usage": {},
        "last_quick_prompt": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    # cada vez que se entra a la app se abre un chat nuevo, si el mas reciente quedo vacio se reusa
    if "chat_activo" not in st.session_state:
        guardados = memoria.listar_chats()
        if guardados and not guardados[0]["mensajes"]:
            st.session_state["chat_activo"] = guardados[0]
        else:
            st.session_state["chat_activo"] = memoria.crear_chat()
    # el historial que se muestra es el mismo que se guarda en el json del chat
    st.session_state["chat_history"] = st.session_state["chat_activo"]["mensajes"]


def reset_case_state(case_key: str) -> None:
    st.session_state["selected_case_key"] = case_key
    st.session_state["draft_dictamen"] = ""
    st.session_state["sql_queries"] = []
    st.session_state["evidence"] = []
    st.session_state["guardrail_issues"] = []
    st.session_state["git_diff_text"] = ""
    st.session_state["last_outputs"] = {}
