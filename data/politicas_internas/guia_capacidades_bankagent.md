# Guía de Capacidades y Uso — Consola BankAgent

## 1. Qué es BankAgent
BankAgent es un asistente agéntico 100% local para análisis de riesgo y rentabilidad del portafolio de tarjetas de crédito Banamex. Separa los cálculos numéricos exactos en **DuckDB** (`read_only=True`) del conocimiento documental y normativo en **ChromaDB** (RAG con `nomic-embed-text`).

## 2. Secciones de la Aplicación
* **Gráficas:** Explora las 6 visualizaciones financieras oficiales (Curva S de Maduración, Curva J de ROA Neto, Puente P&L Waterfall, Heatmap de Severidad, Matriz de Cuadrantes y Embudo de Cobranza) y permite analizar cualquier gráfica en el Copiloto usando sus cifras exactas.
* **Dictamen (Human-in-the-Loop):** Genera un borrador de dictamen ejecutivo respaldado por DuckDB y el Manual de Apetito de Riesgo; permite editar, aprobar, compilar Word (`.docx`), PowerPoint 16:9 (`.pptx`) y PDF, y auditar los cambios con `git diff`.
* **Auditoría:** Muestra el consumo de ventana de contexto y las consultas SQL exactas ejecutadas por el agente en el caso actual.
* **Métricas y DevOps:** Monitorea en vivo las conexiones locales (Ollama, DuckDB, ChromaDB, SQLite), analiza el consumo de tokens y velocidad entre modelos (`qwen3.5:4b` vs. `qwen3.5:9b`), latencias p50/p95, bytes transferidos y tasa de guardrails.
* **Chat (Copiloto):** Permite preguntas abiertas sobre toda la base DuckDB, tablas descargables en CSV (`pd.DataFrame`), gráficas, reportes editables y análisis de documentos PDF, Word o imágenes bancarias.
* **Políticas de riesgo:** Permite subir, visualizar y eliminar manuales normativos en ChromaDB.
* **Contratos:** Permite diseñar, validar y aprobar perfiles especializados del agente (Prompt Contracts) restringidos al dominio bancario y al sandbox.

## 3. Ejemplos de Preguntas Recomendadas para Empezar
* *"Dame una tabla con la pérdida neta (NCL/ENR) por canal en MOB >= 6."*
* *"Compara la pérdida neta de todo el portafolio, cosechas 2024 contra 2025."*
* *"¿Por qué cambió la pérdida entre 2024 y 2025? Sepáralo en efecto mezcla y efecto tasa por canal."*
* *"¿Cuáles son los límites de pérdida neta, morosidad Over30 y recuperación en el manual?"*
* *"Hazme un reporte ejecutivo del canal Branch en cohortes maduras."*

## 4. Guía de Interpretación de las 6 Gráficas Financieras
1. **Curva S de Maduración (`NCL_RATE_PCT` y `OVER30_RATE_PCT` por `MOB`):** Muestra cómo evoluciona el deterioro mes a mes desde `MOB 0` hasta `MOB 32`. Sirve para detectar deterioro temprano entre `MOB 3` y `MOB 9` y comprobar si una cosecha cruza los techos del manual (`15%` en NCL, `25%` en Over30).
2. **Curva J de Rentabilidad (`NET_ROA_PCT` acumulado por `MOB`):** Refleja la inversión inicial de adquisición en `MOB = 0` (`EXPENSES_ACQ`, caída inicial de la "J") y la velocidad a la que los ingresos acumulados recuperan esa inversión hasta alcanzar el punto de equilibrio (*payback*).
3. **Puente P&L Waterfall (Descomposición de Utilidad Neta):** Desglosa paso a paso cómo se llega a `NET_PROFIT` partiendo de `REVENUE` y restando `NCLAMTS` (pérdida neta), `EXPENSES_ACQ` (adquisición), `EXPENSES_ECM_VAR` y `EXPENSES_ECM_FIX`. Permite ver si un segmento pierde dinero por riesgo (`NCL`), por costo de adquisición o por gasto operativo.
4. **Heatmap de Severidad (Cruce `AGE_TAG` x `SCORE_TAG` o `CHANNEL` x `PRODUCT`):** Mapa de calor que concentra los focos rojos de `NCL_RATE_PCT` u `OVER30_RATE_PCT` en cohortes maduras (`MOB >= 6`), facilitando identificar exactamente qué celda requiere recorte.
5. **Matriz de Cuadrantes (Riesgo `NCL_RATE_PCT` vs. Rentabilidad `NET_ROA_PCT`):** Posiciona cada segmento en 4 zonas estratégicas: **Expandir** (bajo riesgo, ROA positivo), **Optimizar / Vigilar** (riesgo controlado, ROA negativo o cercano a 0), **Restringir Línea** (riesgo en zona de vigilancia `10%–15%`) y **Suspender Originación** (fuera de apetito `> 15%`).
6. **Embudo de Cobranza (`OVER30AMTS` -> `GCLAMTS` -> `RECOVERYAMTS` -> `NCLAMTS`):** Muestra qué proporción del saldo moroso termina en castigo bruto (`GCL`) y cuánto logra recuperar cobranza (`RECOVERY_RATE_PCT`, meta mínima `40%`) antes de impactar la pérdida neta (`NCL`).

## 5. Matriz de Decisión para Dictámenes (Alineada al Manual de Apetito de Riesgo)
* **APROBAR / EXPANDIR:** Cohortes maduras (`MOB >= 12`) con `NCL_RATE_PCT <= 10.0%`, `OVER30_RATE_PCT <= 25.0%` y `NET_ROA_PCT > 0.0%`. Palancas: mantener o incrementar líneas de crédito y campañas de originación.
* **VIGILAR (Preventivo):** `NCL_RATE_PCT` entre `12.0%` y `15.0%` en `MOB >= 6`, o `RECOVERY_RATE_PCT < 40.0%` con pérdidas controladas. Palancas: seguimiento mensual por cosecha, revisión de cobranza temprana y validación de *payback* (`<= MOB 18`).
* **RESTRINGIR LÍNEA / CORTE:** `NCL_RATE_PCT` entre `10.0%` y `15.0%` con `NET_ROA_PCT` entre `-2.0%` y `0.0%`, o deterioro concentrado en bandas bajas de `SCORE_TAG`. Palancas: reducir línea inicial promedio (`CREDITLINESAMTS`), endurecer corte de `SCORE_TAG` y revisar costo `EXPENSES_ACQ`.
* **SUSPENDER ORIGINACIÓN:** `NCL_RATE_PCT > 15.0%` o `OVER30_RATE_PCT > 25.0%` en `MOB >= 6` (especialmente con `NET_PROFIT < 0`). Palancas: pausar colocación en la celda/canal afectado y escalar al Comité de Riesgo.
* **NO DICTAMINAR POR MADUREZ INSUFICIENTE:** Cohortes en `MOB = 0` o cosechas recientes de 2026 (`202604`–`202609`) que aún no alcanzan `MOB 6`.

## 6. Uso de Documentos Adjuntos en el Chat
El usuario puede subir archivos **PDF, Word (`.docx`) o imágenes bancarias** en el Copiloto para:
* Extraer hallazgos y políticas de un documento sin sobrescribir el cubo DuckDB.
* Contrastar cifras reportadas en un PDF o captura externa contra los cálculos oficiales de DuckDB y señalar discrepancias.
* Nunca se almacena información personal (PII) ni se modifican las tablas del cubo.
