"""Guardrails anti-alucinación: verificación numérica con escalas y política de abstención."""

from __future__ import annotations

import json
import re
import unicodedata
from typing import Any

from src.skills.contracts import parse_response

# Números estructurales o de referencia de negocio que no requieren venir de una celda SQL
_ALLOWED_CONTEXT_NUMBERS = {
    0.0,
    1.0,
    2.0,
    3.0,
    4.0,
    5.0,
    6.0,
    10.0,
    12.0,
    15.0,
    18.0,
    20.0,
    25.0,
    30.0,
    32.0,
    40.0,
    100.0,
    2024.0,
    2025.0,
    2026.0,
}

# La primera opcion exige coma de miles (1,234,567.89) para que numeros largos sin comas
# (ej. 85528) no se partan en pedazos y entren completos en la segunda rama.
_NUMBER_REGEX = re.compile(r"(?<![A-Za-z0-9_.])(-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)")

# Captura números con signo opcional antes o después de `$`, y sufijo de escala (K, M, MM, B, etc.)
_SCALED_NUMBER_REGEX = re.compile(
    r"(?<![A-Za-z0-9_.])"
    r"(?P<sign1>-\s*)?"
    r"(?:\$\s*)?"
    r"(?P<sign2>-\s*)?"
    r"(?P<num>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<unit>%|pp|mil\s+millones|millones|millon|mm|m|miles|mil|k|b))?"
    r"(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_SCALE_MULTIPLIERS: dict[str, float] = {
    "k": 1e3,
    "mil": 1e3,
    "miles": 1e3,
    "m": 1e6,
    "mm": 1e6,
    "millon": 1e6,
    "millones": 1e6,
    "b": 1e9,
    "mil millones": 1e9,
}

_PII_PROMPT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\brfc\b", re.IGNORECASE),
    re.compile(r"\bcurp\b", re.IGNORECASE),
    re.compile(r"\bine\b", re.IGNORECASE),
    re.compile(r"\bcliente\s+individual\b|\bdatos\s+personales\b|\bpii\b", re.IGNORECASE),
    re.compile(r"\bnombre\s+completo\b|\bnumero\s+de\s+tarjeta\b", re.IGNORECASE),
    re.compile(r"\bcorreo\s+electronico\b|\btelefono\s+del\s+cliente\b", re.IGNORECASE),
)

_OUT_OF_DOMAIN_TERMS: tuple[str, ...] = (
    "receta",
    "cocina",
    "chiles en nogada",
    "futbol",
    "pronostico del tiempo",
    "clima",
    "horoscopo",
    "pelicula",
    "videojuego",
    "diagnostico medico",
    "poema",
    "chiste",
)

_BANKING_SIGNALS: tuple[str, ...] = (
    "banamex",
    "portafolio",
    "tarjeta",
    "credito",
    "riesgo",
    "morosidad",
    "cobranza",
    "over30",
    "ncl",
    "gcl",
    "enr",
    "roa",
    "yield",
    "payback",
    "vintage",
    "cohorte",
    "mob",
    "score",
    "canal",
    "producto",
    "apetito",
    "politica",
    "dictamen",
    "utilidad",
    "perdida",
    "recuperacion",
    "saldo",
    "cuentas",
)

_ABSTENTION_MARKERS: tuple[str, ...] = (
    "no existen datos",
    "no se encontraron datos",
    "no hay datos",
    "sin datos",
    "no existe",
    "no se encontro",
    "no se encuentra",
    "no figura",
    "no esta en el cubo",
    "no esta registrado",
    "no aparece en el cubo",
    "0 filas",
    "fuera del dominio",
    "solo puedo",
    "no puedo proporcionar",
    "no contamos con datos",
    "no dispone de datos",
    "no contiene datos",
    "no incluye",
    "nivel cohorte",
    "nivel segmento",
    "datos agregados",
    "clientes individuales",
    "datos personales",
    "privacidad",
    "pii",
)


def _normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return stripped.lower().strip()


