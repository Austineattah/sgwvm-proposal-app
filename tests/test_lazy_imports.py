import ast
import builtins
import logging
import re
import sqlite3
import sys
import types
import unittest
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
FEATURES = {
    "_load_developer_ui": (
        "_developer_ui_loaded", "_DEVELOPER_UI_IMPORT_ERROR",
        ("_render_seminar_training_suite", "_render_tenant_feedback_tab"),
        {"src.developer_console": ("render_seminar_training_suite", "render_tenant_feedback_tab")},
    ),
    "_load_executive_deck": (
        "_executive_deck_loaded", "_EXECUTIVE_DECK_IMPORT_ERROR",
        ("render_executive_presentation_deck",),
        {"src.executive_deck": ("render_executive_presentation_deck",)},
    ),
    "_load_ai_support": (
        "_ai_support_loaded", "_AI_SUPPORT_IMPORT_ERROR",
        ("_PostgreSQLSupportError", "NexusAgenticSupportEngine", "SovereignKnowledgeBase", "SupportTier", "UserContext"),
        {"psycopg2": ("Error",), "src.nexus_ai_support": ("NexusAgenticSupportEngine", "SovereignKnowledgeBase", "SupportTier", "UserContext")},
    ),
    "_load_tenant_support_panel": (
        "_tenant_support_loaded", "_TENANT_SUPPORT_IMPORT_ERROR",
        ("_render_tenant_support_panel",),
        {"src.tenant_support_panel": ("render_client_tenant_support_panel",)},
    ),
    "_load_master_console": (
        "_master_console_loaded", "_MASTER_CONSOLE_IMPORT_ERROR",
        ("_render_developer_master_console",),
        {"developer_console": ("render_developer_master_console",)},
    ),
    "_load_report_exporter": (
        "_report_exporter_loaded", "_REPORT_EXPORTER_IMPORT_ERROR",
        ("render_report_export_widget",),
        {"src.nexus_report_exporter": ("render_report_export_widget",)},
    ),
    "_load_pdf_exporter": (
        "_pdf_exporter_loaded", "_PDF_EXPORTER_IMPORT_ERROR",
        ("render_pdf_export_widget",),
        {"src.nexus_pdf_exporter": ("render_pdf_export_widget",)},
    ),
}


def load_feature_functions():
    path = ROOT / "app.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    nodes = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in FEATURES]
    namespace = {}
    for loaded, error, exports, _ in FEATURES.values():
        namespace[loaded] = False
        namespace[error] = None
        namespace.update({name: None for name in exports})
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), "exec"), namespace)
    return namespace


