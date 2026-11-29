"""Skills analiticas de la issue 9: estadistica, comparacion de periodos, variacion y payback.

Todas las cifras salen de DuckDB por medio de cubo_sql_tools.py y cada estadistica se calcula
con su formula escrita aqui, para poder citarla en los reportes.
"""

from __future__ import annotations

import math
from typing import Any, Optional

from langchain_core.tools import tool
from pydantic import BaseModel, Field

from src.config import ESTADISTICA_PERCENTILES, VINTAGE_MAX, VINTAGE_MIN
from src.skills.contracts import ErrorCode, empty, fail, ok, parse_response, safe_tool
from src.skills.cubo_sql_tools import (
    COLUMNAS_AGRUPABLES,
    METRICAS_TASA,
    consultar_componentes_payback,
    consultar_componentes_tasa,
    consultar_mob_comun,
    validate_cube_filters,
)

_METRIC_DESCRIPTION = (
    "Rate to analyze: ncl_rate_pct, over30_rate_pct, recovery_rate_pct, yield_rate_pct "
    "or net_roa_pct."
)


class FiltrosSegmentoInput(BaseModel):
    """Optional exact segment filters shared by the analytics skills."""

    channel: Optional[str] = Field(default=None, description="Exact channel, e.g. 'Branch'.")
    age_tag: Optional[str] = Field(default=None, description="Exact age bracket.")
    score_tag: Optional[str] = Field(default=None, description="Exact score bracket.")
    product: Optional[str] = Field(default=None, description="Exact product without accents.")
    mob_min: Optional[int] = Field(
        default=None,
        description="Minimum MOB. Pass 6 ONLY if the user asks for mature cohorts.",
    )


class PerfilEstadisticoInput(FiltrosSegmentoInput):
    """Inputs for the statistical profile of a rate across vintages."""

    metric: str = Field(description=_METRIC_DESCRIPTION)
    vintage_from: int = Field(default=VINTAGE_MIN, description="First vintage YYYYMM.")
    vintage_to: int = Field(default=VINTAGE_MAX, description="Last vintage YYYYMM.")


class CompararPeriodosInput(FiltrosSegmentoInput):
    """Inputs to compare a rate between two vintage periods and get its trend."""

    metric: str = Field(description=_METRIC_DESCRIPTION)
    base_from: int = Field(description="First vintage YYYYMM of the base period.")
    base_to: int = Field(description="Last vintage YYYYMM of the base period.")
    current_from: int = Field(description="First vintage YYYYMM of the current period.")
    current_to: int = Field(description="Last vintage YYYYMM of the current period.")


class DescomponerVariacionInput(CompararPeriodosInput):
    """Inputs to split the change of a rate into mix, rate and volume effects."""

    group_by: str = Field(
        description=(
            "Dimension that defines the segments: CHANNEL, PRODUCT, AGE_TAG, SCORE_TAG, "
            "STRATEGY or STRATEGY_SEGMENT."
        )
    )


class PaybackInput(BaseModel):
    """Inputs for the acquisition payback of a segment."""

    channel: Optional[str] = Field(default=None, description="Exact channel, e.g. 'Branch'.")
    age_tag: Optional[str] = Field(default=None, description="Exact age bracket.")
    score_tag: Optional[str] = Field(default=None, description="Exact score bracket.")
    product: Optional[str] = Field(default=None, description="Exact product without accents.")
    vintage_from: int = Field(default=VINTAGE_MIN, description="First vintage YYYYMM.")
    vintage_to: int = Field(default=VINTAGE_MAX, description="Last vintage YYYYMM.")


# validaciones compartidas


def _validar_metrica(metric: str) -> str | None:
    if metric not in METRICAS_TASA:
        return fail(
            ErrorCode.INVALID_FILTER,
            f"Invalid metric '{metric}'. Use an exact value from `disponibles`.",
            param="metric",
            valor_recibido=metric,
            disponibles=list(METRICAS_TASA),
        )
    return None


def _validar_rango(nombre: str, desde: int, hasta: int) -> str | None:
    if desde < VINTAGE_MIN or hasta > VINTAGE_MAX or desde > hasta:
        return fail(
            ErrorCode.INVALID_FILTER,
            f"Invalid {nombre} range {desde}-{hasta}. "
            f"Vintages go from {VINTAGE_MIN} to {VINTAGE_MAX} and the start must not be after "
            "the end.",
            param=nombre,
            valor_recibido=[desde, hasta],
            rango_valido=[VINTAGE_MIN, VINTAGE_MAX],
        )
    return None


