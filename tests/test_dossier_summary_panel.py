import ast
import io
import sys
import types
from pathlib import Path

from PIL import Image


class FakeSessionState(dict):
    def pop(self, key, *args):
        return super().pop(key, *args)


class FakeUploadedFile:
    def __init__(self, name: str, raw_bytes: bytes):
        self.name = name
        self._raw_bytes = raw_bytes

    def getvalue(self) -> bytes:
        return self._raw_bytes


class FakeExpander:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeSpinner:
    def __init__(self, text: str):
        self.text = text

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


def _make_fake_streamlit(uploaded_holder: dict, click_holder: dict):
    st_mod = types.ModuleType("streamlit")
    st_mod.session_state = FakeSessionState()
    st_mod.captions = []
    st_mod.markdowns = []
    st_mod.text_areas = []

    def file_uploader(label, type=None, key=None):
        return uploaded_holder.get("file")

    def button(label, key=None, disabled=False):
        return bool(click_holder.get("clicked", False))

    def spinner(text):
        return FakeSpinner(text)

    def caption(text):
        st_mod.captions.append(text)

    def markdown(text):
        st_mod.markdowns.append(text)

    def expander(label):
        return FakeExpander()

    def text_area(label, value="", height=180, key=None, **kwargs):
        st_mod.text_areas.append((key, value))
        return value

    st_mod.file_uploader = file_uploader
    st_mod.button = button
    st_mod.spinner = spinner
    st_mod.caption = caption
    st_mod.markdown = markdown
    st_mod.expander = expander
    st_mod.text_area = text_area
    return st_mod


def _load_render_panel(fake_st, fake_sector_logic, fake_generate_summary):
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    app_source = app_path.read_text(encoding="utf-8")
    tree = ast.parse(app_source)
    panel_node = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "render_dossier_summary_panel"
    )
    panel_src = ast.get_source_segment(app_source, panel_node)
    assert panel_src, "Could not extract render_dossier_summary_panel source via AST"

    ns = {
        "__name__": "test_dossier_panel_ns",
        "Image": Image,
        "generate_dossier_summary": fake_generate_summary,
        "LocaleProfile": object,
    }
    prev_st = sys.modules.get("streamlit")
    prev_sector = sys.modules.get("sector_logic")
    sys.modules["streamlit"] = fake_st
    sys.modules["sector_logic"] = fake_sector_logic
    try:
        exec(panel_src, ns)
    finally:
        if prev_st is None:
            sys.modules.pop("streamlit", None)
        else:
            sys.modules["streamlit"] = prev_st
        if prev_sector is None:
            sys.modules.pop("sector_logic", None)
        else:
            sys.modules["sector_logic"] = prev_sector
    return ns["render_dossier_summary_panel"]


def _load_nested_dossier_llm_complete(directorate: str, tenant_slug: str, fake_sector_logic):
    app_path = Path(__file__).resolve().parent.parent / "app.py"
    app_source = app_path.read_text(encoding="utf-8")
    tree = ast.parse(app_source)

    iface_node = next(
        node
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_render_departmental_directorate_interface"
    )
    adapter_node = next(
        node
        for node in ast.walk(iface_node)
        if isinstance(node, ast.FunctionDef) and node.name == "_dossier_llm_complete"
    )
    adapter_src = ast.get_source_segment(app_source, adapter_node)
    assert adapter_src, "Could not extract _dossier_llm_complete source via AST"

    wrapper_lines = [
        "def _enclosing(directorate, tenant_slug, sector_logic):",
    ] + [f"    {line}" for line in adapter_src.splitlines()] + [
        "    return _dossier_llm_complete",
    ]
    ns = {}
    exec("\n".join(wrapper_lines), ns)
    return ns["_enclosing"](directorate, tenant_slug, fake_sector_logic)


