#!/usr/bin/env python3
"""
test_validate_repo.py — Tests de dogfooding para scripts/validate_repo.py

No valida el repositorio real: construye fixtures sintéticos mínimos en un
directorio temporal y comprueba que las funciones públicas del validador
detectan (o no detectan, según el caso) exactamente lo que deberían.

Objetivo (Sesión 7, tarea 7.1): que el propio framework de validación esté
sujeto a la misma disciplina de pruebas que exige a las skills y agentes
generados ("dogfooding").

Uso:
    python3 -m pytest tests/test_validate_repo.py -v
    python3 tests/test_validate_repo.py            # ejecución directa, sin pytest
"""

import sys
import tempfile
import textwrap
import shutil
import unittest
from unittest import mock
from pathlib import Path

# Permite importar scripts/validate_repo.py sin instalar el paquete
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import validate_repo as vr  # noqa: E402


VALID_SKILL_FRONTMATTER = """---
id: "apb-test-fixture-v1.0"
name: "Fixture de Test"
description: "Skill de prueba usada solo por la suite de tests del validador."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "development"
autonomy_level: 1
inputs:
  - "input_ficticio"
outputs:
  - "output_ficticio"
created_date: "2026-06-24"
review_date: "2026-06-24"
---

# Fixture de Test
Cuerpo mínimo de prueba.
"""


class TestParseFrontmatter(unittest.TestCase):
    """Sesión 0: el parser debe basarse en pyyaml real, no en regex frágil."""

    def test_parses_valid_yaml_frontmatter(self):
        metadata, found = vr.parse_frontmatter(VALID_SKILL_FRONTMATTER)
        self.assertTrue(found)
        self.assertEqual(metadata["id"], "apb-test-fixture-v1.0")
        self.assertEqual(metadata["autonomy_level"], 1)

    def test_missing_frontmatter_is_reported_as_not_found(self):
        metadata, found = vr.parse_frontmatter("# Sin frontmatter\nSolo texto.\n")
        self.assertFalse(found)
        self.assertEqual(metadata, {})

    def test_malformed_yaml_is_reported_as_not_found(self):
        broken = "---\nid: \"sin cierre de comillas\n---\nCuerpo\n"
        metadata, found = vr.parse_frontmatter(broken)
        self.assertFalse(found)

    def test_frontmatter_that_is_not_a_mapping_is_rejected(self):
        # Un YAML válido pero que no es un dict (p.ej. una lista) no es un
        # frontmatter válido y debe tratarse igual que "no encontrado".
        not_a_dict = "---\n- item1\n- item2\n---\nCuerpo\n"
        metadata, found = vr.parse_frontmatter(not_a_dict)
        self.assertFalse(found)


class TestSecretAndBrandPatterns(unittest.TestCase):
    """Sesión 0/1: detección de secretos embebidos y marca corporativa
    incorrecta ('Islas Baleares' / dominios antiguos)."""

    def test_secret_patterns_detect_common_leak_shapes(self):
        samples_that_should_match = [
            'password = "Sup3rSecreto!"',
            'api_key: "abc123def456"',
            "secret = 'shh-dont-tell'",
            'connection_string: "Server=tcp:...;Password=x;"',
        ]
        for sample in samples_that_should_match:
            with self.subTest(sample=sample):
                matched = any(p.search(sample) for p in vr.SECRET_PATTERNS)
                self.assertTrue(matched, f"Debería detectar secreto en: {sample}")

    def test_secret_patterns_do_not_match_safe_references(self):
        safe_samples = [
            "Referencia a secretos mediante Azure Key Vault (`prov-akv-v1.0`)",
            "secret_reference: AKV://db-connection-string",
        ]
        for sample in safe_samples:
            with self.subTest(sample=sample):
                matched = any(p.search(sample) for p in vr.SECRET_PATTERNS)
                self.assertFalse(
                    matched, f"No debería marcar como secreto una referencia simbólica: {sample}"
                )

    def test_old_brand_patterns_detect_baleares_reference(self):
        sample = "Esta APB-E corresponde a la Administración Pública de las Islas Baleares"
        matched = any(p.search(sample) for p in vr.OLD_BRAND_PATTERNS)
        self.assertTrue(matched)

    def test_old_brand_patterns_do_not_flag_corrected_text(self):
        sample = "Autoridad Portuaria de Barcelona (APB), referencia APB-EXP-001"
        matched = any(p.search(sample) for p in vr.OLD_BRAND_PATTERNS)
        self.assertFalse(matched)

    def test_ip_pattern_detects_private_ranges(self):
        for ip in ["10.0.0.1", "172.16.5.4", "192.168.1.100"]:
            with self.subTest(ip=ip):
                self.assertIsNotNone(vr.IP_PATTERN.search(f"host: {ip}"))

    def test_ip_pattern_ignores_public_looking_ips(self):
        # 8.8.8.8 no es un rango privado de los que el validador vigila
        self.assertIsNone(vr.IP_PATTERN.search("host: 8.8.8.8"))


class TestIterComponentFiles(unittest.TestCase):
    """El iterador debe ignorar carpetas de plantillas/.git/node_modules."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_ignores_template_and_git_dirs(self):
        (self.tmp_dir / "real").mkdir()
        (self.tmp_dir / "real" / "a.md").write_text(VALID_SKILL_FRONTMATTER, encoding="utf-8")
        (self.tmp_dir / "templates").mkdir()
        (self.tmp_dir / "templates" / "ignored.md").write_text(VALID_SKILL_FRONTMATTER, encoding="utf-8")
        (self.tmp_dir / ".git").mkdir()
        (self.tmp_dir / ".git" / "also_ignored.md").write_text(VALID_SKILL_FRONTMATTER, encoding="utf-8")

        found = list(vr.iter_component_files(self.tmp_dir))
        found_names = {f.name for f in found}
        self.assertIn("a.md", found_names)
        self.assertNotIn("ignored.md", found_names)
        self.assertNotIn("also_ignored.md", found_names)


class TestValidateReferences(unittest.TestCase):
    """Sesión 4: referencias cruzadas rotas deben detectarse, tanto en
    frontmatter (skills/agents/...) como en menciones en el cuerpo."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        (self.tmp_dir / "agents").mkdir()
        (self.tmp_dir / "skills" / "apb-owned").mkdir(parents=True)
        (self.tmp_dir / "skills" / "third_party").mkdir(parents=True)
        (self.tmp_dir / "subagents").mkdir()
        (self.tmp_dir / "workflows").mkdir()
        (self.tmp_dir / "providers").mkdir()
        (self.tmp_dir / "wrappers").mkdir()
        (self.tmp_dir / "adapters").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_frontmatter_reference_to_nonexistent_skill_is_an_error(self):
        agent_content = """---
id: "apb-agent-fixture-v1.0"
name: "Agente Fixture"
description: "Agente de prueba."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "orchestration"
autonomy_level: 1
skills:
  - "apb-dev-no-existe-v9.9"
runtime:
  - "claude"
human_review_points:
  - "Revisión humana"
created_date: "2026-06-24"
review_date: "2026-06-24"
---
# Agente Fixture
"""
        (self.tmp_dir / "agents" / "apb-agent-fixture-v1.0.md").write_text(agent_content, encoding="utf-8")

        all_ids = {"apb-agent-fixture-v1.0": "agents/apb-agent-fixture-v1.0.md"}
        result = vr.ValidationResult()
        vr.validate_references(self.tmp_dir, result, all_ids)

        messages = [i.message for i in result.errors]
        self.assertTrue(
            any("apb-dev-no-existe-v9.9" in m for m in messages),
            f"Se esperaba un error de referencia rota; errores encontrados: {messages}",
        )

    def test_body_reference_to_nonexistent_id_is_a_warning_not_error(self):
        # Las referencias rotas detectadas en el cuerpo (no en frontmatter
        # estructurado) son WARNING, no ERROR: pueden ser gaps de catálogo
        # legítimos pendientes de decisión humana (ver Sesión 7, Grupo C).
        skill_content = """---
id: "apb-dev-fixture-v1.0"
name: "Skill Fixture"
description: "Skill de prueba."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "development"
autonomy_level: 1
inputs:
  - "x"
outputs:
  - "y"
created_date: "2026-06-24"
review_date: "2026-06-24"
---
# Skill Fixture
Usa `apb-agent-no-existe-v1.0` como agente consumidor.
"""
        (self.tmp_dir / "skills" / "apb-owned" / "apb-dev-fixture-v1.0.md").write_text(skill_content, encoding="utf-8")

        all_ids = {"apb-dev-fixture-v1.0": "skills/apb-owned/apb-dev-fixture-v1.0.md"}
        result = vr.ValidationResult()
        vr.validate_references(self.tmp_dir, result, all_ids)

        self.assertEqual(len(result.errors), 0)
        warning_messages = [i.message for i in result.warnings]
        self.assertTrue(any("apb-agent-no-existe-v1.0" in m for m in warning_messages))

    def test_valid_references_produce_no_issues(self):
        agent_content = """---
id: "apb-agent-fixture-v1.0"
name: "Agente Fixture"
description: "Agente de prueba."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "orchestration"
autonomy_level: 1
skills:
  - "apb-dev-fixture-v1.0"
runtime:
  - "claude"
human_review_points:
  - "Revisión humana"
created_date: "2026-06-24"
review_date: "2026-06-24"
---
# Agente Fixture
"""
        skill_content = """---
id: "apb-dev-fixture-v1.0"
name: "Skill Fixture"
description: "Skill de prueba."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "development"
autonomy_level: 1
inputs:
  - "x"
outputs:
  - "y"
created_date: "2026-06-24"
review_date: "2026-06-24"
---
# Skill Fixture
"""
        (self.tmp_dir / "agents" / "apb-agent-fixture-v1.0.md").write_text(agent_content, encoding="utf-8")
        (self.tmp_dir / "skills" / "apb-owned" / "apb-dev-fixture-v1.0.md").write_text(skill_content, encoding="utf-8")

        all_ids = {
            "apb-agent-fixture-v1.0": "agents/apb-agent-fixture-v1.0.md",
            "apb-dev-fixture-v1.0": "skills/apb-owned/apb-dev-fixture-v1.0.md",
        }
        result = vr.ValidationResult()
        vr.validate_references(self.tmp_dir, result, all_ids)

        self.assertEqual(len(result.errors), 0)
        self.assertEqual(len(result.warnings), 0)


