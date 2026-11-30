"""Pruebas de los estilos de respuesta que aprende la politica y de las graficas del agente."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from langchain_core.messages import ToolMessage

from src.skills.contracts import fail, ok
from src.skills.recuerdame import aprendizaje
from src.skills.viz_tools import graficas_del_agente


def test_aprendizaje_cada_estilo_tiene_nombre() -> None:
    assert set(aprendizaje.nombres_acciones) == set(aprendizaje.acciones)
    assert {"con_grafica", "ejecutivo"} <= set(aprendizaje.acciones)


@pytest.mark.parametrize(
    ("estilo", "opinion", "esperado"),
    [
        ("ejecutivo", "pide_mas_detalle", -1),
        ("ejecutivo", "pide_tabla", -1),
        ("con_grafica", "pide_tabla", -1),
        ("con_tabla", "pide_tabla", 0),
        ("ejecutivo", "le_gusto", 1),
    ],
)
def test_aprendizaje_premia_y_castiga_estilos_nuevos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, estilo: str, opinion: str, esperado: int
) -> None:
    monkeypatch.setattr(aprendizaje, "ruta_eventos", tmp_path / "eventos.json")
    aprendizaje.registrar_evento("c", "como esta el NCL de Branch", "agente", "r", estilo)
    aprendizaje.registrar_evento("c", "otra cosa distinta", "agente", "r", "corta", opinion)
    eventos = aprendizaje.leer_json(aprendizaje.ruta_eventos, [])
    assert eventos[0]["recompensa"] == esperado


def test_aprendizaje_grafica_del_agente_llega_a_resultados(tmp_path: Path) -> None:
    ruta = tmp_path / "curva.json"
    ruta.write_text(json.dumps({"data": [], "layout": {}}), encoding="utf-8")
    mensajes = [
        ToolMessage(
            content=ok({"ruta_plotly_json": str(ruta)}),
            tool_call_id="1",
            name="generar_grafica_portafolio",
        ),
        ToolMessage(
            content=fail("INVALID_FILTER", "x"),
            tool_call_id="2",
            name="generar_grafica_portafolio",
        ),
        ToolMessage(
            content=ok({"ruta_plotly_json": str(ruta)}), tool_call_id="3", name="otra_tool"
        ),
    ]
    assert graficas_del_agente(mensajes) == [ruta.read_text(encoding="utf-8")]
