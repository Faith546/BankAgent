"""Comparativa de consumo de tokens, velocidad y guardrails entre modelos Ollama locales.

Uso:
    uv run python -m tests.benchmark_tokens --modelos qwen3.5:4b qwen3.5:9b --limit 5
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.agent.graph import build_agent_graph, make_initial_state  # noqa: E402
from src.observability.telemetry import (  # noqa: E402
    compare_models_summary,
    load_telemetry_dataframe,
    log_graph_run,
)

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

GOLDEN_PATH = Path(__file__).resolve().parent / "golden_dataset.json"


def run_token_comparison(models: list[str], limit: int = 5) -> int:
    """Ejecuta un subconjunto del Golden Dataset por modelo y registra todo en telemetry.jsonl."""
    all_cases = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))
    cases = [c for c in all_cases if not c.get("adversarial")][:limit]
    graph = build_agent_graph(with_interrupt=False)

    print(f"Comparando modelos: {', '.join(models)} en {len(cases)} casos...")
    print("=" * 72)

    for model_name in models:
        print(f"\n>>> Modelo: {model_name}")
        for case in cases:
            cid = case["id"]
            t0 = time.perf_counter()
            res = graph.invoke(
                make_initial_state(
                    prompt=case["pregunta"],
                    case_id=f"TOK-{cid}",
                    modelo=model_name,
                ),
                config={"configurable": {"thread_id": f"tok-{model_name}-{cid}-{int(t0)}"}},
            )
            elapsed = time.perf_counter() - t0
            ev = log_graph_run(
                res,
                source="benchmark",
                route="agente",
                case_id=f"TOK-{cid}",
                prompt_text=case["pregunta"],
                total_latency_s=elapsed,
            )
            print(
                f"  [{cid}] {ev.total_latency_s:.2f}s | "
                f"in={ev.prompt_tokens} out={ev.completion_tokens} | "
                f"{ev.tokens_per_sec:.1f} tok/s | "
                f"guardrail={ev.guardrail_passed} | tools={len(ev.tools_called)}"
            )

    df = load_telemetry_dataframe()
    comp = compare_models_summary(df[df["model"].isin(models)])
    print("\n" + "=" * 72)
    print("RESUMEN COMPARATIVO DE TOKENS Y LATENCIA (guardado en data/state/telemetry.jsonl)")
    print("=" * 72)
    if not comp.empty:
        print(comp.to_string(index=False))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark comparativo de tokens entre modelos.")
    parser.add_argument(
        "--modelos",
        "--models",
        dest="modelos",
        nargs="+",
        default=["qwen3.5:4b", "qwen3.5:9b"],
        help="Lista de modelos instalados en Ollama a comparar.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help="Número de casos del Golden Dataset por modelo (default: 5).",
    )
    args = parser.parse_args()
    return run_token_comparison(args.modelos, limit=args.limit)


if __name__ == "__main__":
    raise SystemExit(main())
