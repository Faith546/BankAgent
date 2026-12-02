"""Copiloto Investigador: el chat, su historial, el aprendizaje y lo que manda a Resultados."""

from __future__ import annotations

import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

import plotly.io as pio
import streamlit as st
import streamlit.components.v1 as components

from app.constantes import PROJECT_ROOT
from app.estado import resolve_active_contract
from app.figuras import resumir_figura
from app.vistas.resultados import render_panel_resultados
from src.agent.graph import build_agent_graph, make_initial_state
from src.agent.guardrails import explicar_cifras
from src.config import (
    APRENDIZAJE_CADA_PREGUNTAS,
    HISTORIAL_CHARS,
    OLLAMA_BASE_URL,
    OLLAMA_MODEL,
    OLLAMA_MODELOS,
)
from src.observability.telemetry import (
    TelemetryEvent,
    build_model_catalog,
    list_installed_ollama_models,
    log_graph_run,
    log_telemetry_event,
    resolve_available_model,
)
from src.skills.estadistica_tools import notas_de_madurez
from src.skills.interpretacion import rag_dinamico
from src.skills.interpretacion.analisis import (
    analizar_datos_grafica,
    leer_documento,
    leer_intencion,
    responder_con_documentos,
    responder_conversacion,
)
from src.skills.interpretacion.dominio import aviso_fuera, es_del_dominio
from src.skills.recuerdame import aprendizaje
from src.skills.recuerdame import chats as memoria
from src.skills.report_tools import generar_reporte_chat as generar_reporte
from src.skills.report_tools import grafica_chat
from src.skills.table_tools import (
    dataframe_to_payload,
    extraer_tablas_desde_tools,
    markdown_to_dataframe,
    solicita_tabla,
)
from src.skills.viz_tools import graficas_del_agente

# lo que se muestra al elegir modelo, de menor a mayor capacidad
MODELOS_DESCRIPCION: dict[str, str] = {
    "Rápido": "Respuestas ágiles, para consultas simples.",
    "Normal": "Equilibrio entre velocidad y detalle.",
    "Potente": "Análisis más profundo, tarda más.",
}

# ancho relativo del chat y del panel de resultados cuando el panel esta abierto
ANCHO_CHAT_Y_PANEL = [1, 1]

# la entrada queda pegada al fondo (como ChatGPT o Claude) y el aviso va debajo de ella
CSS_CHAT = """
<style>

[data-testid="stBottomBlockContainer"] {
    padding-bottom: 1rem !important;
}
[data-testid="stBottom"] [data-testid="stChatInput"] {
    margin-bottom: 0;
}
.st-key-chat_header {
    position: sticky;
    top: 3.5rem;
    z-index: 100;
    padding: 0.5rem 0;
    border-bottom: 1px solid rgba(128, 128, 128, 0.25);
}
.st-key-chat_cuerpo [data-testid="stHorizontalBlock"] {
    align-items: stretch;
}
.st-key-chat_cuerpo [data-testid="stColumn"] > [data-testid="stVerticalBlock"] {
    height: 100%;
}
.st-key-chat_panel {
    position: sticky;
    top: 4rem;
    max-height: calc(100vh - 11rem);
    overflow-y: auto;
}
</style>
"""

# con el panel abierto el cuadro de texto y su aviso se quedan solo en la mitad izquierda,
# igual que el chat. 2rem es la mitad del espacio entre las dos columnas
CSS_PANEL_ABIERTO = """
<style>
[data-testid="stBottom"] [data-testid="stChatInput"] {
    max-width: calc(50% - 2rem);
}

.st-key-chat_panel {
    border-left: 1px solid rgba(128, 128, 128, 0.25);
    padding-left: 1.5rem;
}
</style>
"""

# el encabezado fijo toma el color de fondo de la app para no ser transparente al hacer scroll
JS_FIJAR_ENCABEZADO = """
try {
  const doc = window.parent.document;
  const enc = doc.querySelector('.st-key-chat_header');
  const app = doc.querySelector('.stApp');
  if (enc && app) { enc.style.backgroundColor = getComputedStyle(app).backgroundColor; }
} catch (e) {}
"""

# baja la pagina hasta el ultimo mensaje cuando llega uno nuevo
JS_BAJAR_CHAT = """
try {
  const zona = window.parent.document.querySelector('[data-testid="stMain"]');
  if (zona) { zona.scrollTo({ top: zona.scrollHeight }); }
} catch (e) {}
"""

