---
id: "prov-qa-test-authoring-v1.0"
name: "Provider: QA Test Authoring (BuiltInTool de Mother)"
description: "Proveedor de acción que detecta clases sin test correspondiente (heurística por nombre), acumula ficheros de test nuevos generados por el agente dentro de un paso, y los publica como artefactos descargables. v1 nunca escribe en el repositorio real ni abre PR — Mother solo deja el contenido listo para que un humano decida si lo lleva como PR."
version: "1.0.0"
status: "draft"
owner: "QA APB <arquitectura@portdebarcelona.cat>"
domain: "platform"
provider_type: "action"
access_mode: "read-write"
created_date: "2026-12-10"
review_date: "2026-12-10"
depends_on:
  - "prov-dotnet-test-runner-v1.0"  # Comparte el mismo contexto de ejecución AsyncLocal (DotnetTestRunnerExecutionContextAccessor) y el checkout ya preparado por Mother
  - "prov-github-v1.0"  # Lectura del repositorio bajo prueba (checkout ya fijado a SHA por el preflight de Mother)
---

# Provider: QA Test Authoring (BuiltInTool de Mother)

> ⚠️ **Borrador generado por IA** (APB AI Framework — `prov-qa-test-authoring-v1.0`) — pendiente validación humana. No distribuir sin revisión previa.

---

## Descripción

Tres acciones que, juntas, permiten al `apb-agent-qa-test-author-v1.0` generar tests **nuevos** para
código sin cobertura, nunca para modificar tests ya existentes: detectar huecos por heurística de
nombre, acumular ficheros de test generados dentro de un mismo paso, y publicarlos todos juntos como
artefactos descargables. **v1 nunca escribe en el repositorio real ni abre PR** — Mother deja el
contenido listo para descargar y es un humano quien decide si lo lleva como PR al repo bajo prueba,
mismo patrón de cautela que ya usa `QaManifestAuthor` para el manifiesto `.mother-qa.json` inferido.

Antes de este provider, la capacidad de "crear tests automatizados" que `apb-agent-qa-auto-v1.0`
declaraba en su propósito no tenía ninguna herramienta real detrás — solo podía ejecutar tests ya
existentes (`qa_sandbox_runner`/`dotnet_test_runner`). Este provider es la primera herramienta de
escritura (acotada a artefactos descargables) de esa capacidad.

## Capacidades

| Acción | Descripción | Gate humano |
|--------|-------------|--------------|
| `list_untested_classes` | Lista clases de producción sin test correspondiente (heurística por nombre de fichero) en el/los repositorio(s) QA ya preparados por Mother | Ninguno — es solo lectura, igual que una consulta SQL de solo lectura |
| `stage_new_test_file` | Acumula un fichero de test nuevo generado por el agente, validando ruta/extensión y anteponiendo la cabecera `[IA-GEN]` si falta | Ninguno bloqueante en v1 — el contenido no se publica hasta `publish_staged_tests` |
| `publish_staged_tests` | Cierra el conjunto de ficheros staged en el paso y los publica como artefactos descargables, junto con el resumen de mejoras pendientes a tests existentes | Ninguno bloqueante en v1 — el artefacto resultante es descargable, no se escribe nada real; la revisión humana es antes de llevarlo como PR |

## Mecanismo real

**No es un servidor MCP** — es un `BuiltInTool` de Mother (`list-untested-classes` /
`stage-new-test-file` / `publish-staged-tests`, mismo patrón que `dotnet-test-runner`/
`qa-sandbox-runner`): tres métodos C# de una misma clase (`QaTestAuthoringTool`,
`Core.Agents/Integrations/QaTestAuthoringTool.cs` en Mother-Portal-IA-SDLC-APB) expuestos
directamente al agente. Lee el mismo contexto de ejecución `AsyncLocal`
(`DotnetTestRunnerExecutionContextAccessor`) que ya usa `prov-dotnet-test-runner-v1.0` — instalado por
el orquestador para cada tool-call, nunca un `execution_id`/`stepIndex` que proponga el modelo — y
reutiliza el checkout/los proyectos de test que Mother ya resolvió en el preflight (mismo mecanismo
que usa `apb-agent-qa-auto-v1.0`, sin repetir ninguna llamada a GitHub por su cuenta).

1. `list_untested_classes`: para cada repositorio preparado, enumera clases públicas de producción
   (`.cs` fuera de los directorios de proyectos de test) cuyo nombre no tiene un
   `{ClassName}Tests.cs` correspondiente bajo los proyectos de test ya descubiertos. Heurística
   deliberadamente simple en v1 — no mide cobertura real de línea (no existe hoy una API de
   cobertura por fichero/método en `ISonarClient`); puede incluir falsos positivos (DTOs sin lógica)
   o dejar huecos reales sin detectar.
2. `stage_new_test_file`: valida que la ruta propuesta no sea absoluta ni contenga `..`, que caiga
   dentro de un proyecto de test ya descubierto o de una carpeta `tests`/`test` convencional, y que
   la extensión sea `.cs` (único lenguaje soportado en v1). Antepone la cabecera `[IA-GEN]` si el
   contenido no la incluye ya. Acumula en memoria, aislado por ejecución/paso — nunca escribe en
   disco ni en el repositorio real.