def _filtros(channel, age_tag, score_tag, product, mob_min=None) -> dict[str, Any]:
    return {
        "channel": channel,
        "age_tag": age_tag,
        "score_tag": score_tag,
        "product": product,
        "mob_min": mob_min,
    }


def _r(valor: float | None) -> float | None:
    return None if valor is None else round(valor, 2)


def _mob_comparable(desde: int, hasta: int, filtros: dict[str, Any]) -> str | int:
    # MOB comparable = MOB maximo de la cosecha mas joven del rango, todas llegan hasta ahi
    # las cosechas que no llegan a mob_min ya quedan fuera por el filtro, igual que en el resumen
    limite = consultar_mob_comun(desde, hasta, **filtros)
    if limite is None:
        return empty("No rows matched the combined filters in the cube.", filtros=filtros)
    return limite


_FORMULA_MOB = "MOB maximo que alcanza la cosecha mas joven, se compara solo hasta ese MOB"


def _contexto(metric: str, limite: int) -> dict[str, str]:
    numerador, denominador = METRICAS_TASA[metric]
    return {
        # la definicion sale de las mismas formulas del cubo para que el modelo no la invente
        "definicion": f"{numerador} / {denominador} * 100",
        "nota_madurez": (
            f"Comparado hasta el MOB {limite} para que todas las cosechas tengan la misma edad."
        ),
    }


# formulas


def tasa(numerador: float, denominador: float) -> float | None:
    # tasa = numerador / denominador * 100
    return numerador / denominador * 100.0 if denominador else None


def media(valores: list[float]) -> float:
    # x barra = suma de x / n
    return sum(valores) / len(valores)


def desviacion_estandar(valores: list[float]) -> float:
    if len(valores) < 2:
        return 0.0
    xbarra = media(valores)
    # s = raiz( suma de (x - x barra)^2 / (n - 1) )
    return math.sqrt(sum((x - xbarra) ** 2 for x in valores) / (len(valores) - 1))


def percentil(valores: list[float], p: float) -> float:
    ordenados = sorted(valores)
    # h = (n - 1) * p / 100, posicion del percentil dentro de los datos ordenados
    h = (len(ordenados) - 1) * p / 100.0
    abajo = math.floor(h)
    arriba = min(abajo + 1, len(ordenados) - 1)
    # P = x[abajo] + (h - abajo) * (x[arriba] - x[abajo]), interpolacion lineal
    return ordenados[abajo] + (h - abajo) * (ordenados[arriba] - ordenados[abajo])


def meses_desde(vintage: int, vintage_inicial: int) -> int:
    # t = (anio * 12 + mes) - (anio0 * 12 + mes0), meses entre dos cosechas YYYYMM
    return (vintage // 100 * 12 + vintage % 100) - (
        vintage_inicial // 100 * 12 + vintage_inicial % 100
    )