class TestCircularDependencies(unittest.TestCase):
    """Sesión 4: dos skills que se declaran mutuamente como depends_on deben
    reportarse como ERROR exactamente una vez (no duplicado A→B y B→A)."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        (self.tmp_dir / "skills" / "apb-owned").mkdir(parents=True)
        (self.tmp_dir / "skills" / "third_party").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _write_skill(self, skill_id: str, depends_on):
        depends_yaml = "\n".join(f'  - "{d}"' for d in depends_on) if depends_on else "[]"
        content = f"""---
id: "{skill_id}"
name: "Fixture {skill_id}"
description: "Skill de prueba para dependencias circulares."
version: "1.0.0"
status: "draft"
owner: "Arquitectura APB <arquitectura@portdebarcelona.cat>"
domain: "development"
autonomy_level: 1
inputs:
  - "x"
outputs:
  - "y"
depends_on:
{depends_yaml}
created_date: "2026-06-24"
review_date: "2026-06-24"
---
# Fixture {skill_id}
"""
        (self.tmp_dir / "skills" / "apb-owned" / f"{skill_id}.md").write_text(content, encoding="utf-8")

    def test_direct_circular_dependency_is_detected_once(self):
        self._write_skill("apb-dev-a-v1.0", ["apb-dev-b-v1.0"])
        self._write_skill("apb-dev-b-v1.0", ["apb-dev-a-v1.0"])

        result = vr.ValidationResult()
        vr.validate_no_circular_dependencies(self.tmp_dir, result)

        self.assertEqual(
            len(result.errors), 1,
            f"Se esperaba exactamente 1 error de circularidad, hubo {len(result.errors)}: "
            f"{[e.message for e in result.errors]}",
        )

    def test_linear_dependency_chain_is_not_circular(self):
        self._write_skill("apb-dev-a-v1.0", ["apb-dev-b-v1.0"])
        self._write_skill("apb-dev-b-v1.0", ["apb-dev-c-v1.0"])
        self._write_skill("apb-dev-c-v1.0", [])

        result = vr.ValidationResult()
        vr.validate_no_circular_dependencies(self.tmp_dir, result)

        self.assertEqual(len(result.errors), 0)

    def test_multi_hop_cycle_of_three_is_detected(self):
        """A→B→C→A (3 saltos) no es detectable por la comprobación de 2 nodos
        original — el DFS multi-salto sí debe encontrarlo."""
        self._write_skill("apb-dev-a-v1.0", ["apb-dev-b-v1.0"])
        self._write_skill("apb-dev-b-v1.0", ["apb-dev-c-v1.0"])
        self._write_skill("apb-dev-c-v1.0", ["apb-dev-a-v1.0"])

        result = vr.ValidationResult()
        vr.validate_no_circular_dependencies(self.tmp_dir, result)

        self.assertEqual(
            len(result.errors), 1,
            f"Se esperaba exactamente 1 error de ciclo de 3 nodos, hubo {len(result.errors)}: "
            f"{[e.message for e in result.errors]}",
        )
        self.assertIn("apb-dev-a-v1.0", result.errors[0].message)
        self.assertIn("apb-dev-b-v1.0", result.errors[0].message)
        self.assertIn("apb-dev-c-v1.0", result.errors[0].message)


class TestCircularDependenciesCrossType(unittest.TestCase):
    """El grafo de ciclos debe cruzar tipos de componente (agente → skill →
    agente), no solo skill → skill, usando los campos skills/subagents/
    agents/depends_on."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_cross_"))
        (self.tmp_dir / "skills" / "apb-owned").mkdir(parents=True)
        (self.tmp_dir / "skills" / "third_party").mkdir(parents=True)
        (self.tmp_dir / "agents").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def test_agent_skill_agent_cycle_is_detected(self):
        # Agente A lista la skill S; la skill S depende (depends_on) del agente A → ciclo.
        (self.tmp_dir / "agents" / "apb-agent-a-v1.0.md").write_text(textwrap.dedent("""\
            ---
            id: "apb-agent-a-v1.0"
            name: "Agent A"
            description: "Agente de prueba con ciclo cruzado"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 1
            skills:
              - "apb-dev-s-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Agent A
        """), encoding="utf-8")
        (self.tmp_dir / "skills" / "apb-owned" / "apb-dev-s-v1.0.md").write_text(textwrap.dedent("""\
            ---
            id: "apb-dev-s-v1.0"
            name: "Skill S"
            description: "Skill de prueba con ciclo cruzado"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 1
            depends_on:
              - "apb-agent-a-v1.0"
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Skill S
        """), encoding="utf-8")

        result = vr.ValidationResult()
        vr.validate_no_circular_dependencies(self.tmp_dir, result)

        self.assertEqual(
            len(result.errors), 1,
            f"Se esperaba 1 error de ciclo cruzado agente↔skill, hubo {len(result.errors)}: "
            f"{[e.message for e in result.errors]}",
        )


class TestStrictModeExemptions(unittest.TestCase):
    """Sesión 7: --strict no debe fallar solo por warnings 'source_commit:
    unverified' (política deliberada, GOVERNANCE.md §4.2), pero sí debe
    seguir fallando ante cualquier otro tipo de warning."""

    def test_unverified_source_commit_warning_is_exempt(self):
        issue = vr.ValidationIssue(
            level="WARNING",
            file="skills/third_party/example.md",
            message="source_commit pendiente de verificar (revisado manualmente "
                    "el 2026-06-24). Refinar a SHA real cuando haya acceso de red.",
        )
        self.assertTrue(vr.is_policy_exempt_warning(issue))

    def test_missing_folder_warning_is_not_exempt(self):
        issue = vr.ValidationIssue(
            level="WARNING",
            file="docs",
            message="Carpeta recomendada no encontrada: docs/",
        )
        self.assertFalse(vr.is_policy_exempt_warning(issue))

    def test_broken_body_reference_warning_is_not_exempt(self):
        issue = vr.ValidationIssue(
            level="WARNING",
            file="skills/apb-owned/example.md",
            message="Posible referencia rota en el cuerpo del documento: "
                    "'apb-fake-v9.9' no existe en el repo.",
        )
        self.assertFalse(vr.is_policy_exempt_warning(issue))