3. `publish_staged_tests`: vuelca cada fichero acumulado como un `ArtifactRecord` (`Stored`,
   `OutputKind.File`) asociado al paso actual, y exige que el agente documente — en texto libre,
   nunca aplicado — cualquier mejora pendiente detectada en tests ya existentes.

## Configuración

```json
{
  "provider_id": "prov-qa-test-authoring-v1.0",
  "type": "action",
  "mechanism": "builtin_tool",
  "builtin_tool_names": ["list-untested-classes", "stage-new-test-file", "publish-staged-tests"],
  "write_scope": "staging en memoria del paso actual + artefactos descargables de la ejecución Mother — nunca el repositorio real"
}
```

## Inputs

- `list_untested_classes`: ninguno — opera sobre el/los repositorio(s) QA ya preparados por Mother
  para la ejecución/paso actual.
- `stage_new_test_file`: `relativePath` (ruta relativa dentro del repo bajo prueba), `content`
  (fichero de test completo en C#), `rationale` (motivo breve del hueco cubierto).
- `publish_staged_tests`: `pendingImprovementsSummary` (texto libre; mejoras detectadas en tests ya
  existentes, sin tocarlos — "ninguna" si no se detectó ninguna).

## Outputs

- `list_untested_classes`: lista en texto de candidatos `{repositorio}: {ruta relativa}`, o el motivo
  por el que no hay ninguno/no hay repositorio preparado.
- `stage_new_test_file`: confirmación de registro (ruta normalizada, tamaño) o un error explícito si
  la ruta/extensión no se acepta — nunca falla en silencio.
- `publish_staged_tests`: resumen con el número de artefactos generados y sus IDs, mensaje recordando
  que Mother nunca los publica por su cuenta, y el resumen de mejoras pendientes documentadas.

## Dependencias

- `prov-dotnet-test-runner-v1.0` (mismo contexto de ejecución `AsyncLocal`, mismo mecanismo de
  atribución execution/step/agent, mismo checkout/proyectos de test ya descubiertos).
- `apb-agent-qa-test-author-v1.0` (único agente al que se asigna este provider).

## Restricciones

- v1 nunca escribe en el repositorio real ni abre PR — ninguna de las tres acciones invoca
  `ICodeHostClient`/`GitHubCodeHostClient` ni ninguna otra API de escritura de GitHub. La apertura de
  PR es la extensión natural de fase 2 (lista blanca por repositorio en
  `Integrations:QaWriteActions`, vacía por defecto, mismo patrón que ya existe para la creación de
  proyectos Sonar) — no construida en v1.
- `stage_new_test_file` nunca modifica un fichero ya existente — solo acepta rutas nuevas dentro de
  proyectos de test conocidos o carpetas convencionales; no hay ninguna acción de "editar test
  existente" en v1.
- `list_untested_classes` es una heurística por nombre, no una medición de cobertura — documentarlo
  explícitamente en cualquier informe que la use, nunca presentarla como lista exhaustiva.
- Solo `.cs` soportado en v1 (xUnit/NUnit/MSTest); otros lenguajes quedan fuera de alcance.
- Sin credenciales ni variables secretas en ningún fichero de test generado.

## Marcado IA obligatorio (POLICY_AI_USAGE §6)

`stage_new_test_file` antepone automáticamente la cabecera `// [IA-GEN] Generado por APB AI Framework
(apb-agent-qa-test-author-v1.0) — pendiente revisión humana` cuando el contenido no la incluye ya.
El informe narrativo que el agente redacte (`qa-test-author-report.md`) debe llevar además el
marcado IA de documentos Markdown exigido por `AI_MARKING_STANDARD`.

## Ejemplo de Uso

```
Invocar: prov-qa-test-authoring-v1.0
Action: list_untested_classes
→ "Clases candidatas sin test correspondiente: apb-dmartin/APB.API.TRU: src/Repositories/CamionRepository.cs"

Action: stage_new_test_file
relativePath: "test/Repositories/CamionRepositoryTests.cs"
content: "public class CamionRepositoryTests { ... }"
rationale: "CamionRepository no tenía ningún test correspondiente"
→ "Fichero 'test/Repositories/CamionRepositoryTests.cs' registrado (842 caracteres)."

Action: publish_staged_tests
pendingImprovementsSummary: "ninguna"
→ "Mother generó 1 fichero(s) de test nuevo(s)... revísalos y, si procede, llévalos como PR al repo real."
```

## Historial de Cambios

| Versión | Fecha | Autor | Cambio |
|---|---|---|---|
| 1.0.0 | 2026-12-10 | Claude (Anthropic), a petición de Débora | Creación: primera herramienta de escritura (acotada a artefactos descargables) para la capacidad de "crear tests automatizados" que `apb-agent-qa-auto-v1.0` declaraba sin tenerla nunca implementada. |

---
*Registrado en APB AI Framework. Requiere revisión humana antes de aprobación.*
