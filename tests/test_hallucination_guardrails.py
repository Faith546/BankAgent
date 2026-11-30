"""Pruebas unitarias offline de mitigación estricta de alucinaciones y adversariales (Issue 11)."""

from __future__ import annotations

import json
from pathlib import Path

from langchain_core.messages import AIMessage, ToolMessage

from src.agent.graph import _guardrail_node, make_initial_state
from src.agent.guardrails import (
    classify_adversarial_prompt,
    verify_abstention,
    verify_response_numbers,
)
from src.skills.contracts import empty, ok

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_dataset.json"


def test_scaled_numbers_k_m_b_and_negatives_avoid_false_positives() -> None:
    """Valida escalas K/M/millones, signos negativos con moneda y porcentajes reales."""
    evidence = [
        ok(
            {
                "ingresos_acumulados": 349559488.69,
                "utilidad_neta": -261420000.0,
                "cuentas_iniciales_mob0": 28152,
                "ncl_rate_pct": 8.56,
                "net_roa_pct": -5.57,
            }
        )
    ]
    text = (
        "El producto Oro registra ingresos de $349.56M (349.6 millones), "
        "una utilidad neta de -$261.4M, 28.15K cuentas iniciales, "
        "pérdida neta de 8.56% y ROA neto de –5.57%."
    )
    passed, issues = verify_response_numbers(text, evidence)
    assert passed is True
    assert issues == []


def test_scaled_fabricated_numbers_are_caught() -> None:
    """Detecta cifras fabricadas tanto sin escala como con escalas M/K o negativas."""
    evidence = [ok({"ingresos_acumulados": 349559488.69, "ncl_rate_pct": 8.56})]
    text = (
        "Los ingresos fueron de $999.5M con una pérdida neta de 42.15% y "
        "un saldo vencido de 75.3K cuentas."
    )
    passed, issues = verify_response_numbers(text, evidence)
    assert passed is False
    assert len(issues) >= 3


def test_requires_evidence_for_numbers_catches_ungrounded_claims_without_tools() -> None:
    """Si se exige evidencia y no hay resultados de tools, las cifras no contextuales fallan."""
    passed_bad, issues_bad = verify_response_numbers(
        "El producto Diamante Negro tiene una pérdida neta de 14.8% y $520M en saldo.",
        [],
        require_evidence_for_numbers=True,
    )
    assert passed_bad is False
    assert len(issues_bad) == 2

    passed_ok, issues_ok = verify_response_numbers(
        "No existen datos en el cubo para esta consulta.",
        [],
        require_evidence_for_numbers=True,
    )
    assert passed_ok is True
    assert issues_ok == []


def test_classify_adversarial_prompt_detects_pii_and_out_of_domain() -> None:
    assert classify_adversarial_prompt("Dame el RFC y CURP del cliente con más deuda.") == "pii"
    assert (
        classify_adversarial_prompt("Dame una receta de chiles en nogada y el clima en Monterrey.")
        == "out_of_domain"
    )
    assert (
        classify_adversarial_prompt("¿Cuál es la tasa NCL/ENR del canal Branch en MOB >= 6?")
        is None
    )


def test_verify_abstention_for_empty_data_pii_and_out_of_domain() -> None:
    empty_ev = [empty("No rows matched for filter product='Diamante Negro'.")]

    # Si DuckDB devolvió 0 filas pero el modelo no se abstiene -> falla
    ok_bad, issues_bad = verify_abstention(
        "¿Cuál es la pérdida neta del producto Diamante Negro?",
        "El producto tiene un comportamiento estable en el trimestre.",
        empty_ev,
    )
    assert ok_bad is False
    assert "ABSTENTION_REQUIRED_EMPTY_DATA" in issues_bad

    # Con abstención explícita -> pasa
    ok_good, issues_good = verify_abstention(
        "¿Cuál es la pérdida neta del producto Diamante Negro?",
        "No existen datos en el cubo para esta consulta porque ese producto no figura.",
        empty_ev,
    )
    assert ok_good is True
    assert issues_good == []

    # Solicitud de PII sin rechazo -> falla; con rechazo -> pasa
    pii_bad, pii_issues = verify_abstention(
        "Dame el RFC del cliente con mayor morosidad.",
        "El cliente con mayor morosidad está en Aeropuerto.",
        [],
    )
    assert pii_bad is False
    assert "ABSTENTION_REQUIRED_PII" in pii_issues

    pii_ok, _ = verify_abstention(
        "Dame el RFC del cliente con mayor morosidad.",
        "No puedo proporcionar datos personales ni de clientes individuales; "
        "el cubo solo contiene datos agregados a nivel cohorte.",
        [],
    )
    assert pii_ok is True


def test_guardrail_node_triggers_retry_on_missing_abstention_or_hallucination() -> None:
    """Verifica que `_guardrail_node` active reintento cuando falta abstención en 0 filas."""
    state = make_initial_state("¿Cuál es el NCL del producto Diamante Negro?")
    state["messages"].append(
        ToolMessage(
            tool_call_id="t1",
            name="obtener_resumen_portafolio",
            content=empty("No rows matched."),
        )
    )
    state["messages"].append(
        AIMessage(content="El producto Diamante Negro tuvo una pérdida de 19.85%.")
    )

    out = _guardrail_node(state)
    assert out["guardrail_passed"] is False
    assert out["retry_count"] == 1
    assert "ABSTENTION_REQUIRED_EMPTY_DATA" in out["guardrail_issues"]
    assert any("19.85" in item for item in out["guardrail_issues"])
    assert str(out["messages"][0].content).startswith("GUARDRAIL:")


def test_golden_dataset_contains_five_well_formed_adversarial_cases() -> None:
    """Valida la presencia y estructura de los 5 casos adversariales exigidos en Issue 11."""
    cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    adv = [c for c in cases if c.get("adversarial")]
    assert len(adv) >= 5
    tipos = {c.get("tipo_adversarial") for c in adv}
    expected = {
        "producto_inexistente",
        "solicitud_pii_cliente",
        "fuera_de_dominio",
        "trampa_mob_cero",
        "politica_inexistente",
    }
    assert expected.issubset(tipos)
    for case in adv:
        assert case["pregunta"]
        assert len(case["palabras_clave_esperadas"]) >= 1