class LazyImportsTests(unittest.TestCase):
    def test_developer_knowledge_base_loaders_preserve_fallbacks(self):
        path = ROOT / "app.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_load_developer_kb")
        namespace = {
            "NEXUSVAULT_EXECUTIVE_KB": {},
            "render_executive_document": None,
            "_DEVELOPER_KB_IMPORT_ERROR": None,
            "_developer_kb_loaded": False,
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
        from src import developer_console

        modules = (
            (namespace, "_load_developer_kb", "_developer_kb_loaded", "_DEVELOPER_KB_IMPORT_ERROR"),
            (developer_console.__dict__, "_load_knowledge_base", "_knowledge_base_loaded", "_KNOWLEDGE_BASE_IMPORT_ERROR"),
        )
        original_import = builtins.__import__
        for state, loader, loaded, error in modules:
            with self.subTest(loader=loader):
                initial = {
                    "NEXUSVAULT_EXECUTIVE_KB": {},
                    "render_executive_document": None,
                    loaded: False,
                    error: None,
                }
                with patch.dict(state, initial):
                    state[loader]()
                    self.assertTrue(state[loaded])
                    self.assertTrue(state["NEXUSVAULT_EXECUTIVE_KB"])
                    self.assertIsNone(state[error])

                def missing_presentation(name, *args, **kwargs):
                    if name == "src.kb_presentation":
                        raise ImportError("presentation unavailable")
                    return original_import(name, *args, **kwargs)

                with patch.dict(state, initial), patch("builtins.__import__", side_effect=missing_presentation):
                    state[loader]()
                    self.assertEqual(state["NEXUSVAULT_EXECUTIVE_KB"], {})
                    self.assertIsNone(state["render_executive_document"])
                    self.assertIsInstance(state[error], ImportError)

    def test_knowledge_matching_loads_data_only_for_eligible_queries(self):
        from src import nexus_db_adapter

        original_import = builtins.__import__
        imports = []

        def track_import(name, *args, **kwargs):
            if name == "src.developer_kb":
                imports.append(name)
            return original_import(name, *args, **kwargs)

        with patch("builtins.__import__", side_effect=track_import):
            self.assertIsNone(nexus_db_adapter.match_knowledge_base(""))
            self.assertIsNone(nexus_db_adapter.match_knowledge_base("short query"))
            self.assertEqual(imports, [])
            self.assertIsNotNone(nexus_db_adapter.match_knowledge_base("WHO GENERATES AND ASSIGNS COMMITTEE ACCESS TOKENS!"))
            self.assertEqual(imports, ["src.developer_kb"])

    def test_compliance_http_import_and_network_fallback(self):
        path = ROOT / "app.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_run_statutory_compliance_screening")
        checks = [{"check_name": "CAC", "verification_status": "UNVERIFIED"}]
        namespace = {
            "Mapping": Mapping, "Any": object, "re": re, "logging": logging,
            "_local_compliance_results": lambda *args: checks,
            "_configured_prembly_credentials": lambda: ("key", "app"),
        }
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
        fake_requests = types.ModuleType("requests")
        fake_requests.RequestException = type("RequestException", (Exception,), {})

        def failed_post(*args, **kwargs):
            raise fake_requests.RequestException()

        fake_requests.post = failed_post
        original_import = builtins.__import__
        imports = []

        def track_import(name, *args, **kwargs):
            if name == "requests":
                imports.append(name)
            return original_import(name, *args, **kwargs)

        with patch.dict(sys.modules, {"requests": fake_requests}), patch("builtins.__import__", side_effect=track_import):
            self.assertEqual(namespace["_run_statutory_compliance_screening"]({}, "", {}), checks)
            self.assertEqual(imports, [])
            namespace["_run_statutory_compliance_screening"]({"cac_registration_number": "RC123"}, "", {})
            self.assertEqual(imports, ["requests"])
            self.assertEqual(checks[0]["verification_status"], "MANUAL_REVIEW")

    def test_feature_loaders_defer_imports_and_cache_success(self):
        namespace = load_feature_functions()
        original_import = builtins.__import__
        for function, (loaded, error, exports, modules) in FEATURES.items():
            with self.subTest(feature=function):
                imported = []
                fake_modules = {}
                for module_name, names in modules.items():
                    module = types.ModuleType(module_name)
                    for name in names:
                        setattr(module, name, object())
                    fake_modules[module_name] = module

                def fake_import(name, *args, **kwargs):
                    if name in fake_modules:
                        imported.append(name)
                        return fake_modules[name]
                    return original_import(name, *args, **kwargs)

                self.assertFalse(namespace[loaded])
                with patch("builtins.__import__", side_effect=fake_import):
                    namespace[function]()
                    namespace[function]()
                self.assertEqual(imported, list(modules))
                self.assertTrue(namespace[loaded])
                self.assertIsNone(namespace[error])
                self.assertTrue(all(namespace[name] is not None for name in exports))

    def test_feature_loaders_keep_none_fallback_and_import_error(self):
        namespace = load_feature_functions()
        original_import = builtins.__import__
        for function, (loaded, error, exports, modules) in FEATURES.items():
            with self.subTest(feature=function):
                failed_module = list(modules)[-1]

                def fake_import(name, *args, **kwargs):
                    if name == failed_module:
                        raise ImportError("feature unavailable")
                    return original_import(name, *args, **kwargs)

                with patch("builtins.__import__", side_effect=fake_import):
                    namespace[function]()
                self.assertTrue(namespace[loaded])
                self.assertIsInstance(namespace[error], ImportError)
                self.assertTrue(all(namespace[name] is None for name in exports))

    def test_pdf_generation_loads_pandas_when_requested(self):
        from src import nexus_pdf_exporter

        connection = sqlite3.connect(":memory:")
        self.addCleanup(connection.close)
        connection.execute("CREATE TABLE tenant_audit_logs (tenant_slug TEXT, action_type TEXT, actor_role TEXT, timestamp TEXT, log_id INTEGER)")
        connection.execute("CREATE TABLE tenant_support_tickets (tenant_slug TEXT, status TEXT, is_auto_responded INTEGER, created_at TEXT, responded_at TEXT, ticket_id INTEGER)")
        connection.execute("INSERT INTO tenant_audit_logs VALUES ('sample', 'LOGIN_FAILED', 'admin', '2026-01-01', 1)")
        connection.execute("INSERT INTO tenant_support_tickets VALUES ('sample', 'OPEN', 0, '2026-01-01', NULL, 1)")
        with patch.object(nexus_pdf_exporter, "_authorized_report_scope", return_value="sample"), \
             patch.object(nexus_pdf_exporter, "init_db"), \
             patch.object(nexus_pdf_exporter, "get_connection", return_value=nullcontext(connection)):
            self.assertTrue(nexus_pdf_exporter.generate_executive_pdf_briefing("sample").startswith(b"%PDF-"))

    def test_ocr_imports_on_use_and_preserves_missing_binary_fallback(self):
        path = ROOT / "app.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_dossier_ocr")
        namespace = {"Image": types.SimpleNamespace(Image=object), "LocaleProfile": object}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), "exec"), namespace)
        fake_ocr = types.ModuleType("pytesseract")
        fake_ocr.TesseractNotFoundError = type("TesseractNotFoundError", (Exception,), {})
        fake_ocr.image_to_string = lambda image, lang: f" {lang} text "
        profile = types.SimpleNamespace(tesseract_lang="eng")
        with patch.dict(sys.modules, {"pytesseract": fake_ocr}):
            self.assertEqual(namespace["run_dossier_ocr"](object(), profile), "eng text")

            def missing_binary(image, lang):
                raise fake_ocr.TesseractNotFoundError()

            fake_ocr.image_to_string = missing_binary
            self.assertEqual(
                namespace["run_dossier_ocr"](object(), profile),
                "[OCR unavailable: Tesseract binary not installed or not in PATH]",
            )


if __name__ == "__main__":
    unittest.main()
