---
id: "prov-dotnet-test-runner-v1.0"
name: "Provider: Dotnet Test Runner (BuiltInTool de Mother)"
description: "Proveedor de acción para compilar y ejecutar la suite de tests (xUnit/NUnit) de un proyecto o solución .NET y devolver el resultado real (pass/fail/skipped), en vez de una afirmación sin verificar."
version: "1.1.0"
status: "draft"
owner: "QA APB <arquitectura@portdebarcelona.cat>"
domain: "platform"
provider_type: "action"
access_mode: "read-write"
created_date: "2026-11-23"
review_date: "2026-11-23"
---

# Provider: Dotnet Test Runner (BuiltInTool de Mother)

> ⚠️ **Borrador actualizado por IA** (APB AI Framework — `prov-dotnet-test-runner-v1.0`) — pendiente validación humana. No distribuir sin revisión previa.

---

## Descripción

Ejecuta `dotnet test --logger trx` para un proyecto o solución .NET ya presente en disco,
lee el `.trx` resultante y devuelve el resumen real (total/pass/fail/skipped/duración y
tests fallidos). Mother asocia a la ejecución la respuesta estructurada y el artefacto de
resultados descargable; esta asociación se hace desde el contexto del tool-call, nunca con un
`execution_id` proporcionado por el modelo. No inventa ni asume resultados: si el runner no
está habilitado, la ruta no existe/no está permitida o no se produce `.trx`, lo declara como
bloqueo/fallo y no emite un informe con forma de éxito.

## Capacidades

| Acción | Descripción | Gate humano |
|--------|-------------|--------------|
| `run_tests` | Ejecuta la suite de un proyecto/solución bajo una ruta permitida y asocia la evidencia a la ejecución QA actual | `plan_and_execute` explícito; escribe build/results/evidence solo en área temporal y artefactos Mother, sin editar/commitear el checkout |

## Mecanismo real

**No es un servidor MCP** — es un `BuiltInTool` de Mother (mismo patrón que
`PlaywrightSmokeTool`: una función C# expuesta directamente al agente, sin proceso
externo que mantener). Internamente lanza `dotnet test --logger
"trx;LogFileName=result.trx"` como subproceso, sobre una ruta que Mother valida contra una
lista blanca configurada de raíces de repos conocidos. El código se ejecuta desde una copia
temporal aislada del checkout y los outputs del build/resultados se mantienen en el área
temporal de la ejecución; el checkout de origen no se modifica. El agente nunca compone
comandos ni pasa flags libres — solo indica qué proyecto/solución relativa quiere testear. En
la llamada, Mother instala un contexto de ejecución/agent scoped; el runner guarda el resumen
y TRX como artefactos de esa ejecución. No se incluye un mecanismo de clonado desde GitHub: si
el checkout no existe en una raíz permitida, el resultado es explícitamente `not_run/blocked`.

## Configuración

```json
{
  "provider_id": "prov-dotnet-test-runner-v1.0",
  "type": "action",
  "mechanism": "builtin_tool",
  "builtin_tool_name": "dotnet-test-runner",
  "allowed_roots": ["<configurado en Mother, nunca arbitrario>"],
  "write_scope": "temporary test/build output + evidence artifacts on the current Mother execution"
}
```

## Inputs

- `project_or_solution_path`: ruta relativa a una de las raíces permitidas (`.csproj`,
  `.sln` o directorio con uno de ellos).

## Outputs

- `{ total, passed, failed, skipped, duration_ms, failed_tests: [{name, message}] }`
- Artefacto `qa-test-results.json` con el resultado estructurado y `qa-test-results.trx` con el TRX real cuando el runner lo genera.
- Evidencia vinculada al execution ID y al agente que realizó el tool-call.
- Si la ruta no está en la lista blanca o el build falla: error explícito, nunca un
  resultado simulado.

## Dependencias

- `apb-qa-post-migration-v1.0` (tests funcionales y de regresión del plan de validación)
- `apb-qa-test-auto-v1.0` (ejecución de la suite generada)

## Restricciones

- Solo ejecuta `dotnet build`/`dotnet test` sobre rutas pre-aprobadas — nunca un comando
  arbitrario ni argumentos libres del agente.
- No edita ni commitea el checkout original; ejecuta el código de test en una copia temporal, genera outputs temporales y persiste evidencia en Mother. El código de test puede tener efectos externos: solo ejecutar suites autorizadas contra entornos QA/no productivos y no incluir secretos del host.
- No sustituye a CI/CD — es para validación asistida dentro de una ejecución de agente,
  no para gatear despliegues (eso sigue siendo responsabilidad del pipeline).
- El resultado del tool es evidencia de ejecución, no aprobación de release. El Quality Gate de Sonar es una señal distinta.

## Marcado IA obligatorio (POLICY_AI_USAGE §6)

El `.trx` y el resumen estructurado son evidencia originada por `dotnet test`, no texto generado por IA. Mother los asocia al execution ID/agent del contexto de tool-call; el informe narrativo que QA Automation redacte a partir de ellos sí debe llevar el marcado IA correspondiente. No exponer tokens ni variables secretas en los artefactos.

## Ejemplo de Uso

```
Invocar: prov-dotnet-test-runner-v1.0
Action: run_tests
ProjectOrSolutionPath: "Backend.Api.Tests/Backend.Api.Tests.csproj"
→ { total: 42, passed: 40, failed: 2, skipped: 0, duration_ms: 8341,
    failed_tests: [{name: "..", message: ".."}] }
```

## Historial de Cambios

| Versión | Fecha | Autor | Cambio |
|---------|-------|-------|--------|
| 1.0.0 | 2026-11-23 | Claude (Anthropic), a petición de Débora | Creación: cierra el hueco detectado en la ejecución `ba29cf9d7d254080bdc645ff3779abf3` (apb-qa-post-migration sin runner de tests) |
| 1.1.0 | 2026-12-05 | APB AI Framework | Documenta evidencia TRX persistida/asociada al tool-call, resultados no ejecutados explícitos y límites de checkout/ruta. |

---
*Registrado en APB AI Framework.*
