# [IA-GEN] Generado por APB AI Framework (apb-agent-implementer-v1.0) — pendiente revisión humana
"""Regression tests for the Markdown-to-HTML test-plan generator."""

import sys
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import generate_test_plan_html as generator  # noqa: E402


class TestParseMarkdown(unittest.TestCase):
    def test_repeated_h1_after_nested_headings_is_rendered_as_a_section(self):
        markdown = """# Plan de pruebas

## Contexto

### Bloque 1

Contenido del bloque.

# Resultados globales

## Riesgos

### Hallazgos

Contenido de riesgos.
"""

        title, root = generator.parse_markdown(markdown)

        self.assertEqual(title, "Plan de pruebas")
        self.assertEqual([section.title for section in root.children], ["Contexto", "Resultados globales"])
        self.assertEqual(root.children[1].level, 2)
        self.assertEqual(root.children[1].children[0].title, "Riesgos")
        self.assertEqual(root.children[1].children[0].level, 3)
        self.assertEqual(root.children[1].children[0].children[0].title, "Hallazgos")
        self.assertEqual(root.children[1].children[0].children[0].level, 4)
        rendered = "".join(generator.render_node(section, [False]) for section in root.children)
        self.assertIn('<h2 id="resultados-globales">Resultados globales</h2>', rendered)
        self.assertIn('<h3 id="riesgos">Riesgos</h3>', rendered)
        self.assertIn('<h4 id="hallazgos">Hallazgos</h4>', rendered)


if __name__ == "__main__":
    unittest.main()
