"""Textos en lenguaje claro para segmentos. No importa nada de las vistas."""

from __future__ import annotations

_EDADES = {
    "01| Young < 25": "menores de 25 años",
    "02| Young 25-30": "de 25 a 30 años",
    "03| Mature >30": "mayores de 30 años",
}


def edad_legible(age_tag: str) -> str:
    """Edad del cliente al abrir la cuenta. Si el valor no se conoce, quita el prefijo de orden."""
    return _EDADES.get(age_tag, age_tag.split("|", 1)[-1].strip())


def score_legible(score_tag: str) -> str:
    """Score de originacion. El rango <130 es el primero de la escala Recalibration."""
    if score_tag == "<130":
        return "bajo (menor a 130)"
    return score_tag


def frase_segmento(case: dict, max_ncl: float, max_over30: float) -> str:
    """Una frase que explica que es el segmento y por que esta en alerta."""
    texto = (
        f"Tarjetas del canal {case['channel']}, con score de originación "
        f"{score_legible(case['score_tag'])} y clientes {edad_legible(case['age_tag'])} "
        "al abrir la cuenta."
    )
    motivos = []
    if case["ncl_rate_pct"] > max_ncl:
        motivos.append(f"pierde {case['ncl_rate_pct']:.2f}% del saldo (límite {max_ncl}%)")
    if case["over30_rate_pct"] > max_over30:
        motivos.append(
            f"{case['over30_rate_pct']:.2f}% del saldo lleva más de 30 días de atraso "
            f"(límite {max_over30}%)"
        )
    if motivos:
        texto += " Está en alerta porque " + " y ".join(motivos) + ", en cuentas con 6+ meses."
    return texto
