# Skills analíticas (Issue 9)

* **Fecha:** 2026-11-29
* **Rama:** `feat/issue-9-skills-analiticas`

## Qué cambió
1. Cuatro tools nuevas en `src/skills/estadistica_tools.py`, `perfil_estadistico_segmento`, `comparar_periodos_tendencia`, `descomponer_variacion` y `calcular_payback_adquisicion`. Cada respuesta trae sus fórmulas para citarlas en los reportes.
2. Las consultas viven en `cubo_sql_tools.py` y las tasas salen de `METRICAS_TASA`, siempre como suma entre suma.
3. Perfil, comparación y descomposición comparan las cosechas a la misma edad, hasta el MOB que alcanza la más joven. Sin ese corte 2025 se veía 3 puntos mejor que 2024 y a la misma edad sube 0.1.
4. REVENUE y NCLAMTS ya vienen acumulados por MOB, así que el payback no los suma entre meses. Solo se acumulan los gastos.
5. Si el modelo no escribe la nota de madurez, la app la agrega con `notas_de_madurez`.

## Cómo probarlo
```powershell
uv run ruff check src app tests
uv run pytest tests/test_estadistica_tools.py -v
```