def test_dossier_panel_adapter_cache_and_file_change():
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), color="white").save(buf, format="PNG")
    png_bytes = buf.getvalue()

    pipeline_calls = []
    consultation_calls = []

    def fake_consult(context, question, mode, tenant_id=None):
        consultation_calls.append((context, question, mode, tenant_id))
        return f"[{mode}:{tenant_id}] {question}"

    fake_sector_logic = types.ModuleType("sector_logic")
    fake_sector_logic.generate_executive_ai_consultation = fake_consult

    def fake_generate_dossier_summary(dossier_image, country_scope, ui_lang, llm_complete_fn, max_words=350):
        pipeline_calls.append((country_scope, ui_lang, max_words))
        llm_reply = llm_complete_fn("Summarize this dossier")
        profile = types.SimpleNamespace(
            country=country_scope or "Nigeria",
            output_language=ui_lang,
            tesseract_lang="eng",
        )
        return "Sample OCR text", f"Executive summary -> {llm_reply}", profile

    uploaded_holder = {"file": FakeUploadedFile("dossier_v1.png", png_bytes)}
    click_holder = {"clicked": True}
    fake_st = _make_fake_streamlit(uploaded_holder, click_holder)
    render_panel = _load_render_panel(fake_st, fake_sector_logic, fake_generate_dossier_summary)

    def adapter(prompt: str) -> str:
        return fake_sector_logic.generate_executive_ai_consultation(
            "Directorate review node: Legal & Compliance",
            prompt,
            "summary",
            tenant_id="sgwvm-demo",
        )

    key_prefix = "sgwvm-demo_internal_dossier_summary_Legal_101"

    prev_st = sys.modules.get("streamlit")
    prev_sector = sys.modules.get("sector_logic")
    sys.modules["streamlit"] = fake_st
    sys.modules["sector_logic"] = fake_sector_logic
    try:
        render_panel(
            llm_complete_fn=adapter,
            country_scope="Nigeria",
            ui_lang="en",
            max_words=350,
            key_prefix=key_prefix,
        )
        assert len(pipeline_calls) == 1
        assert len(consultation_calls) == 1
        assert consultation_calls[0] == (
            "Directorate review node: Legal & Compliance",
            "Summarize this dossier",
            "summary",
            "sgwvm-demo",
        )
        assert any("Executive Summary" in m for m in fake_st.markdowns)

        click_holder["clicked"] = False
        render_panel(
            llm_complete_fn=adapter,
            country_scope="Nigeria",
            ui_lang="en",
            max_words=350,
            key_prefix=key_prefix,
        )
        assert len(pipeline_calls) == 1
        assert any("Executive summary -> [summary:sgwvm-demo] Summarize this dossier" in m for m in fake_st.markdowns)

        uploaded_holder["file"] = FakeUploadedFile("dossier_v2.png", png_bytes + b"extra")
        fake_st.markdowns.clear()
        render_panel(
            llm_complete_fn=adapter,
            country_scope="Nigeria",
            ui_lang="en",
            max_words=350,
            key_prefix=key_prefix,
        )
        assert not any("Executive summary ->" in m for m in fake_st.markdowns)
    finally:
        if prev_st is None:
            sys.modules.pop("streamlit", None)
        else:
            sys.modules["streamlit"] = prev_st
        if prev_sector is None:
            sys.modules.pop("sector_logic", None)
        else:
            sys.modules["sector_logic"] = prev_sector


def test_nested_dossier_llm_complete_in_directorate_interface():
    consultation_calls = []

    def fake_consult(context, question, mode, tenant_id=None):
        consultation_calls.append((context, question, mode, tenant_id))
        return f"consulted:{mode}:{tenant_id}:{question}"

    fake_sector_logic = types.ModuleType("sector_logic")
    fake_sector_logic.generate_executive_ai_consultation = fake_consult

    nested_fn = _load_nested_dossier_llm_complete(
        directorate="Procurement & Due Diligence",
        tenant_slug="sgwvm-ng",
        fake_sector_logic=fake_sector_logic,
    )

    result = nested_fn("Provide an executive risk brief.")

    assert result == "consulted:summary:sgwvm-ng:Provide an executive risk brief."
    assert consultation_calls == [
        (
            "Directorate review node: Procurement & Due Diligence",
            "Provide an executive risk brief.",
            "summary",
            "sgwvm-ng",
        )
    ]
