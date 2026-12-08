# Ejecución local de pruebas (Playwright + k6)

> **Borrador generado por IA** (APB AI Framework) — pendiente de validación humana. No distribuir sin revisión.
>
> Guía para el **destino de ejecución `local`** de [`TEST_PLAN_STANDARD §9.1/§9.3`](../../context/apb/standards/TEST_PLAN_STANDARD.md):
> cómo preparar tu PC para lanzar las pruebas funcionales (Playwright) y de rendimiento (k6). Si prefieres
> **no instalar nada**, usa el destino `azure-qa` (`prov-azure-qa-runtime-v1.0`) o un `ci-runner` — esta guía
> es solo para ejecución en tu máquina.

La skill [`apb-qa-test-plan-v1.0`](../../skills/apb-owned/qa/apb-qa-test-plan-v1.0.md) **detecta si falta
tooling y te guía** por estos pasos; también puedes seguirlos manualmente.

---

## 0. Regla de oro sobre credenciales

- **Nunca** escribas usuario, contraseña, token ni un `storageState` con secretos en el repositorio
  (`AGENTS.md §3`, `GOVERNANCE.md §5.2`).
- El usuario de ejecución se resuelve por **referencia Azure Key Vault** (`AKV://<secret>`) o se introduce
  en un **login asistido** en runtime. El `storageState` resultante se guarda **fuera** de control de
  versiones (p. ej. en `.gitignore`).
- **La carga k6 no se lanza desde el portátil** contra infraestructura compartida (PRE/PRO): eso va a
  `ci-runner` o `azure-qa`. En local, k6 solo para pruebas de humo o contra un entorno propio.

---

## 1. Requisitos previos

| Herramienta | Para qué | Versión mínima |
|---|---|---|
| Node.js LTS | Playwright (E2E/funcional/API) | ≥ 18 |
| Playwright | Navegadores + runner de pruebas | última |
| k6 | Rendimiento (solo humo en local) | ≥ 0.50 |
| Navegador | Chrome / Edge ya suelen estar instalados | — |

---

## 2. Windows (PowerShell) — recomendado en APB

> APB usa Windows como entorno principal. Usa `winget` (incluido en Windows 11).

### 2.1 Node.js

```powershell
winget install OpenJS.NodeJS.LTS
# Cierra y reabre la terminal para refrescar el PATH
node --version   # debe mostrar v18+ 
npm --version
```

### 2.2 Playwright (en el repo de la aplicación, no en el del framework)

```powershell
cd C:\ruta\al\repo-de-la-app
npm init -y                      # solo si no hay package.json
npm install -D @playwright/test
npx playwright install           # descarga Chromium/Firefox/WebKit
npx playwright --version
```

### 2.3 k6 (opcional, solo humo en local)

```powershell
winget install k6.k6
# alternativa: choco install k6
k6 version
```

---

## 3. macOS / Linux (bash)

```bash
# Node vía nvm (recomendado)
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.39.7/install.sh | bash
nvm install --lts && node --version

# Playwright (en el repo de la app)
npm install -D @playwright/test
npx playwright install

# k6
brew install k6           # macOS
# Linux: ver instrucciones oficiales de k6 para tu distro
```

---

## 4. Autenticación EntraID (login asistido → storageState)

Muchas apps APB usan EntraID/SSO. En lugar de hardcodear credenciales:

1. Lanza un login asistido una vez (tú completas usuario/rol de prueba + MFA).
2. Guarda la sesión autenticada en un `storageState.json` **fuera** del control de versiones.
3. Reutilízalo en las corridas (Playwright: `use: { storageState: 'auth/storageState.json' }`).

```powershell
# Ejemplo: capturar sesión con Playwright (headed) y guardarla
npx playwright open --save-storage=auth/storageState.json https://dockspre.portdebarcelona.cat/tru/
```

> Añade `auth/` a `.gitignore`. El `storageState` con cookies de sesión es **secreto**.

---

## 5. Verificación rápida

```powershell
node --version && npm --version
npx playwright --version
k6 version            # si instalaste k6
```

Si los tres responden, tu máquina está lista para el destino `local`. Si algo falla, la skill te indicará
el paso concreto que falta.

---

## 5.1 Nota (2026-07-10): preferir Docker si el proxy corporativo bloquea la instalación nativa