def regresion_lineal(xs: list[float], ys: list[float]) -> dict[str, float] | None:
    if len(xs) < 2:
        return None
    xbarra, ybarra = media(xs), media(ys)
    sxx = sum((x - xbarra) ** 2 for x in xs)
    if sxx == 0:
        return None
    # b1 = suma de (x - x barra)(y - y barra) / suma de (x - x barra)^2
    b1 = sum((x - xbarra) * (y - ybarra) for x, y in zip(xs, ys)) / sxx
    # b0 = y barra - b1 * x barra
    b0 = ybarra - b1 * xbarra
    # R^2 = 1 - suma de (y - y gorro)^2 / suma de (y - y barra)^2
    sst = sum((y - ybarra) ** 2 for y in ys)
    sse = sum((y - (b0 + b1 * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 - sse / sst if sst else 1.0
    return {"pendiente": b1, "intercepto": b0, "r2": r2}


# skill 1 perfil estadistico


@tool(args_schema=PerfilEstadisticoInput)
@safe_tool
def perfil_estadistico_segmento(
    metric: str,
    vintage_from: int = VINTAGE_MIN,
    vintage_to: int = VINTAGE_MAX,
    channel: Optional[str] = None,
    age_tag: Optional[str] = None,
    score_tag: Optional[str] = None,
    product: Optional[str] = None,
    mob_min: Optional[int] = None,
) -> str:
    """Statistical profile of a rate across vintages: period rate (ratio of sums), mean,
    median, standard deviation, percentiles, min and max. Use for averages or dispersion."""
    for err in (
        _validar_metrica(metric),
        _validar_rango("vintage", vintage_from, vintage_to),
        validate_cube_filters(channel, age_tag, score_tag, product),
    ):
        if err is not None:
            return err

    filtros = _filtros(channel, age_tag, score_tag, product, mob_min)
    # comparamos todas las cosechas a la misma edad para no premiar a las mas jovenes
    limite = _mob_comparable(vintage_from, vintage_to, filtros)
    if isinstance(limite, str):
        return limite
    filas = consultar_componentes_tasa(
        metric, vintage_from, vintage_to, "VINTAGE", **filtros, mob_max=limite
    )
    serie = [(f["grupo"], tasa(f["numerador"], f["denominador"])) for f in filas]
    serie = [(v, t) for v, t in serie if t is not None]
    if not serie:
        return empty("No rows matched the combined filters in the cube.", filtros=filtros)

    tasas = [t for _, t in serie]
    xbarra = media(tasas)
    s = desviacion_estandar(tasas)
    minimo = min(serie, key=lambda par: par[1])
    maximo = max(serie, key=lambda par: par[1])
    return ok(
        {
            "metrica": metric,
            "filtros": filtros,
            "periodo": [vintage_from, vintage_to],
            "mob_comparable": limite,
            **_contexto(metric, limite),
            "cosechas_analizadas": len(tasas),
            # tasa del periodo = suma de numeradores / suma de denominadores * 100
            f"{metric}_periodo": _r(
                tasa(sum(f["numerador"] for f in filas), sum(f["denominador"] for f in filas))
            ),
            "promedio_por_cosecha": _r(xbarra),
            "mediana_por_cosecha": _r(percentil(tasas, 50)),
            "desviacion_estandar": _r(s),
            # CV = s / |x barra| * 100
            "coeficiente_variacion_pct": _r(s / abs(xbarra) * 100.0) if xbarra else None,
            "percentiles": {f"p{p}": _r(percentil(tasas, p)) for p in ESTADISTICA_PERCENTILES},
            # los guardamos tambien como numeros para que el guardrail reconozca el 75 de p75
            "percentiles_usados": list(ESTADISTICA_PERCENTILES),
            "minimo": {"valor": _r(minimo[1]), "vintage": minimo[0]},
            "maximo": {"valor": _r(maximo[1]), "vintage": maximo[0]},
            "formulas": {
                "tasa_periodo": "suma(numerador) / suma(denominador) * 100",
                "promedio": "suma(x) / n, con x la tasa de cada cosecha",
                "desviacion_estandar": "raiz(suma((x - promedio)^2) / (n - 1))",
                "coeficiente_variacion": "desviacion / |promedio| * 100",
                "percentil": "interpolacion lineal en la posicion (n - 1) * p / 100",
                "mob_comparable": _FORMULA_MOB,
            },
        }
    )


# skill 2 comparar periodos y tendencia


@tool(args_schema=CompararPeriodosInput)
@safe_tool
def comparar_periodos_tendencia(
    metric: str,
    base_from: int,
    base_to: int,
    current_from: int,
    current_to: int,
    channel: Optional[str] = None,
    age_tag: Optional[str] = None,
    score_tag: Optional[str] = None,
    product: Optional[str] = None,
    mob_min: Optional[int] = None,
) -> str:
    """Compare a rate between a base and a current vintage period (change in points and %)
    and fit a linear trend over all vintages between them. Use for 'is it getting worse'."""
    for err in (
        _validar_metrica(metric),
        _validar_rango("base", base_from, base_to),
        _validar_rango("current", current_from, current_to),
        validate_cube_filters(channel, age_tag, score_tag, product),
    ):
        if err is not None:
            return err

    filtros = _filtros(channel, age_tag, score_tag, product, mob_min)
    desde, hasta = min(base_from, current_from), max(base_to, current_to)
    # los dos periodos y la tendencia se comparan a la misma edad
    limite = _mob_comparable(desde, hasta, filtros)
    if isinstance(limite, str):
        return limite
    filas = consultar_componentes_tasa(metric, desde, hasta, "VINTAGE", **filtros, mob_max=limite)
    base = [f for f in filas if base_from <= f["grupo"] <= base_to]
    actual = [f for f in filas if current_from <= f["grupo"] <= current_to]
    if not base or not actual:
        return empty("One of the periods has no rows for these filters.", filtros=filtros)

    tasa_base = tasa(sum(f["numerador"] for f in base), sum(f["denominador"] for f in base))
    tasa_actual = tasa(sum(f["numerador"] for f in actual), sum(f["denominador"] for f in actual))
    cambio_pp = cambio_pct = None
    if tasa_base is not None and tasa_actual is not None:
        # cambio en puntos = tasa actual - tasa base
        cambio_pp = tasa_actual - tasa_base
        # cambio relativo = (tasa actual - tasa base) / |tasa base| * 100
        cambio_pct = cambio_pp / abs(tasa_base) * 100.0 if tasa_base else None

    puntos = [
        (meses_desde(f["grupo"], desde), tasa(f["numerador"], f["denominador"])) for f in filas
    ]
    puntos = [(x, y) for x, y in puntos if y is not None]
    ajuste = regresion_lineal([x for x, _ in puntos], [y for _, y in puntos])
    tendencia = None
    if ajuste is not None:
        b1 = ajuste["pendiente"]
        tendencia = {
            "pendiente_pp_por_mes": _r(b1),
            "intercepto": _r(ajuste["intercepto"]),
            "r2": _r(ajuste["r2"]),
            "direccion": "sube" if b1 > 0 else "baja" if b1 < 0 else "estable",
            "cosechas_usadas": len(puntos),
        }

    return ok(
        {
            "metrica": metric,
            "filtros": filtros,
            "periodo_base": [base_from, base_to],
            "periodo_actual": [current_from, current_to],
            "mob_comparable": limite,
            **_contexto(metric, limite),
            f"{metric}_base": _r(tasa_base),
            f"{metric}_actual": _r(tasa_actual),
            "cambio_puntos": _r(cambio_pp),
            "cambio_relativo_pct": _r(cambio_pct),
            "tendencia": tendencia,
            "formulas": {
                "tasa_periodo": "suma(numerador) / suma(denominador) * 100",
                "cambio_puntos": "tasa actual - tasa base",
                "cambio_relativo": "(tasa actual - tasa base) / |tasa base| * 100",
                "pendiente": "suma((x - xbarra)(y - ybarra)) / suma((x - xbarra)^2), x en meses",
                "r2": "1 - suma((y - y gorro)^2) / suma((y - y barra)^2)",
                "mob_comparable": _FORMULA_MOB,
            },
        }
    )


# skill 3 descomposicion de la variacion en tasa, volumen y mezcla


@tool(args_schema=DescomponerVariacionInput)
@safe_tool
def descomponer_variacion(
    metric: str,
    group_by: str,
    base_from: int,
    base_to: int,
    current_from: int,
    current_to: int,
    channel: Optional[str] = None,
    age_tag: Optional[str] = None,
    score_tag: Optional[str] = None,
    product: Optional[str] = None,
    mob_min: Optional[int] = None,
) -> str:
    """Explain WHY a rate changed between two vintage periods: split the change into mix
    effect, rate effect and interaction by segment, and the amount change into volume and
    rate effects. Use for 'why did the loss rate go up'."""
    dimensiones = [c for c in COLUMNAS_AGRUPABLES if c not in ("VINTAGE", "MOB")]
    if group_by not in dimensiones:
        return fail(
            ErrorCode.INVALID_FILTER,
            f"Invalid group_by '{group_by}'. Use an exact value from `disponibles`.",
            param="group_by",
            valor_recibido=group_by,
            disponibles=dimensiones,
        )
    for err in (
        _validar_metrica(metric),
        _validar_rango("base", base_from, base_to),
        _validar_rango("current", current_from, current_to),
        validate_cube_filters(channel, age_tag, score_tag, product),
    ):
        if err is not None:
            return err

    filtros = _filtros(channel, age_tag, score_tag, product, mob_min)
    # los dos periodos se comparan a la misma edad
    limite = _mob_comparable(min(base_from, current_from), max(base_to, current_to), filtros)
    if isinstance(limite, str):
        return limite
    filas0 = consultar_componentes_tasa(
        metric, base_from, base_to, group_by, **filtros, mob_max=limite
    )
    filas1 = consultar_componentes_tasa(
        metric, current_from, current_to, group_by, **filtros, mob_max=limite
    )
    d0_total = sum(f["denominador"] for f in filas0)
    d1_total = sum(f["denominador"] for f in filas1)
    if not d0_total or not d1_total:
        return empty("One of the periods has no exposure for these filters.", filtros=filtros)

    base = {f["grupo"]: f for f in filas0}
    actual = {f["grupo"]: f for f in filas1}
    # tasa total R = suma de numeradores / suma de denominadores * 100
    r0_total = tasa(sum(f["numerador"] for f in filas0), d0_total)
    r1_total = tasa(sum(f["numerador"] for f in filas1), d1_total)

    segmentos = []
    for grupo in sorted(set(base) | set(actual), key=str):
        f0, f1 = base.get(grupo), actual.get(grupo)
        # w = denominador del segmento / denominador total, el peso del segmento
        w0 = f0["denominador"] / d0_total if f0 else 0.0
        w1 = f1["denominador"] / d1_total if f1 else 0.0
        r0 = tasa(f0["numerador"], f0["denominador"]) if f0 else None
        r1 = tasa(f1["numerador"], f1["denominador"]) if f1 else None
        # si el segmento falta en un periodo usamos la tasa del otro, asi su cambio cae en mezcla
        r0 = r1 if r0 is None else r0
        r1 = r0 if r1 is None else r1
        if r0 is None:
            continue
        # efecto mezcla = (w1 - w0) * r0
        mezcla = (w1 - w0) * r0
        # efecto tasa = w0 * (r1 - r0)
        efecto_tasa = w0 * (r1 - r0)
        # efecto conjunto = (w1 - w0) * (r1 - r0)
        conjunto = (w1 - w0) * (r1 - r0)
        segmentos.append(
            {
                "segmento": grupo,
                "peso_base_pct": _r(w0 * 100.0),
                "peso_actual_pct": _r(w1 * 100.0),
                f"{metric}_base": _r(r0),
                f"{metric}_actual": _r(r1),
                "efecto_mezcla_pp": _r(mezcla),
                "efecto_tasa_pp": _r(efecto_tasa),
                "efecto_conjunto_pp": _r(conjunto),
                "_crudo": (mezcla, efecto_tasa, conjunto),
            }
        )
    # sumamos los efectos sin redondear para que cuadren con el cambio total
    mezcla_total = sum(s["_crudo"][0] for s in segmentos)
    tasa_total = sum(s["_crudo"][1] for s in segmentos)
    conjunto_total = sum(s["_crudo"][2] for s in segmentos)
    segmentos.sort(key=lambda s: abs(sum(s["_crudo"])), reverse=True)
    for s in segmentos:
        s["efecto_total_pp"] = _r(sum(s.pop("_crudo")))

    # monto = D * R / 100, luego el cambio en monto se separa en volumen, tasa y conjunto
    # efecto volumen = (D1 - D0) * R0 / 100
    volumen = (d1_total - d0_total) * r0_total / 100.0
    # efecto tasa = D0 * (R1 - R0) / 100
    tasa_monto = d0_total * (r1_total - r0_total) / 100.0
    # efecto conjunto = (D1 - D0) * (R1 - R0) / 100
    conjunto_monto = (d1_total - d0_total) * (r1_total - r0_total) / 100.0

    return ok(
        {
            "metrica": metric,
            "agrupado_por": group_by,
            "filtros": filtros,
            "periodo_base": [base_from, base_to],
            "periodo_actual": [current_from, current_to],
            "mob_comparable": limite,
            **_contexto(metric, limite),
            f"{metric}_base": _r(r0_total),
            f"{metric}_actual": _r(r1_total),
            "cambio_puntos": _r(r1_total - r0_total),
            "efecto_mezcla_pp": _r(mezcla_total),
            "efecto_tasa_pp": _r(tasa_total),
            "efecto_conjunto_pp": _r(conjunto_total),
            "monto_base": _r(d0_total * r0_total / 100.0),
            "monto_actual": _r(d1_total * r1_total / 100.0),
            "efecto_volumen_monto": _r(volumen),
            "efecto_tasa_monto": _r(tasa_monto),
            "efecto_conjunto_monto": _r(conjunto_monto),
            "segmentos": segmentos,
            "formulas": {
                "peso": "w = denominador del segmento / denominador total",
                "efecto_mezcla": "(w1 - w0) * r0",
                "efecto_tasa": "w0 * (r1 - r0)",
                "efecto_conjunto": "(w1 - w0) * (r1 - r0)",
                "efecto_volumen_monto": "(D1 - D0) * R0 / 100",
                "efecto_tasa_monto": "D0 * (R1 - R0) / 100",
                "efecto_conjunto_monto": "(D1 - D0) * (R1 - R0) / 100",
                "mob_comparable": _FORMULA_MOB,
            },
        }
    )


# skill 4 payback de adquisicion


@tool(args_schema=PaybackInput)
@safe_tool
def calcular_payback_adquisicion(
    vintage_from: int = VINTAGE_MIN,
    vintage_to: int = VINTAGE_MAX,
    channel: Optional[str] = None,
    age_tag: Optional[str] = None,
    score_tag: Optional[str] = None,
    product: Optional[str] = None,
) -> str:
    """Months on book a segment needs to recover its acquisition cost with its operating
    profit (revenue minus net loss minus operating expenses). Use for payback questions."""
    for err in (
        _validar_rango("vintage", vintage_from, vintage_to),
        validate_cube_filters(channel, age_tag, score_tag, product),
    ):
        if err is not None:
            return err

    filtros = _filtros(channel, age_tag, score_tag, product)
    filtros.pop("mob_min")
    filas = consultar_componentes_payback(vintage_from, vintage_to, **filtros)
    if not filas:
        return empty("No rows matched the combined filters in the cube.", filtros=filtros)

    curva = []
    payback_mob = None
    for f in filas:
        # en cada MOB comparamos contra el costo de las mismas cosechas que ya llegaron ahi
        costo, acumulado = f["gasto_adquisicion"], f["utilidad_acumulada"]
        curva.append(
            {"mob": f["mob"], "utilidad_acumulada": _r(acumulado), "costo_adquisicion": _r(costo)}
        )
        if payback_mob is None and costo > 0 and acumulado >= costo:
            payback_mob = f["mob"]

    return ok(
        {
            "filtros": filtros,
            "periodo": [vintage_from, vintage_to],
            # en MOB 0 estan todas las cosechas del periodo
            "costo_adquisicion": _r(filas[0]["gasto_adquisicion"]),
            "utilidad_acumulada_final": _r(filas[-1]["utilidad_acumulada"]),
            "mob_maximo_observado": filas[-1]["mob"],
            "payback_mob": payback_mob,
            "recupera_costo": payback_mob is not None,
            "curva": curva,
            "formulas": {
                "utilidad_acumulada": (
                    "ingresos acumulados - perdida neta acumulada - suma de gastos variables "
                    "y fijos hasta el MOB"
                ),
                "payback": (
                    "primer MOB donde la utilidad acumulada >= costo de adquisicion de las "
                    "mismas cosechas"
                ),
            },
            "nota": (
                "REVENUE y NCLAMTS ya vienen acumulados hasta cada MOB, por eso no se suman "
                "entre meses. Cada MOB solo cuenta las cosechas que ya llegaron a ese mes."
            ),
        }
    )


def notas_de_madurez(mensajes: list[Any]) -> list[str]:
    """Regresa las notas de madurez que dieron las skills de esta pregunta."""
    nombres = {t.name for t in TOOLS_ESTADISTICA}
    notas: list[str] = []
    for mensaje in mensajes:
        # solo leemos las respuestas que salieron bien de estas cuatro skills
        if getattr(mensaje, "name", None) not in nombres:
            continue
        respuesta = parse_response(getattr(mensaje, "content", ""))
        if respuesta is None or respuesta.status != "ok":
            continue
        nota = respuesta.data.get("nota_madurez")
        if nota and nota not in notas:
            notas.append(nota)
    return notas


TOOLS_ESTADISTICA = [
    perfil_estadistico_segmento,
    comparar_periodos_tendencia,
    descomponer_variacion,
    calcular_payback_adquisicion,
]