class TestValidateBidirectionalWiring(unittest.TestCase):
    """Test nº 24 — validate_bidirectional_wiring detecta subagentes huérfanos."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        # Estructura mínima de carpetas
        (self.repo / "agents").mkdir()
        (self.repo / "subagents").mkdir()
        (self.repo / "skills" / "apb-owned" / "development").mkdir(parents=True)
        (self.repo / "skills" / "third_party").mkdir(parents=True)
        (self.repo / "workflows").mkdir()
        (self.repo / "providers").mkdir()
        (self.repo / "wrappers").mkdir()
        (self.repo / "adapters").mkdir()
        (self.repo / "catalog").mkdir()
        (self.repo / "context").mkdir()
        (self.repo / "scripts").mkdir()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmpdir)

    def _write(self, path, content):
        full = self.repo / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")

    def test_subagent_orphan_warns(self):
        """Subagente declara parent_agent pero padre no lo lista → WARNING."""
        self._write("agents/apb-agent-test-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-agent-test-v1.0"
            name: "Test Agent"
            description: "Agente de prueba"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 1
            skills: []
            subagents: []
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Test Agent
            ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
            Generado por APB AI Framework.
        """))
        self._write("subagents/apb-sub-test-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-sub-test-v1.0"
            name: "Test Subagent"
            description: "Subagente de prueba"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 2
            parent_agent: "apb-agent-test-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Test Subagent
            ## 🧠 Prompt de Sistema
            Eres un subagente de prueba.
            ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
            Generado por APB AI Framework.
        """))
        result = vr.ValidationResult()
        vr.validate_bidirectional_wiring(self.repo, result)
        warning_msgs = [i.message for i in result.warnings]
        self.assertTrue(
            any("apb-sub-test-v1.0" in m and "apb-agent-test-v1.0" in m for m in warning_msgs),
            f"Se esperaba WARNING de wiring unidireccional, se obtuvo: {warning_msgs}"
        )

    def test_subagent_wired_no_warning(self):
        """Subagente con parent_agent correctamente listado en agente → sin WARNING."""
        self._write("agents/apb-agent-test-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-agent-test-v1.0"
            name: "Test Agent"
            description: "Agente de prueba"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 1
            skills: []
            subagents:
              - "apb-sub-test-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Test Agent
            ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
            Generado por APB AI Framework.
        """))
        self._write("subagents/apb-sub-test-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-sub-test-v1.0"
            name: "Test Subagent"
            description: "Subagente de prueba"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 2
            parent_agent: "apb-agent-test-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Test Subagent
            ## 🧠 Prompt de Sistema
            Eres un subagente de prueba.
            ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
            Generado por APB AI Framework.
        """))
        result = vr.ValidationResult()
        vr.validate_bidirectional_wiring(self.repo, result)
        self.assertEqual(result.warnings, [],
            f"No se esperaba ningún WARNING, se obtuvo: {result.warnings}")


class TestAgentSubagentMultiParent(unittest.TestCase):
    """validate_agent_subagent_consistency debe permitir que un subagente sea
    referenciado por varios agentes en 'subagents:' sin que eso dispare un
    ERROR, siempre que su 'parent_agent' coincida con AL MENOS uno de ellos
    (patrón real del repo: apb-sub-ops-azure-v1.0 referenciado tanto por
    apb-agent-sre-v1.0 -su parent_agent- como por apb-agent-observability-v1.0)."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        (self.repo / "agents").mkdir()
        (self.repo / "subagents").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _write(self, path, content):
        full = self.repo / path
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")

    def _agent(self, agent_id, subagents_yaml):
        return textwrap.dedent(f"""\
            ---
            id: "{agent_id}"
            name: "Test Agent {agent_id}"
            description: "Agente de prueba"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 1
            skills: []
            subagents:
{subagents_yaml}
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Test Agent
        """)

    def test_subagent_referenced_by_two_agents_no_error(self):
        """Dos agentes listan el mismo subagente; parent_agent coincide con
        uno de ellos → no debe dispararse ERROR de inconsistencia."""
        self._write("agents/apb-agent-owner-v1.0.md",
                     self._agent("apb-agent-owner-v1.0", '              - "apb-sub-shared-v1.0"'))
        self._write("agents/apb-agent-reuser-v1.0.md",
                     self._agent("apb-agent-reuser-v1.0", '              - "apb-sub-shared-v1.0"'))
        self._write("subagents/apb-sub-shared-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-sub-shared-v1.0"
            name: "Shared Subagent"
            description: "Subagente reutilizado por dos agentes"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 2
            parent_agent: "apb-agent-owner-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Shared Subagent
        """))
        all_ids = {
            "apb-agent-owner-v1.0": "agents/apb-agent-owner-v1.0.md",
            "apb-agent-reuser-v1.0": "agents/apb-agent-reuser-v1.0.md",
            "apb-sub-shared-v1.0": "subagents/apb-sub-shared-v1.0.md",
        }
        result = vr.ValidationResult()
        vr.validate_agent_subagent_consistency(self.repo, result, all_ids)
        self.assertEqual(result.errors, [],
            f"No se esperaba ningún ERROR de wiring multi-padre, se obtuvo: {result.errors}")

    def test_subagent_parent_matches_neither_still_errors(self):
        """Si el 'parent_agent' declarado no coincide con NINGUNO de los
        agentes que lo referencian, el ERROR debe seguir disparándose."""
        self._write("agents/apb-agent-owner-v1.0.md",
                     self._agent("apb-agent-owner-v1.0", '              - "apb-sub-shared-v1.0"'))
        self._write("agents/apb-agent-reuser-v1.0.md",
                     self._agent("apb-agent-reuser-v1.0", '              - "apb-sub-shared-v1.0"'))
        self._write("subagents/apb-sub-shared-v1.0.md", textwrap.dedent("""\
            ---
            id: "apb-sub-shared-v1.0"
            name: "Shared Subagent"
            description: "Subagente con parent_agent incorrecto"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: 2
            parent_agent: "apb-agent-other-v1.0"
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Shared Subagent
        """))
        all_ids = {
            "apb-agent-owner-v1.0": "agents/apb-agent-owner-v1.0.md",
            "apb-agent-reuser-v1.0": "agents/apb-agent-reuser-v1.0.md",
            "apb-agent-other-v1.0": "agents/apb-agent-other-v1.0.md",
            "apb-sub-shared-v1.0": "subagents/apb-sub-shared-v1.0.md",
        }
        result = vr.ValidationResult()
        vr.validate_agent_subagent_consistency(self.repo, result, all_ids)
        self.assertTrue(
            any("apb-sub-shared-v1.0" in i.file for i in result.errors),
            f"Se esperaba ERROR de inconsistencia agente↔subagente, se obtuvo: {result.errors}"
        )


class TestTimeoutPolicyCheck(unittest.TestCase):
    """Gap B2 de enforcement de autonomía (cerrado 2026-07-07, SYSTEM.md §5.1):
    todo agent/subagent con autonomy_level >= 2 debe declarar
    'max_duration_minutes' en el frontmatter."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_timeout_"))
        (self.tmp_dir / "agents").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _validate_agent(self, autonomy_level, extra_frontmatter_line=""):
        content = textwrap.dedent(f"""\
            ---
            id: "apb-agent-fixture-v1.0"
            name: "Fixture Agent"
            description: "Agente de prueba para timeout policy"
            version: "1.0.0"
            status: "draft"
            owner: "test"
            domain: "development"
            autonomy_level: {autonomy_level}
            {extra_frontmatter_line}
            skills: []
            runtime: ["claude"]
            human_review_points: ["Revisar output"]
            created_date: "2026-01-01"
            review_date: "2026-07-01"
            ---
            # Fixture Agent
        """)
        path = self.tmp_dir / "agents" / "apb-agent-fixture-v1.0.md"
        path.write_text(content, encoding="utf-8")
        result = vr.ValidationResult()
        vr.validate_component_file(path, self.tmp_dir, "agent", result, {})
        return result

    def test_level_2_without_max_duration_errors(self):
        result = self._validate_agent(2)
        self.assertTrue(
            any("max_duration_minutes" in i.message for i in result.errors),
            f"Se esperaba ERROR por falta de max_duration_minutes, se obtuvo: {result.errors}"
        )

    def test_level_2_with_max_duration_no_error(self):
        result = self._validate_agent(2, 'max_duration_minutes: 30')
        self.assertFalse(
            any("max_duration_minutes" in i.message for i in result.errors),
            f"No se esperaba ERROR de timeout policy, se obtuvo: {result.errors}"
        )

    def test_level_1_without_max_duration_no_error(self):
        """Nivel 1 no requiere timeout policy — solo autonomy_level >= 2."""
        result = self._validate_agent(1)
        self.assertFalse(
            any("max_duration_minutes" in i.message for i in result.errors),
            f"No se esperaba ERROR de timeout policy en nivel 1, se obtuvo: {result.errors}"
        )

    def test_level_2_with_zero_max_duration_errors(self):
        result = self._validate_agent(2, 'max_duration_minutes: 0')
        self.assertTrue(
            any("entero positivo" in i.message for i in result.errors),
            f"Se esperaba ERROR por max_duration_minutes <= 0, se obtuvo: {result.errors}"
        )