En un PC dentro de la red APB, `npx playwright install` puede fallar con
`DEPTH_ZERO_SELF_SIGNED_CERT` porque el proxy corporativo intercepta el TLS de la descarga directa
del CDN de Playwright. Docker Desktop sí atraviesa ese proxy sin problema (usa los registries
oficiales, no el CDN de descarga de navegadores de Playwright). Si te pasa esto, en vez de pelear
con `NODE_EXTRA_CA_CERTS`/`--use-system-ca`, usa directamente las imágenes ya construidas en
`infra/azure-qa-runtime/` (`playwright/` y `k6/`, ver su `README.md`) — es exactamente lo que
`QA3-2` (`discovery/HANDOFF_TECNICOS.md`) resuelve: cero dependencia del puesto de trabajo. El k6
CLI nativo (`winget install GrafanaLabs.k6` — el ID correcto en winget, no `k6.k6`) sí suele
instalar sin problema si lo prefieres para chequeos rápidos, pero para consistencia con el resto del
framework se recomienda usar también la imagen Docker de k6.

## 5.2 Vídeo real con Playwright MCP (verificado 2026-07-10)

`TEST_PLAN_STANDARD §7.2` prefiere vídeo real a GIF para evidencia de navegación exploratoria. Esto
**no** es automático — hacen falta 2 pasos previos y luego 2 llamadas de herramienta por bloque:

1. **Confirma que `.mcp.json` tiene `--caps devtools`** en los args del servidor `playwright` (si lo
   acabas de añadir, **reabre Claude Code** — los args del servidor MCP no se recargan en caliente).
2. **Instala ffmpeg** (aparte de los navegadores, `playwright install` normal no lo trae):
   ```powershell
   npx playwright install ffmpeg
   ```
3. Por cada bloque del plan, en la sesión de Claude Code:
   ```
   browser_start_video({ filename: "qa-evidence/videos/{APP}/{bloque}.webm" })
   ... navegación del bloque ...
   browser_stop_video()
   ```
   **Importante:** `filename` se resuelve relativo a la raíz del repo (el directorio de trabajo del
   proceso MCP), no relativo a `--output-dir` — pasa siempre una ruta explícita bajo `qa-evidence/`
   (ya cubierta por `.gitignore`) para no dejar `.webm` sueltos en la raíz del repo.

Verificación rápida de que el vídeo es real: abrir el `.webm` en cualquier reproductor, o comprobar que
sus primeros 4 bytes son la cabecera EBML `1A 45 DF A3` (formato WebM válido).

## 6. Cuándo NO usar local

| Situación | Destino recomendado |
|---|---|
| Regresión automática por cada PR | `ci-runner` (GitHub Actions / Azure DevOps) |
| Carga/estrés k6 contra PRE/PRO | `azure-qa` (`prov-azure-qa-runtime-v1.0`) o `ci-runner` |
| Carga k6 completa contra una copia local aislada | `local`, con límites de usuarios, duración y recursos aprobados |
| "No quiero instalar nada" | `azure-qa` — job efímero con todo pre-instalado |
| Suite completa contra app/stack local aislado (cuando Mother disponga del dispatcher) | `local` |
| Suite completa contra app desplegada en Azure | `azure-qa` |

## 7. QA por repositorios GitHub y estado del runtime Mother

En QA Automation, aporta `github_repositories` (uno o varios repos requeridos, uno por línea como
`owner/repo`; añade ` | ref` si quieres fijar una rama, tag o SHA por repo), selecciona `qa_mode` y
define `test_types`. Mother reutiliza la identidad GitHub configurada en el MCP: no hace falta otro token ni
una allowlist QA duplicada por repo. `qa_mode` ofrece solo
`plan_only` y `plan_and_execute`; el valor predeterminado es `plan_and_execute`. `test_types` permite
seleccionar `unit`, `integration`, `e2e`, `security`, `performance`, `accessibility` o `Todas`
(predeterminada y exclusiva). No se solicita `source_code_path` ni una ruta de checkout local.

El contrato requiere que Mother realice el preflight determinista del repositorio/ref, resuelva el
SHA analizado, descubra las suites y las orqueste dentro del alcance seleccionado. Los resultados deben
proceder de runners y adjuntar evidencia real; el texto del agente o la existencia de archivos de test no
demuestra ejecución. La aprobación humana explícita de `test-plan.md` sigue siendo un gate anterior a cualquier ejecución. En
`plan_only` no se ejecuta ningún runner. Si el repositorio/ref, una suite o un runtime no está
disponible o autorizado, se registra cada caso afectado como `blocked/not_run` con su motivo; no se
reduce el alcance silenciosamente ni se afirma que las pruebas pasaron.