# Sugerencias clicables al abrir un chat vacío (cubren cubo, tablas, gráficas y RAG)
QUICK_PROMPTS: list[tuple[str, str, str]] = [
    (
        ":material/table_chart:",
        "Tabla por canal",
        "Dame una tabla con la pérdida neta (NCL/ENR) por canal en MOB >= 6",
    ),
    (
        ":material/compare_arrows:",
        "Cosechas 2024 vs 2025",
        "Compara la pérdida neta de todo el portafolio, cosechas 2024 contra 2025",
    ),
    (
        ":material/policy:",
        "Políticas de riesgo (RAG)",
        "¿Cuáles son los límites de pérdida neta, morosidad Over30 y recuperación en el manual?",
    ),
    (
        ":material/description:",
        "Documentos cargados (RAG)",
        "Resume los puntos principales de las políticas y documentos cargados en la base",
    ),
    (
        ":material/bar_chart:",
        "Gráfica comparativa",
        "Muéstrame una gráfica comparando Aeropuerto vs Branch en MOB >= 6",
    ),
    (
        ":material/article:",
        "Reporte ejecutivo",
        "Genera un reporte ejecutivo del canal Branch en cohortes maduras",
    ),
]


@st.cache_resource
def _candado_limpieza() -> threading.Lock:
    # un solo candado para toda la app, asi nunca corren dos limpiezas al mismo tiempo
    return threading.Lock()


def _limpiar_en_fondo(candado: threading.Lock) -> None:
    # corre en otro hilo para que el usuario no espere, si falla no afecta al chat
    if not candado.acquire(blocking=False):
        return
    try:
        aprendizaje.limpieza()
    except Exception as exc:  # noqa: BLE001
        print("no se pudo hacer la limpieza en segundo plano", exc)
    finally:
        candado.release()


def _separar_tablas(texto: str) -> tuple[str, list[str]]:
    # Extraemos tablas en markdown de la respuesta para la pestaña de resultados
    resto: list[str] = []
    tablas: list[str] = []
    actual: list[str] = []
    for linea in texto.split("\n") + [""]:
        if linea.strip().startswith("|"):
            actual.append(linea)
            continue
        es_tabla = len(actual) >= 2 and any(re.match(r"^\s*\|?\s*:?-{3,}", x) for x in actual)
        if es_tabla:
            tablas.append("\n".join(actual))
        else:
            resto.extend(actual)
        actual = []
        resto.append(linea)
    return "\n".join(resto[:-1]).strip(), tablas


def _agregar_resultado(chat: dict[str, Any], resultado: dict[str, Any], aviso: str) -> None:
    # lo que genera el agente se guarda en el chat y se muestra en la pestaña de resultados
    resultado["fecha"] = datetime.now().strftime("%d/%m/%Y %H:%M")
    chat.setdefault("resultados", []).append(resultado)
    st.session_state["aviso_resultados"] = aviso
    # el panel se abre solo y salta al resultado nuevo
    st.session_state["panel_resultados_abierto"] = True
    st.session_state[f"panel_sel_{chat['id']}"] = len(chat["resultados"]) - 1


def _comprimir_en_fondo(chat_id: str) -> None:
    # resume lo viejo del chat en otro hilo para que el usuario no espere
    try:
        memoria.comprimir_chat(chat_id)
    except Exception as exc:  # noqa: BLE001
        print("no se pudo comprimir el chat", exc)


def _grafica_en_pantalla(chat) -> dict[str, Any] | None:
    # "esa grafica" es la ultima que se pidio al Copiloto (Resultados), si no ha pedido
    # ninguna es la ultima que se vio en la pagina de Gráficas
    graficas = [r for r in chat.get("resultados", []) if r["tipo"] == "grafica"]
    if not graficas:
        return st.session_state.get("grafica_actual")
    ultima = graficas[-1]
    figuras = [pio.from_json(f) for f in ultima["figuras"]]
    return {
        "titulo": " y ".join(f.layout.title.text or "sin título" for f in figuras),
        "datos": "\n".join(resumir_figura(f) for f in figuras),
        "segmento": f"lo que pidió el usuario, {ultima['titulo']}",
    }


_AYUDA_RE = re.compile(
    r"\b(que\s+puedes\s+hacer|que\s+puedo\s+hacer|como\s+funciona|"
    r"para\s+que\s+sirve|recomendame\s+.*metricas|recomiendame\s+.*metricas|"
    r"que\s+metricas\s+.*empezar|ayuda\s+para\s+empezar)\b",
    re.IGNORECASE,
)


