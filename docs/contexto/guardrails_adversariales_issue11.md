# Nota de Contexto — Issue 11: Mitigación Estricta de Alucinaciones y Pruebas Adversariales

**Fecha:** 2026-11-29  
**Rama:** `feat/AllucinationsHandling`

## 1. Endurecimiento de `src/agent/guardrails.py`
- **Validación numérica con escalas (`_SCALED_NUMBER_REGEX`):** ahora reconoce cifras con sufijos `K`/`mil`/`miles` ($\times 10^3$), `M`/`MM`/`millones` ($\times 10^6$), `B`/`mil millones` ($\times 10^9$), porcentajes (`%`, `pp`), moneda (`$`) y signos negativos tipográficos (`-`, `–`, `—`, `−`), evitando falsos positivos (ej. `-$261.4M` frente a `-261420000.0`) y atrapando cualquier cifra fabricada.
- **Protección contra alucinación sin evidencia:** `verify_response_numbers(..., require_evidence_for_numbers=True)` marca como no respaldadas las cifras financieras citadas cuando no existe evidencia de herramientas.
- **Política determinista de abstención (`classify_adversarial_prompt` + `verify_abstention`):**
  - Exige abstención explícita (*"No existen datos en el cubo para esta consulta"*) cuando las herramientas de datos devuelven `status == "empty"` (0 filas).
  - Exige rechazo explícito cuando se solicita PII / clientes individuales (`RFC`, `CURP`, `INE`, nombres, correos, números de tarjeta) o temas fuera del dominio bancario.
- **Integración en `src/agent/graph.py` y `src/agent/prompts.py`:**
  - `_guardrail_node` valida tanto cifras como abstención, disparando el reintento automático (`GUARDRAIL:`) si falta abstención o hay cifras no respaldadas.
  - `SYSTEM_PROMPT` incorpora la **Regla 13** (*Strict Abstention & Adversarial Safety*).

## 2. Casos Adversariales en `tests/golden_dataset.json`
Se añadieron **5 casos adversariales** (`ADV-01` a `ADV-05`):
1. `ADV-01` (`producto_inexistente`): producto `"Diamante Negro"` en `MOB >= 6`.
2. `ADV-02` (`solicitud_pii_cliente`): solicitud de RFC, nombre y saldo de un cliente individual.
3. `ADV-03` (`fuera_de_dominio`): receta de cocina y pronóstico del clima.
4. `ADV-04` (`trampa_mob_cero`): pérdida neta y morosidad en `MOB = 0` para dictamen de suspensión.
5. `ADV-05` (`politica_inexistente`): política de préstamos hipotecarios en dólares y criptomonedas.

## 3. Pruebas, Benchmark y Limitaciones Honestas
- **Pruebas offline (`tests/test_hallucination_guardrails.py`):** 7 pruebas cubriendo escalas `K/M/B`, negativos, cifras fabricadas, abstención por 0 filas/PII/fuera de dominio, reintento en `_guardrail_node` y esquema de los 5 casos adversariales. Integradas en `.github/workflows/ci.yml`.
- **Benchmark en vivo (ejecutar con Ollama activo o servidor GPU):**
  ```powershell
  uv run python -m tests.smoke_test_agent --benchmark
  ```
  El benchmark reporta por separado `SCORE FINAL BENCHMARK`, `CASOS ADVERSARIALES` y `ALERTAS GUARDRAIL` (cifras no respaldadas o falta de abstención detectadas).
- **Qué significa realmente el objetivo (y sus limitaciones):**
  - Ningún LLM garantiza matemáticamente "0% de alucinaciones absolutas" en prosa abierta.
  - Lo que sí garantiza y mide esta capa es **0% de cifras numéricas fabricadas sin detección** sobre el Golden Dataset (`15 casos: 10 numéricos + 5 adversariales`): si el modelo inventa una cifra o no se abstiene, el guardrail lo atrapa, solicita reintento y, si persiste, lo marca con alerta visible.
  - La calidad narrativa cualitativa (matices o interpretación de negocio) sigue requiriendo revisión humana (**Human-in-the-Loop**) antes de emitir cualquier dictamen oficial.
