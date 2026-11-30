"""Utilidades para pasar una grafica de Plotly a texto con sus datos y hechos calculados."""

from __future__ import annotations

import base64
import numbers

import numpy as np

from src.config import MAX_NCL_RATE_PCT, MAX_OVER30_RATE_PCT


def _decodificar(valores):
    # Plotly guarda numeros en binario dentro del JSON (dtype/bdata); los pasamos a lista
    if isinstance(valores, dict) and "bdata" in valores:
        arreglo = np.frombuffer(
            base64.b64decode(valores["bdata"]), dtype=np.dtype(valores["dtype"])
        )
        if "shape" in valores:
            arreglo = arreglo.reshape([int(n) for n in str(valores["shape"]).split(",")])
        return arreglo.tolist()
    return valores


def resumir_figura(fig) -> str:
    # pasamos la grafica a texto con sus datos, asi el agente la analiza sin tomarle captura
    def limpiar(valores):
        lista = list(valores) if valores is not None else []
        # si trae muchos puntos tomamos 40 repartidos para no gastar tokens
        if len(lista) > 40:
            paso = len(lista) / 40
            lista = [lista[int(i * paso)] for i in range(40)]
        limpios = []
        for v in lista:
            # Convertimos numeros de numpy a Python nativo para evitar np.float64(...)
            if isinstance(v, numbers.Real) and not isinstance(v, bool):
                v = float(v)
                v = int(v) if v.is_integer() else round(v, 2)
            limpios.append(v)
        return limpios

    titulo = fig.layout.title.text if fig.layout.title and fig.layout.title.text else ""
    lineas = [f"Título  {titulo}"] if titulo else []
    for traza in fig.data:
        nombre = getattr(traza, "name", None) or traza.type
        x = _decodificar(getattr(traza, "x", None))
        y = _decodificar(getattr(traza, "y", None))
        z = _decodificar(getattr(traza, "z", None))
        if z is not None:
            filas = [limpiar(f) for f in z]
            lineas.append(
                f"Serie {nombre} (mapa de calor)  columnas {limpiar(x)}  "
                f"filas {limpiar(y)}  valores {filas}"
            )
        else:
            lineas.append(f"Serie {nombre}  x {limpiar(x)}  y {limpiar(y)}")
            lineas.extend(_hechos_serie(nombre, x, y))
    return "\n".join(lineas)


def _hechos_serie(nombre, xs, ys) -> list[str]:
    # Calculamos maximo, minimo y cruces con limite para que el modelo no los estime
    try:
        puntos = [
            (x, float(y))
            for x, y in zip(list(xs), list(ys))
            if y is not None and not isinstance(y, str)
        ]
    except (TypeError, ValueError):
        return []
    if len(puntos) < 2:
        return []

    def bonito(v):
        v = float(v) if isinstance(v, numbers.Real) else v
        return (int(v) if v.is_integer() else round(v, 2)) if isinstance(v, float) else v

    x_max, y_max = max(puntos, key=lambda p: p[1])
    x_min, y_min = min(puntos, key=lambda p: p[1])
    x_ult, y_ult = puntos[-1]
    hechos = [
        f"Hechos de {nombre}  máximo {bonito(y_max)} en {bonito(x_max)}, "
        f"mínimo {bonito(y_min)} en {bonito(x_min)}, "
        f"último valor {bonito(y_ult)} en {bonito(x_ult)}"
    ]
    n = str(nombre).lower()
    limite = (
        MAX_OVER30_RATE_PCT
        if "over30" in n or "morosidad" in n
        else (MAX_NCL_RATE_PCT if "ncl" in n or "pérdida" in n or "perdida" in n else None)
    )
    if limite is not None:
        arriba = [x for x, y in puntos if y > limite]
        if arriba:
            hechos.append(
                f"Límite de {nombre} {bonito(limite)}%  la serie está ARRIBA del límite "
                f"desde {bonito(arriba[0])}, "
                f"en {len(arriba)} de {len(puntos)} puntos, y su máximo queda "
                f"{bonito(round(y_max - limite, 2))} puntos arriba del límite"
            )
        else:
            hechos.append(
                f"Límite de {nombre} {bonito(limite)}%  la serie nunca pasa el límite, "
                "su máximo queda "
                f"{bonito(round(limite - y_max, 2))} puntos debajo"
            )
    return hechos
