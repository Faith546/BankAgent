"""Pruebas offline de las skills analiticas (issue 9) con un cubo chico armado a mano."""

from __future__ import annotations

import json
import math
from pathlib import Path

import duckdb
import pytest
from langchain_core.messages import ToolMessage

from src.agent.guardrails import verify_response_numbers
from src.skills import cubo_sql_tools
from src.skills.estadistica_tools import (
    calcular_payback_adquisicion,
    comparar_periodos_tendencia,
    descomponer_variacion,
    desviacion_estandar,
    media,
    notas_de_madurez,
    percentil,
    perfil_estadistico_segmento,
    regresion_lineal,
)

# cada fila es VINTAGE, CHANNEL, MOB, ENRAMTS, NCLAMTS, REVENUE, EXPENSES_ACQ, VAR, FIX
_FILAS = [
    (202401, "Branch", 0, 1000.0, 10.0, 0.0, 300.0, 0.0, 0.0),
    (202401, "Branch", 1, 1000.0, 10.0, 200.0, 0.0, 20.0, 10.0),
    (202401, "Branch", 2, 1000.0, 10.0, 200.0, 0.0, 20.0, 10.0),
    (202402, "Branch", 0, 1000.0, 20.0, 0.0, 0.0, 0.0, 0.0),
    (202403, "Branch", 0, 1000.0, 30.0, 0.0, 0.0, 0.0, 0.0),
    (202401, "Internet", 0, 1000.0, 50.0, 0.0, 0.0, 0.0, 0.0),
    (202403, "Internet", 0, 3000.0, 150.0, 0.0, 0.0, 0.0, 0.0),
]