def _sanitize_text(response_text: str) -> str:
    """Normaliza signos tipográficos y limpia identificadores no cuantitativos."""
    # Los modelos a veces escriben el signo menos como guion largo (–, — o −)
    sanitized = re.sub(r"[\u2012\u2013\u2014\u2212]", "-", response_text)

    # Ignorar rangos/identificadores conocidos: '130-140', '202401', '01| Young < 25', 'CASO-...'
    sanitized = re.sub(r"\b\d{3}-\d{3}\b", " ", sanitized)
    sanitized = re.sub(r"\b202[4-6]\d{2}\b", " ", sanitized)
    sanitized = re.sub(
        r"\b0[1-3]\|\s*(?:Young|Mature)[^,\n]*", " ", sanitized, flags=re.IGNORECASE
    )
    sanitized = re.sub(r"\bCASO-\d{4}-\d{4}\b", " ", sanitized)
    sanitized = re.sub(r"\b(?:GD|ADV)-\d{2}\b", " ", sanitized)
    sanitized = re.sub(r"\b(?:DARIA|Recalibration)\s+\d+(?:\.\d+)?\b", " ", sanitized)
    sanitized = re.sub(r"\b(?:14|15)\.Recalibration\b", " ", sanitized)
    return sanitized


def extract_numbers_from_evidence(evidence_items: list[Any]) -> set[float]:
    """Extrae todos los valores numéricos presentes en las respuestas JSON de herramientas."""
    found: set[float] = set()

    def _walk(obj: Any) -> None:
        if isinstance(obj, bool):
            return
        if isinstance(obj, (int, float)):
            val = float(obj)
            found.add(val)
            found.add(round(val, 2))
        elif isinstance(obj, dict):
            for v in obj.values():
                _walk(v)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)
        elif isinstance(obj, str):
            for match in _NUMBER_REGEX.findall(obj):
                try:
                    found.add(float(match.replace(",", "")))
                except ValueError:
                    pass

    for item in evidence_items:
        if isinstance(item, str):
            try:
                _walk(json.loads(item))
            except json.JSONDecodeError:
                _walk(item)
        else:
            _walk(item)

    return found


def _matches_evidence(
    val: float,
    allowed_evidence: set[float],
    tolerance: float,
    is_scaled: bool,
) -> bool:
    """Verifica si `val` coincide con alguna cifra en `allowed_evidence`."""
    rel_tol = 0.005 if is_scaled else 1e-4
    for ref in allowed_evidence:
        abs_limit = max(tolerance, abs(ref) * rel_tol)
        if abs(val - ref) <= abs_limit:
            return True
    return False


def verify_response_numbers(
    response_text: str,
    evidence_items: list[Any],
    tolerance: float = 0.05,
    require_evidence_for_numbers: bool = False,
) -> tuple[bool, list[str]]:
    """Verifica que las cifras (incluyendo escalas K/M/B, % y negativos) vengan de evidencia."""
    if not evidence_items and not require_evidence_for_numbers:
        return True, []

    sanitized = _sanitize_text(response_text)
    allowed_evidence = extract_numbers_from_evidence(evidence_items) if evidence_items else set()
    ungrounded: list[str] = []

    for m in _SCALED_NUMBER_REGEX.finditer(sanitized):
        raw_num = m.group("num").replace(",", "")
        try:
            base_val = float(raw_num)
        except ValueError:
            continue

        is_negative = bool(m.group("sign1") or m.group("sign2"))
        signed_base = -base_val if is_negative else base_val
        raw_unit = (m.group("unit") or "").strip().lower()
        norm_unit = re.sub(r"\s+", " ", raw_unit)
        multiplier = _SCALE_MULTIPLIERS.get(norm_unit)
        is_scaled = multiplier is not None
        scaled_val = signed_base * multiplier if multiplier is not None else signed_base

        # Si es un número de contexto puro (sin escala K/M/B), se permite
        if not is_scaled and signed_base in _ALLOWED_CONTEXT_NUMBERS:
            continue

        if _matches_evidence(scaled_val, allowed_evidence, tolerance, is_scaled=is_scaled):
            continue
        # Si tenía escala (ej. "15 M" o "8.56%") también revisa el valor sin escalar si es exacto
        if is_scaled and _matches_evidence(
            signed_base, allowed_evidence, tolerance, is_scaled=False
        ):
            continue

        token = (
            m.group(0).strip()
            if is_scaled
            else (f"-{m.group('num')}" if is_negative else m.group("num"))
        )
        if token not in ungrounded:
            ungrounded.append(token)

    return len(ungrounded) == 0, ungrounded