class TestNoDeprecatedWiring(unittest.TestCase):
    """Check #25 — validate_no_deprecated_wiring: ningún componente activo
    puede cablear en frontmatter un componente deprecated/retired (Sesión 19,
    anti-repetición del caso apb-agent-accessibility-auditor ↔
    apb-design-wcag-patterns)."""

    AGENT_TPL = textwrap.dedent("""\
        ---
        id: "apb-agent-test-v1.0"
        name: "Test Agent"
        description: "Agente de prueba"
        version: "1.0.0"
        status: "{agent_status}"
        owner: "test"
        domain: "development"
        autonomy_level: 1
        skills:
          - "apb-dev-old-v1.0"
        subagents: []
        runtime: ["claude"]
        human_review_points: ["Revisar output"]
        created_date: "2026-01-01"
        review_date: "2026-07-01"
        ---
        # Test Agent
        ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
        Generado por APB AI Framework.
    """)

    SKILL_TPL = textwrap.dedent("""\
        ---
        id: "apb-dev-old-v1.0"
        name: "Old Skill"
        description: "Skill de prueba"
        version: "1.0.0"
        status: "{skill_status}"
        owner: "test"
        domain: "development"
        autonomy_level: 1
        inputs: ["x"]
        outputs: ["y"]
        created_date: "2026-01-01"
        review_date: "2026-07-01"
        ---
        # Old Skill
        ## Marcado IA obligatorio (POLICY_AI_USAGE §6)
        Generado por APB AI Framework.
    """)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        (self.repo / "agents").mkdir()
        (self.repo / "skills" / "apb-owned" / "development").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _run(self, agent_status, skill_status):
        (self.repo / "agents" / "apb-agent-test-v1.0.md").write_text(
            self.AGENT_TPL.format(agent_status=agent_status), encoding="utf-8")
        (self.repo / "skills" / "apb-owned" / "development" / "apb-dev-old-v1.0.md").write_text(
            self.SKILL_TPL.format(skill_status=skill_status), encoding="utf-8")
        result = vr.ValidationResult()
        vr.validate_no_deprecated_wiring(self.repo, result)
        return result

    def test_wiring_a_deprecated_da_error(self):
        """Agente activo que lista una skill deprecated → ERROR check #25."""
        result = self._run("draft", "deprecated")
        error_msgs = [i.message for i in result.errors]
        self.assertTrue(
            any("apb-dev-old-v1.0" in m and "check #25" in m for m in error_msgs),
            f"Se esperaba ERROR de wiring deprecado, se obtuvo: {error_msgs}"
        )

    def test_wiring_a_activa_sin_error(self):
        """Agente activo que lista una skill draft → sin ERROR."""
        result = self._run("draft", "draft")
        self.assertEqual(result.errors, [],
            f"No se esperaba ningún ERROR, se obtuvo: {result.errors}")

    def test_componente_deprecado_exento(self):
        """Un agente él mismo deprecated con wiring histórico → sin ERROR."""
        result = self._run("deprecated", "deprecated")
        self.assertEqual(result.errors, [],
            f"El wiring histórico de un deprecated debe quedar exento: {result.errors}")


class TestVersionDrift(unittest.TestCase):
    """E-T3: validate_version_drift detecta cuando un agente referencia una
    skill cuya major version es inferior a la última disponible en el repo."""

    def setUp(self):
        self.tmpdir = Path(tempfile.mkdtemp())
        # Estructura mínima requerida
        for folder in ["agents", "skills/apb-owned/development"]:
            (self.tmpdir / folder).mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _write(self, rel, content):
        path = self.tmpdir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(content), encoding="utf-8")

    def _make_skill(self, skill_id, version="1.0.0"):
        parts = skill_id.rsplit("-", 1)  # apb-foo-v1.0
        self._write(f"skills/apb-owned/development/{skill_id}.md", f"""\
---
id: "{skill_id}"
name: "Fixture"
description: "Fixture para tests de version drift."
version: "{version}"
status: "draft"
owner: "test"
domain: "development"
autonomy_level: 1
created_date: "2026-01-01"
review_date: "2026-07-01"
---

# Fixture
## ⚠️ Comportamiento ante inputs incompletos
No aplica.
## Marcado IA obligatorio (POLICY_AI_USAGE §6)
Generado por APB AI Framework.
```python
# ejemplo
```
""")

    def _make_agent(self, agent_id, skills):
        skills_yaml = "\n".join(f'  - "{s}"' for s in skills)
        self._write(f"agents/{agent_id}.md", f"""\
---
id: "{agent_id}"
name: "Test Agent"
description: "Agente de prueba para version drift."
version: "1.0.0"
status: "draft"
owner: "test"
domain: "development"
autonomy_level: 1
skills:
{skills_yaml}
runtime: ["claude"]
human_review_points: ["Revisar output"]
created_date: "2026-01-01"
review_date: "2026-07-01"
---
# Test Agent
## Marcado IA obligatorio (POLICY_AI_USAGE §6)
Generado por APB AI Framework.
""")

    def test_version_drift_warns_on_major_bump(self):
        """Agente referencia apb-fixture-v1.0 pero repo tiene apb-fixture-v2.0 → WARNING."""
        self._make_skill("apb-fixture-v1.0", "1.0.0")
        self._make_skill("apb-fixture-v2.0", "2.0.0")
        self._make_agent("apb-agent-test-v1.0", ["apb-fixture-v1.0"])

        result = vr.ValidationResult()
        all_ids = {
            "apb-fixture-v1.0": "skill",
            "apb-fixture-v2.0": "skill",
            "apb-agent-test-v1.0": "agent",
        }
        vr.validate_version_drift(self.tmpdir, result, all_ids)
        self.assertTrue(
            any("apb-fixture-v1.0" in w.message for w in result.warnings),
            f"Se esperaba WARNING por version drift, obtenido: {result.warnings}"
        )

    def test_version_drift_no_warn_same_major(self):
        """Agente y repo tienen la misma major version → sin WARNING."""
        self._make_skill("apb-fixture-v1.0", "1.0.0")
        self._make_agent("apb-agent-test-v1.0", ["apb-fixture-v1.0"])

        result = vr.ValidationResult()
        all_ids = {
            "apb-fixture-v1.0": "skill",
            "apb-agent-test-v1.0": "agent",
        }
        vr.validate_version_drift(self.tmpdir, result, all_ids)
        drift_warnings = [w for w in result.warnings if "version drift" in w.message.lower()]
        self.assertEqual(drift_warnings, [],
            f"No se esperaba WARNING, obtenido: {drift_warnings}")


class TestGoldenOutputStructure(unittest.TestCase):
    """E-T2: verifica estáticamente que las 5 skills críticas del repo real
    contienen las secciones obligatorias. No ejecuta el LLM — análisis de texto."""

    REPO_ROOT = Path(__file__).resolve().parent.parent
    SKILLS_DIR = REPO_ROOT / "skills" / "apb-owned"

    CRITICAL_SKILLS = [
        ("apb-arch-api-contract-v1.0", "architecture"),
        ("apb-qa-accessibility-v1.0", "qa"),
        ("apb-dev-code-review-v1.0", "development"),
        ("apb-sec-threat-model-v1.0", "security"),
        ("apb-gov-evidence-v1.0", "governance"),
    ]

    def _read_skill(self, skill_id, domain):
        candidates = list(self.SKILLS_DIR.rglob(f"{skill_id}.md"))
        self.assertTrue(candidates, f"Skill '{skill_id}' no encontrada en {self.SKILLS_DIR}")
        return candidates[0].read_text(encoding="utf-8")

    def _assert_skill_structure(self, skill_id, domain):
        content = self._read_skill(skill_id, domain)
        self.assertIn("## Marcado IA obligatorio",
            content, f"[{skill_id}] Falta '## Marcado IA obligatorio'")
        self.assertIn("## ⚠️ Comportamiento ante inputs incompletos",
            content, f"[{skill_id}] Falta '## ⚠️ Comportamiento ante inputs incompletos'")
        # Verificar que el id en frontmatter coincide con el nombre de archivo
        import re as _re
        m = _re.search(r'^id:\s*["\']?([^"\'\n]+)["\']?', content, _re.MULTILINE)
        self.assertIsNotNone(m, f"[{skill_id}] No se encontró campo 'id:' en frontmatter")
        self.assertEqual(m.group(1).strip(), skill_id,
            f"[{skill_id}] El campo 'id' ({m.group(1).strip()}) no coincide con el nombre de archivo")

    def test_golden_apb_arch_api_contract(self):
        self._assert_skill_structure("apb-arch-api-contract-v1.0", "architecture")

    def test_golden_apb_qa_accessibility(self):
        self._assert_skill_structure("apb-qa-accessibility-v1.0", "qa")

    def test_golden_apb_dev_code_review(self):
        self._assert_skill_structure("apb-dev-code-review-v1.0", "development")

    def test_golden_apb_sec_threat_model(self):
        self._assert_skill_structure("apb-sec-threat-model-v1.0", "security")

    def test_golden_apb_gov_evidence(self):
        self._assert_skill_structure("apb-gov-evidence-v1.0", "governance")