**Estado del runtime Mother (2026-12-08):** la credencial compartida con el MCP GitHub y el checkout de
uno o varios repos fijados a SHA están implementados. `QaSuiteDispatcher` conecta cada suite declarada en
`.mother-qa.json` con un runner aislado por Docker (uno por categoría: .NET, Playwright+axe, k6, security con
`sonar-scanner` corporativo + auditoría de dependencias + `gitleaks`) y `QaSuiteEvidenceBuilder` persiste el
artefacto real (TRX/JSON) como evidencia — nunca afirma PASS sin él. La herramienta `qa_sandbox_runner`
(`prov-qa-sandbox-runner-v1.0`) es el puente que de verdad invoca el agente durante una ejecución; el preflight
consulta el dispatcher por suite y solo bloquea aquella cuya imagen no esté configurada en
`Integrations:QaSandbox:Images` o que el repositorio no declare en su manifiesto — ya no bloquea las seis
categorías de forma incondicional. La carga k6 completa queda permitida como política solo contra una copia
local aislada, con límites de VUs/duración impuestos por Mother (no por el script del repo). Tras desplegar la
app en Azure, la ejecución debe seleccionar ese entorno autorizado; nunca dirigir carga local a PRE/PRO
compartido.

La herramienta real por suite:

| Suite | Tool | Runner aislado |
|---|---|---|
| `unit` / `integration` | `qa_sandbox_runner` (o `dotnet_test_runner` como alternativa legada en el host) | Contenedor .NET, red Bridge solo para NuGet, clasifica unit/integration vía `TestCategory` |
| `e2e` | `qa_sandbox_runner` | Contenedor Playwright (versión por defecto o construida a demanda si el repo declara otra en su `package.json`) |
| `accessibility` | `qa_sandbox_runner` | Mismo contenedor Playwright + axe-core inyectado |
| `security` | `qa_sandbox_runner` | Contenedor con `sonar-scanner` contra el Sonar corporativo, auditoría de dependencias y `gitleaks` |
| `performance` | `qa_sandbox_runner` | Contenedor k6, VUs/duración acotados por Mother |

Una suite sin imagen Docker configurada o sin entrada en el manifiesto del repo queda `Blocked`/`NotRun`
explícito — Mother no ejecuta un subconjunto silencioso ni afirma PASS por omisión. Si la suite requiere
autenticarse en la app bajo prueba y no hay credencial configurada (`Integrations:QaCredentials`), queda
`Blocked` pidiendo que se introduzca directamente en el target levantado para la ejecución.

La cobertura de Sonar no es cobertura medida por la ejecución de una suite y no acredita que pase.
E2E puede apuntar a una copia local aislada o, después del despliegue, al target Azure autorizado; nunca a PRO
ni se aprovisiona infraestructura desde este flujo.

### Manifiesto declarativo `.mother-qa.json`

Cuando Mother no pueda deducir la suite desde los archivos estándar, cada repo puede incluir un manifiesto en
su raíz. Es solo datos: no admite comandos, secretos, paths absolutos ni targets externos. Los paths son
relativos al checkout fijado a SHA.

```json
{
  "schemaVersion": 1,
  "suites": {
    "unit": { "projects": ["test/API.Tests.csproj"], "testCategory": "unit" },
    "integration": { "projects": ["test/API.Integration.Tests.csproj"], "testCategory": "integration" },
    "e2e": { "projects": ["app"], "specs": ["app/e2e"], "targetUrl": "http://localhost:5080" },
    "security": { "sonarProjectKey": "APB.TRU.API", "dependencyManifests": ["src/API.csproj"] },
    "performance": { "k6Script": "qa/performance/local.js", "targetUrl": "http://localhost:5080", "maxVus": 8, "maxDurationSeconds": 240 },
    "accessibility": { "targetUrl": "http://localhost:5080", "routes": ["/", "/help"] }
  }
}
```

Los targets se limitan a loopback (`localhost`, `127.0.0.1`, `::1`) o `host.docker.internal`; Azure deberá
resolverse mediante un perfil QA autorizado, no una URL libre. El parser de Mother ya valida el tamaño,
schema, paths, targets locales y límites superiores k6. El manifiesto admite además `requiresAuthentication`
(booleano) por suite, para la suite que necesite login en la app bajo prueba. **Estado (2026-12-08):** el
dispatcher que ejecuta estas entradas ya existe y está integrado — `QaSuiteDispatcher` + `qa_sandbox_runner`
(ver tabla arriba); el manifiesto sigue siendo solo datos, nunca autoriza él mismo una ejecución fuera del
contenedor aislado que decide Mother.

---

*Documento del APB AI Framework. Requiere revisión humana antes de aprobación.*