@pytest.fixture()
def cubo_chico(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ruta = tmp_path / "cubo_prueba.duckdb"
    con = duckdb.connect(str(ruta))
    con.execute(
        """
        CREATE TABLE cubo (
            VINTAGE INTEGER, CHANNEL VARCHAR, MOB INTEGER, ENRAMTS DOUBLE, NCLAMTS DOUBLE,
            REVENUE DOUBLE, EXPENSES_ACQ DOUBLE, EXPENSES_ECM_VAR DOUBLE,
            EXPENSES_ECM_FIX DOUBLE
        )
        """
    )
    con.executemany("INSERT INTO cubo VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", _FILAS)
    con.execute(
        """
        CREATE VIEW v_cubo_metricas AS
        SELECT *, NCLAMTS AS OVER30AMTS, NCLAMTS AS GCLAMTS, 0.0 AS RECOVERYAMTS,
            EXPENSES_ACQ + EXPENSES_ECM_VAR + EXPENSES_ECM_FIX AS EXPENSES_TOTAL,
            'x' AS AGE_TAG, 'x' AS SCORE_TAG, 'x' AS PRODUCT, 'x' AS STRATEGY,
            'x' AS STRATEGY_SEGMENT
        FROM cubo
        """
    )
    con.close()
    monkeypatch.setattr(cubo_sql_tools, "DUCKDB_PATH", ruta)
    return ruta


def _data(raw: str) -> dict:
    respuesta = json.loads(raw)
    assert respuesta["status"] == "ok", respuesta
    return respuesta["data"]


def test_estadistica_formulas_basicas() -> None:
    valores = [1.0, 2.0, 3.0, 4.0]
    assert media(valores) == 2.5
    assert math.isclose(desviacion_estandar(valores), math.sqrt(5 / 3))
    assert percentil(valores, 50) == 2.5
    assert percentil(valores, 25) == 1.75
    ajuste = regresion_lineal([0, 1, 2], [1.0, 3.0, 5.0])
    assert math.isclose(ajuste["pendiente"], 2.0) and math.isclose(ajuste["r2"], 1.0)


def test_estadistica_perfil_segmento(cubo_chico: Path) -> None:
    data = _data(
        perfil_estadistico_segmento.invoke(
            {"metric": "ncl_rate_pct", "channel": "Branch", "vintage_to": 202403}
        )
    )
    # la cosecha mas joven solo llega al MOB 0, asi que todas se cortan ahi
    assert data["mob_comparable"] == 0
    assert data["definicion"] == "SUM(NCLAMTS) / SUM(ENRAMTS) * 100"
    assert "MOB 0" in data["nota_madurez"]
    # tasas por cosecha 1, 2 y 3, la del periodo es 60 / 3000 * 100
    assert data["ncl_rate_pct_periodo"] == 2.0
    assert data["promedio_por_cosecha"] == 2.0
    assert data["mediana_por_cosecha"] == 2.0
    assert data["desviacion_estandar"] == 1.0
    assert data["minimo"] == {"valor": 1.0, "vintage": 202401}
    assert data["maximo"] == {"valor": 3.0, "vintage": 202403}


def test_estadistica_misma_madurez(cubo_chico: Path) -> None:
    # solo 202401 tiene MOB 1 y 2, sin cortar la tasa seria 30 / 3000 y la cosecha se veria igual
    sola = _data(
        perfil_estadistico_segmento.invoke(
            {"metric": "ncl_rate_pct", "channel": "Branch", "vintage_to": 202401}
        )
    )
    assert sola["mob_comparable"] == 2
    juntas = _data(
        perfil_estadistico_segmento.invoke(
            {"metric": "ncl_rate_pct", "channel": "Branch", "vintage_to": 202402}
        )
    )
    # al sumar una cosecha joven, la vieja se compara solo hasta el MOB 0
    assert juntas["mob_comparable"] == 0
    assert juntas["minimo"] == {"valor": 1.0, "vintage": 202401}
    # con mob_min 1 la cosecha 202402 queda fuera porque nunca llega a ese MOB
    madura = _data(
        perfil_estadistico_segmento.invoke(
            {"metric": "ncl_rate_pct", "channel": "Branch", "vintage_to": 202402, "mob_min": 1}
        )
    )
    assert madura["cosechas_analizadas"] == 1 and madura["mob_comparable"] == 2


def test_estadistica_comparar_periodos(cubo_chico: Path) -> None:
    data = _data(
        comparar_periodos_tendencia.invoke(
            {
                "metric": "ncl_rate_pct",
                "channel": "Branch",
                "base_from": 202401,
                "base_to": 202401,
                "current_from": 202403,
                "current_to": 202403,
            }
        )
    )
    assert data["ncl_rate_pct_base"] == 1.0 and data["ncl_rate_pct_actual"] == 3.0
    assert data["cambio_puntos"] == 2.0 and data["cambio_relativo_pct"] == 200.0
    assert data["tendencia"]["pendiente_pp_por_mes"] == 1.0
    assert data["tendencia"]["direccion"] == "sube"


def test_estadistica_descomposicion_cuadra(cubo_chico: Path) -> None:
    data = _data(
        descomponer_variacion.invoke(
            {
                "metric": "ncl_rate_pct",
                "group_by": "CHANNEL",
                "base_from": 202401,
                "base_to": 202401,
                "current_from": 202403,
                "current_to": 202403,
            }
        )
    )
    suma = data["efecto_mezcla_pp"] + data["efecto_tasa_pp"] + data["efecto_conjunto_pp"]
    assert math.isclose(suma, data["cambio_puntos"], abs_tol=0.02)
    monto = (
        data["efecto_volumen_monto"] + data["efecto_tasa_monto"] + data["efecto_conjunto_monto"]
    )
    assert math.isclose(monto, data["monto_actual"] - data["monto_base"], abs_tol=0.02)


def test_estadistica_payback(cubo_chico: Path) -> None:
    data = _data(calcular_payback_adquisicion.invoke({"channel": "Branch"}))
    # costo 300 y la utilidad acumulada llega a -60, 100 y 260, nunca lo recupera
    assert data["costo_adquisicion"] == 300.0
    assert data["payback_mob"] is None and data["recupera_costo"] is False


def test_estadistica_rejects_invalid_filters() -> None:
    malo = json.loads(perfil_estadistico_segmento.invoke({"metric": "inventada"}))
    assert malo["status"] == "error" and malo["error"]["code"] == "INVALID_FILTER"
    assert "ncl_rate_pct" in malo["error"]["disponibles"]
    malo = json.loads(
        descomponer_variacion.invoke(
            {
                "metric": "ncl_rate_pct",
                "group_by": "COLOR",
                "base_from": 202401,
                "base_to": 202401,
                "current_from": 202402,
                "current_to": 202402,
            }
        )
    )
    assert malo["error"]["param"] == "group_by"


def test_estadistica_nota_y_percentil_75(cubo_chico: Path) -> None:
    crudo = perfil_estadistico_segmento.invoke(
        {"metric": "ncl_rate_pct", "channel": "Branch", "vintage_to": 202403}
    )
    mensaje = ToolMessage(content=crudo, name="perfil_estadistico_segmento", tool_call_id="1")
    # la nota que regresa la skill es la que se pega si el modelo no la escribe
    assert notas_de_madurez([mensaje]) == [json.loads(crudo)["data"]["nota_madurez"]]
    # el 75 de Percentil 75 ya no se marca como cifra inventada
    paso, _ = verify_response_numbers("Percentil 75 de la pérdida neta", [crudo])
    assert paso