PROMPTING_BLOCK = """
## 🧭 Estándar de Prompting (PROMPTING_STANDARD v1.0)

### Objetivo
Fixture.

### Proceso (razonar → plan → aceptación → ejecutar)
1. Razonar. 2. Plan. 3. Ejecutar. 4. Verificar.

### Qué NO hacer
- Nada fuera de alcance.

### Ejemplo entrada → salida
ENTRADA: x → SALIDA: y.

### Formato de respuesta
Markdown.

### Separación SISTEMA / USUARIO
- SISTEMA: reglas. USUARIO: datos.
"""

MARKING_BLOCK = "\n## Marcado IA obligatorio (POLICY_AI_USAGE §6)\nFixture.\n"
INCOMPLETE_INPUTS_BLOCK = "\n## ⚠️ Comportamiento ante inputs incompletos\n| a | b | c |\n"


class TestPromptingStandardCheck(unittest.TestCase):
    """Punto #78 (sesión 2026-07-02): skills APB, agentes y subagentes deben
    incluir el bloque canónico del Estándar de Prompting (check #18)."""

    def setUp(self):
        self.tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        (self.tmp_dir / "skills" / "apb-owned").mkdir(parents=True)
        self._original_level = vr.PROMPTING_STANDARD_LEVEL
        vr.PROMPTING_STANDARD_LEVEL = "ERROR"  # estado permanente post-retrofit

    def tearDown(self):
        vr.PROMPTING_STANDARD_LEVEL = self._original_level
        shutil.rmtree(self.tmp_dir, ignore_errors=True)

    def _validate_skill(self, body_extra: str):
        content = VALID_SKILL_FRONTMATTER + body_extra
        path = self.tmp_dir / "skills" / "apb-owned" / "apb-test-fixture-v1.0.md"
        path.write_text(content, encoding="utf-8")
        result = vr.ValidationResult()
        vr.validate_component_file(path, self.tmp_dir, "skill", result, {})
        return result

    def test_skill_without_prompting_block_is_flagged(self):
        result = self._validate_skill(MARKING_BLOCK + INCOMPLETE_INPUTS_BLOCK)
        messages = [i.message for i in result.errors]
        self.assertTrue(
            any("Estándar de Prompting" in m for m in messages),
            f"Se esperaba issue del check #18; errores: {messages}",
        )

    def test_skill_with_incomplete_block_reports_missing_headings(self):
        truncated = PROMPTING_BLOCK.replace("### Qué NO hacer\n- Nada fuera de alcance.\n", "")
        result = self._validate_skill(MARKING_BLOCK + INCOMPLETE_INPUTS_BLOCK + truncated)
        messages = [i.message for i in result.errors]
        self.assertTrue(
            any("Qué NO hacer" in m and "headings canónicos" in m for m in messages),
            f"Se esperaba heading faltante señalado; errores: {messages}",
        )

    def test_skill_with_full_block_passes(self):
        result = self._validate_skill(MARKING_BLOCK + INCOMPLETE_INPUTS_BLOCK + PROMPTING_BLOCK)
        messages = [i.message for i in result.errors + result.warnings]
        self.assertFalse(
            any("Estándar de Prompting" in m for m in messages),
            f"No debía haber issue del check #18; issues: {messages}",
        )


