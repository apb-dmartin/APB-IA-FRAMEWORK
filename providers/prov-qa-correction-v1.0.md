---
id: "prov-qa-correction-v1.0"
name: "Provider: QA Correction (BuiltInTool de Mother)"
description: "Proveedor de acción que reúne los hallazgos de una ejecución QA y registra correcciones acotadas sobre el snapshot fijado como entregables; la PR en borrador la confirma después una persona."
version: "1.0.0"
status: "draft"
owner: "QA APB <arquitectura@portdebarcelona.cat>"
domain: "platform"
provider_type: "action"
access_mode: "read-write"
created_date: "2026-12-15"
review_date: "2026-12-15"
depends_on:
  - "prov-sonar-v1.0"  # Issues abiertos del proyecto Sonar de cada repositorio
  - "prov-github-v1.0"  # Snapshot ya fijado a SHA por el preflight de Mother
---

# Provider: QA Correction (BuiltInTool de Mother)

> ⚠️ **Borrador generado por IA** (APB AI Framework — `prov-qa-correction-v1.0`) — pendiente validación humana.

## Descripción

Da a `apb-agent-qa-corrector-v1.0` una única entrada estructurada y una forma acotada de proponer código. No es un servidor MCP: son `BuiltInTool` de Mother (`Core.Agents/Integrations/QaCorrectionTool.cs`) que leen el contexto de ejecución instalado por el orquestador. **Durante la ejecución no se modifica GitHub.**

## Capacidades

| Acción | Agente | Descripción | Gate humano |
|--------|--------|-------------|-------------|
| `record_policy_findings` | `apb-agent-quality-compliance-v1.1` | Registra los incumplimientos de POLICY_QA con fichero real del snapshot | Ninguno: no propone cambios |
| `list_qa_findings` | `apb-agent-qa-corrector-v1.0` | Tests fallidos, vulnerabilidades, secretos, issues de Sonar y política, con repo, commit, suite, caso, regla, fichero y línea | Ninguno: lectura |
| `inspect_correction_file` | `apb-agent-qa-corrector-v1.0` | Lee un fichero del snapshot o un test generado en la ejecución | Ninguno: lectura |
| `stage_correction` | `apb-agent-qa-corrector-v1.0` | Sustituye un fragmento único y lo vincula a uno o más hallazgos | No escribe en GitHub |
| `publish_corrections` | `apb-agent-qa-corrector-v1.0` | Publica los ficheros corregidos y la relación completa de hallazgos | La PR en borrador exige revisar el diff y confirmarlo en Entregables |

## Configuración

```json
{
  "provider_id": "prov-qa-correction-v1.0",
  "type": "action",
  "mechanism": "builtin_tool",
  "builtin_tool_names": ["record-policy-findings", "list-qa-findings", "inspect-correction-file", "stage-correction", "publish-corrections"],
  "write_scope": "artefactos descargables de la ejecución Mother; nunca GitHub durante el workflow"
}
```

## Restricciones

- Solo código fuente y ficheros de proyecto. Nunca pipelines, `appsettings*` ni rutas ocultas.
- Se rechaza silenciar una regla, omitir un test o relajar autenticación o certificados.
- Se rechazan ficheros o cambios con posibles secretos o datos personales.
- Todo hallazgo acaba corregido o con un motivo. Lo que no se pudo evaluar figura como nota, no como defecto.
- Los issues de Sonar son los del último análisis publicado, que puede no ser el commit evaluado.
- Las correcciones no se han ejecutado: los tests deben pasar sobre la rama corregida antes de integrarla.

## Marcado IA obligatorio (POLICY_AI_USAGE §6)

La PR lleva la etiqueta `ai-generated` y requiere revisión humana.

## Historial de Cambios

| Versión | Fecha | Autor | Cambio |
|---|---|---|---|
| 1.0.0 | 2026-12-15 | APB AI Framework | Creación, para que el workflow QA entregue el código que corrige sus hallazgos. |