def _es_pregunta_ayuda(texto: str) -> bool:
    """Detecta meta-preguntas sobre capacidades de la app (evita mandarlas a generar_reporte)."""
    norm = (
        (texto or "")
        .lower()
        .replace("á", "a")
        .replace("é", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ú", "u")
    )
    return bool(_AYUDA_RE.search(norm))


_FOLLOWUP_INTERPRETACION_RE = re.compile(
    r"\b("
    r"que\s+significan?\s+(estos?|esos?|la|esa|esta)\s+(datos?|cifras?|numeros?|grafica|tabla|curva)"
    r"|que\s+significa\s+(esto|eso)"
    r"|interpreta(\s+me)?\s+(esto|eso|estos?\s+datos?|la\s+grafica|esta\s+grafica|esa\s+grafica|esta\s+tabla|esa\s+tabla)"
    r"|explica(me)?\s+(esto|eso|estos?\s+datos?|la\s+grafica|esta\s+grafica|esa\s+grafica|esta\s+tabla|esa\s+tabla)"
    r"|analiza\s+(esto|eso|estos?\s+datos?|la\s+grafica|esta\s+grafica|esa\s+grafica|esta\s+tabla|esa\s+tabla)"
    r"|que\s+(ves|muestra|dice|indica)\s+(aqui|ahi|en\s+esta|en\s+esa|la\s+grafica|la\s+tabla)"
    r")\b",
    re.IGNORECASE,
)


def _es_followup_interpretacion(texto: str) -> bool:
    """Detecta follow-ups pidiendo interpretar la gráfica o tabla recién generada."""
    norm = (
        (texto or "")
        .lower()
        .replace("á", "a")
        .replace("é", "e")
        .replace("í", "i")
        .replace("ó", "o")
        .replace("ú", "u")
    )
    return bool(_FOLLOWUP_INTERPRETACION_RE.search(norm))


def _resumir_tabla_resultado(resultado: dict[str, Any], max_filas: int = 25) -> str:
    """Serializa una tabla guardada en Resultados a texto legible para análisis."""
    cols = resultado.get("columnas") or []
    filas = resultado.get("filas") or []
    if not cols or not filas:
        return ""
    lineas = [" | ".join(str(c) for c in cols)]
    for fila in filas[:max_filas]:
        if isinstance(fila, dict):
            lineas.append(" | ".join(str(fila.get(c, "")) for c in cols))
        elif isinstance(fila, (list, tuple)):
            lineas.append(" | ".join(str(v) for v in fila))
    return "\n".join(lineas)


def _ultimo_resultado_interpretable(chat: dict[str, Any]) -> dict[str, Any] | None:
    """Devuelve datos exactos del último resultado (gráfica o tabla) en Resultados."""
    resultados = chat.get("resultados") or []
    if not resultados:
        return st.session_state.get("grafica_actual")
    ultimo = resultados[-1]
    if ultimo.get("tipo") == "grafica":
        return _grafica_en_pantalla(chat)
    if ultimo.get("tipo") == "tabla":
        texto_tabla = _resumir_tabla_resultado(ultimo)
        if texto_tabla:
            titulo = str(ultimo.get("titulo", "Tabla del portafolio"))
            return {
                "titulo": titulo,
                "datos": texto_tabla,
                "segmento": f"tabla recién generada en Resultados: {titulo}",
            }
    return None


def send_copilot_message(user_q: str, case_id: str, archivo=None, datos_grafica=None) -> None:
    t0_msg = time.perf_counter()
    logged_telemetry = False
    # limpiamos y aprendemos en segundo plano con la primera pregunta y luego cada
    # APRENDIZAJE_CADA_PREGUNTAS preguntas
    st.session_state["preguntas_sesion"] = st.session_state.get("preguntas_sesion", 0) + 1
    if (st.session_state["preguntas_sesion"] - 1) % APRENDIZAJE_CADA_PREGUNTAS == 0:
        threading.Thread(
            target=_limpiar_en_fondo, args=(_candado_limpieza(),), daemon=True
        ).start()

    chat = st.session_state["chat_activo"]
    anteriores = [m[1] for m in chat["mensajes"] if m[0] == "user"]

    # El modelo seleccionado clasifica el destino y la opinion sobre la respuesta anterior
    # el selector solo existe en la pagina del chat, fuera de ella se usa el modelo guardado
    elegido = st.session_state.get("modelo_elegido") or st.session_state.get("modelo_guardado")
    online, instalados = _obtener_modelos_ollama()
    catalogo = build_model_catalog(OLLAMA_MODELOS, instalados, ollama_online=online)
    label_activo, modelo = resolve_available_model(
        elegido or "Normal", catalogo, fallback_model=OLLAMA_MODEL
    )
    st.session_state["modelo_guardado"] = label_activo
    st.session_state["modelo_ollama_activo"] = modelo
    respuestas = [m[1] for m in chat["mensajes"] if m[0] == "assistant"]
    intencion = leer_intencion(user_q, respuestas[-1] if respuestas else "", modelo)

    # si pregunta por "esa grafica" o pide interpretar "estos datos", usamos el resultado reciente
    pidio_tabla_explicita = solicita_tabla(user_q)
    if archivo is None and datos_grafica is None and not pidio_tabla_explicita:
        if intencion.destino == "grafica_en_pantalla":
            datos_grafica = _grafica_en_pantalla(chat)
        elif _es_followup_interpretacion(user_q):
            datos_grafica = _ultimo_resultado_interpretable(chat)

    # vemos que tipo de pregunta es para saber a donde mandarla
    es_ayuda = archivo is None and datos_grafica is None and _es_pregunta_ayuda(user_q)
    if archivo is not None:
        tipo = "documento"
    elif datos_grafica is not None:
        tipo = "grafica_panel"
    elif es_ayuda or pidio_tabla_explicita:
        # Meta-preguntas de ayuda y solicitudes de tabla siempre van al agente (nunca a reporte)
        tipo = "agente"
    elif intencion.destino in ("reporte", "grafica", "conversacion"):
        tipo = intencion.destino
    else:
        tipo = "agente"
    # la politica escoge el estilo solo en preguntas de datos al agente (no en meta-ayuda)
    accion = aprendizaje.elegir_accion(tipo) if (tipo == "agente" and not es_ayuda) else None
    # Si el usuario pidio un estilo explicito lo aplicamos tambien en documentos y graficas
    # y esa respuesta no cuenta para aprender porque no la escogio la politica
    forzado = (
        not es_ayuda
        and tipo in ("agente", "documento", "grafica_panel")
        and (intencion.opinion in aprendizaje.pedido_a_estilo or pidio_tabla_explicita)
    )
    if forzado:
        accion = (
            "con_tabla"
            if pidio_tabla_explicita
            else aprendizaje.pedido_a_estilo[intencion.opinion]
        )
    # si no hay estilo, documentos y graficas usan su formato de siempre
    estilo = aprendizaje.acciones.get(accion, "")
    historial = memoria.ultimos_mensajes(chat, limite=HISTORIAL_CHARS)

    chat["mensajes"].append(["user", user_q])
    # con la primera pregunta el agente le pone nombre clave al chat
    if len(chat["mensajes"]) == 1:
        chat = memoria.nombrar_chat(chat)
        st.session_state["chat_activo"] = chat

    ruta = ""
    figuras = []
    # si el usuario mando un archivo lo guardamos en el rag del chat y respondemos con sus pedazos
    if tipo == "documento":
        try:
            texto = leer_documento(archivo.getvalue(), archivo.name)
            # filtro de dominio, si el archivo no es de banca no se analiza ni se guarda en el rag
            if not es_del_dominio(texto):
                answer = aviso_fuera
            else:
                rag_dinamico.guardar_documento(chat["id"], archivo.name, texto)
                chat["documento"] = {"nombre": archivo.name}
                fragmentos = rag_dinamico.buscar(user_q)
                answer = responder_con_documentos(user_q, fragmentos, historial, modelo, estilo)
        except Exception as exc:  # noqa: BLE001
            answer = f"No se pudo leer el documento. {exc}"

    elif tipo == "grafica_panel":
        # la grafica de graficas financieras se analiza con sus datos, sin vision
        try:
            answer = analizar_datos_grafica(
                datos_grafica["titulo"],
                datos_grafica["datos"],
                datos_grafica["segmento"],
                historial,
                modelo,
                estilo,
            )
        except Exception as exc:  # noqa: BLE001
            answer = f"No se pudo analizar la gráfica. {exc}"

    elif tipo == "conversacion":
        # si solo comenta o agradece no consultamos el cubo, contestamos breve
        try:
            answer = responder_conversacion(user_q, historial, modelo)
        except Exception as exc:  # noqa: BLE001
            answer = f"No se pudo contestar. {exc}"

    elif tipo == "reporte":
        pregunta = user_q
        if len(user_q.split()) <= 6 and anteriores:
            pregunta = anteriores[-1]
        try:
            ruta = generar_reporte(pregunta)
            if not ruta or not Path(str(ruta)).exists():
                hechos = sorted(
                    (PROJECT_ROOT / "outputs" / "reportes").glob("*.docx"),
                    key=lambda x: x.stat().st_mtime,
                )
                ruta = hechos[-1] if hechos else ""
            ruta_html = Path(str(ruta)).with_suffix(".html") if ruta else None
            _agregar_resultado(
                chat,
                {
                    "tipo": "reporte",
                    "titulo": pregunta,
                    "docx": str(ruta),
                    "html": str(ruta_html or ""),
                },
                "Tu reporte está listo en el panel de Resultados",
            )
            answer = (
                f"Listo, el reporte de {pregunta} está en el panel de Resultados "
                "para revisarlo y descargarlo."
            )
            # el boton de descarga ya no va en el chat sino en resultados
            ruta = ""
        except Exception as exc:  # noqa: BLE001
            err_txt = str(exc)
            if "Qwen no pudo escribir el reporte" in err_txt or "index out of range" in err_txt:
                answer = (
                    "Para generar un reporte necesito que me indiques al menos un canal, "
                    "producto o segmento específico (por ejemplo: *'Hazme un reporte del canal "
                    "Branch'* o *'Reporte del producto Oro en MOB >= 6'*)."
                )
            else:
                answer = f"No se pudo generar el reporte. {exc}"

    elif tipo == "grafica":
        # Armamos la grafica con la misma logica del reporte y la enviamos a Resultados
        try:
            res_grafica = grafica_chat(user_q)
            _agregar_resultado(
                chat,
                {
                    "tipo": "grafica",
                    "titulo": user_q,
                    "texto": res_grafica["texto"],
                    "figuras": res_grafica["figuras"],
                    "tabla": res_grafica["tabla"],
                },
                "Tu gráfica está lista en el panel de Resultados",
            )
            answer = (
                res_grafica["texto"] or "Listo."
            ) + "\n\nLa gráfica y la tabla están en el panel de Resultados."
        except Exception as exc:  # noqa: BLE001
            answer = f"No se pudo generar la gráfica. {exc}"

    else:
        # Pasamos la conversacion y fragmentos de los documentos de todos los chats
        fragmentos = ""
        try:
            if rag_dinamico.tiene_documentos():
                fragmentos = rag_dinamico.buscar(user_q)
        except Exception as exc:  # noqa: BLE001
            print("no se pudo buscar en el rag", exc)
        # le pegamos a la pregunta el estilo que escogio la politica (si aplica)
        instruccion_estilo = aprendizaje.acciones.get(accion, "") if accion else ""
        sufijo_estilo = f"\n\n{instruccion_estilo}" if instruccion_estilo else ""
        prompt_agente = f"{user_q}{sufijo_estilo}"
        if historial or fragmentos:
            # el historial solo sirve para entender referencias, no para limitar la pregunta nueva
            prompt_agente = (
                "Conversación previa, úsala solo para referencias como esas cifras o y Branch. "
                "Si la pregunta actual se entiende sola, respóndela completa "
                "sin limitarte a lo anterior y no le agregues canal, edad, score ni producto "
                "que no mencione. No copies cifras ni notas de madurez de respuestas "
                "anteriores.\n"
                f"{historial}\n\n"
            )
            if fragmentos:
                prompt_agente += f"Fragmentos de documentos del chat\n{fragmentos}\n\n"
            prompt_agente += f"Pregunta actual  {user_q}{sufijo_estilo}"
        try:
            active_prompt, active_tools, _ = resolve_active_contract()
            chat_graph = build_agent_graph(with_interrupt=False)
            # cada pregunta va en su propio hilo porque el historial ya se lo pasamos nosotros,
            # si se usa el mismo hilo langgraph acumula todos los mensajes y se llena el contexto
            res = chat_graph.invoke(
                make_initial_state(
                    prompt=prompt_agente,
                    case_id=case_id,
                    modelo=modelo,
                    system_prompt=active_prompt,
                    allowed_tools=active_tools,
                ),
                config={
                    "configurable": {"thread_id": f"copilot-{chat['id']}-{len(chat['mensajes'])}"}
                },
            )
            log_graph_run(
                res,
                source="chat",
                route="agente",
                case_id=case_id,
                chat_id=chat["id"],
                prompt_text=prompt_agente,
                total_latency_s=time.perf_counter() - t0_msg,
            )
            logged_telemetry = True
            st.session_state["token_usage"] = res.get("token_usage", {})
            # guardamos las consultas del chat para verlas en la pestaña de auditoria
            st.session_state["sql_queries"] = res.get("sql_queries", [])
            answer = res.get("draft_dictamen", "")
            # si el agente termino sin escribir nada lo decimos en lugar de dejar el mensaje vacio
            if not answer.strip():
                answer = (
                    "El agente no alcanzó a escribir la respuesta, "
                    "intenta preguntarlo de otra forma."
                )
            # si el agente hizo graficas tambien las mandamos a Resultados para que se vean
            # si una skill comparo cosechas y el modelo no escribio su nota de madurez la pegamos
            for nota in notas_de_madurez(res.get("messages", [])):
                if nota not in answer:
                    answer += f"\n\n{nota}"
            figuras_agente = graficas_del_agente(res.get("messages", []))
            if figuras_agente:
                _agregar_resultado(
                    chat,
                    {"tipo": "grafica", "titulo": user_q, "figuras": figuras_agente},
                    "Tu gráfica está lista en el panel de Resultados",
                )
                answer += "\n\nLa gráfica está en el panel de Resultados."
            # Si respondio con tablas o pidio tabla, armamos DataFrames de Pandas para Resultados
            answer, tablas = _separar_tablas(answer)
            dataframes: list[dict[str, Any]] = []
            if pidio_tabla_explicita or accion == "con_tabla" or tablas:
                dataframes = extraer_tablas_desde_tools(res.get("messages", []))
                if not dataframes and tablas:
                    for md_t in tablas:
                        df_md = markdown_to_dataframe(md_t)
                        if df_md is not None:
                            dataframes.append(dataframe_to_payload(df_md))
            if dataframes or tablas:
                _agregar_resultado(
                    chat,
                    {
                        "tipo": "tabla",
                        "titulo": user_q,
                        "tablas": tablas,
                        "dataframes": dataframes,
                    },
                    "La tabla está en el panel de Resultados",
                )
                answer += "\n\nLa tabla está en el panel de Resultados."
            if not res.get("guardrail_passed", True):
                # avisamos sin asustar y decimos que cuenta hizo el modelo para sacar cada cifra
                cifras = res.get("guardrail_issues", [])
                cuentas = explicar_cifras(
                    res.get("draft_dictamen", ""), res.get("evidence", []), cifras
                )
                detalle = ", ".join(
                    f"{c} (sale de {cuentas[c]})"
                    if cuentas.get(c)
                    else f"{c} (no encontramos de dónde salió)"
                    for c in cifras
                )
                answer += (
                    "\n\n> :material/fact_check: *Para revisar:* estas cifras las calculó el "
                    f"modelo y no vienen directo de la base de datos, {detalle}"
                )
        except Exception as exc:  # noqa: BLE001
            log_telemetry_event(
                TelemetryEvent(
                    source="chat",
                    route="agente",
                    case_id=case_id,
                    chat_id=chat["id"],
                    model=modelo,
                    status="error",
                    error_type=type(exc).__name__,
                    total_latency_s=round(time.perf_counter() - t0_msg, 2),
                    payload_in_bytes=len(prompt_agente.encode("utf-8")),
                )
            )
            logged_telemetry = True
            answer = (
                f"Error al conectar con Ollama (`{modelo}`): `{exc}`. "
                f"Verifica que Ollama esté corriendo en `{OLLAMA_BASE_URL}`."
            )

    if not logged_telemetry:
        log_telemetry_event(
            TelemetryEvent(
                source="chat",
                route=tipo,
                case_id=case_id,
                chat_id=chat["id"],
                model=modelo,
                status="ok",
                total_latency_s=round(time.perf_counter() - t0_msg, 2),
                payload_in_bytes=len(user_q.encode("utf-8")),
                payload_out_bytes=len(str(answer).encode("utf-8")),
            )
        )

    # guardamos la respuesta en el json del chat y el evento para que el agente aprenda
    # el tercer lugar es la ruta del word y el cuarto las graficas en json para volver a dibujarlas
    mensaje = ["assistant", answer]
    if ruta or figuras:
        mensaje += [str(ruta), figuras]
    chat["mensajes"].append(mensaje)
    memoria.guardar_chat(chat)
    aprendizaje.registrar_evento(
        chat["id"], user_q, tipo, answer, None if forzado else accion, intencion.opinion
    )
    # si la conversacion ya crecio se comprime en segundo plano
    threading.Thread(target=_comprimir_en_fondo, args=(chat["id"],), daemon=True).start()


def _guardar_pulgar(chat_id: str, key: str) -> None:
    # el pulgar arriba suma y el pulgar abajo resta en el ultimo evento del chat
    valor = st.session_state.get(key)
    if valor is not None:
        aprendizaje.dar_recompensa(chat_id, 1 if valor == 1 else -1)


def _render_chats() -> None:
    st.markdown("#### :material/chat: Conversaciones")
    chat = st.session_state["chat_activo"]
    # los chats que se quedaron vacios no se muestran, salvo el que esta abierto
    guardados = [c for c in memoria.listar_chats() if c["mensajes"]]
    titulos = {c["id"]: c["titulo"] for c in guardados}
    titulos[chat["id"]] = chat["titulo"]
    ids = list(titulos)
    elegido = st.selectbox(
        "Conversaciones",
        options=ids,
        index=ids.index(chat["id"]),
        format_func=lambda i: titulos[i],
        label_visibility="collapsed",
    )
    if elegido != chat["id"]:
        st.session_state["chat_activo"] = memoria.cargar_chat(elegido)
        st.rerun()

    c1, c2 = st.columns(2)
    with c1:
        if st.button("Nuevo", icon=":material/add_comment:", use_container_width=True):
            # si el chat actual sigue vacio no creamos otro
            if chat["mensajes"]:
                st.session_state["chat_activo"] = memoria.crear_chat()
            st.rerun()
    with c2:
        if st.button("Borrar", icon=":material/delete:", use_container_width=True):
            # borramos el json, los eventos y los pedazos del rag de este chat
            memoria.borrar_chat(chat["id"])
            aprendizaje.borrar_eventos_chat(chat["id"])
            try:
                rag_dinamico.borrar_documentos_chat(chat["id"])
            except Exception as exc:  # noqa: BLE001
                print("no se pudo borrar del rag", exc)
            restantes = memoria.listar_chats()
            st.session_state["chat_activo"] = restantes[0] if restantes else memoria.crear_chat()
            st.rerun()


def _alternar_panel_resultados() -> None:
    # el estado vive aparte de los widgets para que sobreviva al cambio de pagina
    st.session_state["panel_resultados_abierto"] = not st.session_state.get(
        "panel_resultados_abierto", False
    )


def _render_mensajes() -> tuple[str, list]:
    """Dibuja los mensajes del chat abierto y devuelve su id y su historial."""
    chat_id = st.session_state["chat_activo"]["id"]
    historial_chat = st.session_state["chat_history"]
    if not historial_chat:
        with st.container(border=True):
            st.markdown("#### :material/tips_and_updates: ¿Qué puedes hacer aquí?")
            st.caption(
                "El Copiloto consulta **toda la base DuckDB** (1.08M filas), las **políticas en "
                "ChromaDB (RAG)** y cualquier **PDF, Word o imagen bancaria** que adjuntes abajo."
            )
            col_a, col_b = st.columns(2, gap="small")
            for idx, (icono, titulo, prompt_txt) in enumerate(QUICK_PROMPTS):
                destino = col_a if idx % 2 == 0 else col_b
                with destino:
                    if st.button(
                        f"{titulo}",
                        icon=icono,
                        help=prompt_txt,
                        key=f"quick_prompt_{chat_id}_{idx}",
                        width="stretch",
                    ):
                        st.session_state["pending_quick_prompt"] = prompt_txt
                        st.rerun()
    for i, item in enumerate(historial_chat):
        with st.chat_message(item[0]):
            st.markdown(item[1])
            if len(item) > 2 and item[2] and Path(item[2]).exists():
                # si descarga el reporte es recompensa para el agente
                st.download_button(
                    "Descargar reporte (.docx)",
                    data=Path(item[2]).read_bytes(),
                    file_name=Path(item[2]).name,
                    icon=":material/download:",
                    key=f"descarga_{chat_id}_{i}",
                    on_click=aprendizaje.dar_recompensa,
                    args=(chat_id, 1),
                )
            # Las graficas guardadas en JSON se reconstruyen interactivas
            if len(item) > 3 and item[3]:
                for k, figura_json in enumerate(item[3]):
                    fig_chat = pio.from_json(figura_json)
                    fig_chat.update_layout(width=None, height=360)
                    st.plotly_chart(
                        fig_chat,
                        use_container_width=True,
                        key=f"grafica_{chat_id}_{i}_{k}",
                    )
            # Los pulgares solo van en la ultima respuesta (recompensa al evento)
            if item[0] == "assistant" and i == len(historial_chat) - 1:
                st.feedback(
                    "thumbs",
                    key=f"pulgar_{chat_id}_{i}",
                    on_change=_guardar_pulgar,
                    args=(chat_id, f"pulgar_{chat_id}_{i}"),
                )
    return chat_id, historial_chat


@st.cache_data(ttl=20, show_spinner=False)
def _obtener_modelos_ollama() -> tuple[bool, list[str]]:
    """Consulta modelos instalados en Ollama con caché ligero de 20s."""
    return list_installed_ollama_models(timeout_s=1.5)


def _render_encabezado(compacto: bool) -> None:
    """Titulo, modelo, historial y chat nuevo. Con el panel abierto el chat es angosto, asi que
    Historial y Nuevo se muestran solo con su icono."""
    online, instalados = _obtener_modelos_ollama()
    catalogo = build_model_catalog(OLLAMA_MODELOS, instalados, ollama_online=online)
    modelo_previo = st.session_state.get("modelo_guardado", "Normal")
    modelo_actual, modelo_ollama = resolve_available_model(
        modelo_previo, catalogo, fallback_model=OLLAMA_MODEL
    )
    st.session_state["modelo_guardado"] = modelo_actual
    st.session_state["modelo_elegido"] = modelo_actual
    st.session_state["modelo_ollama_activo"] = modelo_ollama

    anchos = [2.2, 1.3, 0.6, 0.6] if compacto else [2.2, 1.3, 1.2, 1, 2]
    columnas = st.columns(anchos, vertical_alignment="center")
    ch_l, ch_m, ch_h, ch_r = columnas[:4]
    with ch_l:
        st.markdown("#### :material/forum: Copiloto Investigador")
    with ch_m:
        # el usuario escoge con que modelo habla el agente del chat (bloqueando los no instalados)
        with st.popover(modelo_actual, icon=":material/neurology:", use_container_width=True):
            st.markdown("**Modelo local (Ollama)**")
            if not online:
                st.warning(
                    f"Ollama no respondió en `{OLLAMA_BASE_URL}`. "
                    "Enciéndelo para habilitar modelos.",
                    icon=":material/warning:",
                )
            for idx, item in enumerate(catalogo):
                etiqueta = item["label"]
                nombre_modelo = item["model"]
                disponible = bool(item["installed"])
                es_activo = etiqueta == modelo_actual and disponible
                texto_btn = (
                    f"{etiqueta} · {nombre_modelo}"
                    if item["tier"] == "configured"
                    else f"Detectado · {nombre_modelo}"
                )
                icono_btn = (
                    ":material/check_circle:"
                    if es_activo
                    else (":material/smart_toy:" if disponible else ":material/lock:")
                )
                ayuda = (
                    MODELOS_DESCRIPCION.get(etiqueta, "Modelo detectado dinámicamente en Ollama.")
                    if disponible
                    else f"Bloqueado: ejecuta `ollama pull {nombre_modelo}` para habilitarlo."
                )
                if st.button(
                    texto_btn,
                    icon=icono_btn,
                    key=f"btn_modelo_chat_{idx}_{etiqueta}",
                    type="primary" if es_activo else "secondary",
                    disabled=not disponible,
                    help=ayuda,
                    use_container_width=True,
                ):
                    st.session_state["modelo_guardado"] = etiqueta
                    st.session_state["modelo_elegido"] = etiqueta
                    st.session_state["modelo_ollama_activo"] = nombre_modelo
                    st.rerun()
                if not disponible:
                    st.caption(f"Bloqueado · falta `ollama pull {nombre_modelo}`")
            st.divider()
            if st.button(
                "Detectar modelos",
                icon=":material/refresh:",
                key="btn_refrescar_modelos_ollama",
                use_container_width=True,
            ):
                _obtener_modelos_ollama.clear()
                st.rerun()
    with ch_h:
        # el historial de conversaciones vive aqui junto al chat
        if compacto:
            popover_historial = st.popover(
                ":material/history:", help="Historial", use_container_width=True
            )
        else:
            popover_historial = st.popover(
                "Historial", icon=":material/history:", use_container_width=True
            )
        with popover_historial:
            _render_chats()
    with ch_r:
        if compacto:
            nuevo = st.button(
                ":material/add_comment:",
                help="Nuevo chat",
                use_container_width=True,
                key="nuevo_chat_panel",
            )
        else:
            nuevo = st.button(
                "Nuevo",
                icon=":material/add_comment:",
                use_container_width=True,
                key="nuevo_chat_panel",
            )
        if nuevo:
            # si el chat actual sigue vacio no creamos otro
            if st.session_state["chat_activo"]["mensajes"]:
                st.session_state["chat_activo"] = memoria.crear_chat()
            st.rerun()


def render_chat(case: dict[str, Any]) -> None:
    """Pagina del Copiloto Investigador: encabezado con modelo e historial, mensajes y entrada."""
    st.markdown(CSS_CHAT, unsafe_allow_html=True)
    panel_abierto = st.session_state.get("panel_resultados_abierto", False)
    if panel_abierto:
        # el panel de resultados tiene su propio encabezado, aparte del chat
        st.markdown(CSS_PANEL_ABIERTO, unsafe_allow_html=True)
        col_chat, col_panel = st.columns(ANCHO_CHAT_Y_PANEL, gap="large")
        with col_chat:
            with st.container(key="chat_header"):
                _render_encabezado(compacto=True)
            chat_id, historial_chat = _render_mensajes()
        with col_panel, st.container(key="chat_panel"):
            p_titulo, p_cerrar = st.columns([5, 1], vertical_alignment="center")
            with p_titulo:
                st.markdown("#### :material/inventory_2: Resultados")
            with p_cerrar:
                st.button(
                    ":material/right_panel_close:",
                    help="Cerrar el panel de resultados",
                    use_container_width=True,
                    key="cerrar_panel_resultados",
                    on_click=_alternar_panel_resultados,
                )
            render_panel_resultados()
    else:
        with st.container(key="chat_header"):
            h_chat, h_panel = st.columns([14, 1], vertical_alignment="center")
            with h_chat:
                _render_encabezado(compacto=False)
            with h_panel:
                # el boton del panel va aparte de los botones del chat, en la esquina derecha
                st.button(
                    ":material/right_panel_open:",
                    help="Ver resultados",
                    use_container_width=True,
                    key="abrir_panel_resultados",
                    on_click=_alternar_panel_resultados,
                )
        chat_id, historial_chat = _render_mensajes()

    # solo se baja al final cuando cambia la cantidad de mensajes o el chat abierto,
    # asi no brinca si el usuario esta leyendo mensajes anteriores
    marca = (chat_id, len(historial_chat))
    bajar = st.session_state.get("chat_marca_scroll") != marca
    st.session_state["chat_marca_scroll"] = marca
    scripts = JS_FIJAR_ENCABEZADO + (JS_BAJAR_CHAT if bajar else "")
    components.html(f"<script>{scripts}</script>", height=0)

    entrada = st.chat_input(
        "Pregunta sobre el portafolio...",
        accept_file=True,
        file_type=["pdf", "docx", "png", "jpg", "jpeg"],
    )
    active_q = st.session_state.pop("pending_quick_prompt", None)
    archivo = None
    if entrada:
        # si solo mandan el archivo sin texto pedimos un resumen
        active_q = entrada.text or "Resume este documento"
        archivo = entrada.files[0] if entrada.files else None

    if active_q:
        with st.spinner("Consultando agente..."):
            send_copilot_message(active_q, case["case_id"], archivo)
        st.rerun()