class TestHarnessColdStartCheck(unittest.TestCase):
    """Punto #83: el repo real debe pasar el Cold-Start Test y conservar la
    infraestructura del harness (check #19). Se valida contra el repo REAL:
    es un check de System of Record, no de fixtures."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_passes_cold_start(self):
        result = vr.ValidationResult()
        vr.validate_harness_cold_start(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El repo real debe pasar el Cold-Start Test del harness.",
        )

    def test_missing_scaffold_is_detected(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            result = vr.ValidationResult()
            vr.validate_harness_cold_start(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("Cold-Start" in m for m in messages),
                f"Se esperaban errores cold-start en repo vacío; errores: {messages}",
            )
            self.assertTrue(
                any("harness-ready" in m for m in messages),
                f"Se esperaba scaffold faltante señalado; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestTestPlanMethodologyCheck(unittest.TestCase):
    """Punto #82 (sesión QA-2): toda skill de plan de pruebas debe referenciar
    TEST_PLAN_STANDARD (check #20, anti-deriva de la metodología)."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_passes_methodology(self):
        result = vr.ValidationResult()
        vr.validate_test_plan_methodology(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El repo real debe pasar el check de metodología de planes de pruebas.",
        )

    def test_test_plan_skill_without_standard_reference_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            qa = tmp_dir / "skills" / "apb-owned" / "qa"
            qa.mkdir(parents=True)
            (qa / "apb-qa-test-plan-vX.md").write_text(
                "---\n"
                'id: "apb-qa-test-plan-vX"\n'
                'name: "Fixture"\n'
                'status: "draft"\n'
                "---\n\n"
                "# Skill sin referencia al estándar.\n",
                encoding="utf-8",
            )
            result = vr.ValidationResult()
            vr.validate_test_plan_methodology(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("TEST_PLAN_STANDARD" in m for m in messages),
                f"Se esperaba error por falta de referencia al estándar; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestUnifiedPlanConservationCheck(unittest.TestCase):
    """Check #21 (anti-repetición, 2026-07-02): unificar planes de pruebas debe
    conservar TODO el contenido de las fuentes (pruebas Y narrativa), no resumir
    (TEST_PLAN_STANDARD §3.1). La pérdida silenciosa de una sección es ERROR."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_conserves_unified_plan(self):
        result = vr.ValidationResult()
        vr.validate_unified_plan_conservation(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El plan unificado real debe conservar todas las fuentes y secciones narrativas.",
        )

    def test_missing_narrative_section_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            examples = tmp_dir / "docs" / "qa" / "examples"
            (examples / "sources").mkdir(parents=True)
            # Unificado al que le falta la sección "Incidencias históricas"
            (examples / "QA_TRU_TruckCenter_UNIFICADO.md").write_text(
                "# Unificado\n\n## Modelo de datos\n\n## Funcionalidad detallada\n\n"
                "## Proyectos futuros\n\n## Documentos de referencia\n",
                encoding="utf-8",
            )
            result = vr.ValidationResult()
            vr.validate_unified_plan_conservation(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("Incidencias históricas" in m for m in messages),
                f"Se esperaba error por sección narrativa perdida; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_missing_canonical_id_scheme_is_flagged(self):
        """Anti-repetición (2026-07-03): si el unificado vuelve a numeración plana sin
        bloque (p. ej. TRU-T01), sin ningún TRU-B{NN}-T{NN}, el check #21 debe marcarlo."""
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            examples = tmp_dir / "docs" / "qa" / "examples"
            (examples / "sources").mkdir(parents=True)
            (examples / "QA_TRU_TruckCenter_UNIFICADO.md").write_text(
                "# Unificado\n\n## Incidencias históricas\n\n## Modelo de datos\n\n"
                "## Funcionalidad detallada\n\n## Proyectos futuros\n\n## Documentos de referencia\n\n"
                "| ID | Caso |\n|----|------|\n| TRU-T01 | Ejemplo |\n",
                encoding="utf-8",
            )
            result = vr.ValidationResult()
            vr.validate_unified_plan_conservation(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("ID canónico" in m for m in messages),
                f"Se esperaba error por ausencia de esquema de ID canónico; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestAgnosticRootRoutingCheck(unittest.TestCase):
    """Check #22 (anti-deriva, 2026-07-03): AGENTS.md es la fuente única de reglas,
    agnóstica de LLM y herramienta (SYSTEM.md §4.3, §10.1); CLAUDE.md y
    .github/copilot-instructions.md deben existir y remitir a AGENTS.md, nunca
    duplicar reglas de forma independiente."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_passes_agnostic_routing(self):
        result = vr.ValidationResult()
        vr.validate_agnostic_root_routing(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El repo real debe pasar el check de routing agnóstico.",
        )

    def test_missing_agents_md_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            result = vr.ValidationResult()
            vr.validate_agnostic_root_routing(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("AGENTS.md" in m for m in messages),
                f"Se esperaba error por ausencia de AGENTS.md; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_claude_md_without_pointer_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            (tmp_dir / "AGENTS.md").write_text("# Reglas\n\nContenido agnóstico.\n", encoding="utf-8")
            (tmp_dir / "CLAUDE.md").write_text("# Reglas duplicadas sin remitir a la fuente\n", encoding="utf-8")
            github_dir = tmp_dir / ".github"
            github_dir.mkdir()
            (github_dir / "copilot-instructions.md").write_text(
                "Ver AGENTS.md para las reglas.\n", encoding="utf-8"
            )
            result = vr.ValidationResult()
            vr.validate_agnostic_root_routing(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("CLAUDE.md" in m and "no referencia AGENTS.md" in m for m in messages),
                f"Se esperaba error porque CLAUDE.md no remite a AGENTS.md; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestExecutionApprovalMethodologyCheck(unittest.TestCase):
    """Check #23 (Fase I, 2026-07-03): roles + usuario de ejecución + destino +
    acta de aprobación del informe (TEST_PLAN_STANDARD v1.3.0) no deben derivar
    en silencio de la plantilla, el estándar ni el ejemplo canónico."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_passes_execution_approval(self):
        result = vr.ValidationResult()
        vr.validate_execution_and_approval_methodology(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El repo real debe pasar el check de roles/ejecución/aprobación (Fase I).",
        )

    def test_template_without_acta_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            std = tmp_dir / "context" / "apb" / "standards"
            tpl = tmp_dir / "context" / "apb" / "templates"
            std.mkdir(parents=True)
            tpl.mkdir(parents=True)
            # estándar completo
            (std / "TEST_PLAN_STANDARD.md").write_text(
                "Roles de usuario y usuario de ejecución\nAprobación del informe\nDestino de ejecución\n",
                encoding="utf-8",
            )
            # plantilla a la que le falta el «Acta de aprobación»
            (tpl / "TEST_PLAN.md").write_text(
                "Rol requerido\nUsuario de ejecución\n(sin acta)\n", encoding="utf-8"
            )
            result = vr.ValidationResult()
            vr.validate_execution_and_approval_methodology(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("Acta de aprobación" in m for m in messages),
                f"Se esperaba error por falta del «Acta de aprobación» en la plantilla; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_standard_without_execution_target_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            std = tmp_dir / "context" / "apb" / "standards"
            std.mkdir(parents=True)
            # estándar al que le falta «Destino de ejecución»
            (std / "TEST_PLAN_STANDARD.md").write_text(
                "Roles de usuario y usuario de ejecución\nAprobación del informe\n", encoding="utf-8"
            )
            result = vr.ValidationResult()
            vr.validate_execution_and_approval_methodology(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("Destino de ejecución" in m for m in messages),
                f"Se esperaba error por falta de «Destino de ejecución»; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestExecutionReportEvidenceMethodologyCheck(unittest.TestCase):
    """Check #24 (2026-07-03): entrega dual + casos no ejecutados + evidencia
    vídeo del informe de ejecución (TEST_PLAN_STANDARD v1.4.0) no deben derivar
    en silencio del estándar ni de la skill de navegación exploratoria.

    Anti-repetición del error real: un informe de ejecución de QA (TruckCenter,
    2026-07-03) se generó solo en '.md', sin listar por ID los casos NO
    ejecutados, y con un GIF presentado sin verificar su cobertura."""

    def setUp(self):
        self.repo = Path(__file__).resolve().parent.parent

    def test_real_repo_passes_execution_report_evidence(self):
        result = vr.ValidationResult()
        vr.validate_execution_report_evidence_methodology(self.repo, result)
        self.assertEqual(
            [], [i.message for i in result.errors],
            "El repo real debe pasar el check de evidencia de informes de ejecución.",
        )

    def test_standard_without_no_ejecutados_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            std = tmp_dir / "context" / "apb" / "standards"
            std.mkdir(parents=True)
            # estándar al que le falta "Casos NO ejecutados"
            (std / "TEST_PLAN_STANDARD.md").write_text(
                "vídeo real\nNunca solo en el informe\n", encoding="utf-8"
            )
            result = vr.ValidationResult()
            vr.validate_execution_report_evidence_methodology(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("Casos NO ejecutados" in m for m in messages),
                f"Se esperaba error por falta de 'Casos NO ejecutados'; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def test_skill_without_html_is_flagged(self):
        tmp_dir = Path(tempfile.mkdtemp(prefix="apb_validator_test_"))
        try:
            qa = tmp_dir / "skills" / "apb-owned" / "qa"
            qa.mkdir(parents=True)
            # skill de navegación exploratoria a la que le falta mención de HTML
            (qa / "apb-qa-exploratory-nav-v1.0.md").write_text(
                "Formato de Salida: Markdown con Casos NO ejecutados\n", encoding="utf-8"
            )
            result = vr.ValidationResult()
            vr.validate_execution_report_evidence_methodology(tmp_dir, result)
            messages = [i.message for i in result.errors]
            self.assertTrue(
                any("HTML" in m for m in messages),
                f"Se esperaba error por falta de 'HTML'; errores: {messages}",
            )
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


class TestPlanDeliverablesExist(unittest.TestCase):
    """Check #26 — validate_plan_deliverables_exist: una fila de sesión marcada
    CERRADA que declara un entregable (ID con versión) inexistente en el repo →
    ERROR. Anti-repetición del desfase plan↔repo (auditoría 2026-07-04, R11,
    precedente #56–#76)."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        (self.repo / "discovery").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _write_plan(self, body):
        (self.repo / "discovery" / "PLAN_FASES_FUTURAS.md").write_text(body, encoding="utf-8")

    def test_cerrada_con_entregable_inexistente_da_error(self):
        self._write_plan("| Sesión X | tema | ✅ CERRADA — `apb-gov-fantasma-v1.0` creado |\n")
        result = vr.ValidationResult()
        vr.validate_plan_deliverables_exist(self.repo, result, {"apb-gov-real-v1.0": "x"})
        msgs = [i.message for i in result.errors]
        self.assertTrue(
            any("apb-gov-fantasma-v1.0" in m and "check #26" in m for m in msgs),
            f"Se esperaba ERROR de desfase plan↔repo, se obtuvo: {msgs}")

    def test_cerrada_con_entregable_existente_sin_error(self):
        self._write_plan("| Sesión X | tema | ✅ CERRADA — `apb-gov-real-v1.0` creado |\n")
        result = vr.ValidationResult()
        vr.validate_plan_deliverables_exist(self.repo, result, {"apb-gov-real-v1.0": "x"})
        self.assertEqual(result.errors, [], f"No se esperaba ERROR: {result.errors}")

    def test_id_con_negacion_cercana_exento(self):
        self._write_plan("| #59 | tema | ✅ CERRADA — `apb-agent-fantasma-v1.0` NO se creó (decisión) |\n")
        result = vr.ValidationResult()
        vr.validate_plan_deliverables_exist(self.repo, result, {})
        self.assertEqual(result.errors, [], f"Una negación cercana debe eximir: {result.errors}")

    def test_fila_no_cerrada_ignorada(self):
        self._write_plan("| Sesión Y | tema | ⚠️ PARCIAL — `apb-gov-fantasma-v1.0` pendiente |\n")
        result = vr.ValidationResult()
        vr.validate_plan_deliverables_exist(self.repo, result, {})
        self.assertEqual(result.errors, [], f"Una fila no-CERRADA no debe evaluarse: {result.errors}")

    def test_mencion_sin_version_ignorada(self):
        # 'apb-ai-skills' (repo externo, sin -vX.Y) no es un entregable versionado.
        self._write_plan("| 17 | tema | ✅ CERRADA — `apb-ai-skills` deprecado |\n")
        result = vr.ValidationResult()
        vr.validate_plan_deliverables_exist(self.repo, result, {})
        self.assertEqual(result.errors, [], f"Una mención sin versión no debe evaluarse: {result.errors}")


class TestWorkflowCheckpoints(unittest.TestCase):
    """Check #30: human_checkpoints deben nombrar agentes del workflow (decisión H3, 2026-12-15)."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        (self.repo / "workflows").mkdir()
        # El trinquete real está vacío; para probarlo se simula un workflow pendiente de migrar.
        self._known = vr.KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS
        vr.KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS = {"apb-wf-code-review-v1.0"}

    def tearDown(self):
        vr.KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS = self._known
        shutil.rmtree(self.repo, ignore_errors=True)

    def _run(self, wf_id, checkpoints_yaml, extra=""):
        content = "\n".join([
            "---", f'id: "{wf_id}"', 'name: "WF"', "agents:", '  - "apb-agent-a-v1.0"', '  - "apb-agent-b-v1.0"',
            checkpoints_yaml, extra, "---", "", "# WF", ""])
        (self.repo / "workflows" / f"{wf_id}.md").write_text(content, encoding="utf-8")
        metadata, found = vr.parse_frontmatter(content)
        self.assertTrue(found, "el fixture debe tener YAML válido")
        result = vr.ValidationResult()
        vr.validate_workflow_checkpoints(self.repo, result)
        return result

    def test_estructurado_y_id_corto_validos(self):
        r = self._run("apb-wf-x-v1.0", 'human_checkpoints: [{agent: "apb-agent-b-v1.0", description: "CAB", approver_group: "cab"}, "apb-agent-a-v1.0"]',
                      'approval_mode: "checkpoints"\nexternal_approvals: ["Firma"]')
        self.assertEqual(r.errors, [])

    def test_prosa_nueva_da_error(self):
        r = self._run("apb-wf-x-v1.0", 'human_checkpoints: ["Validación humana antes de cada fase"]')
        self.assertTrue(any("prosa" in e.message for e in r.errors), r.errors)

    def test_prosa_conocida_es_info_por_trinquete(self):
        r = self._run("apb-wf-code-review-v1.0", 'human_checkpoints: ["Validación humana antes de cada fase crítica del workflow"]')
        self.assertEqual(r.errors, [])
        self.assertTrue(any("trinquete" in i.message for i in r.infos))

    def test_agente_ajeno_al_workflow_da_error(self):
        r = self._run("apb-wf-x-v1.0", 'human_checkpoints: [{agent: "apb-agent-z-v1.0"}]')
        self.assertTrue(any("no está en 'agents:'" in e.message for e in r.errors), r.errors)

    def test_approval_mode_invalido_da_error(self):
        r = self._run("apb-wf-x-v1.0", "human_checkpoints: []", 'approval_mode: "a-veces"')
        self.assertTrue(any("approval_mode" in e.message for e in r.errors), r.errors)

    def test_trinquete_avisa_cuando_ya_no_hay_prosa(self):
        r = self._run("apb-wf-code-review-v1.0", 'human_checkpoints: ["apb-agent-a-v1.0"]')
        self.assertTrue(any("KNOWN_WORKFLOWS_WITH_PROSE_CHECKPOINTS" in w.message for w in r.warnings))



class TestAgentOutputsParseable(unittest.TestCase):
    """Check nº 29 — los entregables de un agente deben ser legibles por Mother (auditoría H1/H10)."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        for folder in ("agents", "subagents", "workflows", "providers", "wrappers", "adapters"):
            (self.repo / folder).mkdir()
        (self.repo / "skills" / "apb-owned").mkdir(parents=True)
        (self.repo / "skills" / "third_party").mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _agent(self, agent_id, body):
        (self.repo / "agents" / f"{agent_id}.md").write_text(textwrap.dedent(f"""\
            ---
            id: "{agent_id}"
            name: "Test"
            status: "draft"
            ---
            """) + textwrap.dedent(body), encoding="utf-8")

    def _run(self):
        result = vr.ValidationResult()
        vr.validate_agent_outputs_parseable(self.repo, result)
        return result

    def test_valid_outputs_with_optional_tokens_pass(self):
        self._agent("apb-agent-ok-v1.0", """\
            ## 📤 Output Generado
            - Informe (`informe.md`) (tipo: fichero)
            - Resumen ejecutivo (tipo: texto, opcional, por-defecto: si)
            """)
        result = self._run()
        self.assertEqual(result.warnings, [])

    def test_salida_principal_heading_is_not_readable_by_mother(self):
        self._agent("apb-agent-nuevo-v1.0", """\
            ## 📤 Salida Principal
            - Informe
            """)
        result = self._run()
        self.assertEqual(len(result.warnings), 1)
        self.assertIn("check #29", result.warnings[0].message)

    def test_output_heading_inside_code_fence_is_ignored(self):
        self._agent("apb-agent-fence-v1.0", """\
            ## Prompt de Sistema
            ```
            ## 📤 Output Generado
            - Informe
            ```
            """)
        self.assertEqual(len(self._run().warnings), 1)

    def test_known_debt_is_info_not_warning(self):
        # El trinquete real está vacío desde 2026-12-15; se prueba el mecanismo con una entrada temporal.
        known = "apb-agent-deuda-v1.0"
        self._agent(known, "## 📤 Salida Principal\n- Informe\n")
        with mock.patch.object(vr, "KNOWN_AGENTS_WITHOUT_PARSEABLE_OUTPUTS", {known}):
            result = self._run()
        self.assertEqual(result.warnings, [])
        self.assertTrue(any("deuda conocida" in i.message for i in result.infos))

    def test_default_without_optional_warns(self):
        self._agent("apb-agent-def-v1.0", "## 📤 Output Generado\n- Informe (tipo: fichero, por-defecto: no)\n")
        self.assertEqual(len(self._run().warnings), 1)

    def test_prose_parentheses_are_not_convention(self):
        self._agent("apb-agent-prosa-v1.0", "## 📤 Output Generado\n- Informe (en HTML autocontenido, ver estándar)\n")
        self.assertEqual(self._run().warnings, [])


class _TmpRepo(unittest.TestCase):
    """Repositorio temporal mínimo para los checks #31–#34."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp())
        for d in ("agents", "workflows", "skills/apb-owned/x", "context/apb/standards"):
            (self.repo / d).mkdir(parents=True)

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def _write(self, rel, fm_lines, body=""):
        content = "\n".join(["---", *fm_lines, "---", "", body, ""])
        (self.repo / rel).write_text(content, encoding="utf-8")

    def _agent(self, aid, name, extra=(), prompt=""):
        body = f"# {name}\n\n## Prompt de Sistema\n\n```\n{prompt}\n```\n"
        self._write(f"agents/{aid}.md", [f'id: "{aid}"', f'name: "{name}"', *extra], body)


class TestWorkflowAgentOrder(_TmpRepo):
    """Check #31: `agents:` = tabla «Agentes Participantes»; agent_dependencies ⊆ agents (F-02/F-09)."""

    def setUp(self):
        super().setUp()
        self._agent("apb-agent-a-v1.0", "Alfa Agent")
        self._agent("apb-agent-b-v1.0", "Beta")
        self._agent("apb-agent-c-v1.0", "Gamma Agent")

    def _wf(self, agents, table_rows, extra=()):
        fm = ['id: "apb-wf-x-v1.0"', 'name: "WF"', "agents:", *[f'  - "{a}"' for a in agents], *extra]
        body = "## 🎭 Agentes Participantes\n\n| Orden | Agente | Rol |\n|---|---|---|\n" + "".join(
            f"| {i} | {r} | rol |\n" for i, r in enumerate(table_rows, 1))
        self._write("workflows/apb-wf-x-v1.0.md", fm, body)
        result = vr.ValidationResult()
        vr.validate_workflow_agent_order(self.repo, result)
        return result

    def test_orden_coherente_sin_avisos(self):
        r = self._wf(["apb-agent-a-v1.0", "apb-agent-b-v1.0"], ["Alfa", "Beta Agent", "Comité humano"])
        self.assertEqual(r.warnings + r.errors, [])

    def test_orden_invertido_avisa(self):
        r = self._wf(["apb-agent-b-v1.0", "apb-agent-a-v1.0"], ["Alfa Agent", "Beta"])
        self.assertTrue(any("check #31" in w.message for w in r.warnings), r.warnings)

    def test_agente_documentado_que_no_corre_avisa(self):
        r = self._wf(["apb-agent-a-v1.0", "apb-agent-b-v1.0"], ["Alfa", "Beta", "Gamma (`apb-agent-c-v1.0`)"])
        self.assertTrue(any("check #31" in w.message and "'c'" in w.message.split('tabla')[1] for w in r.warnings), r.warnings)

    def test_dependencia_desconocida_es_error(self):
        r = self._wf(["apb-agent-a-v1.0", "apb-agent-b-v1.0"], ["Alfa", "Beta"],
                     ["agent_dependencies:", '  "apb-agent-b-v1.0": "apb-agent-zz-v1.0"'])
        self.assertTrue(any("agent_dependencies" in e.message for e in r.errors), r.errors)

    def test_deuda_conocida_es_info(self):
        known = vr.KNOWN_WORKFLOWS_ORDER_MISMATCH
        vr.KNOWN_WORKFLOWS_ORDER_MISMATCH = {"apb-wf-x-v1.0"}
        try:
            r = self._wf(["apb-agent-b-v1.0", "apb-agent-a-v1.0"], ["Alfa", "Beta"])
            self.assertEqual(r.warnings, [])
            self.assertTrue(any("deuda conocida" in i.message for i in r.infos))
        finally:
            vr.KNOWN_WORKFLOWS_ORDER_MISMATCH = known


class TestContextReferences(_TmpRepo):
    """Check #32: rutas context/ existentes y ≤4 por agente contando sus skills (F-05)."""

    def _run(self):
        result = vr.ValidationResult()
        vr.validate_context_references(self.repo, result)
        return result

    def test_ruta_inexistente_avisa(self):
        self._agent("apb-agent-a-v1.0", "A", prompt="Carga context/apb/standards/NO_EXISTE.md")
        self.assertTrue(any("inexistentes" in w.message for w in self._run().warnings))

    def test_mas_de_cuatro_ficheros_avisa(self):
        paths = []
        for i in range(5):
            rel = f"context/apb/standards/S{i}.md"
            (self.repo / rel).write_text("x", encoding="utf-8")
            paths.append(rel)
        self._write("skills/apb-owned/x/apb-x-s-v1.0.md", ['id: "apb-x-s-v1.0"', 'name: "S"'],
                    f"## Prompt de Sistema\n\n```\n{paths[4]}\n```\n")
        self._agent("apb-agent-a-v1.0", "A", ["skills:", '  - "apb-x-s-v1.0"'], prompt=" ".join(paths[:4]))
        r = self._run()
        self.assertTrue(any("solo carga 4" in w.message for w in r.warnings), r.warnings)

    def test_cuatro_existentes_sin_avisos(self):
        for i in range(4):
            (self.repo / f"context/apb/standards/S{i}.md").write_text("x", encoding="utf-8")
        self._agent("apb-agent-a-v1.0", "A", prompt=" ".join(f"context/apb/standards/S{i}.md" for i in range(4)))
        self.assertEqual(self._run().warnings, [])


class TestSkillsBudget(_TmpRepo):
    """Check #33: skills inyectadas ≤ 80 % de MaxSkillsChars (F-08)."""

    def test_presupuesto_superado_avisa_y_trunca_por_skill(self):
        big = "x" * 20_000  # Mother trunca cada skill a 16.000
        ids = []
        for i in range(5):
            sid = f"apb-x-s{i}-v1.0"
            ids.append(sid)
            self._write(f"skills/apb-owned/x/{sid}.md", [f'id: "{sid}"', 'name: "S"'],
                        f"## Prompt de Sistema\n\n```\n{big}\n```\n")
        self._agent("apb-agent-a-v1.0", "A", ["skills:", *[f'  - "{s}"' for s in ids]])
        result = vr.ValidationResult()
        vr.validate_skills_budget(self.repo, result)
        self.assertTrue(any("80,000" in w.message and "check #33" in w.message for w in result.warnings),
                        result.warnings)


class TestStackVersions(_TmpRepo):
    """Check #34: stack alineado con la Knowledge Base (F-06)."""

    def _run(self, body):
        self._write("skills/apb-owned/x/apb-x-s-v1.0.md", ['id: "apb-x-s-v1.0"', 'name: "S"'], body)
        result = vr.ValidationResult()
        vr.validate_stack_versions(self.repo, result)
        return result

    def test_net8_avisa(self):
        self.assertTrue(self._run("- Stack: .NET 8, C#\n").warnings)

    def test_automapper_avisa(self):
        self.assertTrue(self._run("- Mapeo con AutoMapper\n").warnings)

    def test_mencion_de_legado_permitida(self):
        self.assertEqual(self._run("- Mapperly (AutoMapper solo en legado)\n- Migración de .NET 8 a .NET 10\n").warnings, [])


class TestVersioning(_TmpRepo):
    """Check #35: version SemVer sin sufijo y MAJOR = id (SCHEMA §4.1)."""

    def _run(self, rel, cid, version):
        self._write(rel, [f'id: "{cid}"', 'name: "X"', f'version: "{version}"'], "# X")
        result = vr.ValidationResult()
        vr.validate_versioning(self.repo, result)
        return result

    def test_minor_en_el_mismo_fichero_valido(self):
        self.assertEqual(self._run("agents/apb-agent-a-v1.0.md", "apb-agent-a-v1.0", "1.15.0").warnings, [])

    def test_sufijo_draft_avisa(self):
        self.assertTrue(self._run("agents/apb-agent-a-v1.0.md", "apb-agent-a-v1.0", "1.0.0-draft").warnings)

    def test_major_distinto_del_id_avisa(self):
        r = self._run("skills/apb-owned/x/apb-x-s-v1.0.md", "apb-x-s-v1.0", "2.0.0")
        self.assertTrue(any("MAJOR" in w.message for w in r.warnings), r.warnings)

    def test_terceros_pueden_llevar_major_de_origen(self):
        (self.repo / "skills/third_party").mkdir(parents=True)
        self.assertEqual(self._run("skills/third_party/third-x-y-v1.0.md", "third-x-y-v1.0", "3.2.0").warnings, [])


class TestReviewDates(unittest.TestCase):
    """check_review_dates.py: 180 días para workflows y sus agentes, 365 para el resto (F-11)."""

    def setUp(self):
        import check_review_dates as crd
        self.crd = crd
        self.repo = Path(tempfile.mkdtemp())
        for d in ("workflows", "agents", "skills/apb-owned"):
            (self.repo / d).mkdir(parents=True)
        w = lambda rel, fm: (self.repo / rel).write_text("---\n" + fm + "\n---\n# X\n", encoding="utf-8")
        w("workflows/apb-wf-x-v1.0.md", 'id: "apb-wf-x-v1.0"\nreview_date: "2026-01-01"\nagents: ["apb-agent-a-v1.0"]')
        w("agents/apb-agent-a-v1.0.md", 'id: "apb-agent-a-v1.0"\nreview_date: "2026-01-01"\nskills: ["apb-x-s-v1.0"]')
        w("agents/apb-agent-suelto-v1.0.md", 'id: "apb-agent-suelto-v1.0"\nreview_date: "2026-01-01"')
        w("skills/apb-owned/apb-x-s-v1.0.md", 'id: "apb-x-s-v1.0"\nreview_date: "2026-01-01"')

    def tearDown(self):
        shutil.rmtree(self.repo, ignore_errors=True)

    def test_umbrales_por_nivel(self):
        from datetime import date
        stale = self.crd.find_stale(self.repo, 180, 365, date(2026, 8, 1))  # 212 días
        self.assertEqual(sorted(s[2] for s in stale), ["apb-agent-a-v1.0", "apb-wf-x-v1.0"])
        stale = self.crd.find_stale(self.repo, 180, 365, date(2027, 1, 2))  # 366 días
        self.assertEqual(len(stale), 4)
        self.assertTrue(stale[0][0] and stale[1][0], "el núcleo va primero")

if __name__ == "__main__":
    unittest.main(verbosity=2)


class TestDomainCatalogStatusRule(unittest.TestCase):
    """Check #36 — agentes/subagentes que consultan el APB Domain Catalog deben llevar la regla
    «ESTADO DEL CATÁLOGO» (solo `approved` es estable)."""

    AGENT = textwrap.dedent("""\
        ---
        id: "apb-agent-test-v1.0"
        name: "Test Agent"
        description: "Agente de prueba"
        version: "1.0.0"
        status: "draft"
        owner: "test"
        domain: "architecture"
        autonomy_level: 1
        skills: []
        subagents: []
        runtime: ["claude"]
        human_review_points: ["Revisar output"]
        created_date: "2026-01-01"
        review_date: "2026-07-01"
        ---
        # Test Agent
        {body}
        """)

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp()
        self.repo = Path(self.tmpdir)
        (self.repo / "agents").mkdir()

    def tearDown(self):
        shutil.rmtree(self.tmpdir)

    def _errors(self, body):
        (self.repo / "agents" / "apb-agent-test-v1.0.md").write_text(self.AGENT.format(body=body), encoding="utf-8")
        result = vr.ValidationResult()
        vr.validate_domain_catalog_status_rule(self.repo, result)
        return [i for i in result.errors if "#36" in i.message]

    def test_consulta_catalogo_sin_regla_es_error(self):
        self.assertEqual(len(self._errors("Consulta `catalog/DOMAINS.md` del submodule apb-domain-catalog.")), 1)

    def test_consulta_catalogo_con_regla_pasa(self):
        self.assertEqual(self._errors("Consulta apb-domain-catalog. ESTADO DEL CATÁLOGO: solo approved es estable."), [])

    def test_agente_que_no_consulta_catalogo_no_aplica(self):
        self.assertEqual(self._errors("Revisa código .NET."), [])
