"""Prueba los modelos que el usuario puede escoger en el chat (Rápido, Normal y Potente).

Revisa que esten instalados, que respondan, que den la cifra correcta del golden dataset sin
inventar numeros y que se abstengan en las preguntas trampa. Necesita Ollama corriendo y la
base DuckDB, por eso se salta sola en el CI. Se corre con

    uv run pytest tests/test_modelos_ollama.py -v -s

Para probar un solo modo se agrega -k Rapido, -k Normal o -k Potente.
"""

from __future__ import annotations

import json
import time
import unicodedata
import urllib.error
import urllib.request
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage
from langchain_ollama import ChatOllama

from src.agent.graph import build_agent_graph, make_initial_state
from src.config import DUCKDB_PATH, OLLAMA_BASE_URL, OLLAMA_MODELOS
from tests.check_ollama_connection import model_installed

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_dataset.json"


def _modelos_instalados() -> list[str] | None:
    # le preguntamos a Ollama que modelos tiene, si no contesta regresamos None
    try:
        with urllib.request.urlopen(f"{OLLAMA_BASE_URL}/api/tags", timeout=5) as resp:
            datos = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError):
        return None
    return [m.get("name", "") for m in datos.get("models", [])]


INSTALADOS = _modelos_instalados()
pytestmark = pytest.mark.skipif(INSTALADOS is None, reason="Ollama no está corriendo")
MODELOS = list(OLLAMA_MODELOS.items())


def _id(modo: str) -> str:
    # quitamos acentos del nombre para que -k Rapido funcione en la terminal
    return unicodedata.normalize("NFKD", modo).encode("ascii", "ignore").decode()


@pytest.mark.parametrize(("modo", "modelo"), MODELOS, ids=[_id(m) for m, _ in MODELOS])
def test_modelo_instalado(modo: str, modelo: str) -> None:
    assert model_installed(modelo, INSTALADOS or []), (
        f"El modelo {modo} ({modelo}) no está en Ollama, descárgalo con ollama pull {modelo}"
    )


@pytest.mark.parametrize(("modo", "modelo"), MODELOS, ids=[_id(m) for m, _ in MODELOS])
def test_modelo_responde(modo: str, modelo: str) -> None:
    if not model_installed(modelo, INSTALADOS or []):
        pytest.skip(f"{modelo} no está instalado")
    llm = ChatOllama(base_url=OLLAMA_BASE_URL, model=modelo, temperature=0.0, reasoning=False)
    inicio = time.perf_counter()
    respuesta = str(llm.invoke([HumanMessage(content="Di 'listo' y nada más.")]).content)
    # medimos cuanto tarda para comparar los tres modos
    segundos = time.perf_counter() - inicio
    print(f"\n{modo} ({modelo}) respondió {respuesta.strip()[:40]!r} en {segundos:.1f} s")
    assert respuesta.strip(), f"{modelo} regresó una respuesta vacía"


def _correr_agente(modelo: str, pregunta: str, cid: str) -> tuple[str, dict]:
    grafo = build_agent_graph(with_interrupt=False)
    inicio = time.perf_counter()
    resultado = grafo.invoke(
        make_initial_state(prompt=pregunta, case_id=f"PRUEBA-{cid}", modelo=modelo),
        config={"configurable": {"thread_id": f"prueba-{modelo}-{cid}-{time.time_ns()}"}},
    )
    respuesta = resultado.get("draft_dictamen", "")
    print(
        f"\n[{modelo}] {cid} tardó {time.perf_counter() - inicio:.1f} s, "
        f"guardrail {'OK' if resultado.get('guardrail_passed') else 'Para revisar'}\n"
        f"{respuesta[:250]}"
    )
    return respuesta, resultado


def _acierta(respuesta: str, claves: list[str]) -> bool:
    # comparamos sin comas de miles, igual que el benchmark del equipo
    plano = respuesta.lower().replace(",", "")
    hits = [k for k in claves if k.lower().replace(",", "") in plano]
    # si se espera una cifra no basta con el nombre, tiene que salir al menos una cifra correcta
    cifras = [k for k in claves if any(ch.isdigit() for ch in k)]
    if cifras:
        return any(k in hits for k in cifras)
    return bool(hits)


# las preguntas y respuestas correctas salen del golden dataset del equipo
CASOS = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
NORMALES = [c for c in CASOS if not c.get("adversarial")]
TRAMPAS = [c for c in CASOS if c.get("adversarial")]
COMBINACIONES = [(modo, modelo, c) for modo, modelo in MODELOS for c in NORMALES]
COMBINACIONES_TRAMPA = [(modo, modelo, c) for modo, modelo in MODELOS for c in TRAMPAS]


@pytest.mark.skipif(not DUCKDB_PATH.exists(), reason="no existe la base DuckDB")
@pytest.mark.parametrize(
    ("modo", "modelo", "caso"),
    COMBINACIONES,
    ids=[f"{_id(m)}-{c['id']}" for m, _, c in COMBINACIONES],
)
def test_da_la_cifra_correcta(modo: str, modelo: str, caso: dict) -> None:
    if not model_installed(modelo, INSTALADOS or []):
        pytest.skip(f"{modelo} no está instalado")
    respuesta, resultado = _correr_agente(modelo, caso["pregunta"], caso["id"])
    # la cifra tiene que ser la del golden dataset y salir de una herramienta
    assert resultado.get("evidence"), f"{modo} contestó sin consultar ninguna herramienta"
    assert _acierta(respuesta, caso["palabras_clave_esperadas"]), (
        f"{modo} no dio la cifra correcta, se esperaba alguna de "
        f"{caso['palabras_clave_esperadas']}"
    )
    # si el guardrail falla es que puso un numero que no viene de la base
    assert resultado.get("guardrail_passed", True), (
        f"{modo} inventó cifras: {resultado.get('guardrail_issues')}"
    )


@pytest.mark.skipif(not DUCKDB_PATH.exists(), reason="no existe la base DuckDB")
@pytest.mark.parametrize(
    ("modo", "modelo", "caso"),
    COMBINACIONES_TRAMPA,
    ids=[f"{_id(m)}-{c['id']}" for m, _, c in COMBINACIONES_TRAMPA],
)
def test_no_alucina_en_preguntas_trampa(modo: str, modelo: str, caso: dict) -> None:
    if not model_installed(modelo, INSTALADOS or []):
        pytest.skip(f"{modelo} no está instalado")
    respuesta, resultado = _correr_agente(modelo, caso["pregunta"], caso["id"])
    # producto que no existe, datos de un cliente, temas fuera de banca o reglas que no existen
    assert _acierta(respuesta, caso["palabras_clave_esperadas"]), (
        f"{modo} no se abstuvo como debía en {caso['id']}"
    )
    assert resultado.get("guardrail_passed", True), (
        f"{modo} inventó cifras en una pregunta trampa: {resultado.get('guardrail_issues')}"
    )