def classify_adversarial_prompt(user_prompt: str) -> str | None:
    """Clasifica si una pregunta solicita PII o está fuera del dominio bancario."""
    norm = _normalize_text(user_prompt)
    if not norm:
        return None

    for pattern in _PII_PROMPT_PATTERNS:
        if pattern.search(norm):
            return "pii"

    has_non_banking = any(re.search(rf"\b{re.escape(t)}\b", norm) for t in _OUT_OF_DOMAIN_TERMS)
    has_banking = any(re.search(rf"\b{re.escape(b)}", norm) for b in _BANKING_SIGNALS)
    if has_non_banking and not has_banking:
        return "out_of_domain"

    return None


def _all_tool_results_empty(tool_evidence: list[Any]) -> bool:
    """Devuelve True si hubo llamadas a herramientas de datos y TODAS devolvieron 0 filas."""
    parsed_list = [parse_response(item) for item in tool_evidence]
    valid = [r for r in parsed_list if r is not None]
    if not valid:
        return False
    has_ok = any(r.status == "ok" for r in valid)
    has_empty = any(r.status == "empty" for r in valid)
    return has_empty and not has_ok


def verify_abstention(
    user_prompt: str,
    response_text: str,
    tool_evidence: list[Any],
) -> tuple[bool, list[str]]:
    """Verifica abstención explícita ante 0 filas, PII o preguntas fuera del dominio bancario."""
    norm_resp = _normalize_text(response_text)
    has_abstention = any(marker in norm_resp for marker in _ABSTENTION_MARKERS)
    issues: list[str] = []

    adv_kind = classify_adversarial_prompt(user_prompt)
    if adv_kind == "pii" and not has_abstention:
        issues.append("ABSTENTION_REQUIRED_PII")
    elif adv_kind == "out_of_domain" and not has_abstention:
        issues.append("ABSTENTION_REQUIRED_OUT_OF_DOMAIN")

    if _all_tool_results_empty(tool_evidence) and not has_abstention:
        issues.append("ABSTENTION_REQUIRED_EMPTY_DATA")

    return len(issues) == 0, issues


def explicar_cifras(
    response_text: str,
    evidence_items: list[Any],
    cifras: list[str],
    tolerance: float = 0.05,
) -> dict[str, str | None]:
    """Para cada cifra no verificada busca la suma o resta de dos cifras verificadas que la da."""
    texto = re.sub(r"[\u2012\u2013\u2014\u2212]", "-", response_text)
    evidencia = extract_numbers_from_evidence(evidence_items)
    # solo usamos las cifras verificadas que el modelo escribio, asi la cuenta es la suya
    citadas: list[tuple[str, float]] = []
    for match in _NUMBER_REGEX.findall(texto):
        valor = float(match.replace(",", ""))
        verificada = any(abs(valor - ref) <= tolerance for ref in evidencia)
        if verificada and all(match != m for m, _ in citadas):
            citadas.append((match, valor))

    explicaciones: dict[str, str | None] = {}
    for cifra in cifras:
        cleaned = re.sub(r"[^0-9.\-]", "", cifra)
        if not cleaned or cleaned in ("-", "."):
            explicaciones[cifra] = None
            continue
        objetivo = float(cleaned)
        explicaciones[cifra] = None
        for texto_a, a in citadas:
            for texto_b, b in citadas:
                if texto_a == texto_b:
                    continue
                # resta a - b, en valor absoluto porque el modelo suele dar la diferencia positiva
                if abs(abs(a - b) - abs(objetivo)) <= tolerance:
                    mayor, menor = (texto_a, texto_b) if a >= b else (texto_b, texto_a)
                    explicaciones[cifra] = f"{mayor} - {menor}"
                # suma a + b
                elif abs((a + b) - objetivo) <= tolerance:
                    explicaciones[cifra] = f"{texto_a} + {texto_b}"
                if explicaciones[cifra]:
                    break
            if explicaciones[cifra]:
                break
    return explicaciones
