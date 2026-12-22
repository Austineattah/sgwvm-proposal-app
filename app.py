def _get_help_text(field_key: str) -> str:
    from onboarding_guides import get_help_text

    return get_help_text(field_key)


def _render_active_guide_panel(*args, **kwargs):
    from onboarding_guides import render_active_guide_panel

    return render_active_guide_panel(*args, **kwargs)
import hashlib
import html
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import tempfile
import textwrap
import time
import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parseaddr
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import streamlit as st


def _handle_primary_workspace_change() -> None:
    """Unconditional module-level callback for primary workspace navigation."""
    if not _guard_session_interaction():
        return
    selected_workspace = st.session_state.get(
        "_primary_workspace_selection",
        "Developer Console",
    )
    if selected_workspace not in {"Onboarding Portal", "Developer Console"}:
        logging.error(
            "The primary workspace selector returned an unsupported value: %r.",
            selected_workspace,
        )
        return
    st.session_state["_primary_workspace"] = selected_workspace
    if selected_workspace == "Developer Console":
        st.query_params["mode"] = "dev"
    else:
        st.query_params.pop("mode", None)


from PIL import Image, UnidentifiedImageError

from streamlit.errors import StreamlitSecretNotFoundError

import database as db
try:
    from proposal_evaluation import evaluate_bid_integrity_package as _evaluate_bid_integrity_package
except ImportError:
    _evaluate_bid_integrity_package = None

from src.nexus_db_adapter import NexusDatabaseAdapter
from src.nexus_tenant_engine import NexusTenantLifecycleEngine
from src.tenant_banner import render_tenant_banner

try:
    from draft_manager import clear_draft as _dm_clear_draft, get_draft as _dm_get_draft, save_draft as _dm_save_draft
except Exception:
    def _dm_save_draft(*args, **kwargs): return False
    def _dm_get_draft(*args, **kwargs): return None
    def _dm_clear_draft(*args, **kwargs): return False

try:
    from persistence import (
        clear_working_state as _db_clear_working_state,
        load_working_state as _db_load_working_state,
        load_working_state_with_locale as _db_load_working_state_with_locale,
        save_working_state as _db_save_working_state,
    )
except Exception:
    def _db_save_working_state(*args, **kwargs): return False
    def _db_load_working_state(*args, **kwargs): return None
    def _db_load_working_state_with_locale(*args, **kwargs): return None
    def _db_clear_working_state(*args, **kwargs): return False

try:
    from session_resume import SessionResumeManager as _SessionResumeManager
except Exception:
    _SessionResumeManager = None

_PERSISTED_WORKSPACE_KEYS = (
    "_primary_workspace",
    "onboarded_tenant_id",
    "onboarded_tenant_slug",
    "onboarded_desk_slug",
    "onboarded_admin_slug",
    "current_client_id",
    "entity_type",
    "corp_name",
    "corp_email",
    "corp_phone",
    "corp_address",
    "sub_package",
    "admin_email",
    "custom_portal_heading",
    "active_country_code",
    "active_country_name",
    "active_currency_code",
    "active_language_code",
    "country_code",
    "currency_code",
    "language_code",
    "onboarding_submitted",
)


def _restore_client_working_environment() -> None:
    if st.session_state.get("_working_env_hydrated"):
        return
    st.session_state["_working_env_hydrated"] = True
    try:
        saved_ws_with_locale = _db_load_working_state_with_locale(
            "workspace::active_client"
        )
        saved_ws = (
            saved_ws_with_locale.get("state")
            if isinstance(saved_ws_with_locale, dict)
            else _db_load_working_state("workspace::active_client")
        )
        if isinstance(saved_ws, dict):
            for key in _PERSISTED_WORKSPACE_KEYS:
                if key in saved_ws and saved_ws[key] is not None and not st.session_state.get(key):
                    st.session_state[key] = saved_ws[key]
        if isinstance(saved_ws_with_locale, dict):
            _apply_locale_to_session(
                country_code=saved_ws_with_locale.get("country_code"),
                currency_code=saved_ws_with_locale.get("currency_code"),
                language_code=saved_ws_with_locale.get("language_code"),
                force=False,
            )
        if not st.session_state.get("onboarding_draft_payload"):
            saved_draft = _dm_get_draft("corporate_onboarding", scope_id="onboarding_portal")
            if isinstance(saved_draft, dict):
                st.session_state["onboarding_draft_payload"] = saved_draft
                st.session_state["_draft_last_saved"] = saved_draft.get("last_saved", "")
    except Exception as exc:
        logging.warning("Working environment restore skipped due to transient error: %s", exc)


def _current_session_locale() -> tuple[str, str, str]:
    cc = str(
        st.session_state.get("active_country_code")
        or st.session_state.get("country_code")
        or "NG"
    ).strip().upper() or "NG"
    cur = str(
        st.session_state.get("active_currency_code")
        or st.session_state.get("currency_code")
        or "NGN"
    ).strip().upper() or "NGN"
    lang = str(
        st.session_state.get("active_language_code")
        or st.session_state.get("language_code")
        or "en"
    ).strip().lower() or "en"
    return cc, cur, lang


def _persist_client_working_environment(draft_payload: dict | None = None) -> None:
    try:
        ws_snapshot = {
            key: st.session_state.get(key)
            for key in _PERSISTED_WORKSPACE_KEYS
            if st.session_state.get(key) is not None
        }
        if ws_snapshot:
            _cc, _cur, _lang = _current_session_locale()
            _db_save_working_state("workspace::active_client", ws_snapshot, scope_id="client_session", country_code=_cc, currency_code=_cur, language_code=_lang)
            slug = str(st.session_state.get("onboarded_tenant_slug") or "").strip()
            if slug:
                _cc, _cur, _lang = _current_session_locale()
                _db_save_working_state(f"workspace::{slug}", ws_snapshot, scope_id=slug, country_code=_cc, currency_code=_cur, language_code=_lang)
        if isinstance(draft_payload, dict):
            has_content = any(
                str(draft_payload.get(f) or "").strip()
                for f in ("org", "email", "phone", "address", "admin_email")
            )
            if has_content:
                _dm_save_draft("corporate_onboarding", dict(draft_payload), scope_id="onboarding_portal")
                _cc, _cur, _lang = _current_session_locale()
                _db_save_working_state("draft::corporate_onboarding", dict(draft_payload), scope_id="onboarding_portal", country_code=_cc, currency_code=_cur, language_code=_lang)
                st.session_state["_draft_last_saved"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    except Exception as exc:
        logging.warning("Auto-save kept changes in session state during transient error: %s", exc)


_PORTAL_LABELS = {
    "internal_title": (
        "Internal Directorate Access",
        "Accès interne de la direction",
        "الوصول الداخلي للإدارة",
    ),
    "desk_operator_terminal": (
        "Desk Operator Terminal",
        "Terminal de l’agent d’accueil",
        "محطة موظف الاستقبال",
    ),
    "tenant_admin_control": (
        "Tenant Admin Control",
        "Contrôle administratif du locataire",
        "لوحة مسؤول المؤسسة",
    ),
    "language": ("Language", "Langue", "اللغة"),
    "internal_staff": (
        "Desk Operations · Staff",
        "Opérations d’accueil · Personnel",
        "عمليات مكتب الاستقبال · الموظفون",
    ),
    "executive_management": (
        "Executive Management",
        "Gestion exécutive",
        "الإدارة التنفيذية",
    ),
    "committee_workspace": (
        "Committee Workspace",
        "Espace de travail du comité",
        "مساحة عمل اللجنة",
    ),
    "support_feedback_gateway": (
        "Support & Feedback Gateway",
        "Portail d’assistance et de commentaires",
        "بوابة الدعم والملاحظات",
    ),
    "payment_gateway": (
        "Payment Gateway",
        "Passerelle de paiement",
        "بوابة الدفع",
    ),
    "dfa_reconciliation": (
        "DFA Reconciliation",
        "Rapprochement DFA",
        "مطابقة DFA",
    ),
    "tender_publishing": (
        "Tender Publishing",
        "Publication des appels d’offres",
        "نشر المناقصات",
    ),
    "committee_provisioning": (
        "Committee Provisioning",
        "Configuration du comité",
        "إعداد اللجنة",
    ),
    "apex_proposal_hub": (
        "Apex Proposal Hub",
        "Centre des propositions Apex",
        "مركز مقترحات Apex",
    ),
    "payment_history": (
        "?? Payment History",
        "?? Historique des paiements",
        "?? سجل المدفوعات",
    ),
    "tenant_scoped_ai_query": (
        "Tenant-Scoped AI Query",
        "Requête IA propre au locataire",
        "استعلام ذكاء اصطناعي خاص بالمؤسسة",
    ),
    "support_feedback": (
        "Support & Feedback",
        "Assistance et commentaires",
        "الدعم والملاحظات",
    ),
}


def _resolve_country_language(
    country_code: Any = None,
    country_name: Any = None,
    fallback_lang: Any = "en",
) -> str:
    from src import i18n_staging

    resolver = getattr(i18n_staging, "resolve_language_for_country", None)
    if callable(resolver):
        return str(
            resolver(
                country_code=country_code,
                country_name=country_name,
                fallback_lang=fallback_lang,
            )
        )

    code = str(country_code or "").strip().upper()
    name = str(country_name or "").strip().lower()
    country_defaults = {
        "NG": "en",
        "GH": "en",
        "KE": "en",
        "ZA": "en",
        "US": "en",
        "GB": "en",
        "FR": "fr",
        "SN": "fr",
        "CI": "fr",
        "SA": "ar",
        "AE": "ar",
        "EG": "ar",
    }
    candidate = country_defaults.get(code)
    if candidate is None and name:
        if any(k in name for k in ("france", "senegal", "cote d", "ivory coast")):
            candidate = "fr"
        elif any(k in name for k in ("saudi", "emirates", "egypt", "arab")):
            candidate = "ar"
    if candidate is None:
        candidate = fallback_lang or "en"
    normalizer = getattr(i18n_staging, "normalize_language_code", None)
    if callable(normalizer):
        return str(normalizer(candidate))
    cleaned = str(candidate or "en").strip().lower()
    return cleaned if cleaned else "en"


def _apply_locale_to_session(
    country_code: Any = None,
    currency_code: Any = None,
    language_code: Any = None,
    country_name: Any = None,
    force: bool = True,
    pending_country_selection: bool = False,
) -> str:
    country = str(country_code or "").strip().upper()
    currency = str(currency_code or "").strip().upper()
    if country and (force or not st.session_state.get("active_country_code")):
        st.session_state["active_country_code"] = country
        st.session_state["country_code"] = country
    clean_country_name = str(country_name or "").strip()
    if clean_country_name and (
        force or not st.session_state.get("active_country_name")
    ):
        st.session_state["active_country_name"] = clean_country_name
    if currency and (force or not st.session_state.get("active_currency_code")):
        st.session_state["active_currency_code"] = currency
        st.session_state["currency_code"] = currency
    fallback_language = (
        language_code
        or st.session_state.get("active_language_code")
        or st.session_state.get("language_code")
        or "en"
    )
    resolved_language = _resolve_country_language(
        country_code=country or st.session_state.get("active_country_code"),
        country_name=country_name or st.session_state.get("active_country_name"),
        fallback_lang=fallback_language,
    )
    if language_code or country or country_name:
        if force or not st.session_state.get("active_language_code"):
            st.session_state["active_language_code"] = resolved_language
            st.session_state["language_code"] = resolved_language
    if country and pending_country_selection:
        st.session_state["_pending_onboarding_country_code"] = country
    return resolved_language


def _restore_client_locale() -> None:
    if st.session_state.get("_locale_env_hydrated"):
        return
    if (
        st.session_state.get("active_country_code")
        and st.session_state.get("active_language_code")
    ):
        st.session_state["_locale_env_hydrated"] = True
        return
    st.session_state["_locale_env_hydrated"] = True
    try:
        saved_locale = _db_load_working_state_with_locale(
            "workspace::active_client"
        )
        if not isinstance(saved_locale, dict):
            return
        saved_state = saved_locale.get("state")
        if not isinstance(saved_state, dict):
            saved_state = {}
        _apply_locale_to_session(
            country_code=(
                saved_locale.get("country_code")
                or saved_state.get("active_country_code")
                or saved_state.get("country_code")
            ),
            currency_code=(
                saved_locale.get("currency_code")
                or saved_state.get("active_currency_code")
                or saved_state.get("currency_code")
            ),
            language_code=(
                saved_locale.get("language_code")
                or saved_state.get("active_language_code")
                or saved_state.get("language_code")
            ),
            country_name=saved_state.get("active_country_name"),
            force=False,
        )
    except Exception as exc:
        logging.warning("Locale restore skipped due to transient error: %s", exc)


def _portal_ui_language(language: Any) -> str:
    from src.i18n_staging import normalize_language_code

    normalized = normalize_language_code(language)
    return normalized if normalized in {"en", "fr", "ar"} else "en"


def _portal_language(
    tenant: Mapping[str, Any],
    tenant_slug: str,
    allow_manual_override: bool = False,
) -> str:
    from src.i18n_staging import normalize_language_code

    if allow_manual_override:
        manual_language = st.session_state.get(
            _tenant_key(tenant_slug, "internal", "language_override")
        )
        if manual_language:
            return normalize_language_code(manual_language)
    country_code = (
        tenant.get("country_code")
        or tenant.get("registered_country_code")
        or st.session_state.get("active_country_code")
        or st.session_state.get("country_code")
    )
    country_name = (
        tenant.get("country_name")
        or tenant.get("registered_country")
        or st.session_state.get("active_country_name")
    )
    fallback_language = (
        tenant.get("language_code")
        or st.session_state.get("active_language_code")
        or st.session_state.get("language_code")
        or "en"
    )
    return _resolve_country_language(
        country_code=country_code,
        country_name=country_name,
        fallback_lang=fallback_language,
    )


def _portal_label(label_key: str, language: Any) -> str:
    labels = _PORTAL_LABELS.get(label_key)
    if labels is None:
        return label_key
    label_index = {"en": 0, "fr": 1, "ar": 2}[_portal_ui_language(language)]
    return labels[label_index]


def _render_tab_help_row(tab_keys: tuple[str, ...], language: Any) -> None:
    from onboarding_guides import get_tab_help_text

    ui_language = _portal_ui_language(language)
    help_items = []
    for tab_key in tab_keys:
        label = _portal_label(tab_key, ui_language)
        help_text = get_tab_help_text(tab_key, ui_language)
        if help_text:
            tooltip = html.escape(f"{label}: {help_text}", quote=True)
            help_items.append(
                f'<span class="nv-tab-help" title="{tooltip}" '
                f'aria-label="{tooltip}" role="img">?</span>'
            )
    if help_items:
        direction = "rtl" if ui_language == "ar" else "ltr"
        st.markdown(
            "<style>"
            ".nv-tab-help-row{display:flex;flex-wrap:wrap;gap:.45rem;"
            "margin:.15rem 0 .45rem;}"
            ".nv-tab-help{display:inline-flex;align-items:center;"
            "justify-content:center;width:1.35rem;height:1.35rem;"
            "border:1px solid rgba(125,211,252,.65);border-radius:50%;"
            "color:#7dd3fc;font-weight:700;cursor:help;}"
            "</style>"
            f'<div class="nv-tab-help-row" dir="{direction}">'
            f'{"".join(help_items)}</div>',
            unsafe_allow_html=True,
        )


def _apply_portal_direction(language: Any) -> None:
    if _portal_ui_language(language) != "ar":
        return
    st.markdown(
        '<div dir="rtl" class="nv-portal-rtl-marker" aria-hidden="true"></div>'
        "<style>"
        '[data-testid="stMain"] [data-testid="stMainBlockContainer"]'
        "{direction:rtl;text-align:right;}"
        '[data-testid="stMain"] [data-testid="stTabs"]{direction:rtl;}'
        '[data-testid="stMain"] [data-testid="stTextInput"] input,'
        '[data-testid="stMain"] [data-testid="stTextArea"] textarea'
        "{direction:rtl;text-align:right;}"
        "</style>",
        unsafe_allow_html=True,
    )


def _handle_internal_language_change(
    tenant_slug: str,
    country_code: Any = None,
    currency_code: Any = None,
) -> None:
    language = str(
        st.session_state.get(
            _tenant_key(tenant_slug, "internal", "language_override")
        )
        or "en"
    )
    if language not in {"en", "fr", "ar"}:
        return
    st.session_state["active_language_code"] = language
    st.session_state["language_code"] = language
    if country_code:
        st.session_state["active_country_code"] = str(country_code).strip().upper()
        st.session_state["country_code"] = str(country_code).strip().upper()
    if currency_code:
        st.session_state["active_currency_code"] = str(currency_code).strip().upper()
        st.session_state["currency_code"] = str(currency_code).strip().upper()
    _persist_client_working_environment()


try:
    from src.committee_auth import CommitteeTokenManager
except ImportError as exc:
    CommitteeTokenManager = None
    _COMMITTEE_AUTH_IMPORT_ERROR: ImportError | None = exc
else:
    _COMMITTEE_AUTH_IMPORT_ERROR = None

_render_seminar_training_suite = None
_render_tenant_feedback_tab = None
_DEVELOPER_UI_IMPORT_ERROR: ImportError | None = None
_developer_ui_loaded = False


def _load_developer_ui() -> None:
    global _render_seminar_training_suite, _render_tenant_feedback_tab
    global _DEVELOPER_UI_IMPORT_ERROR, _developer_ui_loaded
    if _developer_ui_loaded:
        return
    try:
        from src.developer_console import (
            render_seminar_training_suite,
            render_tenant_feedback_tab,
        )
    except ImportError as exc:
        _DEVELOPER_UI_IMPORT_ERROR = exc
    else:
        _render_seminar_training_suite = render_seminar_training_suite
        _render_tenant_feedback_tab = render_tenant_feedback_tab
    _developer_ui_loaded = True

NEXUSVAULT_EXECUTIVE_KB = {}
render_executive_document = None
_DEVELOPER_KB_IMPORT_ERROR: ImportError | None = None
_developer_kb_loaded = False


def _load_developer_kb() -> None:
    global NEXUSVAULT_EXECUTIVE_KB, render_executive_document
    global _DEVELOPER_KB_IMPORT_ERROR, _developer_kb_loaded
    if _developer_kb_loaded:
        return
    try:
        from src.developer_kb import NEXUSVAULT_EXECUTIVE_KB
        from src.kb_presentation import render_executive_document
    except ImportError as exc:
        NEXUSVAULT_EXECUTIVE_KB = {}
        render_executive_document = None
        _DEVELOPER_KB_IMPORT_ERROR = exc
    else:
        _DEVELOPER_KB_IMPORT_ERROR = None
    _developer_kb_loaded = True


render_executive_presentation_deck = None
_EXECUTIVE_DECK_IMPORT_ERROR: ImportError | None = None
_executive_deck_loaded = False


def _load_executive_deck() -> None:
    global render_executive_presentation_deck, _EXECUTIVE_DECK_IMPORT_ERROR
    global _executive_deck_loaded
    if _executive_deck_loaded:
        return
    try:
        from src.executive_deck import render_executive_presentation_deck as render
    except ImportError as exc:
        _EXECUTIVE_DECK_IMPORT_ERROR = exc
    else:
        render_executive_presentation_deck = render
    _executive_deck_loaded = True

try:
    from src.nexus_db_adapter import match_knowledge_base as _match_knowledge_base
except ImportError as exc:
    _match_knowledge_base = None
    _SUPPORT_KB_IMPORT_ERROR: ImportError | None = exc
else:
    _SUPPORT_KB_IMPORT_ERROR = None

_PostgreSQLSupportError = None
NexusAgenticSupportEngine = None
SovereignKnowledgeBase = None
SupportTier = None
UserContext = None
_AI_SUPPORT_IMPORT_ERROR: ImportError | None = None
_ai_support_loaded = False


def _load_ai_support() -> None:
    global _PostgreSQLSupportError, NexusAgenticSupportEngine, SovereignKnowledgeBase
    global SupportTier, UserContext, _AI_SUPPORT_IMPORT_ERROR, _ai_support_loaded
    if _ai_support_loaded:
        return
    try:
        from psycopg2 import Error
        from src.nexus_ai_support import (
            NexusAgenticSupportEngine as engine_class,
            SovereignKnowledgeBase as knowledge_base_class,
            SupportTier as support_tier,
            UserContext as user_context,
        )
    except ImportError as exc:
        _AI_SUPPORT_IMPORT_ERROR = exc
    else:
        _PostgreSQLSupportError = Error
        NexusAgenticSupportEngine = engine_class
        SovereignKnowledgeBase = knowledge_base_class
        SupportTier = support_tier
        UserContext = user_context
    _ai_support_loaded = True

_render_tenant_support_panel = None
_TENANT_SUPPORT_IMPORT_ERROR: ImportError | None = None
_tenant_support_loaded = False


def _load_tenant_support_panel() -> None:
    global _render_tenant_support_panel, _TENANT_SUPPORT_IMPORT_ERROR
    global _tenant_support_loaded
    if _tenant_support_loaded:
        return
    try:
        from src.tenant_support_panel import render_client_tenant_support_panel
    except ImportError as exc:
        _TENANT_SUPPORT_IMPORT_ERROR = exc
    else:
        _render_tenant_support_panel = render_client_tenant_support_panel
    _tenant_support_loaded = True


_render_developer_master_console = None
_MASTER_CONSOLE_IMPORT_ERROR: ImportError | None = None
_master_console_loaded = False


def _load_master_console() -> None:
    global _render_developer_master_console, _MASTER_CONSOLE_IMPORT_ERROR
    global _master_console_loaded
    if _master_console_loaded:
        return
    try:
        from developer_console import render_developer_master_console
    except ImportError as exc:
        _MASTER_CONSOLE_IMPORT_ERROR = exc
    else:
        _render_developer_master_console = render_developer_master_console
    _master_console_loaded = True


render_report_export_widget = None
_REPORT_EXPORTER_IMPORT_ERROR: ImportError | None = None
_report_exporter_loaded = False


def _load_report_exporter() -> None:
    global render_report_export_widget, _REPORT_EXPORTER_IMPORT_ERROR
    global _report_exporter_loaded
    if _report_exporter_loaded:
        return
    try:
        from src.nexus_report_exporter import render_report_export_widget as render
    except ImportError as exc:
        _REPORT_EXPORTER_IMPORT_ERROR = exc
    else:
        render_report_export_widget = render
    _report_exporter_loaded = True


render_pdf_export_widget = None
_PDF_EXPORTER_IMPORT_ERROR: ImportError | None = None
_pdf_exporter_loaded = False


def _load_pdf_exporter() -> None:
    global render_pdf_export_widget, _PDF_EXPORTER_IMPORT_ERROR, _pdf_exporter_loaded
    if _pdf_exporter_loaded:
        return
    try:
        from src.nexus_pdf_exporter import render_pdf_export_widget as render
    except ImportError as exc:
        _PDF_EXPORTER_IMPORT_ERROR = exc
    else:
        render_pdf_export_widget = render
    _pdf_exporter_loaded = True

PRODUCTION_BASE_URL = "https://nexusvault-proposal-enterprise-connect.streamlit.app"


def inject_production_security_css() -> None:
    """Hide Streamlit chrome and source controls from the public portal UI."""
    isolated_portals = {"vendor", "internal", "frontdesk", "registry", "admin"}
    portal = st.query_params.get("portal")
    hide_sidebar_navigation = (
        isinstance(portal, str) and portal.strip().lower() in isolated_portals
    )
    selectors = [
        'header[data-testid="stHeader"]',
        'div[data-testid="stToolbar"]',
        'div[data-testid="stStatusWidget"]',
        "#MainMenu",
        "footer",
        ".viewerBadge_container__16g8m",
        'button[title="View app source"]',
    ]
    if hide_sidebar_navigation:
        selectors.append('div[data-testid="stSidebarNav"]')
    selector_list = ",\n".join(selectors)
    st.markdown(
        f"""
        <style>
        {selector_list} {{
            display: none !important;
            visibility: hidden !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


def inject_sovereign_workspace_css() -> None:
    """Apply a shared dark surface to the onboarding and developer workspaces."""
    st.markdown(
        """
        <style>
        .stApp {
            background: linear-gradient(135deg, #0f172a, #1e1b4b);
            color: #f8fafc;
        }
        div[data-testid="stForm"],
        div[data-testid="stExpander"],
        div[data-testid="stMetric"],
        .onboarding-title-banner {
            background: rgba(15, 23, 42, 0.85);
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            border: 1px solid rgba(56, 189, 248, 0.2);
            border-radius: 12px;
        }
        div[data-testid="stMetric"] {
            padding: 1rem;
        }
        div[data-testid="stMetric"],
        div[data-testid="stButton"] > button,
        div[data-testid="stFormSubmitButton"] > button,
        table tbody tr {
            transition: all 0.2s cubic-bezier(0.4, 0, 0.2, 1);
        }
        div[data-testid="stMetric"]:hover,
        div[data-testid="stButton"] > button:hover,
        div[data-testid="stFormSubmitButton"] > button:hover {
            border-color: #2563eb;
            box-shadow: 0 4px 16px rgba(37, 99, 235, 0.25);
        }
        table tbody tr:hover {
            background: rgba(37, 99, 235, 0.2);
        }
        div[data-testid="stMetricLabel"],
        div[data-testid="stMetricValue"],
        div[data-testid="stExpander"] summary,
        div[data-testid="stForm"] label {
            color: #f8fafc;
        }
        .section-hdr, .onboarding-title-banner h2,
        div[data-testid="stBadge"] {
            color: #38bdf8;
        }
        @media (prefers-reduced-motion: reduce) {
            div[data-testid="stMetric"],
            div[data-testid="stButton"] > button,
            div[data-testid="stFormSubmitButton"] > button,
            table tbody tr {
                transition: none;
            }
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


st.set_page_config(
    page_title="NEXUSVAULT Sovereign Enterprise Portal",
    page_icon="🛡️",
    layout="wide",
    initial_sidebar_state="expanded",
)
inject_production_security_css()


def _tenant_portal_url(
    portal: str,
    tenant_slug: str,
    intake_type: str | None = None,
) -> str:
    params = {"portal": portal, "tenant": tenant_slug}
    if intake_type is not None:
        params["type"] = intake_type
    return f"{PRODUCTION_BASE_URL}/?{urlencode(params)}"


_DEPARTMENTAL_SECTORS = (
    "Food / Consumables",
    "Engineering / Infrastructure",
    "Private Security",
    "IT & Software",
    "Other / Not specified",
)
_SECTOR_COMPLIANCE_CHECKS = {
    "NAFDAC": "Food / Consumables",
    "COREN": "Engineering / Infrastructure",
    "NSCDC": "Private Security",
    "NITDA": "IT & Software",
}

_query_params = st.query_params
_raw_portal = _query_params.get("portal")
_raw_tenant = _query_params.get("tenant")
_raw_intake_type = _query_params.get("type")
_LEGACY_ROUTING_KEYS = {"mode", "slug", "client", "view", "t"}
_TENANT_SLUG_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,62}\Z")
_ALLOWED_INTERNAL_ROLES = {
    "admin",
    "tenant_admin",
    "directorate_staff",
    "committee_member",
    "front_desk",
}
_TENANT_SESSION_PREFIX = "tenant:"
_TENANT_ACCESS_KEY_NAMES = {
    "staff": "NEXUSVAULT_TENANT_STAFF_ACCESS_KEY",
    "executive": "NEXUSVAULT_TENANT_EXEC_ACCESS_KEY",
}
_LEGACY_TENANT_SESSION_KEYS = {
    "active_tenant_slug",
    "verified_qr_pass",
    "vendor_email",
    "tracking_id",
    "payment_verified",
    "tender_submitted",
    "is_admin_authenticated",
    "admin_authenticated",
    "staff_authenticated",
}
_TENANT_SCOPED_AUTH_KEYS = {
    "tenant_staff_auth",
    "tenant_staff_auth_slug",
    "tenant_exec_auth",
    "tenant_exec_auth_slug",
    "committee_authenticated",
    "committee_payload",
}
_IDLE_SESSION_TIMEOUT_SECONDS = 15 * 60
_SESSION_ACTIVITY_KEY = "last_activity"
_SECURITY_SESSION_ID_KEY = "security_session_id"
_SESSION_EXPIRY_NOTICE = (
    "Session expired due to 15 minutes of inactivity. Re-authentication required."
)


def _security_session_identifier() -> str:
    session_id = st.session_state.get(_SECURITY_SESSION_ID_KEY)
    if not isinstance(session_id, str) or not session_id:
        session_id = uuid.uuid4().hex
        st.session_state[_SECURITY_SESSION_ID_KEY] = session_id
    return f"session:{session_id}"


def _authenticated_actor_context() -> tuple[str, str] | None:
    if _refresh_dev_session_auth():
        return "platform", "platform_admin"

    for key in list(st.session_state.keys()):
        if not isinstance(key, str) or not key.endswith(":identity"):
            continue
        identity = st.session_state.get(key)
        if not isinstance(identity, Mapping):
            continue
        tenant_slug = identity.get("tenant_slug")
        role = identity.get("user_role") or identity.get("role")
        if not isinstance(role, str):
            surface = key.split(":")[-2] if ":" in key else ""
            role = {
                "committee": "committee_member",
                "front_desk": "front_desk",
                "admin": "admin",
            }.get(surface)
        if isinstance(tenant_slug, str) and isinstance(role, str):
            return tenant_slug, role

    tenant_slug = st.session_state.get("tenant_exec_auth_slug")
    if st.session_state.get("tenant_exec_auth") is True and isinstance(
        tenant_slug, str
    ):
        return tenant_slug, "executive"
    tenant_slug = st.session_state.get("tenant_staff_auth_slug")
    if st.session_state.get("tenant_staff_auth") is True and isinstance(
        tenant_slug, str
    ):
        return tenant_slug, "staff"
    return None


def _expire_idle_session(now: float | None = None) -> bool:
    current_time = time.time() if now is None else now
    last_activity = st.session_state.get(
        _SESSION_ACTIVITY_KEY, st.session_state.get("last_activity_timestamp")
    )
    if not isinstance(last_activity, (int, float)):
        return False
    if current_time - float(last_activity) <= _IDLE_SESSION_TIMEOUT_SECONDS:
        return False

    actor = _authenticated_actor_context()
    session_id = _security_session_identifier()
    if actor is not None:
        tenant_slug, role = actor
        try:
            db.log_security_audit_event(
                tenant_slug,
                role,
                "SESSION_EXPIRED",
                {"reason": "idle_timeout"},
                session_id,
            )
        except Exception:
            logging.exception("Could not record an idle session expiration.")

    for key in list(st.session_state.keys()):
        del st.session_state[key]
    st.session_state[_SESSION_ACTIVITY_KEY] = current_time
    st.session_state[_SECURITY_SESSION_ID_KEY] = uuid.uuid4().hex
    st.session_state["session_expired_msg"] = _SESSION_EXPIRY_NOTICE
    return True


def _guard_session_interaction() -> bool:
    return not _expire_idle_session()


def _touch_session_activity() -> bool:
    now = time.time()
    expired = _expire_idle_session(now)
    st.session_state[_SESSION_ACTIVITY_KEY] = now
    _security_session_identifier()
    return expired




_TENANT_SEIZURE_INTERVAL_SEC = 5.0
_TENANT_SEIZURE_LAST_CHECK_KEY = "_tenant_seizure_last_check_ts"
_TENANT_SEIZURE_LOCKED_SLUG_KEY = "_tenant_seizure_locked_slug"


def _clear_deactivated_tenant_session(tenant_slug: str) -> None:
    for key in list(st.session_state.keys()):
        if (
            isinstance(key, str) and key.startswith(_TENANT_SESSION_PREFIX)
        ) or key in _LEGACY_TENANT_SESSION_KEYS | _TENANT_SCOPED_AUTH_KEYS:
            del st.session_state[key]
    st.session_state.pop("_active_tenant_slug", None)
    st.session_state.pop("_active_tenant_portal", None)
    st.session_state.pop("tenant_slug", None)
    st.session_state[_TENANT_SEIZURE_LOCKED_SLUG_KEY] = tenant_slug


def _enforce_five_second_tenant_seizure(force: bool = False) -> bool:
    active_slug = str(
        st.session_state.get("_active_tenant_slug")
        or st.session_state.get("tenant_slug")
        or ""
    ).strip().lower()
    if not active_slug:
        return False
    now_mono = time.monotonic()
    last_check = float(st.session_state.get(_TENANT_SEIZURE_LAST_CHECK_KEY) or 0.0)
    if not force and (now_mono - last_check) < _TENANT_SEIZURE_INTERVAL_SEC:
        return False
    st.session_state[_TENANT_SEIZURE_LAST_CHECK_KEY] = now_mono
    if not db.is_tenant_active(active_slug):
        _clear_deactivated_tenant_session(active_slug)
        return True
    return False
def _session_idle_timeout_monitor() -> None:
    if _expire_idle_session():
        st.rerun()
    if _enforce_five_second_tenant_seizure():
        st.rerun()


_SESSION_EXPIRED_THIS_RUN = _touch_session_activity()
if _SESSION_EXPIRED_THIS_RUN:
    st.rerun()
if _enforce_five_second_tenant_seizure():
    st.rerun()
if not hasattr(st, "fragment"):
    st.error("Session security requires Streamlit 1.37 or newer.")
    st.stop()
st.fragment(run_every="1s")(_session_idle_timeout_monitor)()


def _single_query_value(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        if len(value) != 1:
            raise ValueError(f"Query parameter {name!r} must appear only once.")
        value = value[0]
    if not isinstance(value, str):
        raise ValueError(f"Query parameter {name!r} must be text.")
    normalized = value.strip()
    return normalized or None


def _parse_route() -> tuple[str, str | None, str | None]:
    live_qp = st.query_params
    if _LEGACY_ROUTING_KEYS.intersection(live_qp.keys()):
        raise ValueError(
            "Legacy routing parameters are not supported. Use the canonical portal URL."
        )

    portal = _single_query_value(live_qp.get("portal"), "portal")
    tenant_slug = _single_query_value(live_qp.get("tenant"), "tenant")
    intake_type = _single_query_value(live_qp.get("type"), "type")

    if portal is None and tenant_slug is None and intake_type is None:
        return "home", None, None
    if portal is None:
        raise ValueError("A portal parameter is required.")

    portal = portal.lower()
    if portal == "vendor":
        if tenant_slug is None:
            raise ValueError("Vendor links must include portal=vendor and tenant.")
        if intake_type is not None:
            intake_type = intake_type.lower()
            if intake_type not in {"solicited", "unsolicited"}:
                raise ValueError("Vendor type must be solicited or unsolicited.")
    elif portal in {"internal", "frontdesk", "registry", "admin"}:
        if tenant_slug is None:
            raise ValueError("Tenant portal links must include a tenant.")
        if intake_type is not None:
            raise ValueError("Tenant portals do not accept a vendor type.")
    else:
        raise ValueError(
            "Unsupported portal. Use portal=vendor, internal, frontdesk, registry, or admin."
        )

    tenant_slug = tenant_slug.lower()
    if not _TENANT_SLUG_PATTERN.fullmatch(tenant_slug):
        raise ValueError("The tenant identifier is invalid.")

    return portal, tenant_slug, intake_type


def _tenant_key(tenant_slug: str, surface: str, name: str) -> str:
    return f"{_TENANT_SESSION_PREFIX}{tenant_slug}:{surface}:{name}"


def _sync_tenant_session(
    tenant_slug: str | None,
    portal: str | None,
) -> None:
    previous_slug = st.session_state.get("_active_tenant_slug")
    previous_portal = st.session_state.get("_active_tenant_portal")
    has_active_tenant = "_active_tenant_slug" in st.session_state
    if has_active_tenant and previous_slug == tenant_slug and previous_portal == portal:
        for key in _LEGACY_TENANT_SESSION_KEYS:
            st.session_state.pop(key, None)
        return

    for key in list(st.session_state.keys()):
        if (
            isinstance(key, str) and key.startswith(_TENANT_SESSION_PREFIX)
        ) or key in _LEGACY_TENANT_SESSION_KEYS | _TENANT_SCOPED_AUTH_KEYS:
            del st.session_state[key]

    st.session_state["_active_tenant_slug"] = tenant_slug
    st.session_state["_active_tenant_portal"] = portal


def _configured_staff_users() -> dict[str, Any]:
    raw_users = os.environ.get("NEXUSVAULT_STAFF_USERS_JSON")
    if raw_users:
        try:
            users = json.loads(raw_users)
        except json.JSONDecodeError:
            logging.exception("NEXUSVAULT_STAFF_USERS_JSON is not valid JSON.")
            return {}
    else:
        try:
            users = st.secrets.get("NEXUSVAULT_STAFF_USERS", {})
        except (KeyError, StreamlitSecretNotFoundError):
            return {}

    if not isinstance(users, Mapping):
        logging.error("Configured staff users must be a mapping.")
        return {}
    resolved = dict(users)
    if resolved:
        return resolved
    try:
        db.init_db()
        with db.get_connection() as conn:
            cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(tenant_role_gates)").fetchall()}
            if {"tenant_slug", "role_key", "password_hash"}.issubset(cols):
                revoked_expr = "COALESCE(developer_access_revoked, 0)" if "developer_access_revoked" in cols else "0"
                rows = conn.execute(
                    f"SELECT tenant_slug, role_key, password_hash FROM tenant_role_gates "
                    f"WHERE {revoked_expr} = 0 AND password_hash LIKE 'pbkdf2_sha256$%'"
                ).fetchall()
                for row in rows:
                    rec = dict(row) if not isinstance(row, (tuple, list)) else {
                        "tenant_slug": row[0], "role_key": row[1], "password_hash": row[2]
                    }
                    slug = str(rec.get("tenant_slug") or "").strip().lower()
                    rk = str(rec.get("role_key") or "").strip().lower()
                    pwh = str(rec.get("password_hash") or "").strip()
                    role = "front_desk" if rk in {"front_desk", "desk_operator", "desk", "registry"} else ("admin" if rk in {"admin", "master_admin"} else "")
                    if slug and role and pwh:
                        key = f"{slug}_{role if role == 'admin' else 'desk'}"
                        resolved.setdefault(
                            key,
                            {
                                "tenant_slug": slug,
                                "role": role,
                                "password_hash": pwh,
                                "directorate": "Registry / Front Desk" if role == "front_desk" else "Master Admin",
                            },
                        )
    except Exception:
        logging.exception("DB fallback for _configured_staff_users failed.")
    return resolved


def _configured_developer_password() -> str | None:
    password = os.environ.get("NEXUSVAULT_DEVELOPER_GRANT_PASSWORD")
    if isinstance(password, str) and password.strip():
        return password.strip()
    try:
        password = st.secrets.get("NEXUSVAULT_DEVELOPER_GRANT_PASSWORD")
    except (KeyError, StreamlitSecretNotFoundError):
        return ""
    return password.strip() if isinstance(password, str) and password.strip() else ""


def _handle_developer_login() -> None:
    if not _guard_session_interaction():
        return
    stage = st.session_state.get("dev_auth_stage", "password")
    username = str(st.session_state.get("dev_username_input", "platform_dev")).strip() or "platform_dev"
    if stage == "mfa":
        code_val = str(st.session_state.get("dev_mfa_code_input", "")).strip()
        st.session_state["dev_mfa_code_input"] = ""
        rec = db.get_dev_auth_record(username)
        if not rec:
            st.session_state["dev_login_feedback"] = "invalid"
            return
        lu = rec.get("locked_until")
        if lu and float(lu) > time.time():
            st.session_state["dev_login_feedback"] = "locked"
            return
        verified = False
        cid = st.session_state.get("dev_mfa_challenge_id")
        if cid and db.verify_dev_challenge(str(cid), rec["dev_id"], code_val):
            verified = True
        elif db.consume_dev_recovery_code(rec["dev_id"], code_val):
            verified = True
        elif int(rec.get("totp_enabled") or 0) == 1 and db.verify_and_consume_dev_totp(rec["dev_id"], str(rec.get("totp_secret_encrypted") or ""), code_val):
            verified = True
        if verified:
            st.session_state["dev_authenticated"] = True
            st.session_state["dev_auth_user"] = username
            st.session_state["dev_auth_expires_at"] = time.time() + _DEV_SESSION_TTL_SECONDS
            st.session_state.pop("dev_auth_stage", None)
            st.session_state.pop("dev_mfa_challenge_id", None)
            st.session_state["dev_login_feedback"] = "success"
            db.log_dev_audit(rec["dev_id"], "MFA_SUCCESS", username)
        else:
            st.session_state["dev_login_feedback"] = _record_dev_auth_failure(username, "mfa_failed")
        return
    submitted_password = str(st.session_state.get("dev_password_input", "")).strip()
    st.session_state["dev_password_input"] = ""
    configured_password = _configured_developer_password()
    rec = db.get_dev_auth_record(username)
    if rec and rec.get("locked_until") and float(rec["locked_until"]) > time.time():
        st.session_state["dev_login_feedback"] = "locked"
        return
    pw_ok = bool(submitted_password and configured_password) and hmac.compare_digest(submitted_password.encode("utf-8"), configured_password.encode("utf-8"))
    if rec and str(rec.get("secret_hash") or "").startswith("pbkdf2_sha256$"):
        pw_ok = pw_ok and db._verify_role_gate_password(submitted_password, rec["secret_hash"])
    try:
        db.log_security_audit_event("platform", "platform_admin", "LOGIN_SUCCESS" if pw_ok else "LOGIN_FAILED", {"authentication_method": "developer_password_step1", "username": username}, _security_session_identifier())
    except Exception:
        logging.exception("Could not record a developer login attempt.")
        st.session_state.pop("dev_authenticated", None)
        st.session_state["dev_login_feedback"] = "audit_error"
        return
    if pw_ok:
        if rec and int(rec.get("totp_enabled") or 0) == 1:
            st.session_state["dev_auth_stage"] = "mfa"
            st.session_state["dev_auth_user"] = username
            st.session_state["dev_login_feedback"] = "mfa_required"
        else:
            st.session_state["dev_authenticated"] = True
            st.session_state["dev_auth_user"] = username
            st.session_state["dev_auth_expires_at"] = time.time() + _DEV_SESSION_TTL_SECONDS
            st.session_state["dev_login_feedback"] = "success"
            db.log_dev_audit((rec or {}).get("dev_id"), "PASSWORD_LOGIN_SUCCESS", username)
    else:
        st.session_state.pop("dev_authenticated", None)
        st.session_state["dev_login_feedback"] = _record_dev_auth_failure(username, "password_failed")


_DEV_SESSION_TTL_SECONDS = 1800
_DEV_MAX_FAILED_ATTEMPTS = 5
_DEV_LOCKOUT_SECONDS = 300

def _lock_dev_console_session(reason: str = "manual_lock") -> None:
    st.session_state.pop("dev_authenticated", None)
    st.session_state.pop("dev_auth_expires_at", None)
    st.session_state.pop("dev_mfa_pending", None)
    st.session_state.pop("dev_mfa_challenge_id", None)
    try:
        db.log_dev_audit(st.session_state.get("dev_auth_user"), "CONSOLE_LOCKED", reason)
    except Exception:
        logging.exception("Failed to record developer console lock.")

def _refresh_dev_session_auth() -> bool:
    if st.session_state.get("dev_authenticated") is not True:
        return False
    exp = st.session_state.get("dev_auth_expires_at")
    if not isinstance(exp, (int, float)) or time.time() >= float(exp):
        _lock_dev_console_session("session_expired")
        return False
    st.session_state["dev_auth_expires_at"] = time.time() + _DEV_SESSION_TTL_SECONDS
    return True

def _record_dev_auth_failure(username: str, reason: str) -> str:
    rec = db.get_dev_auth_record(username) if username else None
    attempts = int((rec or {}).get("failed_attempts") or 0) + 1
    locked_until = None
    if attempts >= _DEV_MAX_FAILED_ATTEMPTS:
        locked_until = time.time() + _DEV_LOCKOUT_SECONDS
        attempts = 0
    if rec:
        with db.get_connection() as conn:
            conn.execute("UPDATE dev_console_auth SET failed_attempts = ?, locked_until = ?, updated_at = ? WHERE dev_id = ?", (attempts, str(locked_until) if locked_until else None, db._dev_now_iso(), rec["dev_id"]))
    db.log_dev_audit((rec or {}).get("dev_id"), "AUTH_FAILURE", f"{username}:{reason}")
    return "locked" if locked_until else "invalid"


def _configured_tenant_access_key(tier: str) -> str | None:
    secret_name = _TENANT_ACCESS_KEY_NAMES.get(tier)
    if secret_name is None:
        raise ValueError("Unsupported tenant access tier.")

    password = os.environ.get(secret_name)
    if isinstance(password, str) and password.strip():
        return password.strip()

    try:
        password = st.secrets.get(secret_name)
    except (KeyError, StreamlitSecretNotFoundError):
        return None
    return password.strip() if isinstance(password, str) and password.strip() else None


def _tenant_access_is_authenticated(tier: str, tenant_slug: str) -> bool:
    flag_key = "tenant_staff_auth" if tier == "staff" else "tenant_exec_auth"
    scope_key = f"{flag_key}_slug"
    return (
        st.session_state.get(flag_key) is True
        and st.session_state.get(scope_key) == tenant_slug
    )


def _handle_tenant_access_login(tenant_slug: str, tier: str) -> None:
    if not _guard_session_interaction():
        return
    flag_key = "tenant_staff_auth" if tier == "staff" else "tenant_exec_auth"
    scope_key = f"{flag_key}_slug"
    password_key = _tenant_key(tenant_slug, "internal", f"{tier}_access_key")
    error_key = _tenant_key(tenant_slug, "internal", f"{tier}_access_error")
    supplied_password = st.session_state.get(password_key, "")
    supplied_password = (
        supplied_password.strip() if isinstance(supplied_password, str) else ""
    )
    st.session_state[password_key] = ""

    gate_slug = f"{tenant_slug}-desk" if tier == "staff" else f"{tenant_slug}-admin"
    tenant_gate = db.resolve_role_gate_by_slug(gate_slug) if hasattr(db, "resolve_role_gate_by_slug") else None
    if tenant_gate:
        authenticated = bool(supplied_password) and bool(db.verify_tenant_role_gate(gate_slug, supplied_password))
    else:
        expected_password = _configured_tenant_access_key(tier)
        if not expected_password:
            st.session_state.pop(flag_key, None)
            st.session_state.pop(scope_key, None)
            st.session_state[error_key] = "This access tier is not configured."
            return
        authenticated = bool(supplied_password) and hmac.compare_digest(
            supplied_password,
            expected_password,
        )
    try:
        db.log_tenant_access_attempt(tenant_slug, tier, authenticated)
        db.log_tenant_activity(
            tenant_slug,
            "tenant_access_key",
            f"{tier}_access_key_{'accepted' if authenticated else 'rejected'}",
            f"{tier.title()} access-key authentication attempt.",
        )
        db.log_security_audit_event(
            tenant_slug,
            f"{tier}_access",
            "LOGIN_SUCCESS" if authenticated else "LOGIN_FAILED",
            {"access_tier": tier},
            _security_session_identifier(),
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception(
            "Could not record %s access attempt for tenant %s.",
            tier,
            tenant_slug,
        )
        st.session_state.pop(flag_key, None)
        st.session_state.pop(scope_key, None)
        st.session_state[error_key] = (
            "Access could not be verified and recorded. Please try again."
        )
        return

    if authenticated:
        st.session_state[flag_key] = True
        st.session_state[scope_key] = tenant_slug
        st.session_state.pop(error_key, None)
    else:
        st.session_state.pop(flag_key, None)
        st.session_state.pop(scope_key, None)
        st.session_state[error_key] = "The access key is incorrect."


def _render_tenant_access_gate(tenant_slug: str, tier: str) -> bool:
    if _tenant_access_is_authenticated(tier, tenant_slug):
        return True

    labels = {
        "staff": "Desk Officer / Staff Access",
        "executive": "Executive / Management Access",
    }
    label = labels[tier]
    _gate_slug = f"{tenant_slug}-desk" if tier == "staff" else f"{tenant_slug}-admin"
    _has_tenant_gate = bool(db.resolve_role_gate_by_slug(_gate_slug)) if hasattr(db, "resolve_role_gate_by_slug") else False
    if not _has_tenant_gate and _configured_tenant_access_key(tier) is None:
        st.error(
            f"{label} is unavailable. Configure "
            f"{_TENANT_ACCESS_KEY_NAMES[tier]} in the deployment environment "
            "or Streamlit secrets."
        )
        return False

    st.subheader(label)
    st.caption("Enter the access key assigned to this tenant access tier.")
    password_key = _tenant_key(tenant_slug, "internal", f"{tier}_access_key")
    error_key = _tenant_key(tenant_slug, "internal", f"{tier}_access_error")
    with st.form(key=_tenant_key(tenant_slug, "internal", f"{tier}_access_form")):
        st.text_input("Access key", type="password", key=password_key)
        st.form_submit_button(
            "Unlock",
            key=_tenant_key(tenant_slug, "internal", f"{tier}_access_submit"),
            on_click=_handle_tenant_access_login,
            args=(tenant_slug, tier),
            type="primary",
        )

    error_message = st.session_state.get(error_key)
    if isinstance(error_message, str) and error_message:
        st.error(error_message)
    return False


def _verify_password(password: str, encoded_hash: Any) -> bool:
    if not isinstance(encoded_hash, str):
        return False
    try:
        algorithm, iterations_text, salt_hex, digest_hex = encoded_hash.split("$", 3)
        iterations = int(iterations_text)
        salt = bytes.fromhex(salt_hex)
        expected_digest = bytes.fromhex(digest_hex)
    except (ValueError, TypeError):
        return False

    if (
        algorithm != "pbkdf2_sha256"
        or not 100_000 <= iterations <= 2_000_000
        or len(salt) < 16
        or len(expected_digest) != hashlib.sha256().digest_size
    ):
        return False

    actual_digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt,
        iterations,
        dklen=len(expected_digest),
    )
    return hmac.compare_digest(actual_digest, expected_digest)


def _authenticate_internal_user(
    tenant_slug: str,
    username: str,
    password: str,
) -> dict[str, str] | None:
    normalized_username = username.strip().lower()
    normalized_password = password.strip()
    if not normalized_username or not normalized_password:
        return None

    users = _configured_staff_users()
    account = users.get(normalized_username)
    if not isinstance(account, Mapping):
        return None

    configured_tenant = account.get("tenant_slug")
    role = account.get("role")
    password_hash = account.get("password_hash")
    if (
        not isinstance(configured_tenant, str)
        or configured_tenant.strip().lower() != tenant_slug
        or not isinstance(role, str)
        or role.strip().lower() not in _ALLOWED_INTERNAL_ROLES
        or not _verify_password(normalized_password, password_hash)
    ):
        return None

    return {
        "username": normalized_username,
        "role": role.strip().lower(),
        "tenant_slug": tenant_slug,
        "directorate": str(
            account.get("directorate") or account.get("department") or ""
        ).strip(),
    }


def _handle_internal_login(tenant_slug: str) -> None:
    if not _guard_session_interaction():
        return
    username_key = _tenant_key(tenant_slug, "internal", "username")
    password_key = _tenant_key(tenant_slug, "internal", "password")
    identity_key = _tenant_key(tenant_slug, "internal", "identity")
    failed_key = _tenant_key(tenant_slug, "internal", "login_failed")

    identity = _authenticate_internal_user(
        tenant_slug,
        str(st.session_state.get(username_key, "")),
        str(st.session_state.get(password_key, "")).strip(),
    )
    st.session_state[password_key] = ""
    try:
        db.log_security_audit_event(
            tenant_slug,
            identity["role"] if identity is not None else "internal",
            "LOGIN_SUCCESS" if identity is not None else "LOGIN_FAILED",
            {"authentication_method": "staff_account"},
            _security_session_identifier(),
        )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception("Could not record an internal login attempt.")
        st.session_state[failed_key] = True
        st.session_state.pop(identity_key, None)
        return
    if identity is None:
        st.session_state[failed_key] = True
        st.session_state.pop(identity_key, None)
        return

    st.session_state[failed_key] = False
    st.session_state[identity_key] = identity


_TERMINAL_LOCKOUT_MESSAGE = (
    "⚠️ TERMINAL LOCKED: 3 consecutive failed authentication attempts detected. "
    "Access is suspended until credentials are reset by the Master Administrator "
    "or IT Officer."
)


def _handle_terminal_role_login(tenant_slug: str, role: str) -> None:
    if not _guard_session_interaction():
        return
    username_key = _tenant_key(tenant_slug, role, "username")
    passkey_key = _tenant_key(tenant_slug, role, "passkey")
    identity_key = _tenant_key(tenant_slug, role, "identity")
    error_key = _tenant_key(tenant_slug, role, "login_error")
    supplied_username = str(st.session_state.get(username_key, ""))
    supplied_passkey = str(st.session_state.get(passkey_key, ""))
    st.session_state[passkey_key] = ""

    try:
        lockout = db.get_tenant_role_lockout(tenant_slug, role)
        if lockout["is_locked_out"]:
            st.session_state.pop(identity_key, None)
            st.session_state[error_key] = _TERMINAL_LOCKOUT_MESSAGE
            return

        identity = _authenticate_internal_user(
            tenant_slug,
            supplied_username,
            supplied_passkey,
        )
        if identity is None or identity["role"] != role:
            lockout = db.record_tenant_role_login_failure(
                tenant_slug,
                role,
                _security_session_identifier(),
            )
            st.session_state.pop(identity_key, None)
            st.session_state[error_key] = (
                _TERMINAL_LOCKOUT_MESSAGE
                if lockout["is_locked_out"]
                else "The username or passkey is incorrect for this access role."
            )
            return

        if not db.record_tenant_role_login_success(
            tenant_slug,
            role,
            _security_session_identifier(),
        ):
            st.session_state.pop(identity_key, None)
            st.session_state[error_key] = _TERMINAL_LOCKOUT_MESSAGE
            return
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not verify %s credentials for tenant %s.",
            role,
            tenant_slug,
        )
        st.session_state.pop(identity_key, None)
        st.session_state[error_key] = (
            "Authentication could not be verified securely. Please try again."
        )
        return

    identity["user_role"] = role
    st.session_state[identity_key] = identity
    st.session_state.pop(error_key, None)


def _handle_terminal_lockout_reset(tenant_slug: str, role: str) -> None:
    if not _guard_session_interaction():
        return
    import sector_logic

    reset_key_name = _tenant_key(tenant_slug, role, "reset_key")
    result_key = _tenant_key(tenant_slug, role, "reset_result")
    supplied_key = st.session_state.get(reset_key_name, "")
    st.session_state[reset_key_name] = ""

    if not sector_logic.terminal_reset_key_is_configured():
        st.session_state[result_key] = "unconfigured"
        return
    if not sector_logic.verify_terminal_reset_key(supplied_key):
        try:
            db.log_security_audit_event(
                tenant_slug,
                "master_admin",
                "TERMINAL_RESET_REJECTED",
                {"role": role},
                _security_session_identifier(),
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError):
            logging.exception(
                "Could not record a rejected %s terminal reset request.",
                role,
            )
        st.session_state[result_key] = "rejected"
        return

    try:
        db.reset_tenant_role_login_lockout(
            tenant_slug,
            role,
            "master_admin_recovery_key",
            _security_session_identifier(),
        )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not reset the %s terminal lockout for tenant %s.",
            role,
            tenant_slug,
        )
        st.session_state[result_key] = "error"
        return

    st.session_state.pop(_tenant_key(tenant_slug, role, "identity"), None)
    st.session_state.pop(_tenant_key(tenant_slug, role, "login_error"), None)
    st.session_state[result_key] = "accepted"


def _render_terminal_lockout_alert(tenant_slug: str, role: str) -> None:
    import sector_logic

    st.markdown(
        """
        <div style="background:#3b0a0a;border:2px solid #ef4444;border-left:8px solid #facc15;
                    border-radius:12px;color:#fff;padding:1.1rem 1.25rem;
                    font-weight:800;line-height:1.55;margin:1rem 0;">
            ⚠️ TERMINAL LOCKED: 3 consecutive failed authentication attempts detected.
            Access is suspended until credentials are reset by the Master Administrator
            or IT Officer.
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.markdown("**Request IT / Admin Reset**")
    st.caption(
        "Enter the configured master recovery key. The reset is tenant- and "
        "role-scoped and written to the security audit trail."
    )
    configured = sector_logic.terminal_reset_key_is_configured()
    if not configured:
        st.error(
            "Lockout recovery is not configured. Set "
            "NEXUSVAULT_TERMINAL_RESET_KEY in the deployment environment or "
            "Streamlit secrets, then retry."
        )
    with st.form(key=_tenant_key(tenant_slug, role, "reset_form")):
        st.text_input(
            "Master recovery key",
            type="password",
            key=_tenant_key(tenant_slug, role, "reset_key"),
            disabled=not configured,
        )
        st.form_submit_button(
            "Request IT / Admin Reset",
            key=_tenant_key(tenant_slug, role, "reset_submit"),
            on_click=_handle_terminal_lockout_reset,
            args=(tenant_slug, role),
            disabled=not configured,
            type="primary",
        )

    result_key = _tenant_key(tenant_slug, role, "reset_result")
    result = st.session_state.pop(result_key, None)
    if result == "accepted":
        st.success("The terminal lockout was reset. Sign in with your role account.")
        st.rerun()
    if result == "rejected":
        st.error("The recovery key was not accepted.")
    elif result == "error":
        st.error("The lockout could not be reset. Please contact IT.")
    elif result == "unconfigured":
        st.error("The master recovery key is not configured.")


def _resolve_role_gate_route(
    route_slug: str | None,
    role: str,
) -> tuple[str | None, str | None, str | None]:
    """Return (canonical_tenant_slug, effective_role_slug, error_message)."""
    cleaned = str(route_slug or "").strip().lower()
    if not cleaned:
        return None, None, "A tenant slug is required."
    normalized_role = "front_desk" if str(role or "").strip().lower() in {"frontdesk", "front_desk", "desk_operator"} else str(role or "").strip().lower()
    suffix = "-desk" if normalized_role == "front_desk" else "-admin" if normalized_role == "admin" else ""
    gate_record = db.resolve_role_gate_by_slug(cleaned)
    if gate_record is not None:
        resolved_role = str(gate_record.get("role_key") or "")
        expected_gate_role = "desk_operator" if normalized_role == "front_desk" else "admin"
        if resolved_role != expected_gate_role:
            return (
                None,
                cleaned,
                f"Slug '{cleaned}' is not authorized for {normalized_role.replace('_', ' ')}. "
                f"Use the dedicated '{suffix.lstrip('-')}' slug for this role.",
            )
        return str(gate_record["tenant_slug"]), cleaned, None

    if cleaned.endswith(suffix):
        candidate_base = cleaned[: -len(suffix)]
        if candidate_base:
            return candidate_base, cleaned, None

    return (
        None,
        f"{cleaned}{suffix}" if suffix else cleaned,
        f"Invalid role slug '{cleaned}'. Use the role-specific slug ending in '{suffix}'.",
    )


def _render_terminal_role_login(
    tenant_slug: str,
    role: str,
) -> dict[str, str] | None:
    identity_key = _tenant_key(tenant_slug, role, "identity")
    error_key = _tenant_key(tenant_slug, role, "login_error")
    try:
        lockout = db.get_tenant_role_lockout(tenant_slug, role)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception(
            "Could not load %s lockout state for tenant %s.",
            role,
            tenant_slug,
        )
        st.error("Authentication is unavailable because security state could not load.")
        return None

    if lockout["is_locked_out"]:
        st.session_state.pop(identity_key, None)
        _render_terminal_lockout_alert(tenant_slug, role)
        return None

    reset_result_key = _tenant_key(tenant_slug, role, "reset_result")
    if st.session_state.pop(reset_result_key, None) == "accepted":
        st.success("The terminal lockout was reset. Sign in with your role account.")

    identity = st.session_state.get(identity_key)
    if (
        isinstance(identity, Mapping)
        and identity.get("tenant_slug") == tenant_slug
        and identity.get("role") == role
        and identity.get("user_role") == role
    ):
        gate_verified_key = _tenant_key(tenant_slug, role, "gate_verified")
        active_gate_key = _tenant_key(tenant_slug, role, "active_gate_slug")
        try:
            current_tenant = db.get_tenant_by_slug(tenant_slug)
        except (sqlite3.Error, RuntimeError):
            logging.exception(
                "Could not re-verify active session tenant %s for role %s.",
                tenant_slug,
                role,
            )
            st.session_state.pop(identity_key, None)
            st.session_state.pop(gate_verified_key, None)
            st.session_state.pop(active_gate_key, None)
            st.error("Session security status could not be verified. Please sign in again.")
            return None

        tenant_status = str((current_tenant or {}).get("status") or "").strip().upper()
        if (
            current_tenant is None
            or tenant_status not in {"ACTIVE", "DEMO_ACTIVE"}
            or bool(current_tenant.get("is_deleted"))
        ):
            st.session_state.pop(identity_key, None)
            st.session_state.pop(gate_verified_key, None)
            st.session_state.pop(active_gate_key, None)
            status_label = tenant_status or "UNAVAILABLE"
            st.error(
                f"Active session ended because tenant '{tenant_slug}' is {status_label}."
            )
            return None

        return dict(identity)

    users = _configured_staff_users()
    account_is_configured = any(
        isinstance(account, Mapping)
        and str(account.get("tenant_slug") or "").strip().lower() == tenant_slug
        and str(account.get("role") or "").strip().lower() == role
        for account in users.values()
    )
    if not account_is_configured:
        st.error(
            f"No {role.replace('_', ' ')} accounts are configured for this tenant."
        )
        return None

    labels = {
        "front_desk": "Front Desk Authentication",
        "admin": "Master Admin Authentication",
    }
    st.subheader(labels[role])
    st.caption("Sign in with the account assigned exclusively to this role.")
    with st.form(key=_tenant_key(tenant_slug, role, "login_form")):
        st.text_input(
            "Username",
            key=_tenant_key(tenant_slug, role, "username"),
        )
        st.text_input(
            "Passkey",
            type="password",
            key=_tenant_key(tenant_slug, role, "passkey"),
        )
        gate_password_val = st.text_input(
            "Role Gate Password",
            type="password",
            key=_tenant_key(tenant_slug, role, "gate_password"),
        )
        st.session_state[_tenant_key(tenant_slug, role, "gate_password_entered")] = gate_password_val
        st.form_submit_button(
            "Authenticate",
            key=_tenant_key(tenant_slug, role, "login_submit"),
            on_click=_handle_terminal_role_login,
            args=(tenant_slug, role),
            type="primary",
        )

    error = st.session_state.pop(error_key, None)
    if isinstance(error, str) and error:
        if error == _TERMINAL_LOCKOUT_MESSAGE:
            _render_terminal_lockout_alert(tenant_slug, role)
        else:
            st.error(error)

    expected_gate_slug = (
        f"{tenant_slug}-desk" if role == "front_desk" else f"{tenant_slug}-admin"
    )
    active_gate_slug = str(
        st.session_state.get(_tenant_key(tenant_slug, role, "active_gate_slug")) or ""
    ).strip().lower()
    gate_verified_flag = bool(
        st.session_state.get(_tenant_key(tenant_slug, role, "gate_verified"))
    )

    entered_gate_pw = str(
        st.session_state.pop(
            _tenant_key(tenant_slug, role, "gate_password_entered"), ""
        )
        or ""
    )
    if entered_gate_pw and not gate_verified_flag:
        verified_gate = db.verify_tenant_role_gate(expected_gate_slug, entered_gate_pw)
        if verified_gate is not None:
            if int(verified_gate.get("must_rotate") or 0) == 1:
                st.session_state[_tenant_key(tenant_slug, role, "must_rotate_required")] = True
                st.session_state[_tenant_key(tenant_slug, role, "active_gate_slug")] = expected_gate_slug
                st.warning("This role gate requires credential rotation after break-glass reset before entry.")
                gate_verified_flag = False
            else:
                st.session_state[_tenant_key(tenant_slug, role, "gate_verified")] = True
                st.session_state[_tenant_key(tenant_slug, role, "active_gate_slug")] = (
                    expected_gate_slug
                )
                gate_verified_flag = True
                active_gate_slug = expected_gate_slug
        else:
            gate_meta = None
            try:
                gate_meta = db.resolve_role_gate_by_slug(expected_gate_slug)
            except (sqlite3.Error, RuntimeError):
                logging.exception(
                    "Could not resolve role gate metadata for slug %s.",
                    expected_gate_slug,
                )
            if gate_meta is None:
                st.error(
                    f"Role gate '{expected_gate_slug}' is not provisioned or the tenant is unavailable."
                )
            else:
                gate_status = str(gate_meta.get("status") or "").strip().upper()
                if gate_status and gate_status not in {"ACTIVE", "DEMO_ACTIVE"}:
                    st.error(
                        f"Role gate '{expected_gate_slug}' is locked because tenant status is {gate_status}."
                    )
                else:
                    st.error(
                        f"Invalid Role Gate Password for slug '{expected_gate_slug}'."
                    )

    if not gate_verified_flag or active_gate_slug != expected_gate_slug:
        st.info(
            f"Enter a valid Role Gate Password for slug '{expected_gate_slug}' "
            "above to unlock role authentication."
        )
        return None

    identity = st.session_state.get(identity_key)
    if (
        isinstance(identity, Mapping)
        and identity.get("tenant_slug") == tenant_slug
        and identity.get("role") == role
        and identity.get("user_role") == role
    ):
        return dict(identity)
    return None


def _render_role_pan_banner(
    role_badge: str,
    title_text: str,
    subtitle_text: str,
    tenant_slug: str,
) -> None:
    safe_badge = html.escape(role_badge)
    safe_title = html.escape(title_text)
    safe_sub = html.escape(subtitle_text)
    safe_slug = html.escape(tenant_slug)
    st.markdown(
        f"""
        <style>
            @keyframes nv-banner-pan {{
                0% {{ transform: translateX(-115%) skewX(-22deg); opacity: 0; }}
                18% {{ opacity: 0.9; }}
                82% {{ opacity: 0.9; }}
                100% {{ transform: translateX(240%) skewX(-22deg); opacity: 0; }}
            }}
            .nv-role-pan-card {{
                position: relative;
                overflow: hidden;
                background:
                    linear-gradient(120deg, rgba(56, 189, 248, 0.14) 0%, transparent 38%),
                    linear-gradient(135deg, #091322 0%, #0f1c30 58%, #070e1a 100%);
                padding: 14px 20px 14px 22px;
                border-radius: 3px 14px 3px 14px;
                border: 1px solid rgba(56, 189, 248, 0.45);
                border-left: 4px solid #38bdf8;
                box-shadow: 0 10px 28px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(125, 211, 252, 0.25);
                margin: 0.4rem 0 1rem 0;
            }}
            .nv-role-pan-card::after {{
                content: "";
                position: absolute;
                top: -20%;
                bottom: -20%;
                left: 0;
                width: 34%;
                background: linear-gradient(
                    90deg,
                    transparent 0%,
                    rgba(56, 189, 248, 0.06) 25%,
                    rgba(125, 211, 252, 0.24) 50%,
                    rgba(56, 189, 248, 0.06) 75%,
                    transparent 100%
                );
                animation: nv-banner-pan 5.5s cubic-bezier(0.22, 1, 0.36, 1) infinite;
                pointer-events: none;
            }}
            @media (prefers-reduced-motion: reduce) {{
                .nv-role-pan-card::after {{
                    animation: none !important;
                    display: none !important;
                }}
            }}
        </style>
        <div class="nv-role-pan-card">
            <div style="position: relative; z-index: 1; display: flex; flex-direction: column; gap: 4px;">
                <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                    <span style="font-size: 10.5px; font-weight: 800; letter-spacing: 0.9px; text-transform: uppercase;
                                 color: #7dd3fc; background: rgba(14, 165, 233, 0.16);
                                 border: 1px solid rgba(56, 189, 248, 0.5); border-radius: 4px; padding: 2px 9px;">
                        {safe_badge}
                    </span>
                    <code style="font-size: 0.78rem; color: #bae6fd;">{safe_slug}</code>
                </div>
                <div style="color: #f8fafc; margin: 2px 0 1px 0; font-size: 18px; font-weight: 900;
                            letter-spacing: 0.7px; line-height: 1.25; font-family: 'Plus Jakarta Sans', sans-serif;
                            text-shadow: 0 2px 12px rgba(56, 189, 248, 0.25);">
                    {safe_title}
                </div>
                <div style="color: #cbd5e1; margin: 0; font-size: 12.5px; font-weight: 500; line-height: 1.4;
                            font-family: 'Plus Jakarta Sans', sans-serif;">
                    {safe_sub}
                </div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def _render_frontdesk_portal(
    tenant: Mapping[str, Any],
    tenant_slug: str,
) -> None:
    _portal_lang = _portal_language(tenant, tenant_slug)
    _apply_portal_direction(_portal_lang)
    _render_tab_help_row(("desk_operator_terminal",), _portal_lang)
    _render_role_pan_banner(
        _portal_label("desk_operator_terminal", _portal_lang),
        "AGENTIC AI PROPOSAL & KYC INTAKE PORTAL ? DESK OPERATIONS",
        "Log physical submissions, verify front-desk intake records, and route dossiers cleanly.",
        tenant_slug,
    )
    identity = _render_terminal_role_login(tenant_slug, "front_desk")
    if identity is None:
        return

    st.success(f"Authenticated as {identity['username']} (Front Desk).")
    _render_physical_proposal_intake(
        tenant,
        tenant_slug,
        identity["username"],
    )
    if st.button(
        "Sign out of Front Desk",
        key=_tenant_key(tenant_slug, "front_desk", "logout"),
    ):
        st.session_state.pop(_tenant_key(tenant_slug, "front_desk", "identity"), None)
        st.rerun()


def _render_registry_portal(
    tenant: Mapping[str, Any],
    tenant_slug: str,
) -> None:
    _portal_lang = _portal_language(tenant, tenant_slug)
    _apply_portal_direction(_portal_lang)
    _render_tab_help_row(("desk_operator_terminal",), _portal_lang)
    _render_role_pan_banner(
        "Tenant Registry Desk",
        "AGENTIC AI PROPOSAL & KYC INTAKE PORTAL - DETACHED REGISTRY CAPTURE",
        "Capture unsolicited hard-copy scans, phone page screenshots/photos, or digital files into structured registry records.",
        tenant_slug,
    )
    identity = _render_terminal_role_login(tenant_slug, "front_desk")
    if identity is None:
        return

    st.success(f"Authenticated as {identity['username']} (Registry Desk).")
    encryption_key = _physical_document_encryption_key()
    if encryption_key is None:
        st.error(
            "Registry capture is unavailable. Configure a valid Fernet "
            "NEXUSVAULT_DOSSIER_ENCRYPTION_KEY."
        )
        return

    with st.form(
        key=_tenant_key(tenant_slug, "registry", "proposal_capture_form"),
        clear_on_submit=True,
    ):
        capture_mode = st.selectbox(
            "Proposal Capture / Retrieval Method*",
            options=[
                "Hard-Copy Scan (PDF / Image)",
                "Phone Photo / Page Screenshot Capture",
                "Digital Proposal File / Retrieval",
            ],
            key=_tenant_key(tenant_slug, "registry", "capture_mode"),
        )
        organization_name = st.text_input(
            "Name of Organization",
            max_chars=200,
            help=_get_help_text("organization_name"),
        )
        organization_address = st.text_area(
            "Address of Organization",
            max_chars=1_000,
            help=_get_help_text("organization_address"),
        )
        cac_registration_number = st.text_input(
            "CAC Registration Number",
            max_chars=100,
            help=_get_help_text("cac_registration_number"),
        )
        tin_number = st.text_input(
            "Tax Identification Number (optional; 10 digits)",
            max_chars=100,
            help=_get_help_text("tin_number"),
        )
        sector = st.selectbox(
            "Proposal sector*",
            options=_DEPARTMENTAL_SECTORS,
            key=_tenant_key(tenant_slug, "registry", "proposal_sector"),
        )
        contact_phone = st.text_input(
            "Contact Phone Number",
            max_chars=40,
            help=_get_help_text("contact_phone"),
        )
        official_email = st.text_input(
            "Official Email Address",
            max_chars=254,
            help=_get_help_text("corporate_email"),
        )
        proposal_title = st.text_input(
            "Proposal Title",
            max_chars=250,
            help=_get_help_text("proposal_title"),
        )
        submission_date = st.date_input(
            "Date of Proposal Submission",
            value=date.today(),
            max_value=date.today(),
            help=_get_help_text("submission_date"),
        )
        signature_verified = st.radio(
            "Signature Verification",
            options=["Yes", "No"],
            horizontal=True,
            help=_get_help_text("signature_verified"),
        )
        statutory_declaration_accepted = st.checkbox(
            "Registry confirmation: the captured dossier includes the vendor's "
            "statutory and NDPA data-protection declaration.*",
            key=_tenant_key(tenant_slug, "registry", "statutory_declaration"),
        )
        captured_files = st.file_uploader(
            "Upload Scanned Pages, Phone Screenshots/Photos, or Digital Proposal Files",
            type=["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp"],
            accept_multiple_files=True,
            max_upload_size=25,
            help=_get_help_text("scanned_document"),
        )
        submitted = st.form_submit_button(
            "Record Registry Proposal",
            type="primary",
            use_container_width=True,
        )

    primary_file = captured_files[0] if captured_files else None
    if submitted:
        org_clean = organization_name.strip()
        addr_clean = organization_address.strip()
        cac_clean = cac_registration_number.strip()
        tin_clean = re.sub(r"[\s-]+", "", tin_number.strip())
        phone_clean = contact_phone.strip()
        email_clean = official_email.strip()
        title_clean = proposal_title.strip()
        _, parsed_email = parseaddr(email_clean)
        if tin_clean and not re.fullmatch(r"\d{10}", tin_clean):
            st.error("Enter a valid 10-digit TIN, or leave the field blank.")
        elif not all((org_clean, addr_clean, cac_clean, phone_clean, email_clean, title_clean)):
            st.error("Complete all required proposal intake fields.")
        elif not statutory_declaration_accepted:
            st.error(
                "Confirm that the statutory and NDPA declaration is present "
                "in the captured proposal."
            )
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", parsed_email):
            st.error("Enter a valid official email address.")
        elif primary_file is None:
            st.error("Upload at least one scan, phone screenshot/photo, or digital proposal file.")
        else:
            try:
                doc_bytes = primary_file.getvalue()
                _validate_physical_proposal_document(primary_file.name, doc_bytes)
                route, routing_basis = _recommend_proposal_directorate(title_clean, tenant)
                page_count = len(captured_files)
                combined_basis = f"{routing_basis} | Registry mode: {capture_mode} ({page_count} file(s))"
                proposal_data = {
                    "organization_name": org_clean,
                    "organization_address": addr_clean,
                    "cac_registration_number": cac_clean,
                    "contact_phone": phone_clean,
                    "official_email": parsed_email,
                    "proposal_title": title_clean,
                    "submission_date": submission_date.isoformat(),
                    "signature_verified": signature_verified == "Yes",
                    "tin_number": tin_clean,
                    "sector": sector,
                    "capture_mode": capture_mode,
                    "captured_file_count": page_count,
                    "statutory_declaration_accepted": True,
                    "compliance_declared_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
                doc_sha256 = hashlib.sha256(doc_bytes).hexdigest()
                dup_fields = db.normalize_proposal_duplicate_fields(cac_clean, org_clean, title_clean)
                dup_matches = db.find_duplicate_physical_proposals(
                    tenant_slug=tenant_slug,
                    document_sha256=doc_sha256,
                    **dup_fields,
                )
                result = None
                if dup_matches:
                    pending_key = _tenant_key(tenant_slug, "registry", "duplicate_pending")
                    db.record_proposal_duplicate_event(
                        tenant_slug,
                        "physical",
                        identity["username"],
                        dup_matches,
                        actor_role="front_desk",
                        ip_or_session=_security_session_identifier(),
                    )
                    st.session_state[pending_key] = {
                        "pending_id": uuid.uuid4().hex,
                        "proposal_data": proposal_data,
                        "document_bytes": doc_bytes,
                        "document_filename": primary_file.name,
                        "routed_directorate": route,
                        "routing_basis": combined_basis,
                        "submitted_by": identity["username"],
                        "matches": dup_matches,
                    }
                else:
                    from cryptography.fernet import Fernet

                    result = db.create_physical_proposal(
                        tenant_slug=tenant_slug,
                        proposal_data=proposal_data,
                        document_bytes=doc_bytes,
                        document_ciphertext=Fernet(encryption_key).encrypt(doc_bytes),
                        document_filename=primary_file.name,
                        routed_directorate=route,
                        routing_basis=combined_basis,
                        submitted_by=identity["username"],
                        actor_role="front_desk",
                        ip_or_session=_security_session_identifier(),
                    )
            except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception("Registry proposal capture failed for tenant %s.", tenant_slug)
                st.error(f"The registry proposal could not be recorded: {exc}")
            else:
                if result is not None:
                    st.session_state[_tenant_key(tenant_slug, "registry", "last_receipt")] = result
                    st.success("Registry proposal recorded and encrypted successfully.")

    pending_key = _tenant_key(tenant_slug, "registry", "duplicate_pending")
    pending_dup = st.session_state.get(pending_key)
    if isinstance(pending_dup, Mapping):
        st.warning(
            "A matching proposal already exists for this tenant. Confirm only "
            "if this is an intentional resubmission."
        )
        for match in pending_dup.get("matches", []):
            st.write(
                f"Prior reference: {match.get('reference') or 'Not recorded'} - "
                f"Title: {match.get('proposal_title') or 'Not recorded'} - "
                f"Submitted: {match.get('submitted_at') or 'Not recorded'}"
            )
        confirm_key = _tenant_key(
            tenant_slug,
            "registry",
            f"confirm_duplicate_{pending_dup['pending_id']}",
        )
        confirmed = st.checkbox(
            "I reviewed the matching record and confirm this duplicate submission.",
            key=confirm_key,
        )
        confirm_col, cancel_col = st.columns(2)
        if confirm_col.button(
            "Confirm duplicate submission",
            key=f"{confirm_key}_submit",
            type="primary",
            disabled=not confirmed,
        ):
            try:
                from cryptography.fernet import Fernet

                current_key = _physical_document_encryption_key()
                if current_key is None:
                    raise ValueError("Registry encryption key is unavailable.")
                doc_bytes = pending_dup["document_bytes"]
                result = db.create_physical_proposal(
                    tenant_slug=tenant_slug,
                    proposal_data=pending_dup["proposal_data"],
                    document_bytes=doc_bytes,
                    document_ciphertext=Fernet(current_key).encrypt(doc_bytes),
                    document_filename=pending_dup["document_filename"],
                    routed_directorate=pending_dup["routed_directorate"],
                    routing_basis=pending_dup["routing_basis"],
                    submitted_by=pending_dup["submitted_by"],
                    actor_role="front_desk",
                    ip_or_session=_security_session_identifier(),
                    allow_duplicate=True,
                )
            except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception("Confirmed registry duplicate failed for %s.", tenant_slug)
                st.error(f"The confirmed proposal could not be recorded: {exc}")
            else:
                st.session_state.pop(pending_key, None)
                st.session_state[_tenant_key(tenant_slug, "registry", "last_receipt")] = result
                st.success("Confirmed duplicate registry proposal recorded.")
        if cancel_col.button("Cancel duplicate submission", key=f"{confirm_key}_cancel"):
            st.session_state.pop(pending_key, None)
            st.info("Duplicate submission cancelled.")

    def _registry_acknowledgment_summary(rcpt: Mapping[str, Any]) -> dict[str, str]:
        ref_id = str(rcpt.get("tracking_id") or "")
        rcpt_hash = str(rcpt.get("receipt_hash") or "")
        org_label = str(rcpt.get("organization_name") or "Vendor")
        title_label = str(rcpt.get("proposal_title") or "Proposal")
        phone_target = str(rcpt.get("contact_phone") or "").strip()
        email_target = str(rcpt.get("official_email") or "").strip()
        ack_body = (
            f"Proposal acknowledged for {org_label} ({title_label}). "
            f"Reference ID: {ref_id} | Receipt SHA-256: {rcpt_hash}. "
            "Due attention will be accorded for possible action."
        )
        summary: dict[str, str] = {}
        try:
            from notifications import send_email_notification, send_sms_notification

            email_ok, email_info = send_email_notification(
                subject=f"Proposal Receipt & Acknowledgment - {ref_id}",
                body=ack_body,
                recipient_email=email_target,
            )
            summary["email"] = (
                f"Sent ({email_target})"
                if email_ok
                else f"Queued in outbox ({email_target}) - {email_info}"
            )
            sms_ok, sms_info = send_sms_notification(
                body=ack_body,
                recipient_phone=phone_target,
            )
            summary["sms"] = (
                f"Sent ({phone_target})"
                if sms_ok
                else f"Queued in outbox ({phone_target}) - {sms_info}"
            )
        except Exception as exc:
            summary["email"] = f"Queued in outbox ({email_target}) - {exc}"
            summary["sms"] = f"Queued in outbox ({phone_target}) - {exc}"
        return summary

    receipt = st.session_state.get(_tenant_key(tenant_slug, "registry", "last_receipt"))
    if isinstance(receipt, Mapping):
        st.markdown("#### Registry intake receipt")
        st.write("Tracking ID:", receipt["tracking_id"])
        st.write("SHA-256 receipt:", receipt["receipt_hash"])
        st.write("Document SHA-256:", receipt["document_sha256"])
        st.write("Routing recommendation:", receipt["routed_directorate"])
        st.caption(receipt["routing_basis"])
        ack_status = _registry_acknowledgment_summary(receipt)
        st.info(
            f"Vendor acknowledgments - SMS/Phone: {ack_status.get('sms', 'Queued in outbox')} | "
            f"Email: {ack_status.get('email', 'Queued in outbox')}"
        )

    try:
        proposals = db.get_physical_proposals(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load registry proposals for %s.", tenant_slug)
        st.warning("Previously recorded registry proposals could not be loaded.")
        proposals = []
    if proposals:
        st.markdown("#### Recent registry submissions")
        st.dataframe(
            [
                {
                    "Tracking ID": proposal["tracking_id"],
                    "Organization": proposal["organization_name"],
                    "Proposal": proposal["proposal_title"],
                    "Phone": proposal.get("contact_phone", ""),
                    "Email": proposal.get("official_email", ""),
                    "Submitted": proposal["submitted_at"],
                    "Directorate": proposal["routed_directorate"],
                    "Receipt SHA-256": proposal["receipt_hash"],
                }
                for proposal in proposals
            ],
            use_container_width=True,
        )
        ref_options = [p["tracking_id"] for p in proposals if p.get("tracking_id")]
        selected_ref = st.selectbox(
            "Outbox lookup by proposal reference",
            options=ref_options,
            key=_tenant_key(tenant_slug, "registry", "outbox_lookup_ref"),
        )
        if selected_ref:
            try:
                outbox_rows = db.get_proposal_notification_outbox(tenant_slug, selected_ref)
            except (sqlite3.Error, RuntimeError, ValueError):
                outbox_rows = []
            if outbox_rows:
                st.dataframe(outbox_rows, use_container_width=True)
            else:
                st.caption("No notification outbox rows found for this proposal reference.")

    if st.button(
        "Sign out of Registry Desk",
        key=_tenant_key(tenant_slug, "registry", "logout"),
    ):
        st.session_state.pop(_tenant_key(tenant_slug, "registry", "identity"), None)
        st.rerun()


def _render_master_admin_portal(
    tenant: Mapping[str, Any],
    tenant_slug: str,
) -> None:
    _portal_lang = _portal_language(tenant, tenant_slug, allow_manual_override=True)
    _apply_portal_direction(_portal_lang)
    _render_tab_help_row(("tenant_admin_control",), _portal_lang)
    _render_role_pan_banner(
        _portal_label("tenant_admin_control", _portal_lang),
        "AGENTIC AI PROPOSAL & KYC INTAKE PORTAL ? TENANT ADMINISTRATION",
        "Manage workspace governance, gate credentials, and institutional intake controls.",
        tenant_slug,
    )
    identity = _render_terminal_role_login(tenant_slug, "admin")
    if identity is None:
        return

    st.success(f"Authenticated as {identity['username']} (Master Admin).")
    with st.expander("Rotate Admin Gate Password & Revoke Developer Access"):
        with st.form(key=_tenant_key(tenant_slug, "admin", "rotate_gate_form")):
            cur_pw = st.text_input(
                "Current Admin Gate Password",
                type="password",
                key=_tenant_key(tenant_slug, "admin", "cur_gate_pw"),
            )
            nxt_pw = st.text_input(
                "New Admin Gate Password (min 10 characters)",
                type="password",
                key=_tenant_key(tenant_slug, "admin", "nxt_gate_pw"),
            )
            cfm_pw = st.text_input(
                "Confirm New Admin Gate Password",
                type="password",
                key=_tenant_key(tenant_slug, "admin", "cfm_gate_pw"),
            )
            rotate_clicked = st.form_submit_button("Rotate Gate Password")
        if rotate_clicked:
            if nxt_pw != cfm_pw:
                st.error("New Admin Gate Password and confirmation do not match.")
            else:
                rotated_ok, rotate_msg = db.rotate_admin_role_gate_password(
                    tenant_slug,
                    cur_pw,
                    nxt_pw,
                    rotated_by=str(identity.get("username") or "tenant_admin"),
                )
                if rotated_ok:
                    st.success(rotate_msg)
                else:
                    st.error(rotate_msg)
    _show_desk_ops = st.checkbox(
        "Show Desk Operations & Internal Tabs (Isolated Preview)",
        value=False,
        key=_tenant_key(tenant_slug, "admin", "show_internal_ops"),
    )
    if _show_desk_ops:
        st.info("Desk Operations preview is isolated from Master Admin credentials.")
        _render_internal_portal(tenant, tenant_slug, surface_mode="admin_preview")
    if st.button(
        "Sign out of Master Admin",
        key=_tenant_key(tenant_slug, "admin", "logout"),
    ):
        st.session_state.pop(_tenant_key(tenant_slug, "admin", "identity"), None)
        st.rerun()


def _persist_general_broadcast() -> None:
    message = str(st.session_state.get("developer_broadcast_message", ""))
    try:
        db.set_general_broadcast(message)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not save the tenant administrator broadcast.")
        st.error("The broadcast could not be saved. Please try again.")


def _physical_document_encryption_key() -> bytes | None:
    value = os.environ.get("NEXUSVAULT_DOSSIER_ENCRYPTION_KEY", "").strip()
    if not value:
        try:
            value = st.secrets.get("NEXUSVAULT_DOSSIER_ENCRYPTION_KEY", "")
        except (KeyError, StreamlitSecretNotFoundError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    from cryptography.fernet import Fernet

    try:
        key = value.strip().encode("ascii")
        Fernet(key)
    except (UnicodeEncodeError, ValueError, TypeError):
        return None
    return key


def _tenant_directorate_nodes(tenant: Mapping[str, Any]) -> tuple[str, ...]:
    configured = tenant.get("sub_directorates_json")
    if isinstance(configured, str):
        try:
            configured = json.loads(configured)
        except json.JSONDecodeError:
            logging.warning(
                "Tenant %s has invalid sub-directorate configuration.",
                tenant.get("tenant_slug"),
            )
            configured = []
    names = list(_DIRECTORATE_NODES)
    if isinstance(configured, list):
        for item in configured:
            name = item.get("name") if isinstance(item, Mapping) else item
            if isinstance(name, str) and name.strip() and name.strip() not in names:
                names.append(name.strip())
    return tuple(names)


def _parse_dual_proposal_headings(title_text: str) -> dict[str, str]:
    """Deterministically extract President / Commission or split dual headings."""
    raw = str(title_text or "").strip()
    if not raw:
        return {}
    headings: dict[str, str] = {}
    pres_match = re.search(
        r"\bpresident(?:'s|\s+office|\s+commission|\s+directorate)?\s*[:\-/]\s*([^|;/\n]+)",
        raw,
        flags=re.IGNORECASE,
    )
    comm_match = re.search(
        r"\bcommission(?:\s+office|\s+secretariat|\s+directorate)?\s*[:\-/]\s*([^|;/\n]+)",
        raw,
        flags=re.IGNORECASE,
    )
    if pres_match:
        headings["president"] = pres_match.group(1).strip()
    if comm_match:
        headings["commission"] = comm_match.group(1).strip()
    if not headings and "/" in raw:
        parts = [p.strip() for p in raw.split("/", 1) if p.strip()]
        if len(parts) == 2:
            headings["primary_heading"] = parts[0]
            headings["secondary_heading"] = parts[1]
    return headings


def _match_subject_directorate(
    segment_text: str,
    configured_departments: list[Any],
) -> tuple[str | None, list[str]]:
    normalized = re.sub(r"[^a-z0-9]+", " ", str(segment_text or "").casefold()).strip()
    if not normalized:
        return None, []
    matches = [
        (
            sum(keyword in normalized for keyword in keywords),
            directorate,
            keywords,
        )
        for directorate, keywords in _DIRECTORATE_SUBJECT_RULES
    ]
    match_count, directorate, keywords = max(matches, default=(0, "", ()))
    if match_count <= 0 or not directorate:
        return None, []
    resolved = directorate
    if configured_departments:
        norm_kw = set(keywords)
        norm_kw.update(w for w in directorate.casefold().split() if len(w) > 3)
        for item in configured_departments:
            name = item.get("name") if isinstance(item, Mapping) else item
            if isinstance(name, str) and name.strip():
                tokens = set(re.sub(r"[^a-z0-9]+", " ", name.casefold()).split())
                if norm_kw.intersection(tokens):
                    resolved = name.strip()
                    break
    matched_terms = [kw for kw in keywords if kw in normalized]
    return resolved, matched_terms


def _resolve_proposal_routing_details(
    proposal: Mapping[str, Any],
    tenant: Mapping[str, Any],
) -> dict[str, Any]:
    saved_directorate = str(proposal.get("routed_directorate") or "").strip()
    title = str(proposal.get("proposal_title") or "")
    allowed_nodes = list(_tenant_directorate_nodes(tenant))

    configured_departments = tenant.get("sub_directorates_json")
    if isinstance(configured_departments, str):
        try:
            configured_departments = json.loads(configured_departments)
        except json.JSONDecodeError:
            configured_departments = []
    if not isinstance(configured_departments, list):
        configured_departments = []

    headings = _parse_dual_proposal_headings(title)
    dual_detected = len(headings) >= 2

    if proposal.get("source_type") == "physical" and saved_directorate:
        primary_dir = saved_directorate
        basis = "Persisted desk-officer routing recommendation."
        corouted: list[str] = []
    else:
        primary_dir, basis = _recommend_proposal_directorate(title, tenant)
        corouted = []

    if dual_detected:
        ordered_segments = []
        for key in ("president", "commission", "primary_heading", "secondary_heading"):
            if key in headings:
                ordered_segments.append((key, headings[key]))
        for _, seg_text in ordered_segments[1:]:
            sec_dir, _ = _match_subject_directorate(seg_text, configured_departments)
            if sec_dir and sec_dir != primary_dir and sec_dir not in corouted:
                corouted.append(sec_dir)
        if not corouted and len(ordered_segments) >= 2:
            fallback_node = next(
                (n for n in allowed_nodes if n != primary_dir and n != "General Administration / Manual Review"),
                None,
            )
            if fallback_node:
                corouted.append(fallback_node)
        basis = f"{basis} | Dual-heading co-route ({', '.join(corouted) or 'none'})."

    audit_trace = {
        "rule_version": "dual-heading-v1",
        "tracking_id": str(proposal.get("tracking_id") or ""),
        "source_type": str(proposal.get("source_type") or ""),
        "dual_heading_detected": dual_detected,
        "headings": headings,
        "primary_directorate": primary_dir,
        "corouted_stakeholders": corouted,
        "routing_basis": basis,
    }
    return {
        "primary_directorate": primary_dir,
        "corouted_stakeholders": corouted,
        "dual_heading_detected": dual_detected,
        "headings": headings,
        "routing_basis": basis,
        "audit_trace": audit_trace,
    }


def _proposal_directorate(
    proposal: Mapping[str, Any],
    tenant: Mapping[str, Any],
) -> tuple[str, str]:
    details = _resolve_proposal_routing_details(proposal, tenant)
    return details["primary_directorate"], details["routing_basis"]


def _masked_compliance_reference(value: str) -> str:
    normalized = value.strip()
    if not normalized:
        return ""
    return f"***{normalized[-4:]}" if len(normalized) > 4 else "***"


def _load_proposal_intake_compliance(
    tenant_slug: str,
    proposal: Mapping[str, Any],
) -> dict[str, Any]:
    source_type = str(proposal.get("source_type") or "").strip().lower()
    tracking_id = str(proposal.get("tracking_id") or "").strip()
    source_tables = {
        "physical": ("physical_proposals", "tracking_id"),
        "unsolicited": ("unsolicited_proposals", "submission_id"),
        "solicited": ("clearance_passes", "qr_pass_id"),
    }
    if source_type not in source_tables or not tracking_id:
        return {}
    table, identifier_column = source_tables[source_type]

    try:
        with db.get_connection() as connection:
            table_exists = connection.execute(
                """
                SELECT 1 FROM sqlite_master
                WHERE type = 'table' AND name = ?
                """,
                (table,),
            ).fetchone()
            if table_exists is None:
                return {}
            available_columns = {
                row["name"]
                for row in connection.execute(
                    f'PRAGMA table_info("{table}")'
                ).fetchall()
            }
            if not {"tenant_slug", identifier_column}.issubset(available_columns):
                return {}

            column_sources = {
                "cac_registration_number": ("cac_registration_number",),
                "tin_number": ("tin_number", "tax_identification_number"),
                "sector": ("sector",),
                "statutory_declaration_accepted": (
                    "statutory_declaration_accepted",
                ),
                "compliance_declared_at": ("compliance_declared_at",),
            }
            selected_columns = {}
            for output_name, candidates in column_sources.items():
                selected_columns[output_name] = next(
                    (
                        column_name
                        for column_name in candidates
                        if column_name in available_columns
                    ),
                    None,
                )
            source_columns = list(
                dict.fromkeys(
                    column_name
                    for column_name in selected_columns.values()
                    if column_name is not None
                )
            )
            if not source_columns:
                return {}
            selected_sql = ", ".join(f'"{name}"' for name in source_columns)
            row = connection.execute(
                f'SELECT {selected_sql} '
                f'FROM "{table}" WHERE tenant_slug = ? AND "{identifier_column}" = ?',
                (tenant_slug, tracking_id),
            ).fetchone()
    except sqlite3.Error:
        logging.exception(
            "Could not load optional intake compliance metadata for %s.",
            tracking_id,
        )
        return {}

    if row is None:
        return {}
    record = dict(row)
    return {
        output_name: record.get(source_name) if source_name is not None else None
        for output_name, source_name in selected_columns.items()
    }


def _local_compliance_results(
    proposal: Mapping[str, Any],
    sector: str,
    references: Mapping[str, str],
) -> list[dict[str, str]]:
    universal_values = {
        "CAC": (
            str(proposal.get("cac_registration_number") or "").strip()
            or references.get("CAC", "").strip()
        ),
        "TIN": (
            str(proposal.get("tax_identification_number") or "").strip()
            or references.get("TIN", "").strip()
        ),
        "KYB": references.get("KYB", "").strip(),
        "EFCC": references.get("EFCC", "").strip(),
        "PenCom": references.get("PenCom", "").strip(),
    }
    results = []
    for check_name in ("CAC", "TIN", "KYB", "EFCC", "PenCom"):
        reference = universal_values[check_name]
        results.append(
            {
                "check_name": check_name,
                "verification_status": (
                    "PROVIDED_UNVERIFIED" if reference else "MISSING"
                ),
                "registry_source": "Local field-presence screening; no registry connector configured",
                "credential_reference": _masked_compliance_reference(reference),
                "result_details": (
                    "A credential or supporting reference is present; "
                    "the issuing registry has not been queried."
                    if reference
                    else "No credential or supporting reference was provided."
                ),
            }
        )

    for check_name, applicable_sector in _SECTOR_COMPLIANCE_CHECKS.items():
        if sector != applicable_sector:
            results.append(
                {
                    "check_name": check_name,
                    "verification_status": "NOT_APPLICABLE",
                    "registry_source": "Sector applicability rule",
                    "credential_reference": "",
                    "result_details": f"Proposal sector is {sector}.",
                }
            )
            continue
        reference = references.get(check_name, "").strip()
        results.append(
            {
                "check_name": check_name,
                "verification_status": (
                    "PROVIDED_UNVERIFIED" if reference else "MISSING"
                ),
                "registry_source": "Local field-presence screening; no registry connector configured",
                "credential_reference": _masked_compliance_reference(reference),
                "result_details": (
                    "A supporting reference is present; the sector registry "
                    "has not been queried."
                    if reference
                    else "This sector-specific credential was not provided."
                ),
            }
        )
    return results


def _configured_prembly_credentials() -> tuple[str | None, str | None]:
    api_key = (
        os.environ.get("PREMBLY_API_KEY") or os.environ.get("PREMBLY_SECRET_KEY") or ""
    ).strip()
    app_id = (os.environ.get("PREMBLY_APP_ID") or "").strip()
    if api_key and app_id:
        return api_key, app_id
    try:
        secrets = st.secrets
        api_key = (
            api_key
            or str(
                secrets.get("PREMBLY_API_KEY")
                or secrets.get("PREMBLY_SECRET_KEY")
                or ""
            ).strip()
        )
        app_id = app_id or str(secrets.get("PREMBLY_APP_ID") or "").strip()
    except (KeyError, StreamlitSecretNotFoundError):
        return None, None
    if not api_key:
        return None, None
    if not app_id:
        return None, None
    return api_key, app_id


def _run_statutory_compliance_screening(
    proposal: Mapping[str, Any],
    sector: str,
    references: Mapping[str, str],
) -> list[dict[str, str]]:
    checks = _local_compliance_results(proposal, sector, references)
    cac_reference = (
        str(proposal.get("cac_registration_number") or "").strip()
        or references.get("CAC", "").strip()
    )
    if not cac_reference:
        return checks

    api_key, app_id = _configured_prembly_credentials()
    if not api_key or not app_id:
        return checks

    cac_check = next(check for check in checks if check["check_name"] == "CAC")

    def mark_cac_for_manual_review(details: str) -> None:
        cac_check.update(
            {
                "verification_status": "MANUAL_REVIEW",
                "registry_source": "Prembly CAC registry",
                "result_details": details,
            }
        )

    clean_reference = re.sub(r"^(?:RC|BN)\s*", "", cac_reference, flags=re.IGNORECASE)
    company_type = "BN" if cac_reference.strip().upper().startswith("BN") else "RC"
    import requests

    try:
        response = requests.post(
            "https://api.prembly.com/identitypass/verification/cac",
            json={"rc_number": clean_reference, "company_type": company_type},
            headers={
                "x-api-key": api_key,
                "app-id": app_id,
                "Content-Type": "application/json",
            },
            timeout=12,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.RequestException, ValueError):
        logging.warning(
            "Prembly CAC verification was unavailable for proposal %s.",
            proposal.get("tracking_id"),
        )
        mark_cac_for_manual_review(
            "Lookup API network isn't accessible at the moment - let's do it later. Screening continues with manual review available."
        )
        return checks
    if not isinstance(payload, Mapping):
        mark_cac_for_manual_review(
            "Prembly returned an unreadable response; confirm this reference manually."
        )
        return checks

    if payload.get("status") is not True:
        mark_cac_for_manual_review(
            "Prembly did not confirm a match; verify this reference with the "
            "issuing authority."
        )
        return checks

    data = payload.get("data")
    if not isinstance(data, Mapping):
        mark_cac_for_manual_review(
            "Prembly returned no entity details; confirm this reference manually."
        )
        return checks
    company_status = str(data.get("company_status") or "UNKNOWN").strip().upper()
    verification_status = (
        "VERIFIED"
        if company_status == "ACTIVE"
        else (
            "FAILED"
            if company_status in {"INACTIVE", "DORMANT", "DISSOLVED", "CANCELLED"}
            else "MANUAL_REVIEW"
        )
    )
    cac_check.update(
        {
            "verification_status": verification_status,
            "registry_source": "Prembly CAC registry",
            "result_details": (f"Prembly returned company status {company_status}."),
        }
    )
    registry_tin = data.get(
        "tax_identification_number",
        data.get("tin"),
    )
    if isinstance(registry_tin, str) and registry_tin.strip():
        tin_check = next(check for check in checks if check["check_name"] == "TIN")
        if registry_tin.strip().casefold() not in {
            "not listed on registry",
            "not verified",
            "unverified",
            "n/a",
            "none",
        }:
            tin_check.update(
                {
                    "verification_status": "VERIFIED",
                    "registry_source": "Prembly CAC registry",
                    "credential_reference": _masked_compliance_reference(registry_tin),
                    "result_details": "Prembly returned a TIN for the matched entity.",
                }
            )
    return checks


def _generate_departmental_executive_summary(
    proposal: Mapping[str, Any],
    directorate: str,
    sector: str,
    appraisal_notes: str,
    checks: list[Mapping[str, Any]],
) -> str:
    present = sum(
        check.get("verification_status") == "PROVIDED_UNVERIFIED" for check in checks
    )
    missing = sum(check.get("verification_status") == "MISSING" for check in checks)
    notes = appraisal_notes.strip()
    note_sentence = f" Directorate appraisal: {notes}" if notes else ""
    external_checks = sorted(
        {
            str(check.get("registry_source"))
            for check in checks
            if check.get("registry_source") == "Prembly CAC registry"
        }
    )
    registry_sentence = (
        "External registry lookups were attempted for "
        + ", ".join(external_checks)
        + "."
        if external_checks
        else "No external statutory registries were queried."
    )
    return (
        f"{proposal.get('organization_name') or 'The submitting organization'} "
        f"submitted “{proposal.get('proposal_title') or 'Untitled proposal'}” "
        f"({proposal.get('tracking_id')}) for review by {directorate}. "
        f"Sector: {sector}. The local screening recorded {present} credential "
        f"references as provided but unverified and {missing} as missing; no "
        f"local status should be treated as proof of compliance. "
        f"{registry_sentence}{note_sentence}"
    )


def _render_departmental_directorate_interface(
    tenant: Mapping[str, Any],
    tenant_slug: str,
    identity: Mapping[str, Any],
) -> None:
    role = str(identity.get("role") or "")
    admin_roles = {"admin", "tenant_admin"}
    if role not in admin_roles | {"directorate_staff"}:
        return

    st.divider()
    st.header("Departmental Evaluation & Statutory Compliance")
    st.caption(
        "Directorate access is restricted to this tenant. The screening runner "
        "checks submitted fields locally. If Prembly credentials are configured, "
        "only the CAC reference is sent for a CAC/TIN registry lookup; no proposal "
        "document or summary is sent. EFCC, PenCom, NAFDAC, COREN, NSCDC, and "
        "NITDA still require their own authorized registry integrations."
    )
    feedback_key = _tenant_key(
        tenant_slug,
        "internal",
        "departmental_review_feedback",
    )
    feedback = st.session_state.pop(feedback_key, None)
    if isinstance(feedback, tuple) and len(feedback) == 2:
        feedback_level, feedback_message = feedback
        if feedback_level == "success":
            st.success(feedback_message)
        elif feedback_level == "error":
            st.error(feedback_message)
    directorate_nodes = _tenant_directorate_nodes(tenant)
    if role in admin_roles:
        directorate = st.selectbox(
            "Directorate review node",
            options=directorate_nodes,
            key=_tenant_key(tenant_slug, "internal", "departmental_directorate"),
        )
    else:
        directorate = str(identity.get("directorate") or "").strip()
        if not directorate:
            st.error(
                "This directorate account has no assigned directorate. Configure "
                "the account's directorate field before opening departmental review."
            )
            return
        if directorate not in directorate_nodes:
            st.error(
                "This account's assigned directorate is not configured for this tenant."
            )
            return
        st.info(f"Assigned directorate: **{directorate}**")

    try:
        proposals = db.get_tenant_governance_proposals(tenant_slug)
        routed_proposals = []
        for proposal in proposals:
            routing_details = _resolve_proposal_routing_details(proposal, tenant)
            proposal_route = routing_details["primary_directorate"]
            routing_basis = routing_details["routing_basis"]
            proposal_with_route = dict(proposal)
            proposal_with_route["routed_directorate"] = proposal_route
            proposal_with_route["routing_basis"] = routing_basis
            proposal_with_route["corouted_stakeholders"] = routing_details["corouted_stakeholders"]
            proposal_with_route["routing_audit"] = routing_details["audit_trace"]
            db.save_departmental_review_dossier(
                tenant_slug=tenant_slug,
                tracking_id=str(proposal["tracking_id"]),
                source_type=str(proposal["source_type"]),
                organization_name=str(proposal["organization_name"]),
                proposal_title=str(proposal["proposal_title"]),
                routed_directorate=proposal_route,
                submitted_at=str(proposal.get("submitted_at") or ""),
                sector=(
                    str(proposal.get("sector") or "")
                    if proposal.get("sector") is not None
                    else None
                ),
            )
            if proposal_route == directorate:
                routed_proposals.append(proposal_with_route)
        queue = db.get_departmental_review_queue(tenant_slug, directorate)
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not load departmental queue for %s / %s.",
            tenant_slug,
            directorate,
        )
        st.error("The departmental proposal queue could not be loaded.")
        return

    st.subheader(f"Incoming proposals · {directorate}")
    if not routed_proposals:
        st.info("No proposals are currently routed to this directorate.")
        return
    proposals_by_id = {
        str(proposal["tracking_id"]): proposal for proposal in routed_proposals
    }
    queue_by_id = {str(item["tracking_id"]): item for item in queue}
    proposal_ids = list(proposals_by_id)
    selected_id = st.selectbox(
        "Select a proposal dossier",
        options=proposal_ids,
        format_func=lambda tracking_id: (
            f"{proposals_by_id[tracking_id]['proposal_title']} · "
            f"{proposals_by_id[tracking_id]['organization_name']} · "
            f"{tracking_id}"
        ),
        key=_tenant_key(tenant_slug, "internal", f"departmental_select_{directorate}"),
    )
    proposal = proposals_by_id[selected_id]
    intake_compliance = _load_proposal_intake_compliance(tenant_slug, proposal)
    for field_name, field_value in intake_compliance.items():
        if field_value is not None:
            proposal[field_name] = field_value
    review_record = queue_by_id.get(selected_id, {})
    st.write("Source:", str(proposal.get("source_type") or "").title())
    st.write("Organization:", proposal["organization_name"])
    st.write("Proposal:", proposal["proposal_title"])
    st.write("Tracking ID:", proposal["tracking_id"])
    st.write("Routing basis:", proposal["routing_basis"])
    corouted = proposal.get("corouted_stakeholders") or []
    if corouted:
        st.write("Co-routed stakeholders:", ", ".join(str(item) for item in corouted))
    if proposal.get("routing_audit"):
        with st.expander("Routing audit trace", expanded=False):
            st.json(proposal["routing_audit"])
    cac_value = str(proposal.get("cac_registration_number") or "").strip()
    tin_value = str(
        proposal.get("tin_number")
        or proposal.get("tax_identification_number")
        or ""
    ).strip()

    inferred_sector = "Other / Not specified"
    title_lower = str(proposal["proposal_title"]).casefold()
    if any(term in title_lower for term in ("food", "consumable", "medicine", "drug")):
        inferred_sector = "Food / Consumables"
    elif any(
        term in title_lower
        for term in ("engineering", "construction", "bridge", "road", "infrastructure")
    ):
        inferred_sector = "Engineering / Infrastructure"
    elif any(term in title_lower for term in ("security", "guard", "surveillance")):
        inferred_sector = "Private Security"
    elif any(
        term in title_lower
        for term in ("software", "digital", "ict", "technology", "data")
    ):
        inferred_sector = "IT & Software"
    stored_sector = str(review_record.get("sector") or "").strip()
    declared_sector = str(proposal.get("sector") or "").strip()
    preferred_sector = (
        stored_sector
        if stored_sector in _DEPARTMENTAL_SECTORS
        else (
            declared_sector
            if declared_sector in _DEPARTMENTAL_SECTORS
            else inferred_sector
        )
    )
    sector = st.selectbox(
        "Proposal sector for applicability rules",
        options=_DEPARTMENTAL_SECTORS,
        index=_DEPARTMENTAL_SECTORS.index(preferred_sector),
        key=_tenant_key(
            tenant_slug,
            "internal",
            f"departmental_sector_{selected_id}",
        ),
    )
    declaration_recorded = proposal.get("statutory_declaration_accepted") in (
        True,
        1,
        "1",
        "true",
        "True",
        "yes",
        "accepted",
    )
    declaration_timestamp = str(
        proposal.get("compliance_declared_at") or ""
    ).strip()
    with st.container():
        st.markdown("#### Intake compliance & declaration")
        summary_col_a, summary_col_b = st.columns(2)
        summary_col_a.write(
            "CAC registration number:",
            _masked_compliance_reference(cac_value) if cac_value else "Not provided",
        )
        summary_col_b.write(
            "TIN:",
            _masked_compliance_reference(tin_value) if tin_value else "Not provided",
        )
        st.write("Declared sector:", declared_sector or "Not recorded")
        st.write("Effective review sector:", sector)
        st.write(
            "Statutory / NDPA declaration:",
            (
                f"Recorded · {declaration_timestamp or 'timestamp not recorded'}"
                if declaration_recorded
                else "Not recorded / pending"
            ),
        )
    manual_route_options = list(_tenant_directorate_nodes(tenant))
    if "General Administration / Manual Review" not in manual_route_options:
        manual_route_options.append("General Administration / Manual Review")
    if directorate not in manual_route_options:
        manual_route_options.insert(0, directorate)
    target_directorate = st.selectbox(
        "Manual triage / department routing override",
        options=manual_route_options,
        index=manual_route_options.index(directorate),
        key=_tenant_key(
            tenant_slug,
            "internal",
            f"departmental_reroute_{selected_id}_{directorate}",
        ),
    )
    if target_directorate != directorate and st.button(
        "Apply department routing override",
        key=_tenant_key(
            tenant_slug,
            "internal",
            f"departmental_reroute_btn_{selected_id}_{directorate}",
        ),
    ):
        try:
            db.save_departmental_review_dossier(
                tenant_slug=tenant_slug,
                tracking_id=str(proposal["tracking_id"]),
                source_type=str(proposal["source_type"]),
                organization_name=str(proposal["organization_name"]),
                proposal_title=str(proposal["proposal_title"]),
                routed_directorate=target_directorate,
                submitted_at=str(proposal.get("submitted_at") or ""),
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError):
            logging.exception("Departmental routing override failed for %s.", selected_id)
            st.error("Could not update departmental routing for this proposal.")
        else:
            st.rerun()
    references: dict[str, str] = {}
    with st.expander("Optional registry identifiers / evidence references"):
        for check_name, label in (
            ("CAC", "CAC registration reference (if not supplied)"),
            ("TIN", "Tax identification number (if not supplied)"),
            ("KYB", "KYB / beneficial ownership evidence reference"),
            ("EFCC", "EFCC clearance reference"),
            ("PenCom", "PenCom compliance reference"),
            ("NAFDAC", "NAFDAC license/reference"),
            ("COREN", "COREN registration/reference"),
            ("NSCDC", "NSCDC license/reference"),
            ("NITDA", "NITDA registration/reference"),
        ):
            references[check_name] = st.text_input(
                label,
                max_chars=120,
                key=_tenant_key(
                    tenant_slug,
                    "internal",
                    f"compliance_{check_name}_{selected_id}",
                ),
            )
    if st.button(
        "One-Click Statutory Compliance Deep-Search",
        type="primary",
        key=_tenant_key(tenant_slug, "internal", f"screen_{selected_id}"),
    ):
        checks = _run_statutory_compliance_screening(
            proposal,
            sector,
            references,
        )
        if _evaluate_bid_integrity_package is not None:
            try:
                _pkg_records = [
                    {
                        "code": chk["check_name"],
                        "status": chk["verification_status"],
                        "reference": chk["credential_reference"],
                    }
                    for chk in checks
                    if chk.get("verification_status") != "NOT_APPLICABLE"
                ]
                _pkg_kyb = {
                    "rc_number": str(proposal.get("cac_registration_number") or references.get("CAC") or "").strip(),
                    "tin": str(proposal.get("tax_identification_number") or references.get("TIN") or "").strip(),
                }
                _pkg_report = _evaluate_bid_integrity_package(
                    kyb_data=_pkg_kyb,
                    statutory_records=_pkg_records,
                )
                _cac_chk = next((c for c in checks if c.get("check_name") == "CAC"), None)
                if _cac_chk is not None:
                    _flags = ", ".join(_pkg_report.get("blocking_flags") or _pkg_report.get("review_flags") or ["NONE"])
                    _cac_chk["result_details"] = (
                        f"{_cac_chk['result_details']} "
                        f"[Bid Integrity: {_pkg_report['package_status']} | Flags: {_flags}]"
                    )
            except Exception:
                logging.exception("Bid integrity package check failed during screening for %s.", selected_id)
        try:
            db.save_statutory_compliance_checks(
                tenant_slug=tenant_slug,
                tracking_id=selected_id,
                directorate=directorate,
                sector=sector,
                checks=checks,
                checked_by=str(identity["username"]),
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError):
            logging.exception(
                "Statutory screening failed for %s in %s.",
                selected_id,
                tenant_slug,
            )
            st.error("The statutory screening results could not be saved.")
        else:
            cac_check = next(check for check in checks if check["check_name"] == "CAC")
            screening_message = (
                "Prembly CAC lookup completed with status "
                f"{cac_check['verification_status']}; other registry states "
                "remain locally screened and unverified."
                if cac_check["registry_source"] == "Prembly CAC registry"
                else "Local credential-presence screening completed. External "
                "registry verification is still required."
            )
            st.session_state[feedback_key] = (
                "success",
                screening_message,
            )
            st.rerun()

    try:
        dossier = db.get_departmental_review_dossier(tenant_slug, selected_id)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load review details for %s.", selected_id)
        st.error("Compliance and appraisal details could not be loaded.")
        return
    if dossier is None:
        st.error("This proposal is no longer available in the tenant review queue.")
        return
    if dossier["compliance_checks"]:
        st.markdown("#### Statutory compliance matrix")
        status_labels = {
            "PROVIDED_UNVERIFIED": "🟢 Provided · unverified",
            "MISSING": "🔴 Missing",
            "NOT_APPLICABLE": "⚪ Not applicable",
            "VERIFIED": "🟢 Registry verified",
            "FAILED": "🔴 Registry check failed",
            "MANUAL_REVIEW": "🟡 Manual review required",
        }
        st.dataframe(
            [
                {
                    "Registry": check["check_name"],
                    "Status": status_labels.get(
                        check["verification_status"],
                        check["verification_status"],
                    ),
                    "Reference": check["credential_reference"] or "—",
                    "Result": check["result_details"],
                    "Checked at": check["checked_at"],
                }
                for check in dossier["compliance_checks"]
            ],
            use_container_width=True,
            hide_index=True,
        )
        st.caption(
            "Green means a credential reference was supplied or externally "
            "verified as labeled; provided/unverified is not proof of compliance."
        )
    else:
        st.info("Run the screening action to create the compliance matrix.")

    import sector_logic

    def _dossier_llm_complete(prompt: str) -> str:
        return sector_logic.generate_executive_ai_consultation(
            f"Directorate review node: {directorate}",
            prompt,
            "summary",
            tenant_id=tenant_slug,
        )

    render_dossier_summary_panel(
        llm_complete_fn=_dossier_llm_complete,
        country_scope=st.session_state.get(
            _tenant_key(tenant_slug, "internal", "dossier_country")
        ),
        ui_lang=st.session_state.get(
            _tenant_key(tenant_slug, "internal", "dossier_lang"),
            "en",
        ),
        max_words=350,
        key_prefix=_tenant_key(
            tenant_slug,
            "internal",
            f"dossier_summary_{directorate}_{selected_id}",
        ),
    )

    st.markdown("#### Departmental appraisal & sign-off")
    notes_key = _tenant_key(tenant_slug, "internal", f"appraisal_notes_{selected_id}")
    summary_key = _tenant_key(
        tenant_slug, "internal", f"appraisal_summary_{selected_id}"
    )
    st.text_area(
        "Official departmental appraisal notes",
        value=str(dossier.get("appraisal_notes") or ""),
        max_chars=8_000,
        key=notes_key,
    )
    st.text_area(
        "Executive proposal summary",
        value=str(dossier.get("executive_summary") or ""),
        max_chars=4_000,
        key=summary_key,
        help="Generated locally from dossier fields and appraisal notes; no external AI service is called.",
    )
    if st.button(
        "Generate executive proposal summary",
        key=_tenant_key(tenant_slug, "internal", f"generate_summary_{selected_id}"),
    ):
        summary = _generate_departmental_executive_summary(
            proposal,
            directorate,
            sector,
            str(st.session_state.get(notes_key, "")),
            dossier["compliance_checks"],
        )
        st.session_state[summary_key] = summary
        st.rerun()

    def save_appraisal(status: str, push_to_apex: bool = False) -> bool:
        try:
            saved = db.save_departmental_appraisal(
                tenant_slug=tenant_slug,
                tracking_id=selected_id,
                directorate=directorate,
                appraiser=str(identity["username"]),
                appraisal_notes=str(st.session_state.get(notes_key, "")),
                executive_summary=str(st.session_state.get(summary_key, "")),
                signoff_status=status,
                push_to_apex=push_to_apex,
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
            logging.exception(
                "Departmental appraisal save failed for %s.",
                selected_id,
            )
            st.error(f"The departmental appraisal could not be saved: {exc}")
            return False
        st.session_state[feedback_key] = (
            "success",
            f"Appraisal saved as {saved['signoff_status']}."
            + (" Pushed to Apex Command." if push_to_apex else ""),
        )
        return True

    save_col, approve_col, query_col, reject_col, apex_col = st.columns(5)
    if save_col.button(
        "Save pending",
        key=_tenant_key(tenant_slug, "internal", f"appraisal_pending_{selected_id}"),
    ):
        if save_appraisal("Pending"):
            st.rerun()
    if approve_col.button(
        "Approve",
        key=_tenant_key(tenant_slug, "internal", f"appraisal_approve_{selected_id}"),
    ):
        if save_appraisal("Approved"):
            st.rerun()
    if query_col.button(
        "Query",
        key=_tenant_key(tenant_slug, "internal", f"appraisal_query_{selected_id}"),
    ):
        if save_appraisal("Queried"):
            st.rerun()
    if reject_col.button(
        "Reject",
        key=_tenant_key(tenant_slug, "internal", f"appraisal_reject_{selected_id}"),
    ):
        if save_appraisal("Rejected"):
            st.rerun()
    if apex_col.button(
        "Push to Apex Command",
        type="primary",
        key=_tenant_key(tenant_slug, "internal", f"appraisal_apex_{selected_id}"),
    ):
        if save_appraisal(
            "Pending",
            push_to_apex=True,
        ):
            st.rerun()

    packet_lines = [
        "NEXUSVAULT — Departmental Proposal Dossier",
        f"Tenant: {tenant_slug}",
        f"Directorate: {directorate}",
        f"Tracking ID: {selected_id}",
        f"Source: {proposal.get('source_type')}",
        f"Organization: {proposal.get('organization_name')}",
        f"Proposal: {proposal.get('proposal_title')}",
        f"Submission date: {proposal.get('submission_date') or proposal.get('submitted_at') or 'Not recorded'}",
        f"Sector: {sector}",
        f"Appraisal status: {dossier.get('signoff_status') or 'Pending'}",
        "",
        "Statutory screening (local presence checks only; not registry verification):",
    ]
    packet_lines.extend(
        f"- {check['check_name']}: {check['verification_status']} — "
        f"{check['result_details']}"
        for check in dossier["compliance_checks"]
    )
    packet_lines.extend(
        [
            "",
            "Departmental appraisal:",
            str(dossier.get("appraisal_notes") or st.session_state.get(notes_key, "")),
            "",
            "Executive summary:",
            str(
                dossier.get("executive_summary")
                or st.session_state.get(summary_key, "")
            ),
        ]
    )
    st.download_button(
        "Download / Print Dossier Packet",
        data="\n".join(packet_lines),
        file_name=f"{selected_id}-departmental-dossier.txt",
        mime="text/plain",
        key=_tenant_key(tenant_slug, "internal", f"download_dossier_{selected_id}"),
    )
    st.caption(
        "Open the downloaded dossier packet and use your browser/OS print command."
    )
    if st.button(
        "Prepare original uploaded proposal document",
        key=_tenant_key(
            tenant_slug,
            "internal",
            f"prepare_source_document_{selected_id}",
        ),
    ):
        from cryptography.fernet import InvalidToken

        try:
            from sector_logic import get_departmental_proposal_document

            source_filename, source_bytes = get_departmental_proposal_document(
                tenant_slug,
                selected_id,
            )
        except (
            FileNotFoundError,
            InvalidToken,
            OSError,
            RuntimeError,
            sqlite3.Error,
            ValueError,
        ) as exc:
            logging.exception(
                "Could not prepare source proposal document %s.",
                selected_id,
            )
            st.error(f"The original proposal document is unavailable: {exc}")
        else:
            st.session_state[
                _tenant_key(
                    tenant_slug,
                    "internal",
                    f"source_document_{selected_id}",
                )
            ] = {
                "filename": source_filename,
                "bytes": source_bytes,
            }
            st.rerun()

    source_document = st.session_state.get(
        _tenant_key(
            tenant_slug,
            "internal",
            f"source_document_{selected_id}",
        )
    )
    if isinstance(source_document, Mapping):
        source_filename = str(source_document.get("filename") or "proposal")
        source_bytes = source_document.get("bytes")
        if isinstance(source_bytes, bytes):
            st.download_button(
                "Download original uploaded document",
                data=source_bytes,
                file_name=Path(source_filename).name,
                mime=(
                    "application/pdf"
                    if Path(source_filename).suffix.lower() == ".pdf"
                    else (
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                        if Path(source_filename).suffix.lower() == ".docx"
                        else "application/octet-stream"
                    )
                ),
                key=_tenant_key(
                    tenant_slug,
                    "internal",
                    f"download_source_document_{selected_id}",
                ),
            )


def _validate_physical_proposal_document(filename: str, document_bytes: bytes) -> None:
    if not document_bytes:
        raise ValueError("The scanned proposal document is empty.")
    if len(document_bytes) > 25 * 1024 * 1024:
        raise ValueError("Scanned proposal documents must be 25 MB or smaller.")

    extension = Path(filename).suffix.lower()
    if extension == ".pdf":
        if not document_bytes.startswith(b"%PDF-"):
            raise ValueError("The uploaded file does not have a valid PDF signature.")
        return
    if extension not in {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}:
        raise ValueError("Upload a PDF or supported image file.")

    try:
        with Image.open(BytesIO(document_bytes)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("The uploaded file is not a valid image.") from exc


_DIRECTORATE_SUBJECT_RULES = (
    (
        "Information and Communications Technology",
        (
            "ict",
            "technology",
            "digital",
            "software",
            "cybersecurity",
            "data",
            "network",
        ),
    ),
    (
        "Works and Infrastructure",
        (
            "construction",
            "building",
            "road",
            "infrastructure",
            "facility",
            "water",
            "power",
        ),
    ),
    (
        "Finance and Treasury",
        ("finance", "tax", "budget", "treasury", "payment", "accounting", "revenue"),
    ),
    (
        "Health and Social Services",
        ("health", "hospital", "medical", "clinic", "medicine", "public health"),
    ),
    (
        "Education and Research",
        ("education", "school", "university", "research", "training", "curriculum"),
    ),
    (
        "Agriculture and Environment",
        ("agriculture", "farming", "livestock", "environment", "climate", "forestry"),
    ),
    (
        "Procurement and Supply Chain",
        ("procurement", "tender", "supply", "purchase", "logistics", "contract"),
    ),
    (
        "Legal and Compliance",
        ("legal", "law", "compliance", "regulation", "policy", "statutory"),
    ),
    (
        "Security and Public Safety",
        ("security", "safety", "policing", "emergency", "defense", "surveillance"),
    ),
)
_DIRECTORATE_NODES = tuple(
    directorate for directorate, _ in _DIRECTORATE_SUBJECT_RULES
) + ("General Administration / Manual Review",)


def _recommend_proposal_directorate(
    proposal_title: str,
    tenant: Mapping[str, Any],
) -> tuple[str, str]:
    normalized_title = re.sub(r"[^a-z0-9]+", " ", proposal_title.casefold()).strip()
    matches = [
        (
            sum(keyword in normalized_title for keyword in keywords),
            directorate,
            keywords,
        )
        for directorate, keywords in _DIRECTORATE_SUBJECT_RULES
    ]
    match_count, directorate, keywords = max(matches, default=(0, "", ()))
    if match_count == 0:
        return (
            "General Administration / Manual Review",
            "No configured subject keyword matched; manual review is required.",
        )

    configured_departments = tenant.get("sub_directorates_json")
    if isinstance(configured_departments, str):
        try:
            configured_departments = json.loads(configured_departments)
        except json.JSONDecodeError:
            logging.warning(
                "Tenant %s has invalid sub-directorate configuration.",
                tenant.get("tenant_slug"),
            )
            configured_departments = []

    if isinstance(configured_departments, list):
        normalized_keywords = set(keywords)
        normalized_keywords.update(
            word for word in directorate.casefold().split() if len(word) > 3
        )
        configured_names = [
            item.get("name") if isinstance(item, Mapping) else item
            for item in configured_departments
        ]
        matching_departments = [
            name.strip()
            for name in configured_names
            if isinstance(name, str)
            and name.strip()
            and normalized_keywords.intersection(
                set(re.sub(r"[^a-z0-9]+", " ", name.casefold()).split())
            )
        ]
        if matching_departments:
            directorate = matching_departments[0]

    matched_terms = [keyword for keyword in keywords if keyword in normalized_title]
    return (
        directorate,
        "Local title-keyword match: " + ", ".join(matched_terms),
    )


def _render_physical_proposal_intake(
    tenant: Mapping[str, Any],
    tenant_slug: str,
    actor: str,
) -> None:
    st.subheader("Desk Officer Physical Proposal Intake")
    st.caption(
        "Scanned files are encrypted before storage. Directorate routing is a "
        "local keyword recommendation and should be reviewed by staff."
    )
    encryption_key = _physical_document_encryption_key()
    if encryption_key is None:
        st.error(
            "Physical proposal intake is unavailable. Configure a valid Fernet "
            "NEXUSVAULT_DOSSIER_ENCRYPTION_KEY."
        )
        return

    _render_active_guide_panel(
        f"{tenant_slug}_physical_intake",
        default_key="organization_name",
    )
    with st.form(
        key=_tenant_key(tenant_slug, "internal", "physical_proposal_form"),
        clear_on_submit=True,
    ):
        organization_name = st.text_input(
            "Name of Organization",
            max_chars=200,
            help=_get_help_text("organization_name"),
        )
        organization_address = st.text_area(
            "Address of Organization",
            max_chars=1_000,
            help=_get_help_text("organization_address"),
        )
        cac_registration_number = st.text_input(
            "CAC Registration Number",
            max_chars=100,
            help=_get_help_text("cac_registration_number"),
        )
        tin_number = st.text_input(
            "Tax Identification Number (optional; 10 digits)",
            max_chars=100,
            help=_get_help_text("tin_number"),
        )
        sector = st.selectbox(
            "Proposal sector*",
            options=_DEPARTMENTAL_SECTORS,
            key=_tenant_key(tenant_slug, "internal", "physical_proposal_sector"),
        )
        contact_phone = st.text_input(
            "Contact Phone Number",
            max_chars=40,
            help=_get_help_text("contact_phone"),
        )
        official_email = st.text_input(
            "Official Email Address",
            max_chars=254,
            help=_get_help_text("corporate_email"),
        )
        proposal_title = st.text_input(
            "Proposal Title",
            max_chars=250,
            help=_get_help_text("proposal_title"),
        )
        submission_date = st.date_input(
            "Date of Proposal Submission",
            value=date.today(),
            max_value=date.today(),
            help=_get_help_text("submission_date"),
        )
        signature_verified = st.radio(
            "Signature Verification",
            options=["Yes", "No"],
            horizontal=True,
            help=_get_help_text("signature_verified"),
        )
        statutory_declaration_accepted = st.checkbox(
            "Desk confirmation: the lodged dossier contains the vendor's required "
            "statutory and NDPA data-protection declaration.*",
            key=_tenant_key(
                tenant_slug,
                "internal",
                "physical_statutory_declaration",
            ),
        )
        scanned_document = st.file_uploader(
            "Scanned Document Upload (PDF or image file)",
            type=["pdf", "png", "jpg", "jpeg", "tif", "tiff", "webp"],
            max_upload_size=25,
            help=_get_help_text("scanned_document"),
        )
        submitted = st.form_submit_button(
            "Submit Physical Proposal",
            type="primary",
            use_container_width=True,
        )

    if submitted:
        organization_name = organization_name.strip()
        organization_address = organization_address.strip()
        cac_registration_number = cac_registration_number.strip()
        tin_number = re.sub(r"[\s-]+", "", tin_number.strip())
        contact_phone = contact_phone.strip()
        official_email = official_email.strip()
        proposal_title = proposal_title.strip()
        _, parsed_email = parseaddr(official_email)
        if tin_number and not re.fullmatch(r"\d{10}", tin_number):
            st.error("Enter a valid 10-digit TIN, or leave the field blank.")
        elif not all(
            (
                organization_name,
                organization_address,
                cac_registration_number,
                contact_phone,
                official_email,
                proposal_title,
            )
        ):
            st.error("Complete all required proposal intake fields.")
        elif not statutory_declaration_accepted:
            st.error(
                "Confirm that the statutory and NDPA declaration is present "
                "in the lodged dossier."
            )
        elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", parsed_email):
            st.error("Enter a valid official email address.")
        elif scanned_document is None:
            st.error("Upload the scanned proposal document.")
        else:
            try:
                document_bytes = scanned_document.getvalue()
                _validate_physical_proposal_document(
                    scanned_document.name,
                    document_bytes,
                )
                route, routing_basis = _recommend_proposal_directorate(
                    proposal_title,
                    tenant,
                )
                proposal_data = {
                    "organization_name": organization_name,
                    "organization_address": organization_address,
                    "cac_registration_number": cac_registration_number,
                    "contact_phone": contact_phone,
                    "official_email": parsed_email,
                    "proposal_title": proposal_title,
                    "submission_date": submission_date.isoformat(),
                    "signature_verified": signature_verified == "Yes",
                    "tin_number": tin_number,
                    "sector": sector,
                    "statutory_declaration_accepted": True,
                    "compliance_declared_at": datetime.now(timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                }
                document_sha256 = hashlib.sha256(document_bytes).hexdigest()
                duplicate_fields = db.normalize_proposal_duplicate_fields(
                    cac_registration_number,
                    organization_name,
                    proposal_title,
                )
                duplicate_matches = db.find_duplicate_physical_proposals(
                    tenant_slug=tenant_slug,
                    document_sha256=document_sha256,
                    **duplicate_fields,
                )
                result = None
                if duplicate_matches:
                    pending_key = _tenant_key(
                        tenant_slug,
                        "internal",
                        "physical_duplicate_pending",
                    )
                    pending_id = uuid.uuid4().hex
                    db.record_proposal_duplicate_event(
                        tenant_slug,
                        "physical",
                        actor,
                        duplicate_matches,
                        actor_role="front_desk",
                        ip_or_session=_security_session_identifier(),
                    )
                    st.session_state[pending_key] = {
                        "pending_id": pending_id,
                        "proposal_data": proposal_data,
                        "document_bytes": document_bytes,
                        "document_filename": scanned_document.name,
                        "routed_directorate": route,
                        "routing_basis": routing_basis,
                        "submitted_by": actor,
                        "matches": duplicate_matches,
                    }
                else:
                    from cryptography.fernet import Fernet

                    encrypted_document = Fernet(encryption_key).encrypt(document_bytes)
                    result = db.create_physical_proposal(
                        tenant_slug=tenant_slug,
                        proposal_data=proposal_data,
                        document_bytes=document_bytes,
                        document_ciphertext=encrypted_document,
                        document_filename=scanned_document.name,
                        routed_directorate=route,
                        routing_basis=routing_basis,
                        submitted_by=actor,
                        actor_role="front_desk",
                        ip_or_session=_security_session_identifier(),
                    )
            except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception(
                    "Physical proposal intake failed for tenant %s.",
                    tenant_slug,
                )
                st.error(f"The physical proposal could not be recorded: {exc}")
            else:
                if result is not None:
                    st.session_state[
                        _tenant_key(tenant_slug, "internal", "last_physical_receipt")
                    ] = result
                    st.success("Proposal acknowledged and recorded successfully.")

    pending_key = _tenant_key(
        tenant_slug,
        "internal",
        "physical_duplicate_pending",
    )
    pending_duplicate = st.session_state.get(pending_key)
    if isinstance(pending_duplicate, Mapping):
        st.warning(
            "A matching proposal already exists for this tenant. Confirm only "
            "if this is an intentional resubmission."
        )
        for match in pending_duplicate.get("matches", []):
            st.write(
                f"Prior reference: {match.get('reference') or 'Not recorded'} · "
                f"Title: {match.get('proposal_title') or 'Not recorded'} · "
                f"Submitted: {match.get('submitted_at') or 'Not recorded'}"
            )
        confirm_key = _tenant_key(
            tenant_slug,
            "internal",
            f"confirm_physical_duplicate_{pending_duplicate['pending_id']}",
        )
        confirmed = st.checkbox(
            "I reviewed the matching record and confirm this duplicate submission.",
            key=confirm_key,
        )
        confirm_col, cancel_col = st.columns(2)
        if confirm_col.button(
            "Confirm duplicate submission",
            key=f"{confirm_key}_submit",
            type="primary",
            disabled=not confirmed,
        ):
            try:
                from cryptography.fernet import Fernet

                current_key = _physical_document_encryption_key()
                if current_key is None:
                    raise ValueError("Physical proposal encryption is unavailable.")
                document_bytes = pending_duplicate["document_bytes"]
                result = db.create_physical_proposal(
                    tenant_slug=tenant_slug,
                    proposal_data=pending_duplicate["proposal_data"],
                    document_bytes=document_bytes,
                    document_ciphertext=Fernet(current_key).encrypt(document_bytes),
                    document_filename=pending_duplicate["document_filename"],
                    routed_directorate=pending_duplicate["routed_directorate"],
                    routing_basis=pending_duplicate["routing_basis"],
                    submitted_by=pending_duplicate["submitted_by"],
                    actor_role="front_desk",
                    ip_or_session=_security_session_identifier(),
                    allow_duplicate=True,
                )
            except (OSError, sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception(
                    "Confirmed physical duplicate submission failed for %s.",
                    tenant_slug,
                )
                st.error(f"The confirmed proposal could not be recorded: {exc}")
            else:
                st.session_state.pop(pending_key, None)
                st.session_state[
                    _tenant_key(tenant_slug, "internal", "last_physical_receipt")
                ] = result
                st.success("Confirmed duplicate proposal recorded successfully.")
        if cancel_col.button(
            "Cancel duplicate submission",
            key=f"{confirm_key}_cancel",
        ):
            st.session_state.pop(pending_key, None)
            st.info("Duplicate submission cancelled.")

    result = st.session_state.get(
        _tenant_key(tenant_slug, "internal", "last_physical_receipt")
    )
    if isinstance(result, Mapping):
        st.markdown("#### Intake receipt")
        st.write("Tracking ID:", result["tracking_id"])
        st.write("SHA-256 receipt:", result["receipt_hash"])
        st.write("Document SHA-256:", result["document_sha256"])
        st.write("Routing recommendation:", result["routed_directorate"])
        st.caption(result["routing_basis"])
        st.info(
            "Your proposal is acknowledged and due attention will be accorded "
            "for possible action. SMS and Email acknowledgments were simulated "
            "and queued in the notification outbox."
        )

    try:
        proposals = db.get_physical_proposals(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load physical proposals for %s.", tenant_slug)
        st.warning("Previously received physical proposals could not be loaded.")
    else:
        if proposals:
            st.markdown("#### Recent physical submissions")
            st.dataframe(
                [
                    {
                        "Tracking ID": proposal["tracking_id"],
                        "Organization": proposal["organization_name"],
                        "Proposal": proposal["proposal_title"],
                        "Submitted": proposal["submitted_at"],
                        "Directorate": proposal["routed_directorate"],
                        "Receipt SHA-256": proposal["receipt_hash"],
                    }
                    for proposal in proposals
                ],
                use_container_width=True,
            )


def _valid_gateway_endpoint(value: str, label: str) -> str:
    normalized = value.strip()
    if normalized:
        parsed = urlparse(normalized)
        if (
            parsed.scheme != "https"
            or not parsed.netloc
            or parsed.username is not None
            or parsed.password is not None
        ):
            raise ValueError(
                f"{label} must be an HTTPS URL without embedded credentials."
            )
    return normalized


def _render_executive_gateway_tab(tenant_slug: str, actor: str) -> None:
    st.subheader("Tenant Payment Gateway Configuration")
    st.caption(
        "Configure tenant-specific payment instructions and choose the active "
        "collection mode. TSA/Remita endpoints are configuration only; live "
        "provider verification remains subject to the existing Paystack integration."
    )
    try:
        config = db.get_tenant_gateway_config(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load gateway settings for %s.", tenant_slug)
        st.error("Gateway settings could not be loaded.")
        return

    config = config or {}
    tsa_default = str(config.get("tsa_endpoint") or "")
    remita_default = str(config.get("remita_endpoint") or "")
    service_head_default = str(
        config.get("service_head") or "Tender Fee/Bidding Document Fee"
    )
    fee_default = f"{Decimal(config.get('fee_amount_minor') or 0) / 100:.2f}"
    payment_modes = ("remita_tsa", "corporate_lodgment")
    configured_mode = str(config.get("payment_mode") or "corporate_lodgment")
    if configured_mode not in payment_modes:
        configured_mode = "corporate_lodgment"
    mode_key = _tenant_key(tenant_slug, "executive", "payment_mode")
    _render_active_guide_panel(f"{tenant_slug}_payment", default_key="payment_mode")
    selected_mode = st.radio(
        "Active payment mode",
        options=payment_modes,
        index=payment_modes.index(configured_mode),
        format_func=lambda mode: (
            "Government TSA / Remita"
            if mode == "remita_tsa"
            else "Corporate bank lodgment"
        ),
        horizontal=True,
        key=mode_key,
        help=_get_help_text("payment_mode"),
    )
    st.caption(
        "The selected mode becomes active when either configuration tab is saved."
    )

    def save_config(
        *,
        tsa_endpoint: str,
        tsa_key: str,
        remita_endpoint: str,
        remita_key: str,
        service_head: str,
        fee_amount: str,
        corporate_bank_name: str,
        corporate_account_number: str,
        corporate_account_name: str,
        payment_reference_prefix: str,
        lodgment_instructions: str,
    ) -> None:
        try:
            tsa_url = _valid_gateway_endpoint(tsa_endpoint, "TSA endpoint")
            remita_url = _valid_gateway_endpoint(remita_endpoint, "Remita endpoint")
            fee_decimal = Decimal(fee_amount.strip())
            if not fee_decimal.is_finite() or fee_decimal < 0:
                raise ValueError("Fee amount must be a non-negative number.")
            if fee_decimal.as_tuple().exponent < -2:
                raise ValueError("Fee amount cannot have more than two decimal places.")
            fee_minor = int(fee_decimal * 100)
            encryption_key = _physical_document_encryption_key()
            if (tsa_key.strip() or remita_key.strip()) and encryption_key is None:
                raise ValueError(
                    "A valid NEXUSVAULT_DOSSIER_ENCRYPTION_KEY is required "
                    "to save gateway credentials."
                )
            if encryption_key:
                from cryptography.fernet import Fernet

            fernet = Fernet(encryption_key) if encryption_key else None
            tsa_ciphertext = (
                fernet.encrypt(tsa_key.strip().encode("utf-8"))
                if fernet and tsa_key.strip()
                else None
            )
            remita_ciphertext = (
                fernet.encrypt(remita_key.strip().encode("utf-8"))
                if fernet and remita_key.strip()
                else None
            )
            db.save_tenant_gateway_config(
                tenant_slug=tenant_slug,
                tsa_endpoint=tsa_url,
                tsa_key_ciphertext=tsa_ciphertext,
                remita_endpoint=remita_url,
                remita_merchant_key_ciphertext=remita_ciphertext,
                service_head=service_head,
                fee_amount_minor=fee_minor,
                updated_by=actor,
                payment_mode=selected_mode,
                corporate_bank_name=corporate_bank_name,
                corporate_account_number=corporate_account_number,
                corporate_account_name=corporate_account_name,
                payment_reference_prefix=payment_reference_prefix,
                lodgment_instructions=lodgment_instructions,
            )
        except (
            InvalidOperation,
            sqlite3.Error,
            RuntimeError,
            TypeError,
            ValueError,
        ) as exc:
            logging.exception("Could not save gateway settings for %s.", tenant_slug)
            st.error(f"Gateway configuration was not saved: {exc}")
        else:
            st.success("Tenant gateway configuration saved.")
            st.session_state[
                _tenant_key(tenant_slug, "executive", "gateway_config_saved")
            ] = True
            st.rerun()

    tsa_tab, corporate_tab = st.tabs(
        [
            "🏛️ Government TSA & Remita Gateway",
            "🏢 Corporate & Institutional Bank Lodgment",
        ]
    )
    with tsa_tab:
        _render_active_guide_panel(
            f"{tenant_slug}_tsa_gateway",
            default_key="tsa_endpoint",
        )
        with st.form(
            key=_tenant_key(tenant_slug, "executive", "tsa_gateway_form"),
        ):
            tsa_endpoint = st.text_input(
                "TSA payment endpoint",
                value=tsa_default,
                key=_tenant_key(tenant_slug, "executive", "tsa_endpoint"),
                help=_get_help_text("tsa_endpoint"),
            )
            tsa_key = st.text_input(
                "TSA key (leave blank to preserve saved key)",
                type="password",
                max_chars=512,
                key=_tenant_key(tenant_slug, "executive", "tsa_key_input"),
                help=_get_help_text("tsa_key"),
            )
            remita_endpoint = st.text_input(
                "Remita payment endpoint",
                value=remita_default,
                key=_tenant_key(tenant_slug, "executive", "remita_endpoint"),
                help=_get_help_text("remita_endpoint"),
            )
            remita_key = st.text_input(
                "Remita merchant key (leave blank to preserve saved key)",
                type="password",
                max_chars=512,
                key=_tenant_key(tenant_slug, "executive", "remita_merchant_key_input"),
                help=_get_help_text("remita_key"),
            )
            service_head = st.text_input(
                "Service head",
                value=service_head_default,
                max_chars=160,
                key=_tenant_key(tenant_slug, "executive", "service_head"),
                help=_get_help_text("service_head"),
            )
            fee_amount = st.text_input(
                "Tender Fee/Bidding Document Fee (NGN)",
                value=fee_default,
                max_chars=24,
                key=_tenant_key(tenant_slug, "executive", "fee_amount"),
                help=_get_help_text("fee_amount"),
            )
            save_tsa = st.form_submit_button(
                "Save TSA / Remita configuration",
                type="primary",
            )
        if save_tsa:
            save_config(
                tsa_endpoint=tsa_endpoint,
                tsa_key=tsa_key,
                remita_endpoint=remita_endpoint,
                remita_key=remita_key,
                service_head=service_head,
                fee_amount=fee_amount,
                corporate_bank_name=str(config.get("corporate_bank_name") or ""),
                corporate_account_number=str(
                    config.get("corporate_account_number") or ""
                ),
                corporate_account_name=str(config.get("corporate_account_name") or ""),
                payment_reference_prefix=str(
                    config.get("payment_reference_prefix") or ""
                ),
                lodgment_instructions=str(config.get("lodgment_instructions") or ""),
            )

    with corporate_tab:
        _render_active_guide_panel(
            f"{tenant_slug}_corporate_gateway",
            default_key="corporate_bank_name",
        )
        with st.form(
            key=_tenant_key(tenant_slug, "executive", "corporate_gateway_form"),
        ):
            corporate_bank_name = st.text_input(
                "Bank Name",
                value=str(config.get("corporate_bank_name") or ""),
                max_chars=120,
                key=_tenant_key(tenant_slug, "executive", "corporate_bank_name"),
                help=_get_help_text("corporate_bank_name"),
            )
            corporate_account_number = st.text_input(
                "Account Number",
                value=str(config.get("corporate_account_number") or ""),
                max_chars=34,
                key=_tenant_key(tenant_slug, "executive", "corporate_account_number"),
                help=_get_help_text("corporate_account_number"),
            )
            corporate_account_name = st.text_input(
                "Account Name",
                value=str(config.get("corporate_account_name") or ""),
                max_chars=160,
                key=_tenant_key(tenant_slug, "executive", "corporate_account_name"),
                help=_get_help_text("corporate_account_name"),
            )
            payment_reference_prefix = st.text_input(
                "Payment Reference Prefix",
                value=str(config.get("payment_reference_prefix") or ""),
                max_chars=40,
                key=_tenant_key(tenant_slug, "executive", "payment_reference_prefix"),
                help=_get_help_text("payment_reference_prefix"),
            )
            lodgment_instructions = st.text_area(
                "Transfer Instructions",
                value=str(config.get("lodgment_instructions") or ""),
                max_chars=2000,
                key=_tenant_key(tenant_slug, "executive", "lodgment_instructions"),
                help=_get_help_text("lodgment_instructions"),
            )
            save_corporate = st.form_submit_button(
                "Save corporate lodgment configuration",
                type="primary",
            )
        if save_corporate:
            save_config(
                tsa_endpoint=tsa_default,
                tsa_key="",
                remita_endpoint=remita_default,
                remita_key="",
                service_head=service_head_default,
                fee_amount=fee_default,
                corporate_bank_name=corporate_bank_name,
                corporate_account_number=corporate_account_number,
                corporate_account_name=corporate_account_name,
                payment_reference_prefix=payment_reference_prefix,
                lodgment_instructions=lodgment_instructions,
            )

    if config:
        tsa_col, remita_col, fee_col = st.columns(3)
        tsa_col.metric(
            "TSA credential",
            "Configured" if config["tsa_key_configured"] else "Not configured",
        )
        remita_col.metric(
            "Remita credential",
            "Configured" if config["remita_key_configured"] else "Not configured",
        )
        fee_col.metric(
            "Configured fee",
            f"{config['currency']} {Decimal(config['fee_amount_minor']) / 100:.2f}",
        )
        st.caption(f"Last updated {config['updated_at']} by {config['updated_by']}.")


def _render_executive_financial_tab(tenant_slug: str) -> None:
    st.subheader("DFA Financial Reconciliation")
    st.caption(
        "Tenant-local payment reference ledger sourced from recorded clearance "
        "passes and provider verification events. Corporate bank references remain "
        "locked until an executive approves them; TSA/Remita configuration does "
        "not itself verify a payment."
    )
    try:
        ledger = db.get_tenant_financial_ledger(tenant_slug)
        config = db.get_tenant_gateway_config(tenant_slug)
        pending_lodgments = db.get_pending_corporate_lodgments(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load financial ledger for %s.", tenant_slug)
        st.error("The financial ledger could not be loaded.")
        return

    verified = [row for row in ledger if row["amount_minor"] is not None]
    unmatched = [row for row in ledger if row not in verified]
    verified_col, unmatched_col, fee_col = st.columns(3)
    verified_col.metric("Provider-verified payments", len(verified))
    unmatched_col.metric("Missing verification / RRR match", len(unmatched))
    fee_col.metric(
        "Configured tender fee",
        (
            f"{config['currency']} {Decimal(config['fee_amount_minor']) / 100:.2f}"
            if config
            else "Not configured"
        ),
    )
    if ledger:
        st.dataframe(
            [
                {
                    "Pass ID": row["qr_pass_id"],
                    "RFQ / Tender": row["rfq_code"],
                    "Vendor": row["vendor_name"],
                    "Payment / RRR Reference": row["payment_reference"],
                    "Proposal": row["proposal_title"],
                    "Clearance Status": row["clearance_status"],
                    "Provider": row["provider"] or "Not verified",
                    "Verified Amount": (
                        f"{row['currency']} {Decimal(row['amount_minor']) / 100:.2f}"
                        if row["amount_minor"] is not None
                        else "Not recorded"
                    ),
                    "Vendor Fee Match": (
                        (
                            "Matched"
                            if row["currency"] == config["currency"]
                            and row["amount_minor"] == config["fee_amount_minor"]
                            else "Amount / currency mismatch"
                        )
                        if config and row["amount_minor"] is not None
                        else (
                            "Not configured"
                            if not config
                            else "No provider-verified amount"
                        )
                    ),
                    "Verified At": row["verified_at"] or "—",
                }
                for row in ledger
            ],
            use_container_width=True,
        )
    else:
        st.info("No payment-reference records exist for this tenant yet.")

    st.markdown("#### Corporate lodgment review queue")
    if not pending_lodgments:
        st.info("There are no corporate transfer references awaiting review.")
        return
    for lodgment in pending_lodgments:
        st.text(
            f"{lodgment['vendor_name']} · {lodgment['email']}\n"
            f"Reference: {lodgment['payment_reference']} · "
            f"Tender: {lodgment['rfq_code']}\n"
            f"Proposal: {lodgment['proposal_title']} · "
            f"Submitted: {lodgment['submitted_at']}"
        )
        approve_col, reject_col = st.columns(2)
        if approve_col.button(
            "Approve transfer",
            key=_tenant_key(
                tenant_slug,
                "executive",
                f"approve_lodgment_{lodgment['qr_pass_id']}",
            ),
            type="primary",
        ):
            try:
                resolved = db.resolve_corporate_lodgment(
                    tenant_slug,
                    lodgment["qr_pass_id"],
                    "APPROVE",
                    "tenant_executive",
                    _security_session_identifier(),
                )
            except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception(
                    "Could not approve corporate lodgment for %s.",
                    tenant_slug,
                )
                st.error(f"The transfer could not be approved: {exc}")
            else:
                if resolved:
                    st.success("Transfer approved and clearance pass activated.")
                    st.rerun()
                st.warning("This transfer was already resolved by another session.")
        if reject_col.button(
            "Reject transfer",
            key=_tenant_key(
                tenant_slug,
                "executive",
                f"reject_lodgment_{lodgment['qr_pass_id']}",
            ),
        ):
            try:
                resolved = db.resolve_corporate_lodgment(
                    tenant_slug,
                    lodgment["qr_pass_id"],
                    "REJECT",
                    "tenant_executive",
                    _security_session_identifier(),
                )
            except (sqlite3.Error, RuntimeError, TypeError, ValueError):
                logging.exception(
                    "Could not reject corporate lodgment for %s.",
                    tenant_slug,
                )
                st.error("The transfer could not be rejected.")
            else:
                if resolved:
                    st.success("Transfer rejected; its clearance pass remains locked.")
                    st.rerun()
                st.warning("This transfer was already resolved by another session.")
        st.divider()


def _render_executive_tenders_tab(tenant_slug: str, actor: str) -> None:
    st.subheader("Tender Publishing & Time-Locks")
    st.caption(
        "Published tenders with Auto-lock enabled are locked on the first dashboard "
        "load at or after their expiration timestamp. Countdown values refresh on "
        "dashboard reruns."
    )
    if st.button(
        "Refresh countdowns and expiration locks",
        key=_tenant_key(
            tenant_slug,
            "executive",
            "refresh_tender_countdowns",
        ),
    ):
        st.rerun()
    with st.form(
        key=_tenant_key(tenant_slug, "executive", "tender_form"),
        clear_on_submit=True,
    ):
        title = st.text_input(
            "Tender title",
            max_chars=250,
            key=_tenant_key(tenant_slug, "executive", "tender_title"),
        )
        description = st.text_area(
            "Tender description",
            max_chars=4_000,
            key=_tenant_key(tenant_slug, "executive", "tender_description"),
        )
        selection_criteria = st.text_area(
            "Selection criteria (published upfront to applicants)",
            max_chars=4_000,
            key=_tenant_key(tenant_slug, "executive", "tender_selection_criteria"),
        )
        expiration = st.datetime_input(
            "Hard expiration date and time",
            value=datetime.now().astimezone() + timedelta(days=30),
            key=_tenant_key(tenant_slug, "executive", "tender_expiration"),
        )
        auto_lock = st.checkbox(
            "Automatically lock at expiration",
            value=True,
            key=_tenant_key(tenant_slug, "executive", "tender_auto_lock"),
        )
        publish_now = st.checkbox(
            "Publish immediately",
            value=False,
            key=_tenant_key(tenant_slug, "executive", "tender_publish_now"),
        )
        create_tender = st.form_submit_button(
            "Create solicited tender",
            type="primary",
        )

    if create_tender:
        try:
            if expiration.tzinfo is None:
                expiration = expiration.astimezone()
            tender = db.create_tenant_tender(
                tenant_slug=tenant_slug,
                title=title,
                description=description,
                expiration_at=expiration.isoformat(timespec="seconds"),
                auto_lock=auto_lock,
                created_by=actor,
                publish_now=publish_now,
                selection_criteria=selection_criteria,
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
            logging.exception("Could not create tender for tenant %s.", tenant_slug)
            st.error(f"The tender could not be created: {exc}")
        else:
            st.success(
                f"Tender {tender['tender_id']} created as "
                f"{tender['publishing_status']}."
            )

    try:
        tenders = db.get_tenant_tenders(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load tenders for tenant %s.", tenant_slug)
        st.error("Tenant tenders could not be loaded.")
        return
    if not tenders:
        st.info("No solicited tenders have been created for this tenant.")
        return

    now = datetime.now().astimezone()
    for tender in tenders:
        expires_at = datetime.fromisoformat(tender["expiration_at"]).astimezone()
        remaining_seconds = max(0, int((expires_at - now).total_seconds()))
        remaining_days, remainder = divmod(remaining_seconds, 86_400)
        remaining_hours, remainder = divmod(remainder, 3_600)
        remaining_minutes, remaining_seconds = divmod(remainder, 60)
        countdown = (
            f"{remaining_days}d {remaining_hours}h "
            f"{remaining_minutes}m {remaining_seconds}s"
        )
        with st.expander(
            f"{tender['title']} · {tender['publishing_status']} · {countdown}"
        ):
            st.write("Tender ID:", tender["tender_id"])
            st.write("Expiration:", tender["expiration_at"])
            st.write("Auto-lock:", "Enabled" if tender["auto_lock"] else "Disabled")
            if tender["description"]:
                st.write(tender["description"])
            action_col, lock_col, auto_col = st.columns(3)
            if tender["publishing_status"] in {"DRAFT", "LOCKED"}:
                action_label = "Publish"
                next_status = "PUBLISHED"
            else:
                action_label = "Cancel tender"
                next_status = "CANCELLED"
            if action_col.button(
                action_label,
                key=_tenant_key(
                    tenant_slug,
                    "executive",
                    f"tender_action_{tender['tender_id']}",
                ),
            ):
                try:
                    changed = db.update_tenant_tender(
                        tenant_slug,
                        tender["tender_id"],
                        next_status,
                        bool(tender["auto_lock"]),
                        actor,
                    )
                except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                    logging.exception("Tender update failed for %s.", tenant_slug)
                    st.error(f"The tender could not be updated: {exc}")
                else:
                    if changed:
                        st.rerun()
                    st.error("The tender was not found for this tenant.")
            if tender["publishing_status"] == "PUBLISHED" and lock_col.button(
                "Lock now",
                key=_tenant_key(
                    tenant_slug,
                    "executive",
                    f"tender_lock_{tender['tender_id']}",
                ),
            ):
                try:
                    changed = db.update_tenant_tender(
                        tenant_slug,
                        tender["tender_id"],
                        "LOCKED",
                        bool(tender["auto_lock"]),
                        actor,
                    )
                except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                    logging.exception("Tender lock failed for %s.", tenant_slug)
                    st.error(f"The tender could not be locked: {exc}")
                else:
                    if changed:
                        st.rerun()
                    st.error("The tender was not found for this tenant.")
            toggled_auto_lock = not bool(tender["auto_lock"])
            if auto_col.button(
                f"Turn auto-lock {'on' if toggled_auto_lock else 'off'}",
                key=_tenant_key(
                    tenant_slug,
                    "executive",
                    f"tender_autolock_{tender['tender_id']}",
                ),
            ):
                try:
                    changed = db.update_tenant_tender(
                        tenant_slug,
                        tender["tender_id"],
                        tender["publishing_status"],
                        toggled_auto_lock,
                        actor,
                    )
                except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                    logging.exception(
                        "Tender auto-lock update failed for %s.", tenant_slug
                    )
                    st.error(f"Auto-lock could not be updated: {exc}")
                else:
                    if changed:
                        st.rerun()
                    st.error("The tender was not found for this tenant.")


def _render_executive_committee_tab(tenant_slug: str, actor: str) -> None:
    st.subheader("Committee Slot Provisioning")
    st.caption(
        "Provisioning replaces the existing roster and resets all COI state. "
        "Legacy roster credentials are encrypted at rest; issue signed tender "
        "tokens below for the evaluation workspace."
    )
    encryption_key = _physical_document_encryption_key()
    roster_count = st.selectbox(
        "Committee member slots",
        options=list(range(10, 16)),
        key=_tenant_key(tenant_slug, "executive", "committee_count"),
    )
    member_values: list[tuple[str, str]] = []
    with st.container():
        for index in range(roster_count):
            name_col, email_col = st.columns(2)
            name = name_col.text_input(
                f"Member {index + 1} name",
                key=_tenant_key(tenant_slug, "executive", f"committee_name_{index}"),
            )
            email = email_col.text_input(
                f"Member {index + 1} email",
                key=_tenant_key(tenant_slug, "executive", f"committee_email_{index}"),
            )
            member_values.append((name.strip(), email.strip()))
        provision = st.button(
            "Provision committee and credentials",
            key=_tenant_key(tenant_slug, "executive", "provision_committee"),
            type="primary",
            disabled=encryption_key is None,
        )
    if encryption_key is None:
        st.warning(
            "Committee credential provisioning requires a valid "
            "NEXUSVAULT_DOSSIER_ENCRYPTION_KEY."
        )

    if provision:
        invalid_email = next(
            (
                email
                for _, email in member_values
                if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
            ),
            None,
        )
        empty_member = any(not name for name, _ in member_values)
        if empty_member:
            st.error("Enter a name for every committee member.")
        elif invalid_email is not None:
            st.error(f"Enter a valid email address for {invalid_email!r}.")
        elif encryption_key is None:
            st.error("Committee credentials cannot be encrypted.")
        else:
            from cryptography.fernet import Fernet

            fernet = Fernet(encryption_key)
            credentials = []
            db_members = []
            for name, email in member_values:
                token = secrets.token_urlsafe(32)
                member_id = f"NV-CMT-{uuid.uuid4().hex.upper()}"
                credentials.append(
                    {
                        "member_id": member_id,
                        "name": name,
                        "email": email,
                        "access_token": token,
                    }
                )
                db_members.append(
                    {
                        "member_id": member_id,
                        "name": name,
                        "email": email,
                        "encrypted_access_token": fernet.encrypt(token.encode("utf-8")),
                    }
                )
            try:
                db.replace_tenant_committee(tenant_slug, db_members, actor)
            except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                logging.exception(
                    "Could not provision committee for tenant %s.",
                    tenant_slug,
                )
                st.error(f"The committee roster was not provisioned: {exc}")
            else:
                st.session_state[
                    _tenant_key(tenant_slug, "executive", "committee_credentials")
                ] = credentials
                st.success(f"Provisioned {len(credentials)} committee member slots.")

    credentials = st.session_state.get(
        _tenant_key(tenant_slug, "executive", "committee_credentials")
    )
    if isinstance(credentials, list) and credentials:
        with st.expander("Legacy roster credentials — copy and distribute securely"):
            st.warning(
                "These plaintext tokens are retained only in this Streamlit session. "
                "They cannot be retrieved from the database later."
            )
            st.dataframe(
                [
                    {
                        "Member ID": member["member_id"],
                        "Name": member["name"],
                        "Email": member["email"],
                        "Access token": member["access_token"],
                    }
                    for member in credentials
                ],
                use_container_width=True,
            )
            if st.button(
                "Hide plaintext credentials",
                key=_tenant_key(
                    tenant_slug,
                    "executive",
                    "hide_committee_credentials",
                ),
            ):
                st.session_state.pop(
                    _tenant_key(
                        tenant_slug,
                        "executive",
                        "committee_credentials",
                    ),
                    None,
                )
                st.rerun()

    st.subheader("Issue signed committee access")
    try:
        members = db.get_tenant_committee_members(tenant_slug)
        tenders = db.get_active_solicited_tenders(tenant_slug)
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not load committee token issuance options for %s.", tenant_slug
        )
        st.error("Committee token issuance is temporarily unavailable.")
        _render_executive_committee_roster(tenant_slug, actor)
        return
    manager = _configured_committee_token_manager()
    if manager is None:
        st.warning(
            "Signed token issuance requires DOSSIER_ENCRYPTION_KEY configuration."
        )
        _render_executive_committee_roster(tenant_slug, actor)
        return
    if not members or not tenders:
        st.info(
            "A committee roster and an active tender are required to issue signed access."
        )
        _render_executive_committee_roster(tenant_slug, actor)
        return
    member_options = {member["member_id"]: member for member in members}
    tender_options = {tender["tender_id"]: tender for tender in tenders}
    with st.container():
        member_id = st.selectbox(
            "Evaluator",
            options=list(member_options),
            format_func=lambda value: f"{member_options[value]['name']} ({member_options[value]['email']})",
        )
        tender_id = st.selectbox(
            "Tender batch",
            options=list(tender_options),
            format_func=lambda value: f"{tender_options[value]['title']} ({value})",
        )
        issue = st.button(
            "Issue signed access token",
            key=_tenant_key(tenant_slug, "executive", "issue_signed_token"),
        )
    issued_key = _tenant_key(tenant_slug, "executive", "issued_signed_token")
    if issue:
        st.session_state.pop(issued_key, None)
        try:
            active_ids = {
                tender["tender_id"]
                for tender in db.get_active_solicited_tenders(tenant_slug)
            }
            current_members = db.get_tenant_committee_members(tenant_slug)
            member = next(
                (entry for entry in current_members if entry["member_id"] == member_id),
                None,
            )
            if tender_id not in active_ids or member is None:
                st.error("The evaluator or active tender is no longer available.")
            else:
                token = manager.generate_token(member["email"], tenant_slug, tender_id)
                db.log_security_audit_event(
                    tenant_slug,
                    actor,
                    "COMMITTEE_TOKEN_ISSUED",
                    {"member_id": member_id, "tender_id": tender_id},
                    _security_session_identifier(),
                )
                st.session_state[issued_key] = token
        except (sqlite3.Error, RuntimeError, TypeError, ValueError, KeyError):
            logging.exception(
                "Could not issue signed committee token for %s.", tenant_slug
            )
            st.error("The signed committee token could not be issued and recorded.")
    issued_token = st.session_state.get(issued_key)
    if isinstance(issued_token, str):
        st.code(issued_token)
        if st.button(
            "Hide signed token",
            key=_tenant_key(tenant_slug, "executive", "hide_signed_token"),
        ):
            st.session_state.pop(issued_key, None)
            st.rerun()

    _render_executive_committee_roster(tenant_slug, actor)


def _render_executive_committee_roster(tenant_slug: str, actor: str) -> None:
    try:
        members = db.get_tenant_committee_members(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load committee roster for %s.", tenant_slug)
        st.warning("The committee roster could not be loaded.")
        return
    if not members:
        st.info("No committee roster has been provisioned.")
        return

    signed_count = sum(bool(member["coi_signed"]) for member in members)
    st.metric("COI sign-offs recorded", f"{signed_count} / {len(members)}")
    st.caption(
        "Use this control only after receiving the member's signed digital COI "
        "declaration. The audit trail records the executive who attested receipt."
    )
    for member in members:
        with st.expander(f"{member['name']} · {member['email']}"):
            st.write("Member ID:", member["member_id"])
            st.write(
                "COI status:",
                "Signed" if member["coi_signed"] else "Pending",
            )
            if member["coi_signed"]:
                st.caption(f"Recorded at {member['coi_signed_at']}.")
            else:
                with st.container():
                    attested = st.checkbox(
                        "I confirm the member's signed COI declaration was received.",
                        key=_tenant_key(
                            tenant_slug,
                            "executive",
                            f"coi_attested_{member['member_id']}",
                        ),
                    )
                    record_signoff = st.button(
                        "Record received COI sign-off",
                        key=_tenant_key(
                            tenant_slug,
                            "executive",
                            f"coi_submit_{member['member_id']}",
                        ),
                        disabled=not attested,
                    )
                if record_signoff:
                    try:
                        updated = db.record_tenant_committee_coi_signoff(
                            tenant_slug,
                            member["member_id"],
                            actor,
                        )
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception(
                            "Could not record committee COI for tenant %s.",
                            tenant_slug,
                        )
                        st.error("The COI sign-off could not be recorded.")
                    else:
                        if updated:
                            st.rerun()
                        st.error("The committee member was not found.")

    _render_committee_leaderboard(tenant_slug)


def _render_committee_leaderboard(tenant_slug: str) -> None:
    st.markdown("#### Consolidated Committee Ranking")
    try:
        proposals = db.get_tenant_governance_proposals(tenant_slug)
        leaderboard = []
        reviewer_details = []
        for proposal in proposals:
            scores = db.get_consolidated_committee_scores(
                tenant_slug,
                str(proposal["tracking_id"]),
            )
            if not scores["reviewer_count"]:
                continue
            leaderboard.append(
                {
                    "Tracking ID": proposal["tracking_id"],
                    "Proposal": proposal["proposal_title"],
                    "Reviewers": scores["reviewer_count"],
                    "Technical avg": round(scores["technical_average"], 2),
                    "Financial avg": round(scores["financial_average"], 2),
                    "Compliance avg": round(scores["compliance_average"], 2),
                    "Equal-weight avg": round(scores["weighted_average"], 2),
                    "Score variance": round(scores["score_variance"], 2),
                }
            )
            reviewer_details.append((proposal, scores))
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not load committee rankings for tenant %s.",
            tenant_slug,
        )
        st.error("The committee ranking summary could not be loaded.")
        return

    if not leaderboard:
        st.info("No committee evaluations have been submitted.")
        return

    top_score = max(row["Equal-weight avg"] for row in leaderboard)
    for row in leaderboard:
        row["Recommendation"] = (
            "Recommended Winner" if row["Equal-weight avg"] == top_score else ""
        )
    st.caption(
        "Scores weight Technical, Financial, and Compliance equally (1/3 each). "
        "Variance is the population variance of reviewers' combined scores; "
        "recommendation is advisory, not an award decision."
    )
    st.dataframe(leaderboard, use_container_width=True, hide_index=True)

    st.divider()
    st.subheader("Tender Award Justification & Participant Summary Broadcast")
    try:
        all_tenders = db.get_tenant_tenders(tenant_slug)
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        all_tenders = []

    if not all_tenders:
        st.info("No tenders found for this tenant to record an award or broadcast a summary.")
    else:
        tender_choices = {
            str(t["tender_id"]): f"{t.get('title') or t['tender_id']} ({t['tender_id']})"
            for t in all_tenders
        }
        selected_tender_id = st.selectbox(
            "Select tender for award justification & summary email",
            options=list(tender_choices.keys()),
            format_func=lambda tid: tender_choices.get(tid, tid),
            key=_tenant_key(tenant_slug, "committee", "award_tender_select"),
        )
        selected_tender_obj = next(
            (t for t in all_tenders if str(t.get("tender_id")) == str(selected_tender_id)),
            {},
        )
        participants = db.get_tender_participants(tenant_slug, str(selected_tender_id))
        existing_award = db.get_tender_award(tenant_slug, str(selected_tender_id))

        criteria_text = str(selected_tender_obj.get("selection_criteria") or "").strip()
        if criteria_text:
            st.markdown(f"**Published Selection Criteria:** {criteria_text}")
        else:
            st.caption("No selection criteria text was recorded on this tender.")

        candidate_options: list[tuple[str, str, str]] = []
        for p in participants:
            candidate_options.append(
                (
                    str(p.get("qr_pass_id") or ""),
                    str(p.get("vendor_name") or "Participant"),
                    str(p.get("email") or ""),
                )
            )
        for item in leaderboard:
            tid_val = str(item.get("Tracking ID") or "")
            prop_val = str(item.get("Proposal") or "Bidder")
            if all(existing_id != tid_val for existing_id, _, _ in candidate_options):
                candidate_options.append((tid_val, prop_val, ""))

        if existing_award:
            st.success(
                f"Recorded Winner: **{existing_award.get('winning_vendor_name')}** "
                f"(`{existing_award.get('winning_tracking_id')}`) — "
                f"Decided by `{existing_award.get('decided_by')}` on `{existing_award.get('decided_at')}`."
            )
            st.markdown(f"**Award Justification:** {existing_award.get('justification')}")
            if existing_award.get("summary_sent_at"):
                st.caption(
                    f"Summary last emailed to {existing_award.get('summary_recipients_count', 0)} "
                    f"participant(s) at {existing_award.get('summary_sent_at')}."
                )

        if candidate_options:
            winner_labels = {
                f"{vid} | {vname}": (vid, vname, vemail)
                for vid, vname, vemail in candidate_options
            }
            default_label = next(
                (
                    lbl
                    for lbl, (vid, vname, _) in winner_labels.items()
                    if existing_award
                    and (
                        vid == existing_award.get("winning_tracking_id")
                        or vname == existing_award.get("winning_vendor_name")
                    )
                ),
                next(iter(winner_labels.keys())),
            )
            chosen_winner_label = st.selectbox(
                "Winning company / bid",
                options=list(winner_labels.keys()),
                index=list(winner_labels.keys()).index(default_label),
                key=_tenant_key(tenant_slug, "committee", "winner_select"),
            )
            winner_id, winner_name, winner_email = winner_labels[chosen_winner_label]
            justification_input = st.text_area(
                "Justification for selecting the winning company",
                value=str(existing_award.get("justification") or "") if existing_award else "",
                max_chars=4_000,
                key=_tenant_key(tenant_slug, "committee", "winner_justification"),
            )
            actor_name = str(
                (st.session_state.get("committee_payload") or {}).get("email")
                or st.session_state.get(_tenant_key(tenant_slug, "committee", "identity"))
                or "tender_committee"
            )
            if st.button(
                "Save tender award & justification",
                key=_tenant_key(tenant_slug, "committee", "save_award_btn"),
            ):
                try:
                    saved_award = db.record_tender_award(
                        tenant_slug=tenant_slug,
                        tender_id=str(selected_tender_id),
                        winning_tracking_id=winner_id,
                        winning_vendor_name=winner_name,
                        winning_email=winner_email,
                        justification=justification_input,
                        decided_by=actor_name,
                    )
                except (sqlite3.Error, RuntimeError, TypeError, ValueError) as exc:
                    st.error(f"Could not save award justification: {exc}")
                else:
                    existing_award = saved_award
                    st.success(
                        f"Award and justification recorded for **{saved_award['winning_vendor_name']}**."
                    )

            active_award = existing_award or db.get_tender_award(tenant_slug, str(selected_tender_id))
            participant_emails = [
                str(p.get("email") or "").strip()
                for p in participants
                if str(p.get("email") or "").strip()
            ]
            st.caption(
                f"Participating entries found: {len(participants)} "
                f"({len(participant_emails)} with email addresses)."
            )
            if st.button(
                "Email tender summary to all participants",
                key=_tenant_key(tenant_slug, "committee", "email_summary_btn"),
            ):
                if not active_award:
                    st.warning("Record a tender award and justification before emailing the summary.")
                elif not participant_emails:
                    st.warning("No participant email addresses were found for this tender.")
                else:
                    from src.utils.smtp_handler import send_tender_summary_email

                    subject = (
                        f"Tender Summary & Award Notice: "
                        f"{selected_tender_obj.get('title') or selected_tender_id}"
                    )
                    participant_lines = [
                        f"- {p.get('vendor_name') or 'Participant'} ({p.get('clearance_status') or 'Registered'})"
                        for p in participants
                    ] or ["- Participating tender applicants"]
                    body = (
                        f"Tender: {selected_tender_obj.get('title') or selected_tender_id} "
                        f"({selected_tender_id})\n"
                        f"Total Participating Entries: {len(participants)}\n"
                        f"Participants:\n" + "\n".join(participant_lines) + "\n\n"
                        f"Published Selection Criteria:\n"
                        f"{criteria_text or 'Standard evaluation criteria'}\n\n"
                        f"Selected Winning Company: {active_award.get('winning_vendor_name')} "
                        f"({active_award.get('winning_tracking_id')})\n"
                        f"Justification for Selection:\n{active_award.get('justification')}\n"
                    )
                    sent_count = 0
                    failed_msgs: list[str] = []
                    for addr in participant_emails:
                        ok, err_msg = send_tender_summary_email(addr, subject, body)
                        if ok:
                            sent_count += 1
                        else:
                            failed_msgs.append(f"{addr}: {err_msg}")
                    if sent_count > 0:
                        db.mark_tender_summary_sent(
                            tenant_slug=tenant_slug,
                            tender_id=str(selected_tender_id),
                            recipients_count=sent_count,
                            actor=actor_name,
                        )
                        st.success(
                            f"Tender summary emailed to {sent_count} of {len(participant_emails)} participant(s)."
                        )
                    if failed_msgs:
                        st.warning("Some summary emails could not be delivered: " + "; ".join(failed_msgs))
                    all_tenders_button = st.button(
                        "Email summary of ALL tenders to all participants",
                        key=_tenant_key(tenant_slug, "committee", "email_all_tenders_btn"),
                    )
                    if all_tenders_button:
                        from src.utils.smtp_handler import send_tender_summary_email

                        all_recipient_emails: list[str] = []
                        seen_all_emails: set[str] = set()
                        tender_sections: list[str] = []
                        awarded_tender_ids: list[str] = []

                        for t_item in all_tenders:
                            t_id = str(t_item.get("tender_id") or "").strip()
                            t_title = str(t_item.get("title") or t_id or "Untitled Tender").strip()
                            t_status = str(t_item.get("publishing_status") or "").strip()
                            t_criteria = str(t_item.get("selection_criteria") or "").strip() or "Standard evaluation criteria"
                            t_participants = db.get_tender_participants(tenant_slug, t_id) if t_id else []
                            t_award = db.get_tender_award(tenant_slug, t_id) if t_id else None

                            for part in t_participants:
                                p_email = str(part.get("email") or "").strip()
                                p_key = p_email.casefold()
                                if p_email and "@" in p_email and p_key not in seen_all_emails:
                                    seen_all_emails.add(p_key)
                                    all_recipient_emails.append(p_email)

                            part_lines = [
                                f"  - {part.get('vendor_name') or 'Participant'} ({part.get('clearance_status') or 'Registered'})"
                                for part in t_participants
                            ] or ["  - No registered participants recorded"]

                            if t_award:
                                if t_id:
                                    awarded_tender_ids.append(t_id)
                                outcome_block = (
                                    f"Selected Winning Company: {t_award.get('winning_vendor_name')} "
                                    f"({t_award.get('winning_tracking_id')})\n"
                                    f"Justification for Selection: {t_award.get('justification')}"
                                )
                            else:
                                outcome_block = "Outcome Status: Award Pending / Not Yet Recorded"

                            tender_sections.append(
                                f"--- Tender: {t_title} ({t_id}) ---\n"
                                f"Status: {t_status or 'N/A'}\n"
                                f"Published Selection Criteria: {t_criteria}\n"
                                f"Participants ({len(t_participants)}):\n" + "\n".join(part_lines) + "\n"
                                f"{outcome_block}"
                            )

                        if not all_recipient_emails:
                            st.warning("No participant email addresses were found across any tenders for this tenant.")
                        else:
                            all_subject = f"All Tenders Summary & Award Report ? {tenant_slug}"
                            all_body = (
                                f"Tenant: {tenant_slug}\n"
                                f"Total Tenders Reviewed: {len(all_tenders)}\n"
                                f"Total Unique Participants Emailed: {len(all_recipient_emails)}\n\n"
                                + "\n\n".join(tender_sections)
                                + "\n"
                            )
                            all_sent_count = 0
                            all_failed_msgs: list[str] = []
                            for addr in all_recipient_emails:
                                ok, err_msg = send_tender_summary_email(addr, all_subject, all_body)
                                if ok:
                                    all_sent_count += 1
                                else:
                                    all_failed_msgs.append(f"{addr}: {err_msg}")
                            if all_sent_count > 0:
                                for awarded_id in awarded_tender_ids:
                                    db.mark_tender_summary_sent(
                                        tenant_slug=tenant_slug,
                                        tender_id=awarded_id,
                                        recipients_count=all_sent_count,
                                        actor=actor_name,
                                    )
                                st.success(
                                    f"All-tenders summary emailed to {all_sent_count} of {len(all_recipient_emails)} participant(s) across {len(all_tenders)} tender(s)."
                                )
                            if all_failed_msgs:
                                st.warning("Some all-tenders summary emails could not be delivered: " + "; ".join(all_failed_msgs))
        else:
            st.info("No participating vendors or scored proposals are available yet for this tender.")
    for proposal, scores in reviewer_details:
        with st.expander(
            f"Individual scores · {proposal['tracking_id']} · "
            f"{proposal['proposal_title']}"
        ):
            st.dataframe(
                [
                    {
                        "Member": reviewer["name"],
                        "Member ID": reviewer["member_id"],
                        "Technical": reviewer["technical_score"],
                        "Financial": reviewer["financial_score"],
                        "Compliance": reviewer["compliance_score"],
                        "Combined": round(reviewer["combined_score"], 2),
                        "Submitted": reviewer["submitted_at"],
                    }
                    for reviewer in scores["reviewers"]
                ],
                use_container_width=True,
                hide_index=True,
            )


def _configured_committee_token_manager() -> Any | None:
    """Load the signing key without treating a missing key as valid."""
    if CommitteeTokenManager is None:
        logging.error(
            "Committee token authentication is unavailable: %s",
            _COMMITTEE_AUTH_IMPORT_ERROR,
        )
        return None
    key = os.environ.get("DOSSIER_ENCRYPTION_KEY", "").strip()
    if not key:
        try:
            secret = st.secrets.get("DOSSIER_ENCRYPTION_KEY", "")
        except (KeyError, StreamlitSecretNotFoundError):
            secret = ""
        if isinstance(secret, str):
            key = secret.strip()
    return CommitteeTokenManager(key) if key else None


def _verified_committee_token(
    manager: Any, token: str, tenant_slug: str
) -> dict[str, str] | None:
    """Validate signed claims and bind the token to the current tenant."""
    valid, payload, _ = manager.verify_token(token)
    if not valid or not isinstance(payload, dict):
        return None
    email = payload.get("email")
    tenant_id = payload.get("tenant_id")
    tender_id = payload.get("tender_id")
    expires = payload.get("exp")
    if (
        not isinstance(email, str)
        or not email.strip()
        or not isinstance(tenant_id, str)
        or tenant_id != tenant_slug
        or not isinstance(tender_id, str)
        or not tender_id.strip()
        or type(expires) is not int
        or expires <= time.time()
    ):
        return None
    return {"email": email, "tenant_id": tenant_id, "tender_id": tender_id}


def enforce_committee_access(
    token: str, target_tenant_id: str, target_tender_id: str
) -> tuple[dict[str, Any] | None, str]:
    manager = _configured_committee_token_manager()
    if manager is None:
        return None, "Committee access requires DOSSIER_ENCRYPTION_KEY configuration."
    valid, payload, _ = manager.verify_token(token)
    if not valid or not isinstance(payload, dict):
        return None, "Compliance error: the committee token is invalid or expired."
    expires = payload.get("exp")
    email = payload.get("email")
    if type(expires) is not int or expires <= time.time():
        return None, "Compliance error: the committee token is expired or invalid."
    if not isinstance(email, str) or not email.strip():
        return None, "Compliance error: the committee token has an invalid evaluator."
    if (
        payload.get("tenant_id") != target_tenant_id
        or payload.get("tender_id") != target_tender_id
    ):
        return (
            None,
            "Compliance error: the token does not match this tenant and tender.",
        )
    return payload, ""


def _handle_signed_committee_login(tenant_slug: str) -> None:
    if not _guard_session_interaction():
        return
    input_key = _tenant_key(tenant_slug, "committee_signed", "input")
    token_key = _tenant_key(tenant_slug, "committee_signed", "token")
    error_key = _tenant_key(tenant_slug, "committee_signed", "login_error")
    token = str(st.session_state.get(input_key, "")).strip()
    st.session_state[input_key] = ""
    st.session_state.pop(token_key, None)
    manager = _configured_committee_token_manager()
    identity = (
        _verified_committee_token(manager, token, tenant_slug)
        if manager is not None
        else None
    )
    try:
        db.log_security_audit_event(
            tenant_slug,
            "committee_member",
            "LOGIN_SUCCESS" if identity is not None else "LOGIN_FAILED",
            {"authentication_method": "signed_committee_token"},
            _security_session_identifier(),
        )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception("Could not audit signed committee login for %s.", tenant_slug)
        st.session_state[error_key] = (
            "Committee access could not be verified and recorded."
        )
        return
    if identity is None:
        st.session_state[error_key] = (
            "The committee token is invalid, expired, or for another tenant."
        )
        return
    st.session_state[token_key] = token
    st.session_state.pop(error_key, None)


def _render_signed_committee_sandbox(tenant_slug: str) -> None:
    """Display only the claims from a valid, tenant-bound signed token."""
    st.subheader("Signed-token evaluation sandbox")
    st.caption(
        "Use a signed token issued by your administrator for this tenant slug "
        "and tender."
    )
    manager = _configured_committee_token_manager()
    token_key = _tenant_key(tenant_slug, "committee_signed", "token")
    if manager is None:
        st.session_state.pop(token_key, None)
        st.error(
            "Committee access requires DOSSIER_ENCRYPTION_KEY in the environment "
            "or Streamlit secrets."
        )
        return
    token = st.session_state.get(token_key)
    identity = (
        _verified_committee_token(manager, token, tenant_slug)
        if isinstance(token, str)
        else None
    )
    if identity is None:
        if token is not None:
            st.session_state.pop(token_key, None)
            st.warning("Your committee token has expired or is no longer valid.")
        with st.container():
            st.text_input(
                "Signed committee token",
                type="password",
                key=_tenant_key(tenant_slug, "committee_signed", "input"),
            )
            st.button(
                "Unlock signed-token sandbox",
                key=_tenant_key(tenant_slug, "committee_signed", "submit"),
                on_click=_handle_signed_committee_login,
                args=(tenant_slug,),
            )
        error = st.session_state.pop(
            _tenant_key(tenant_slug, "committee_signed", "login_error"), None
        )
        if isinstance(error, str) and error:
            st.error(error)
        return

    st.success("Signed committee token verified.")
    st.write("Committee member email:", identity["email"])
    st.write("Tenant ID:", identity["tenant_id"])
    st.write("Tender ID:", identity["tender_id"])
    st.caption(
        "Sandbox only: proposal dossiers and evaluations remain protected by "
        "the separate roster-backed workspace."
    )
    if st.button(
        "Lock signed-token sandbox",
        key=_tenant_key(tenant_slug, "committee_signed", "logout"),
    ):
        st.session_state.pop(token_key, None)
        st.rerun()


def _handle_committee_login(tenant_slug: str) -> None:
    if not _guard_session_interaction():
        return
    identity_key = _tenant_key(tenant_slug, "committee", "identity")
    token_key = _tenant_key(tenant_slug, "committee", "access_token")
    error_key = _tenant_key(tenant_slug, "committee", "login_error")
    token = str(st.session_state.get(token_key, "")).strip()
    st.session_state[token_key] = ""
    encryption_key = _physical_document_encryption_key()
    if encryption_key is None:
        st.session_state[error_key] = (
            "Committee access is unavailable because the dossier encryption key "
            "is not configured."
        )
        return
    try:
        identity = db.authenticate_tenant_committee_member(
            tenant_slug,
            token,
            encryption_key,
        )
        db.log_security_audit_event(
            tenant_slug,
            "committee_member",
            "LOGIN_SUCCESS" if identity is not None else "LOGIN_FAILED",
            {"authentication_method": "committee_token"},
            _security_session_identifier(),
        )
        if identity is not None:
            db.log_tenant_activity(
                tenant_slug,
                identity["member_id"],
                "committee_workspace_accessed",
                "Committee member authenticated to the evaluation workspace.",
            )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Committee member authentication failed for tenant %s.",
            tenant_slug,
        )
        st.session_state[error_key] = (
            "Committee access could not be verified. Please retry."
        )
        return
    if identity is None:
        st.session_state[error_key] = (
            "The committee access token is invalid for this tenant."
        )
        st.session_state.pop(identity_key, None)
        return
    st.session_state[identity_key] = identity
    st.session_state.pop(error_key, None)


def _clear_committee_access(tenant_slug: str) -> None:
    st.session_state["committee_authenticated"] = False
    st.session_state["committee_payload"] = None
    st.session_state.pop(_tenant_key(tenant_slug, "committee", "signed_token"), None)
    st.session_state.pop(_tenant_key(tenant_slug, "committee", "identity"), None)


def _handle_committee_access(tenant_slug: str) -> None:
    if not _guard_session_interaction():
        return
    input_key = _tenant_key(tenant_slug, "committee", "signed_input")
    tender_key = _tenant_key(tenant_slug, "committee", "tender")
    error_key = _tenant_key(tenant_slug, "committee", "login_error")
    token = str(st.session_state.get(input_key, "")).strip()
    st.session_state[input_key] = ""
    _clear_committee_access(tenant_slug)
    tender_id = st.session_state.get(tender_key, "")
    payload, error = enforce_committee_access(token, tenant_slug, tender_id)
    try:
        tenders = db.get_active_solicited_tenders(tenant_slug)
        members = db.get_tenant_committee_members(tenant_slug) if payload else []
        if payload and tender_id not in {tender["tender_id"] for tender in tenders}:
            payload = None
            error = "Compliance error: the selected tender is no longer active."
        member = (
            next(
                (
                    member
                    for member in members
                    if str(member.get("email", "")).strip().casefold()
                    == str(payload["email"]).strip().casefold()
                ),
                None,
            )
            if payload
            else None
        )
        if payload and member is None:
            payload = None
            error = "Compliance error: the evaluator is not on this tenant's committee roster."
        db.log_security_audit_event(
            tenant_slug,
            "committee_member",
            "LOGIN_SUCCESS" if payload else "LOGIN_FAILED",
            {"authentication_method": "signed_committee_token"},
            _security_session_identifier(),
        )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError, KeyError):
        logging.exception(
            "Could not verify committee access for tenant %s.", tenant_slug
        )
        st.session_state[error_key] = (
            "Committee access could not be verified and recorded."
        )
        return
    if payload is None or member is None:
        st.session_state[error_key] = error
        return
    st.session_state[_tenant_key(tenant_slug, "committee", "signed_token")] = token
    st.session_state[_tenant_key(tenant_slug, "committee", "identity")] = {
        "member_id": str(member["member_id"]),
        "name": str(member["name"]),
        "tenant_slug": tenant_slug,
    }
    st.session_state["committee_payload"] = payload
    st.session_state["committee_authenticated"] = True
    st.session_state.pop(error_key, None)


def _render_committee_workspace(tenant_slug: str) -> None:
    st.header("Committee Evaluation Workspace")
    st.session_state.setdefault("committee_authenticated", False)
    st.session_state.setdefault("committee_payload", None)
    identity_key = _tenant_key(tenant_slug, "committee", "identity")
    identity = st.session_state.get(identity_key)
    token = st.session_state.get(_tenant_key(tenant_slug, "committee", "signed_token"))
    saved_payload = st.session_state.get("committee_payload")
    try:
        tenders = db.get_active_solicited_tenders(tenant_slug)
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        _clear_committee_access(tenant_slug)
        logging.exception("Could not load active tenders for tenant %s.", tenant_slug)
        st.error(
            "Committee access is unavailable: active tenders could not be verified."
        )
        return
    tender_options = {
        str(tender["tender_id"]): str(tender["title"]) for tender in tenders
    }
    payload = None
    if st.session_state.committee_authenticated is True and isinstance(
        saved_payload, dict
    ):
        tender_id = saved_payload.get("tender_id")
        if (
            isinstance(token, str)
            and isinstance(tender_id, str)
            and tender_id in tender_options
        ):
            payload, _ = enforce_committee_access(token, tenant_slug, tender_id)
        if (
            payload != saved_payload
            or not isinstance(identity, Mapping)
            or identity.get("tenant_slug") != tenant_slug
        ):
            payload = None
        if payload is not None:
            try:
                members = db.get_tenant_committee_members(tenant_slug)
                if not any(
                    member.get("member_id") == identity.get("member_id")
                    and str(member.get("email", "")).strip().casefold()
                    == payload["email"].strip().casefold()
                    for member in members
                ):
                    payload = None
            except (sqlite3.Error, RuntimeError, TypeError, ValueError):
                logging.exception(
                    "Could not verify committee roster for tenant %s.", tenant_slug
                )
                payload = None
        if payload is None:
            _clear_committee_access(tenant_slug)
            st.warning(
                "Compliance error: committee access has expired or is no longer valid."
            )
    if payload is None:
        _clear_committee_access(tenant_slug)
        if _configured_committee_token_manager() is None:
            st.error(
                "Committee access requires DOSSIER_ENCRYPTION_KEY in the environment or Streamlit secrets."
            )
            return
        if not tender_options:
            st.info("No active tender batches are available for committee evaluation.")
            return
        with st.container():
            st.text_input(
                "Cryptographic access token",
                type="password",
                key=_tenant_key(tenant_slug, "committee", "signed_input"),
            )
            st.selectbox(
                "Active tender batch",
                options=list(tender_options),
                format_func=lambda tender_id: f"{tender_options[tender_id]} ({tender_id})",
                key=_tenant_key(tenant_slug, "committee", "tender"),
            )
            submitted = st.button(
                "Authenticate & Unlock Workspace",
                key=_tenant_key(tenant_slug, "committee", "login_submit"),
                type="primary",
                on_click=_handle_committee_access,
                args=(tenant_slug,),
            )
        if submitted and st.session_state.committee_authenticated:
            st.rerun()
        login_error = st.session_state.pop(
            _tenant_key(tenant_slug, "committee", "login_error"),
            None,
        )
        if isinstance(login_error, str) and login_error:
            st.error(login_error)
        return

    st.success(
        f"Evaluator: {payload['email']} | Tenant: {payload['tenant_id']} | "
        f"Tender: {payload['tender_id']}"
    )
    if st.button(
        "Lock Workspace / Logout",
        key=_tenant_key(tenant_slug, "committee", "logout"),
    ):
        _clear_committee_access(tenant_slug)
        st.rerun()
    try:
        proposals = db.get_tenant_governance_proposals(tenant_slug)
        passes = db.get_tenant_financial_ledger(tenant_slug)
        tender_passes = {
            str(entry["qr_pass_id"])
            for entry in passes
            if entry.get("rfq_code") == payload["tender_id"]
            and entry.get("clearance_status") == "DOSSIER_SUBMITTED"
        }
        proposals = [
            proposal
            for proposal in proposals
            if proposal.get("source_type") == "solicited"
            and str(proposal["tracking_id"]) in tender_passes
        ]
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load committee proposals for %s.", tenant_slug)
        st.error("Proposal assignments could not be loaded.")
        return
    if not proposals:
        st.info("No proposals are available for committee evaluation.")
        return

    scanned_map = st.session_state.setdefault(_tenant_key(tenant_slug, "committee", "solicited_scanned_map"), {})
    try:
        _persisted_scans = db.get_committee_vendor_scans(tenant_slug, str(payload.get("tender_id") or ""))
        if isinstance(_persisted_scans, dict) and _persisted_scans:
            for _k_tid, _k_rec in _persisted_scans.items():
                if _k_tid not in scanned_map and isinstance(_k_rec, dict):
                    scanned_map[_k_tid] = _k_rec
    except Exception:
        logging.exception("Could not hydrate persisted vendor scans for %s.", tenant_slug)
    if not isinstance(scanned_map, dict):
        scanned_map = {}
        st.session_state[_tenant_key(tenant_slug, "committee", "solicited_scanned_map")] = scanned_map

    st.subheader("Solicited Vendors Queue")
    st.caption(
        "Click any vendor number below to select that vendor for BPP procurement review, "
        "KYB & Agentic scanning, and executive summary generation."
    )
    for idx_v, item in enumerate(proposals, 1):
        vid = str(item.get("tracking_id") or "")
        vname = str(item.get("organization_name") or "Unnamed Vendor")
        vtitle = str(item.get("proposal_title") or "Untitled Proposal")
        vref = str(item.get("payment_reference") or "N/A")
        scan_rec = scanned_map.get(vid)
        status_badge = (
            f"[SCANNED / CHECKED] ({scan_rec.get('scanned_at', '')})"
            if isinstance(scan_rec, dict) and scan_rec.get("checked")
            else "[UNSCANNED]"
        )
        r_col1, r_col2, r_col3, r_col4 = st.columns([2.2, 2.4, 2.0, 1.8])
        with r_col1:
            if st.button(
                f"No. {idx_v}: {vid}",
                key=_tenant_key(tenant_slug, "committee", f"pick_vendor_{payload['tender_id']}_{vid}"),
                use_container_width=True,
            ):
                st.session_state[_tenant_key(tenant_slug, "committee", "proposal_selection")] = f"{vid} · {vtitle}"
                st.rerun()
        with r_col2:
            st.markdown(f"**{vname}**\n\n{vtitle}")
        with r_col3:
            st.caption(f"Payment Ref: {vref}")
        with r_col4:
            st.markdown(f"**{status_badge}**")

    proposal_options = {
        f"{proposal['tracking_id']} · {proposal['proposal_title']}": proposal
        for proposal in proposals
    }
    selected_label = st.selectbox(
        "Active solicited vendor dossier",
        options=list(proposal_options),
        key=_tenant_key(tenant_slug, "committee", "proposal_selection"),
    )
    proposal = proposal_options[selected_label]
    tracking_id = str(proposal["tracking_id"])

    try:
        coi_status = db.get_committee_coi_status(
            tenant_slug,
            str(identity["member_id"]),
            tracking_id,
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception(
            "Could not load COI status for proposal %s.",
            tracking_id,
        )
        st.error("The proposal's COI gate could not be checked.")
        return

    if coi_status is None or coi_status.get("declaration_status") != "Signed":
        st.warning("Proposal access is locked until you sign the COI declaration.")
        st.markdown(
            "> I declare no direct, indirect, or pecuniary interest in the "
            "bidding organization or this proposal. I will disclose any actual "
            "or potential conflict and will not participate in an evaluation "
            "where such a conflict exists."
        )
        attested = st.checkbox(
            "I have read and agree to this Conflict of Interest declaration.",
            key=_tenant_key(
                tenant_slug,
                "committee",
                f"coi_attested_{tracking_id}",
            ),
        )
        if st.button(
            "Sign Digital COI Attestation",
            type="primary",
            disabled=not attested,
            key=_tenant_key(tenant_slug, "committee", f"sign_coi_{tracking_id}"),
        ):
            try:
                db.record_committee_coi_signoff(
                    tenant_slug,
                    str(identity["member_id"]),
                    tracking_id,
                    str(identity["name"]),
                )
            except (sqlite3.Error, RuntimeError, TypeError, ValueError):
                logging.exception(
                    "Committee COI sign-off failed for proposal %s.",
                    tracking_id,
                )
                st.error("The COI attestation could not be recorded.")
            else:
                st.session_state[
                    _tenant_key(
                        tenant_slug,
                        "committee",
                        "workspace_feedback",
                    )
                ] = "COI attestation recorded. Proposal review is now unlocked."
                st.rerun()
        return

    feedback_key = _tenant_key(tenant_slug, "committee", "workspace_feedback")
    feedback = st.session_state.pop(feedback_key, None)
    if isinstance(feedback, str) and feedback:
        st.success(feedback)
    st.success(
        f"COI signed by {coi_status['signed_by_name']} at {coi_status['timestamp']}."
    )
    st.caption(f"Digital signature SHA-256: {coi_status['digital_signature_hash']}")
    _scan_map = st.session_state.setdefault(_tenant_key(tenant_slug, "committee", "solicited_scanned_map"), {})
    if not isinstance(_scan_map, dict):
        _scan_map = {}
        st.session_state[_tenant_key(tenant_slug, "committee", "solicited_scanned_map")] = _scan_map
    _existing_scan = _scan_map.get(tracking_id) if isinstance(_scan_map.get(tracking_id), dict) else None

    st.subheader("BPP Procurement Vendor Profile & KYB / Agentic Scan")
    _scan_status_label = (
        f"Checked / Scanned ({_existing_scan.get('scanned_at', '')})"
        if _existing_scan and _existing_scan.get("checked")
        else "Not Yet Scanned"
    )
    st.markdown(f"**Scan Status for `{tracking_id}`:** {_scan_status_label}")

    _m1, _m2, _m3, _m4 = st.columns(4)
    with _m1:
        st.metric("Vendor / Tracking No.", tracking_id)
    with _m2:
        st.metric("Vendor Organization", str(proposal.get("organization_name") or "N/A"))
    with _m3:
        st.metric("Tender / RFQ ID", str(payload.get("tender_id") or "N/A"))
    with _m4:
        st.metric("Governance Status", str(proposal.get("governance_status") or "DOSSIER_SUBMITTED"))

    with st.expander("BPP / PPA 2007 Statutory & Eligibility Details", expanded=True):
        st.write("Proposal Title:", str(proposal.get("proposal_title") or "N/A"))
        st.write("Official Contact Email:", str(proposal.get("official_email") or "Not provided"))
        st.write("Payment / Remita Reference:", str(proposal.get("payment_reference") or "Not recorded"))
        st.write(
            "CAC / RC Registration:",
            str(proposal.get("cac_registration_number") or "Not captured on clearance pass (verify in dossier)"),
        )
        st.write(
            "Tax Identification Number (TIN):",
            str(proposal.get("tax_identification_number") or "Not captured on clearance pass (verify in dossier)"),
        )
        st.caption(
            "BPP / PPA 2007 review checkpoints: CAC/MEMART/BPP IRR registration, "
            "FIRS TCC & statutory remittances (PENCOM, ITF, NSITF), sworn affidavit/due diligence, "
            "audited financials/bank reference/bid security, and technical capacity/CVs."
        )

    if st.button(
        "Run KYB & Agentic Scan + Executive Summary",
        key=_tenant_key(tenant_slug, "committee", f"run_bpp_scan_{tracking_id}"),
        type="primary",
    ):
        _rc_val = str(proposal.get("cac_registration_number") or "").strip()
        _kyb_res = None
        if _rc_val:
            try:
                from kyb_verifier import verify_company_kyb
                _kyb_res = verify_company_kyb(_rc_val)
            except Exception as _kyb_exc:
                _kyb_res = {"status": "DEFERRED_NETWORK", "risk_label": "Lookup API network isn't accessible at the moment - let's do it later.", "flagged": False}
        else:
            _kyb_res = {
                "status": "NO_RC_ON_PASS",
                "risk_label": "RC/CAC number not present on clearance pass; inspect uploaded statutory dossier.",
                "flagged": None,
            }

        _bid_audit = None
        if _evaluate_bid_integrity_package is not None:
            try:
                _comp_list = [
                    {
                        "bid_id": str(p_item.get("tracking_id") or ""),
                        "vendor_name": str(p_item.get("organization_name") or p_item.get("proposal_title") or ""),
                        "rc_number": str(p_item.get("cac_registration_number") or ""),
                        "tin": str(p_item.get("tax_identification_number") or ""),
                    }
                    for p_item in proposals
                    if p_item.get("tracking_id")
                ]
                _bid_audit = _evaluate_bid_integrity_package(
                    kyb_data={
                        "rc_number": _rc_val,
                        "tin": str(proposal.get("tax_identification_number") or ""),
                    },
                    competing_bids=_comp_list if len(_comp_list) > 1 else None,
                )
            except Exception as _bid_exc:
                _bid_audit = {"package_status": "ERROR", "error": str(_bid_exc)}

        _exec_summary = (
            f"Solicited Vendor {tracking_id} ({proposal.get('organization_name') or 'N/A'}) submitted "
            f"'{proposal.get('proposal_title') or 'Untitled Proposal'}' under tender {payload.get('tender_id')}. "
            f"KYB posture: {(_kyb_res or {}).get('risk_label', 'Pending')}. "
            f"Bid integrity posture: {(_bid_audit or {}).get('package_status', 'Not evaluated')}. "
            f"Proceed with PPA 2007 statutory document verification and rubric scoring below."
        )
        _scan_map[tracking_id] = {
            "checked": True,
            "scanned_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
            "scanned_by": str(payload.get("email") or identity.get("email") or "committee"),
            "kyb": _kyb_res,
            "bid_audit": _bid_audit,
            "executive_summary": _exec_summary,
        }
        try:
            db.save_committee_vendor_scan(
                tenant_slug=tenant_slug,
                tender_id=str(payload.get("tender_id") or ""),
                tracking_id=tracking_id,
                scanned_by=str(payload.get("email") or identity.get("email") or "committee"),
                scan_payload=_scan_map[tracking_id],
                executive_summary=_exec_summary,
            )
        except Exception:
            logging.exception("Could not persist vendor scan for %s.", tracking_id)
        st.session_state[_tenant_key(tenant_slug, "committee", "solicited_scanned_map")] = _scan_map
        st.rerun()

    _active_scan = _scan_map.get(tracking_id) if isinstance(_scan_map.get(tracking_id), dict) else None
    if _active_scan and _active_scan.get("checked"):
        st.success(
            f"Scanned / Checked on {_active_scan.get('scanned_at')} by {_active_scan.get('scanned_by')}."
        )
        _kyb_block = _active_scan.get("kyb") or {}
        st.markdown(f"**KYB & Agentic Scan Findings:** {_kyb_block.get('risk_label', 'Completed')}")
        if _active_scan.get("bid_audit"):
            st.json(_active_scan["bid_audit"])
        st.markdown("**Executive Summary (BPP Committee Brief):**")
        st.info(str(_active_scan.get("executive_summary") or ""))

    st.subheader("Proposal dossier")
    st.write("Tracking ID:", tracking_id)
    st.write("Proposal:", proposal["proposal_title"])
    st.caption(
        "The source dossier may identify the submitting organization and is not "
        "automatically redacted. Review technical specifications and bill-of-"
        "quantities content in the source file; these are not separately indexed."
    )
    try:
        from sector_logic import get_departmental_proposal_document

        source_filename, source_bytes = get_departmental_proposal_document(
            tenant_slug,
            tracking_id,
        )
    except (FileNotFoundError, OSError, RuntimeError, ValueError, sqlite3.Error):
        logging.exception(
            "Could not load committee dossier %s for tenant %s.",
            tracking_id,
            tenant_slug,
        )
        st.error("The proposal dossier could not be opened.")
        return
    st.download_button(
        "Download proposal dossier",
        data=source_bytes,
        file_name=source_filename,
        mime="application/octet-stream",
        key=_tenant_key(
            tenant_slug,
            "committee",
            f"download_dossier_{tracking_id}",
        ),
    )

    if _evaluate_bid_integrity_package is not None:
        with st.expander("Bid Integrity, Ownership Overlap & Pricing Audit", expanded=False):
            try:
                _competing_bids = [
                    {
                        "bid_id": str(item.get("tracking_id") or ""),
                        "vendor_name": str(item.get("organization_name") or item.get("proposal_title") or ""),
                        "rc_number": str(item.get("cac_registration_number") or ""),
                        "tin": str(item.get("tax_identification_number") or ""),
                    }
                    for item in proposals
                    if item.get("tracking_id")
                ]
                _integrity_summary = _evaluate_bid_integrity_package(
                    kyb_data={
                        "rc_number": str(proposal.get("cac_registration_number") or ""),
                        "tin": str(proposal.get("tax_identification_number") or ""),
                    },
                    competing_bids=_competing_bids if len(_competing_bids) > 1 else None,
                )
                st.write("Integrity Status:", _integrity_summary["package_status"])
                st.write("Blocking Flags:", _integrity_summary["blocking_flags"] or ["None"])
                st.write("Review Flags:", _integrity_summary["review_flags"] or ["None"])
                if _integrity_summary.get("ownership_conflicts"):
                    st.json(_integrity_summary["ownership_conflicts"])
            except Exception:
                logging.exception("Committee bid integrity summary failed for %s.", tracking_id)
                st.info("Bid integrity summary could not be computed for this dossier.")

    try:
        saved_evaluation = db.get_committee_proposal_evaluation(
            tenant_slug,
            str(identity["member_id"]),
            tracking_id,
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception(
            "Could not load member evaluation for proposal %s.",
            tracking_id,
        )
        st.error("Your saved evaluation could not be loaded.")
        return
    st.subheader("Evaluation matrix")
    _eval_member_id = str(identity["member_id"])
    _eval_draft_name = f"committee_eval_{tenant_slug}_{_eval_member_id}_{tracking_id}"
    _eval_ws_key = f"eval_draft::{tenant_slug}::{_eval_member_id}::{tracking_id}"
    _eval_scope = f"committee_eval::{tenant_slug}"

    def _load_eval_draft() -> dict[str, Any] | None:
        ws_data = _db_load_working_state(_eval_ws_key)
        if isinstance(ws_data, dict):
            return ws_data
        dm_data = _dm_get_draft(_eval_draft_name, scope_id=_eval_scope)
        if isinstance(dm_data, dict):
            return dm_data
        return None

    def _save_eval_draft(payload: dict[str, Any]) -> None:
        _dm_save_draft(_eval_draft_name, dict(payload), scope_id=_eval_scope)
        _cc, _cur, _lang = _current_session_locale()
        _db_save_working_state(_eval_ws_key, dict(payload), scope_id=_eval_scope, country_code=_cc, currency_code=_cur, language_code=_lang)

    def _clear_eval_draft() -> None:
        _dm_clear_draft(_eval_draft_name, scope_id=_eval_scope)
        _db_clear_working_state(_eval_ws_key)

    _draft_eval = _load_eval_draft()
    _draft_notice_key = _tenant_key(
        tenant_slug,
        "committee",
        f"eval_draft_status_{tracking_id}",
    )

    with st.container():
        score_keys = {}
        score_values = (
            ("technical", "Technical Capacity", "technical_score"),
            ("financial", "Financial Capability", "financial_score"),
            ("compliance", "Regulatory Compliance", "compliance_score"),
        )
        notes_key = _tenant_key(
            tenant_slug,
            "committee",
            f"evaluation_notes_{tracking_id}",
        )

        def _on_eval_draft_change() -> None:
            draft_snapshot = {
                "technical": int(st.session_state.get(score_keys["technical"], 50)),
                "financial": int(st.session_state.get(score_keys["financial"], 50)),
                "compliance": int(st.session_state.get(score_keys["compliance"], 50)),
                "notes": str(st.session_state.get(notes_key, "")),
                "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            }
            _save_eval_draft(draft_snapshot)
            st.session_state[_draft_notice_key] = f"Draft auto-saved ({draft_snapshot['updated_at']})"

        for score_name, label, db_field in score_values:
            key = _tenant_key(
                tenant_slug,
                "committee",
                f"{score_name}_score_{tracking_id}",
            )
            if key not in st.session_state:
                if _draft_eval and score_name in _draft_eval:
                    initial_val = int(_draft_eval[score_name])
                    st.session_state.setdefault(_draft_notice_key, "Restored unsaved draft")
                elif saved_evaluation:
                    initial_val = int(saved_evaluation[db_field])
                else:
                    initial_val = 50
                st.session_state[key] = initial_val
            st.slider(
                label,
                min_value=0,
                max_value=100,
                key=key,
                on_change=_on_eval_draft_change,
            )
            score_keys[score_name] = key

        if notes_key not in st.session_state:
            if _draft_eval and "notes" in _draft_eval:
                st.session_state[notes_key] = str(_draft_eval["notes"])
                st.session_state.setdefault(_draft_notice_key, "Restored unsaved draft")
            elif saved_evaluation:
                st.session_state[notes_key] = str(saved_evaluation["notes"])
            else:
                st.session_state[notes_key] = ""

        st.text_area(
            "Appraisal notes",
            max_chars=8_000,
            key=notes_key,
            on_change=_on_eval_draft_change,
        )
        if st.session_state.get(_draft_notice_key):
            st.caption(str(st.session_state[_draft_notice_key]))

        submitted = st.button(
            "Save proposal evaluation",
            key=_tenant_key(
                tenant_slug,
                "committee",
                f"save_evaluation_{tracking_id}",
            ),
            type="primary",
        )
    if submitted:
        scores = {name: int(st.session_state[key]) for name, key in score_keys.items()}
        try:
            db.save_committee_proposal_evaluation(
                tenant_slug=tenant_slug,
                member_id=_eval_member_id,
                tracking_id=tracking_id,
                scores_dict=scores,
                notes=str(st.session_state.get(notes_key, "")),
            )
        except (sqlite3.Error, RuntimeError, TypeError, ValueError):
            logging.exception(
                "Committee evaluation save failed for proposal %s.",
                tracking_id,
            )
            st.error("The evaluation could not be saved.")
        else:
            _clear_eval_draft()
            st.session_state.pop(_draft_notice_key, None)
            st.session_state[feedback_key] = "Your evaluation has been saved."
            st.rerun()


def _proposal_compliance_matrix(proposal: Mapping[str, Any]) -> list[dict[str, str]]:
    return [
        {
            "Check": "CAC registration",
            "Completeness": (
                "Provided; registry verification required"
                if str(proposal.get("cac_registration_number") or "").strip()
                else "Missing"
            ),
            "Verification": "Not externally verified",
        },
        {
            "Check": "TIN",
            "Completeness": "Not captured in this intake",
            "Verification": "Manual verification required",
        },
        {
            "Check": "KYB / beneficial ownership",
            "Completeness": "Not captured in this intake",
            "Verification": "Manual verification required",
        },
        *[
            {
                "Check": check_name,
                "Completeness": "Not captured in this intake",
                "Verification": "Sector authority review required",
            }
            for check_name in (
                "EFCC",
                "PenCom",
                "NAFDAC",
                "COREN",
                "NSCDC",
                "NITDA / NDPA",
            )
        ],
        {
            "Check": "Contact details",
            "Completeness": (
                "Provided"
                if proposal.get("official_email") and proposal.get("contact_phone")
                else "Missing"
            ),
            "Verification": "Not externally verified",
        },
    ]


def _render_executive_ai_advisor(
    tenant_id: str,
    proposals_data: list[dict[str, Any]],
) -> None:
    if not _tenant_access_is_authenticated("executive", tenant_id):
        return

    import sector_logic

    try:
        advisor_data = sector_logic.build_executive_ai_advisor_context(
            tenant_id,
            proposals_data,
        )
        ai_configured = sector_logic.executive_ai_is_configured()
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not prepare the executive AI advisor for tenant %s.",
            tenant_id,
        )
        st.error("The executive AI advisor could not load its proposal audit.")
        return

    summary_key = _tenant_key(tenant_id, "executive", "ai_advisor_summary")
    strategy_key = _tenant_key(tenant_id, "executive", "ai_advisor_strategy")
    with st.container(border=True):
        st.markdown(
            """
            <style>
            div[data-testid="stVerticalBlockBorderWrapper"]:has(
                .executive-ai-advisor-anchor
            ) {
                border: 2px solid transparent !important;
                border-radius: 18px !important;
                background:
                    linear-gradient(#121827, #121827) padding-box,
                    linear-gradient(120deg, #10b981, #d4af37) border-box !important;
            }
            div[data-testid="stVerticalBlockBorderWrapper"]:has(
                .executive-ai-advisor-anchor
            ) [data-testid="stMarkdownContainer"] {
                color: #f8fafc;
            }
            .executive-ai-advisor-anchor { height: 0; }
            .executive-ai-advisor-status {
                color: #34d399;
                font-weight: 700;
                letter-spacing: 0.02em;
            }
            </style>
            <div class="executive-ai-advisor-anchor"></div>
            <div class="executive-ai-advisor-status">
                ● Agentic AI Executive Strategy Node Active
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.subheader("Sovereign Executive AI Consultation Advisor")
        st.caption(
            "Decision support only; not a procurement decision or compliance "
            "certification. Gemini receives proposal titles, routing/workflow "
            "status, compliance-check names and statuses, and aggregate committee "
            "scores only. Proposal documents, organization/contact details, and "
            "reviewer identities are not sent."
        )

        st.markdown("**Committee Evaluation & COI Anomaly Audit**")
        if advisor_data["committee_audit"]:
            st.dataframe(
                advisor_data["committee_audit"],
                use_container_width=True,
                hide_index=True,
            )
        else:
            st.info(
                "No committee members or proposal-scoped COI records are available."
            )

        st.caption(
            "Scoring outlier screening flags reviewer category scores at least "
            f"{advisor_data['outlier_threshold']} points from that proposal's panel "
            "average. This is a review heuristic, not evidence of misconduct."
        )
        if advisor_data["scoring_outliers"]:
            st.dataframe(
                [
                    {
                        "Proposal": finding["proposal"],
                        "Committee member": finding["reviewer"],
                        "Category": finding["category"],
                        "Score": finding["score"],
                        "Panel average": finding["panel_average"],
                        "Difference": finding["difference"],
                    }
                    for finding in advisor_data["scoring_outliers"]
                ],
                use_container_width=True,
                hide_index=True,
            )
        elif advisor_data["committee_audit"]:
            st.success("No scoring outliers were detected by this screening heuristic.")

        if not ai_configured:
            st.warning(
                "Gemini consultation is unavailable. Configure GEMINI_API_KEY in "
                ".streamlit/secrets.toml to enable AI-generated summaries and "
                "strategy responses. The committee audit and all other portal "
                "features remain available."
            )

        st.markdown("**Executive Summary Generator**")
        if st.button(
            "Generate executive summary",
            key=_tenant_key(tenant_id, "executive", "ai_summary_button"),
            disabled=not ai_configured or advisor_data["proposal_count"] == 0,
        ):
            try:
                st.session_state[summary_key] = (
                    sector_logic.generate_executive_ai_consultation(
                        advisor_data["ai_context"],
                        (
                            "Assess overall proposal viability and policy alignment "
                            "across the available proposals."
                        ),
                        "summary",
                        tenant_id=tenant_id,
                    )
                )
            except (RuntimeError, ValueError) as exc:
                st.error(str(exc))

        summary = st.session_state.get(summary_key)
        if isinstance(summary, str) and summary:
            st.markdown(summary)

        st.markdown("**Interactive Strategy Query**")
        with st.form(key=_tenant_key(tenant_id, "executive", "ai_strategy_form")):
            strategy_question = st.text_area(
                "Ask the Executive Strategy Advisor",
                placeholder=("Analyze risk profiles for physical security proposals"),
                max_chars=2_000,
                key=_tenant_key(tenant_id, "executive", "ai_strategy_question"),
            )
            submitted = st.form_submit_button(
                "Run strategy consultation",
                disabled=not ai_configured,
            )
        if submitted:
            if not strategy_question.strip():
                st.warning("Enter a question for the executive advisor.")
            else:
                try:
                    st.session_state[strategy_key] = (
                        sector_logic.generate_executive_ai_consultation(
                            advisor_data["ai_context"],
                            strategy_question,
                            "strategy",
                            tenant_id=tenant_id,
                        )
                    )
                except (RuntimeError, ValueError) as exc:
                    st.error(str(exc))

        strategy_response = st.session_state.get(strategy_key)
        if isinstance(strategy_response, str) and strategy_response:
            st.markdown(strategy_response)


def _render_executive_apex_tab(tenant_slug: str, actor: str) -> None:
    st.subheader("Apex Proposal Hub")
    st.caption(
        "Completeness indicators below are local rules, not external registry checks "
        "or an AI compliance certification. Executive overrides are tenant-scoped "
        "and written to the audit trail."
    )
    _render_committee_leaderboard(tenant_slug)
    try:
        proposals = db.get_tenant_governance_proposals(tenant_slug)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not load apex proposals for %s.", tenant_slug)
        st.error("The proposal hub could not be loaded.")
        return
    _render_executive_ai_advisor(tenant_slug, proposals)
    if not proposals:
        st.info("No physical proposals are available for executive review.")
        return

    st.dataframe(
        [
            {
                "Tracking ID": proposal["tracking_id"],
                "Organization": proposal["organization_name"],
                "Proposal": proposal["proposal_title"],
                "Directorate": proposal["routed_directorate"],
                "Submitted": proposal["submitted_at"],
                "Governance status": proposal["governance_status"],
                "Departmental sign-off": (
                    proposal.get("departmental_signoff_status") or "Pending"
                ),
                "Pushed to Apex": bool(proposal.get("appraisal_pushed_to_apex")),
            }
            for proposal in proposals
        ],
        use_container_width=True,
    )
    for proposal in proposals:
        status = proposal["governance_status"]
        with st.expander(
            f"{proposal['tracking_id']} · {proposal['proposal_title']} · {status}"
        ):
            st.write("Organization:", proposal["organization_name"])
            st.write("Receipt SHA-256:", proposal["receipt_hash"])
            st.write("Directorate:", proposal["routed_directorate"])
            st.write(
                "Departmental sign-off:",
                proposal.get("departmental_signoff_status") or "Pending",
            )
            st.write(
                "Pushed to Apex:",
                "Yes" if proposal.get("appraisal_pushed_to_apex") else "No",
            )
            try:
                departmental_dossier = db.get_departmental_review_dossier(
                    tenant_slug,
                    proposal["tracking_id"],
                )
            except (sqlite3.Error, RuntimeError, ValueError):
                logging.exception(
                    "Could not load Apex appraisal for %s.",
                    proposal["tracking_id"],
                )
                departmental_dossier = None
            if departmental_dossier and departmental_dossier["compliance_checks"]:
                st.dataframe(
                    [
                        {
                            "Registry": check["check_name"],
                            "Status": check["verification_status"],
                            "Details": check["result_details"],
                        }
                        for check in departmental_dossier["compliance_checks"]
                    ],
                    use_container_width=True,
                    hide_index=True,
                )
            else:
                st.dataframe(
                    _proposal_compliance_matrix(proposal),
                    use_container_width=True,
                    hide_index=True,
                )
            if departmental_dossier:
                st.markdown("**Departmental appraisal notes**")
                st.write(
                    departmental_dossier.get("appraisal_notes") or "Not submitted."
                )
                st.markdown("**Executive summary**")
                st.write(
                    departmental_dossier.get("executive_summary") or "Not generated."
                )
            choices = (
                [("Recall proposal", "RECALLED"), ("Stop processing", "STOPPED")]
                if status in {"RECEIVED", "RESUMED"}
                else [("Resume processing", "RESUMED")]
            )
            action_columns = st.columns(len(choices))
            for action_column, (label, next_status) in zip(
                action_columns,
                choices,
            ):
                if action_column.button(
                    label,
                    key=_tenant_key(
                        tenant_slug,
                        "executive",
                        f"proposal_{next_status}_{proposal['tracking_id']}",
                    ),
                ):
                    try:
                        updated = db.set_tenant_proposal_governance_status(
                            tenant_slug,
                            proposal["tracking_id"],
                            next_status,
                            actor,
                            actor_role="executive",
                            ip_or_session=_security_session_identifier(),
                        )
                    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
                        logging.exception(
                            "Proposal override failed for tenant %s.",
                            tenant_slug,
                        )
                        st.error("The executive proposal override failed.")
                    else:
                        if updated:
                            st.rerun()
                        st.error("The proposal was not found for this tenant.")


def _render_executive_command_center(
    tenant: Mapping[str, Any],
    tenant_slug: str,
) -> None:
    actor = "tenant_executive"
    _portal_lang = _portal_language(tenant, tenant_slug, allow_manual_override=True)
    _render_tab_help_row(
        (
            "payment_gateway",
            "dfa_reconciliation",
            "tender_publishing",
            "committee_provisioning",
            "apex_proposal_hub",
            "payment_history",
        ),
        _portal_lang,
    )
    st.header("Executive Protected Command Center")
    st.caption(
        f"{tenant.get('apex_title') or 'Permanent Secretary / Top Management'} · "
        f"{tenant.get('full_corporation_name') or tenant_slug}"
    )
    gateway_tab, finance_tab, tenders_tab, committee_tab, apex_tab, payment_history_tab = st.tabs(
        [
            _portal_label("payment_gateway", _portal_lang),
            _portal_label("dfa_reconciliation", _portal_lang),
            _portal_label("tender_publishing", _portal_lang),
            _portal_label("committee_provisioning", _portal_lang),
            _portal_label("apex_proposal_hub", _portal_lang),
            _portal_label("payment_history", _portal_lang),
        ]
    )
    with gateway_tab:
        _render_executive_gateway_tab(tenant_slug, actor)
    with finance_tab:
        _render_executive_financial_tab(tenant_slug)
    with tenders_tab:
        _render_executive_tenders_tab(tenant_slug, actor)
    with committee_tab:
        _render_executive_committee_tab(tenant_slug, actor)
    with apex_tab:
        _render_executive_apex_tab(tenant_slug, actor)
    with payment_history_tab:
        try:
            from payment_history import render_payment_history_tab
        except ImportError:
            from src.payment_history import render_payment_history_tab
        _tenant_org_name = str(
            tenant.get("full_corporation_name") or tenant.get("organization_name") or tenant_slug
        ).strip()
        render_payment_history_tab(
            role="tenant",
            org_id=tenant_slug,
            organization_name=_tenant_org_name,
            actor=actor,
        )
    with st.expander("Workspace Settings & Branding", expanded=False):
        import tenant_settings
        tenant_settings.render_tenant_workspace_settings(
            tenant_slug=tenant_slug,
            actor=actor,
            is_executive_authenticated=_tenant_access_is_authenticated("executive", tenant_slug),
            tenant_meta=dict(tenant) if tenant is not None else {},
            available_themes=tuple(db.TENANT_UI_THEMES.values()) if isinstance(getattr(db, "TENANT_UI_THEMES", None), dict) else tuple(getattr(db, "TENANT_UI_THEMES", ())),
            store_logo_fn=_store_tenant_logo,
            rotate_gate_password_fn=None,
        )


def _create_primary_tenant_support_ticket(
    *,
    tenant_id: str,
    tenant_slug: str,
    org_name: str,
    sender_email: str,
    message: str,
) -> tuple[bool, str | None]:
    if tenant_id != tenant_slug:
        raise ValueError("Support tenant identity does not match the active route.")
    if not org_name.strip():
        raise ValueError("org_name is required.")
    automated_response = (
        _match_knowledge_base(message) if _match_knowledge_base is not None else None
    )
    return db.create_tenant_support_ticket(
        tenant_slug=tenant_slug,
        sender_email=sender_email,
        message=message,
        automated_response=automated_response,
    )


def _configured_support_postgresql_dsn() -> str | None:
    dsn = os.environ.get("DATABASE_URL", "").strip()
    if not dsn:
        try:
            secret = st.secrets.get("DATABASE_URL", "")
        except (KeyError, StreamlitSecretNotFoundError):
            secret = ""
        if isinstance(secret, str):
            dsn = secret.strip()
    if dsn.startswith("postgresql+psycopg2://"):
        dsn = dsn.replace("postgresql+psycopg2://", "postgresql://", 1)
    if dsn.startswith(("postgresql://", "postgres://")):
        return dsn
    return None


def _render_tenant_ai_support_query(
    tenant_slug: str,
    identity: Mapping[str, Any],
) -> None:
    _load_ai_support()
    st.markdown("### Tenant-Scoped AI Knowledge Base")
    st.caption(
        "Queries and any escalation tickets are scoped to this authenticated "
        "tenant by PostgreSQL row-level security."
    )
    if (
        NexusAgenticSupportEngine is None
        or SovereignKnowledgeBase is None
        or SupportTier is None
        or UserContext is None
    ):
        detail = (
            f" {_AI_SUPPORT_IMPORT_ERROR}"
            if _AI_SUPPORT_IMPORT_ERROR is not None
            else ""
        )
        st.error(f"The tenant-scoped AI support engine is unavailable.{detail}")
        return
    dsn = _configured_support_postgresql_dsn()
    if dsn is None:
        st.info(
            "The tenant-scoped PostgreSQL Knowledge Base is not configured. "
            "Submit an inquiry in Support & Feedback for local Knowledge Base "
            "matching and executive follow-up."
        )
        return

    query_key = _tenant_key(tenant_slug, "support", "ai_query")
    result_key = _tenant_key(tenant_slug, "support", "ai_result")
    with st.form(key=_tenant_key(tenant_slug, "support", "ai_query_form")):
        query_text = st.text_area(
            "Ask a question about this tenant's services or procedures",
            key=query_key,
            max_chars=10_000,
        )
        submitted = st.form_submit_button("Submit Knowledge Base Query")

    if submitted:
        if not _guard_session_interaction():
            st.rerun()
        if not query_text.strip():
            st.warning("Enter a question before submitting.")
        else:
            context = UserContext(
                user_id=str(identity["username"]),
                tenant_id=tenant_slug,
                role=str(identity["role"]),
                tier=SupportTier.INTERNAL_ADMIN,
                email=None,
            )
            try:
                engine = NexusAgenticSupportEngine(
                    SovereignKnowledgeBase(connection_string=dsn),
                )
                response = engine.process_query(query_text, context)
            except (RuntimeError, ValueError):
                logging.exception(
                    "Tenant Knowledge Base query failed for %s.",
                    tenant_slug,
                )
                st.session_state.pop(result_key, None)
                st.error(
                    "The tenant Knowledge Base could not process this query. "
                    "Please use the Support & Feedback gateway."
                )
            except Exception as exc:
                if (
                    _PostgreSQLSupportError is None
                    or not isinstance(exc, _PostgreSQLSupportError)
                ):
                    raise
                logging.exception(
                    "Tenant PostgreSQL Knowledge Base query failed for %s.",
                    tenant_slug,
                )
                st.session_state.pop(result_key, None)
                st.error(
                    "The tenant Knowledge Base is temporarily unavailable. "
                    "Please use the Support & Feedback gateway."
                )
            else:
                st.session_state[result_key] = response

    response = st.session_state.get(result_key)
    if response is not None:
        st.markdown("#### Query response")
        st.markdown(response.response_text)
        st.caption(
            f"Confidence: {response.confidence_score:.0%} · "
            f"{'Grounded in the tenant Knowledge Base' if response.grounded_in_kb else 'No matching Knowledge Base entry'}"
        )
        if response.escalated_to_human:
            st.warning(
                f"Escalated for human assistance · Ticket {response.ticket_id}"
            )
        else:
            st.success("Answered from the tenant Knowledge Base.")


def _render_authenticated_tenant_support(
    tenant: Mapping[str, Any],
    tenant_slug: str,
) -> None:
    identity = st.session_state.get(
        _tenant_key(tenant_slug, "internal", "identity")
    )
    if (
        not _tenant_access_is_authenticated("staff", tenant_slug)
        or not isinstance(identity, Mapping)
        or identity.get("tenant_slug") != tenant_slug
        or identity.get("role")
        not in {"admin", "tenant_admin", "directorate_staff"}
    ):
        st.info(
            "Sign in under Desk Operations · Staff before opening this "
            "tenant-scoped support gateway."
        )
        return
    _load_tenant_support_panel()
    if _render_tenant_support_panel is None:
        detail = (
            f" {_TENANT_SUPPORT_IMPORT_ERROR}"
            if _TENANT_SUPPORT_IMPORT_ERROR is not None
            else ""
        )
        st.error(f"The tenant support interface is unavailable.{detail}")
        return
    if _SUPPORT_KB_IMPORT_ERROR is not None:
        st.warning(
            "Automated Knowledge Base responses are unavailable; inquiries "
            "will still be routed for manual review."
        )
    _portal_lang = _portal_language(tenant, tenant_slug, allow_manual_override=True)
    _render_tab_help_row(
        ("tenant_scoped_ai_query", "support_feedback"),
        _portal_lang,
    )
    ai_query_tab, feedback_tab = st.tabs(
        [
            _portal_label("tenant_scoped_ai_query", _portal_lang),
            _portal_label("support_feedback", _portal_lang),
        ]
    )
    with ai_query_tab:
        _render_tenant_ai_support_query(tenant_slug, identity)
    with feedback_tab:
        _render_tenant_support_panel(
            tenant_id=tenant_slug,
            tenant_slug=tenant_slug,
            org_name=str(tenant.get("full_corporation_name") or tenant_slug),
            create_ticket=_create_primary_tenant_support_ticket,
            get_tickets=db.get_tenant_support_tickets,
        )


def _render_internal_portal(tenant: Mapping[str, Any], tenant_slug: str, surface_mode: str = "internal") -> None:
    _scoped_slug = str(tenant_slug or tenant.get("tenant_slug") or "").strip()
    _picked_theme = render_quick_theme_picker(
        "tenant_admin",
        tenant_slug=_scoped_slug or None,
        current_theme=tenant.get("ui_theme"),
    )
    _tenant_themed = dict(tenant)
    _tenant_themed["ui_theme"] = _picked_theme
    _apply_tenant_ui_theme(_tenant_themed)
    _portal_lang = _portal_language(tenant, tenant_slug, allow_manual_override=True)
    _ui_language = _portal_ui_language(_portal_lang)
    _language_key = _tenant_key(tenant_slug, "internal", "language_override")
    if st.session_state.get(_language_key) not in {"en", "fr", "ar"}:
        st.session_state[_language_key] = _ui_language
    _tenant_country = (
        tenant.get("country_code")
        or tenant.get("registered_country_code")
        or st.session_state.get("active_country_code")
        or st.session_state.get("country_code")
    )
    _tenant_currency = (
        tenant.get("currency_code")
        or st.session_state.get("active_currency_code")
        or st.session_state.get("currency_code")
    )
    st.title(_portal_label("internal_title", _ui_language))
    st.caption(str(tenant.get("full_corporation_name") or tenant_slug))
    _language_col, _language_space = st.columns([1.2, 4.8])
    with _language_col:
        st.selectbox(
            _portal_label("language", _ui_language),
            options=("en", "fr", "ar"),
            index=("en", "fr", "ar").index(
                st.session_state.get(_language_key, _ui_language)
            ),
            format_func=lambda code: {
                "en": "English",
                "fr": "Français",
                "ar": "العربية",
            }[code],
            key=_language_key,
            on_change=_handle_internal_language_change,
            args=(tenant_slug, _tenant_country, _tenant_currency),
            help="Choose the portal display language. This does not change access permissions.",
        )
    _portal_lang = _portal_language(tenant, tenant_slug, allow_manual_override=True)
    _ui_language = _portal_ui_language(_portal_lang)
    _apply_portal_direction(_portal_lang)
    _render_tab_help_row(
        (
            "internal_staff",
            "executive_management",
            "committee_workspace",
            "support_feedback_gateway",
        ),
        _portal_lang,
    )

    _show_staff_tab = str(surface_mode or "internal").strip().lower() not in {"executive", "admin", "exec"}
    _tab_labels = [
        *([_portal_label("internal_staff", _portal_lang)] if _show_staff_tab else []),
        _portal_label("executive_management", _portal_lang),
        _portal_label("committee_workspace", _portal_lang),
        _portal_label("support_feedback_gateway", _portal_lang),
    ]
    _rendered_tabs = st.tabs(_tab_labels)
    staff_tab = _rendered_tabs[0] if _show_staff_tab else None
    executive_tab, committee_tab, support_tab = _rendered_tabs[1:] if _show_staff_tab else _rendered_tabs

    if staff_tab is not None:
        with staff_tab:
            if _render_tenant_access_gate(tenant_slug, "staff"):
                identity_key = _tenant_key(tenant_slug, "internal", "identity")
                failed_key = _tenant_key(tenant_slug, "internal", "login_failed")
                identity = st.session_state.get(identity_key)
                if (
                    not isinstance(identity, Mapping)
                    or identity.get("tenant_slug") != tenant_slug
                    or identity.get("role") not in _ALLOWED_INTERNAL_ROLES
                ):
                    users = _configured_staff_users()
                    if not users:
                        st.error(
                            "Desk operations are unavailable: no staff accounts are configured."
                        )
                    else:
                        st.caption("Sign in with your tenant staff account to continue.")
                        with st.form(
                            key=_tenant_key(tenant_slug, "internal", "login_form")
                        ):
                            st.text_input(
                                "Staff username",
                                key=_tenant_key(tenant_slug, "internal", "username"),
                            )
                            st.text_input(
                                "Password",
                                type="password",
                                key=_tenant_key(tenant_slug, "internal", "password"),
                            )
                            st.form_submit_button(
                                "Sign in",
                                key=_tenant_key(tenant_slug, "internal", "login_submit"),
                                on_click=_handle_internal_login,
                                args=(tenant_slug,),
                            )

                        if st.session_state.get(failed_key, False):
                            st.error(
                                "Sign-in failed or this account is not authorized for this tenant."
                            )
                else:
                    st.success(
                        f"Authenticated as {identity['username']} ({identity['role']})."
                    )
                    if identity["role"] not in {
                        "admin",
                        "tenant_admin",
                        "directorate_staff",
                    }:
                        st.info(
                            "This account is not assigned to desk or directorate "
                            "operations. Open the committee workspace when it is provisioned."
                        )
                    else:
                        try:
                            broadcast = db.get_general_broadcast()
                        except (sqlite3.Error, RuntimeError):
                            logging.exception(
                                "Could not load tenant administrator broadcast for %s.",
                                tenant_slug,
                            )
                            st.warning("The platform broadcast is temporarily unavailable.")
                        else:
                            if broadcast is not None:
                                st.info(
                                    f"**Platform broadcast** · Updated "
                                    f"{broadcast['updated_at']}\n\n{broadcast['message']}"
                                )

                        st.subheader("Tenant profile")
                        st.write(
                            "Institution category:",
                            tenant.get("institution_category") or "Not configured",
                        )
                        st.write(
                            "Executive title:",
                            tenant.get("apex_title") or "Not configured",
                        )
                        _render_physical_proposal_intake(
                            tenant,
                            tenant_slug,
                            str(identity["username"]),
                        )
                        _render_departmental_directorate_interface(
                            tenant,
                            tenant_slug,
                            identity,
                        )

                    if st.button(
                        "Sign out of desk operations",
                        key=_tenant_key(tenant_slug, "internal", "logout"),
                    ):
                        st.session_state.pop(identity_key, None)
                        st.session_state.pop("tenant_staff_auth", None)
                        st.session_state.pop("tenant_staff_auth_slug", None)
                        st.rerun()

    with executive_tab:
        if _render_tenant_access_gate(tenant_slug, "executive"):
            st.success("Executive / Management access granted for this tenant.")
            _render_executive_command_center(
                tenant,
                tenant_slug,
            )
            with st.container():
                _load_pdf_exporter()
                if render_pdf_export_widget is None:
                    detail = (
                        f" {_PDF_EXPORTER_IMPORT_ERROR}"
                        if _PDF_EXPORTER_IMPORT_ERROR is not None
                        else ""
                    )
                    st.error(f"The Executive PDF Briefing exporter is unavailable.{detail}")
                else:
                    render_pdf_export_widget(tenant_slug=tenant_slug)
            if st.button(
                "Sign out of executive management",
                key=_tenant_key(tenant_slug, "internal", "executive_logout"),
            ):
                st.session_state.pop("tenant_exec_auth", None)
                st.session_state.pop("tenant_exec_auth_slug", None)
                st.rerun()

    with committee_tab:
        _render_committee_workspace(tenant_slug)

    with support_tab:
        _render_authenticated_tenant_support(tenant, tenant_slug)


def _render_vendor_portal(
    tenant_slug: str,
    intake_type: str | None = None,
) -> None:
    from sector_logic import render_unified_vendor_portal

    render_unified_vendor_portal(
        tenant_slug=tenant_slug,
        key_prefix=f"tenant:{tenant_slug}:vendor",
        intake_type=intake_type,
    )


def _apply_tenant_ui_theme(tenant: Mapping[str, Any]) -> None:
    """Apply a supported tenant theme, defaulting safely for legacy records."""
    _raw_theme = str(tenant.get("ui_theme") or "").strip()
    theme = _raw_theme if _raw_theme in ("pearl_slate", "ivory_gold") else db.normalize_tenant_ui_theme(_raw_theme)
    palettes = {
        "dark_2026": {
            "background": "#070d19",
            "surface": "#0f172a",
            "text": "#f8fafc",
            "muted": "#cbd5e1",
            "accent": "#38bdf8",
            "border": "#334155",
        },
        "dark_high_contrast": {
            "background": "#000000",
            "surface": "#111111",
            "text": "#ffffff",
            "muted": "#f0f0f0",
            "accent": "#ffff00",
            "border": "#ffffff",
        },
        "solarized_dark": {
            "background": "#002b36",
            "surface": "#073642",
            "text": "#fdf6e3",
            "muted": "#93a1a1",
            "accent": "#2aa198",
            "border": "#586e75",
        },
        "nord_sovereign": {
            "background": "#1b202a",
            "surface": "#242933",
            "text": "#eceff4",
            "muted": "#aeb8c6",
            "accent": "#88c0d0",
            "border": "#4c566a",
        },
        "obsidian_emerald": {
            "background": "#06110e",
            "surface": "#0d1f1a",
            "text": "#ecfdf5",
            "muted": "#a7f3d0",
            "accent": "#10b981",
            "border": "#1f4d3e",
        },
        "light_high_contrast": {
            "background": "#f8fafc",
            "surface": "#ffffff",
            "text": "#0f172a",
            "muted": "#475569",
            "accent": "#0284c7",
            "border": "#cbd5e1",
        },
        "pearl_slate": {
            "background": "#f1f5f9",
            "surface": "#ffffff",
            "text": "#0f172a",
            "muted": "#475569",
            "accent": "#0369a1",
            "border": "#cbd5e1",
        },
        "ivory_gold": {
            "background": "#faf8f5",
            "surface": "#ffffff",
            "text": "#1c1917",
            "muted": "#57534e",
            "accent": "#b45309",
            "border": "#e7e5e4",
        },
    }
    colors = palettes.get(theme, palettes["dark_high_contrast"])
    st.markdown(
        f"""
        <style>
        .stApp {{
            background: {colors["background"]} !important;
            color: {colors["text"]} !important;
        }}
        .stApp :is(p, label, h1, h2, h3, h4, h5, h6, [data-testid="stMarkdownContainer"]) {{
            color: {colors["text"]} !important;
        }}
        .stApp [data-testid="stCaptionContainer"] {{
            color: {colors["muted"]} !important;
        }}
        .stApp [data-testid="stForm"],
        .stApp [data-testid="stVerticalBlockBorderWrapper"] {{
            background: {colors["surface"]} !important;
            border-color: {colors["border"]} !important;
        }}
        .stApp input, .stApp textarea,
        .stApp [data-baseweb="select"] > div,
        .stApp [data-baseweb="input"] > div {{
            background: {colors["surface"]} !important;
            border-color: {colors["border"]} !important;
            color: {colors["text"]} !important;
        }}
        .stApp button {{
            border-color: {colors["border"]} !important;
            color: {colors["text"]} !important;
        }}
        .stApp a, .stApp [role="tab"][aria-selected="true"] {{
            color: {colors["accent"]} !important;
        }}
        .stApp [data-testid="stTable"],
        .stApp [data-testid="stDataFrame"] {{
            color: {colors["text"]} !important;
        }}
        </style>
        """,
        unsafe_allow_html=True,
    )


QUICK_THEME_PRESETS = (
    ("dark_high_contrast", "Dark High Contrast", "#000000", "#ffd60a"),
    ("light_high_contrast", "Executive White", "#f8fafc", "#0284c7"),
    ("pearl_slate", "Pearl Slate", "#f1f5f9", "#0369a1"),
    ("ivory_gold", "Ivory Gold", "#faf8f5", "#b45309"),
    ("solarized_dark", "Solarized Dark", "#002b36", "#2aa198"),
    ("dark_2026", "Dark 2026", "#070b14", "#22d3ee"),
    ("nord_sovereign", "Nord Sovereign", "#1b202a", "#88c0d0"),
    ("obsidian_emerald", "Obsidian Emerald", "#06110e", "#10b981"),
)


def render_quick_theme_picker(
    scope: str,
    tenant_slug: str | None = None,
    current_theme: str | None = None,
) -> str:
    """One-click per-scope background theme picker (default: dark_high_contrast)."""
    scope_key = f"nv_theme_{scope}_{tenant_slug}" if tenant_slug else f"nv_theme_{scope}"
    _custom_keys = {k for k, _, _, _ in QUICK_THEME_PRESETS}
    if scope_key not in st.session_state:
        candidate = current_theme or "dark_high_contrast"
        st.session_state[scope_key] = candidate if candidate in _custom_keys else db.normalize_tenant_ui_theme(candidate)

    _cur_val = str(st.session_state[scope_key] or "").strip()
    active = _cur_val if _cur_val in _custom_keys else db.normalize_tenant_ui_theme(_cur_val)
    label_map = {k: name for k, name, _, _ in QUICK_THEME_PRESETS}
    active_label = label_map.get(active, "Dark High Contrast")

    with st.popover(f"Theme: {active_label}", use_container_width=False):
        cols = st.columns(len(QUICK_THEME_PRESETS))
        for idx, (key, name, bg, accent) in enumerate(QUICK_THEME_PRESETS):
            dot = "\u25cf " if key == active else ""
            if cols[idx].button(
                f"{dot}{name}",
                key=f"quick_theme_{scope_key}_{key}",
                use_container_width=True,
            ):
                st.session_state[scope_key] = key
                if scope == "tenant_admin" and tenant_slug:
                    with db.get_connection() as conn:
                        conn.execute(
                            "UPDATE tenants SET ui_theme = ? WHERE tenant_slug = ?",
                            (key, tenant_slug),
                        )
                        conn.commit()
                st.rerun()

    preset = next((p for p in QUICK_THEME_PRESETS if p[0] == active), QUICK_THEME_PRESETS[0])
    _, _, bg, accent = preset
    st.markdown(
        f"<style>:root{{--nv-picker-bg:{bg};}}"
        f".stApp,[data-testid=\"stAppViewContainer\"],[data-testid=\"stHeader\"],.main .block-container{{background:{bg}!important;background-image:none!important;}}"
        f".nv-theme-chip{{border-color:{accent}!important;}}</style>",
        unsafe_allow_html=True,
    )
    return active


class _StagedLogoUpload:
    def __init__(self, name: str, data: bytes, mime: str = "image/png"):
        self.name = name
        self.type = mime
        self._data = data
        self.size = len(data)
    def getvalue(self) -> bytes:
        return self._data
    def read(self, size: int = -1) -> bytes:
        return self._data if size < 0 else self._data[:size]
    def seek(self, pos: int, whence: int = 0) -> int:
        return 0


def _tenant_logo_directory() -> Path:
    return Path(
        os.environ.get(
            "NEXUSVAULT_TENANT_LOGO_DIR",
            Path(__file__).resolve().parent / "uploads" / "tenant_logos",
        )
    ).expanduser()


def _store_tenant_logo(tenant_slug: str, uploaded_logo: Any) -> str:
    image_bytes = uploaded_logo.getvalue()
    if not image_bytes:
        raise ValueError("The uploaded institution logo is empty.")
    if len(image_bytes) > 10 * 1024 * 1024:
        raise ValueError("Institution logos must be 10 MB or smaller.")

    try:
        with Image.open(BytesIO(image_bytes)) as source:
            source.load()
            if source.width * source.height > 16_000_000:
                raise ValueError("Institution logos must be 16 megapixels or smaller.")
            image = source.convert("RGBA" if "A" in source.getbands() else "RGB")
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Upload a valid PNG or JPEG institution logo.") from exc

    logo_directory = _tenant_logo_directory()
    logo_directory.mkdir(parents=True, exist_ok=True)
    logo_filename = f"{tenant_slug}.png"
    destination = logo_directory / logo_filename
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=logo_directory,
            prefix=".tenant-logo-",
            suffix=".tmp",
            delete=False,
        ) as temporary_file:
            temporary_path = Path(temporary_file.name)
            image.save(temporary_file, format="PNG")
            temporary_file.flush()
            os.fsync(temporary_file.fileno())
        os.replace(temporary_path, destination)
    except Exception:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise

    return logo_filename


def _tenant_audit_actor(tenant_slug: str) -> str:
    identity = st.session_state.get(_tenant_key(tenant_slug, "internal", "identity"))
    if isinstance(identity, Mapping) and identity.get("tenant_slug") == tenant_slug:
        username = identity.get("username")
        if isinstance(username, str) and username.strip():
            return username.strip()
    if _tenant_access_is_authenticated("executive", tenant_slug):
        return "tenant_executive"
    if _tenant_access_is_authenticated("staff", tenant_slug):
        return "tenant_staff"
    return "tenant_user"


def _toggle_tenant_audit(tenant_slug: str, open_key: str) -> None:
    if st.session_state.get("_active_tenant_slug") != tenant_slug:
        return
    if st.session_state.get(open_key, False):
        st.session_state[open_key] = False
        return

    st.session_state[open_key] = True
    if not (
        _tenant_access_is_authenticated("staff", tenant_slug)
        or _tenant_access_is_authenticated("executive", tenant_slug)
    ):
        return
    try:
        db.log_tenant_activity(
            tenant_slug,
            _tenant_audit_actor(tenant_slug),
            "audit_log_opened",
            "Opened the tenant activity log.",
        )
        st.session_state.pop(_tenant_key(tenant_slug, "audit", "error"), None)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not record audit log access for %s.", tenant_slug)
        st.session_state[_tenant_key(tenant_slug, "audit", "error")] = (
            "Audit log access could not be recorded."
        )


def _open_tenant_audit_entry(tenant_slug: str, activity_id: int) -> None:
    if st.session_state.get("_active_tenant_slug") != tenant_slug or not (
        _tenant_access_is_authenticated("staff", tenant_slug)
        or _tenant_access_is_authenticated("executive", tenant_slug)
    ):
        return
    st.session_state[_tenant_key(tenant_slug, "audit", "selected_id")] = activity_id
    try:
        db.log_tenant_activity(
            tenant_slug,
            _tenant_audit_actor(tenant_slug),
            "audit_entry_opened",
            f"Opened tenant audit entry {activity_id}.",
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Could not record audit entry access for %s.", tenant_slug)


def _delete_tenant_audit_entry(tenant_slug: str, activity_id: int) -> None:
    if st.session_state.get(
        "_active_tenant_slug"
    ) != tenant_slug or not _tenant_access_is_authenticated("executive", tenant_slug):
        st.session_state[_tenant_key(tenant_slug, "audit", "error")] = (
            "Executive tenant access is required to delete audit records."
        )
        return
    try:
        deleted = db.delete_tenant_activity(
            activity_id,
            tenant_slug,
            actor=_tenant_audit_actor(tenant_slug),
        )
    except (sqlite3.Error, RuntimeError, TypeError, ValueError):
        logging.exception(
            "Could not delete audit entry %s for tenant %s.",
            activity_id,
            tenant_slug,
        )
        st.session_state[_tenant_key(tenant_slug, "audit", "error")] = (
            "The audit entry could not be deleted."
        )
        return

    if deleted:
        st.session_state.pop(_tenant_key(tenant_slug, "audit", "selected_id"), None)
        st.session_state.pop(_tenant_key(tenant_slug, "audit", "error"), None)
    else:
        st.session_state[_tenant_key(tenant_slug, "audit", "error")] = (
            "That audit entry is no longer available for this tenant."
        )


def _render_tenant_audit_drawer(tenant_slug: str) -> None:
    open_key = _tenant_key(tenant_slug, "audit", "open")
    if not st.session_state.get(open_key, False):
        return

    with st.expander("Tenant Activity Log", expanded=True):
        st.caption("Activity records are scoped to this tenant.")
        is_staff = _tenant_access_is_authenticated("staff", tenant_slug)
        is_executive = _tenant_access_is_authenticated("executive", tenant_slug)
        if not (is_staff or is_executive):
            st.info(
                "Sign in to this tenant's internal portal to view activity records."
            )
            return

        error_key = _tenant_key(tenant_slug, "audit", "error")
        error_message = st.session_state.get(error_key)
        if isinstance(error_message, str) and error_message:
            st.error(error_message)

        try:
            activities = db.get_tenant_activities(tenant_slug)
        except (sqlite3.Error, RuntimeError, ValueError):
            logging.exception("Could not load audit trail for tenant %s.", tenant_slug)
            st.error("The tenant activity log is temporarily unavailable.")
            return

        if not activities:
            st.info("No activity has been recorded for this tenant yet.")
            return

        selected_key = _tenant_key(tenant_slug, "audit", "selected_id")
        selected_id = st.session_state.get(selected_key)
        for activity in activities:
            activity_id = activity["id"]
            try:
                timestamp = datetime.fromisoformat(activity["timestamp"])
                date_text = timestamp.strftime("%Y-%m-%d")
                time_text = timestamp.strftime("%H:%M:%S %z").strip()
                year_text = timestamp.strftime("%Y")
            except (TypeError, ValueError):
                logging.error("Audit record %s has an invalid timestamp.", activity_id)
                date_text = time_text = year_text = "Unknown"

            with st.container():
                summary, open_column, delete_column = st.columns([6, 1, 1])
                plain_title, plain_desc = db.format_tenant_activity_nigerian(
                    activity.get("action_type", ""),
                    activity.get("details", ""),
                )
                summary.markdown(
                    f"**{plain_title}** ? `{date_text} {time_text}`\n\n"
                    f"{plain_desc} *(Recorded by: {activity['actor']})*"
                )
                open_column.button(
                    "Open",
                    key=_tenant_key(tenant_slug, "audit", f"open_entry_{activity_id}"),
                    on_click=_open_tenant_audit_entry,
                    args=(tenant_slug, activity_id),
                    help="Open this activity's details.",
                )
                delete_column.button(
                    "Delete",
                    key=_tenant_key(
                        tenant_slug, "audit", f"delete_entry_{activity_id}"
                    ),
                    on_click=_delete_tenant_audit_entry,
                    args=(tenant_slug, activity_id),
                    disabled=not is_executive,
                    help=(
                        "Executive tenant access is required to delete audit records."
                        if not is_executive
                        else "Delete this activity record."
                    ),
                )
                if selected_id == activity_id:
                    st.write("**Date:**", date_text)
                    st.write("**Time:**", time_text)
                    st.write("**Year:**", year_text)
                    plain_title, plain_desc = db.format_tenant_activity_nigerian(
                        activity.get("action_type", ""),
                        activity.get("details", ""),
                    )
                    st.write("**Performed By:**", activity["actor"])
                    st.write("**What Happened:**", plain_title)
                    st.write("**Plain Explanation:**", plain_desc)
                    st.caption(f"System Reference Code: {activity['action_type']}")


def render_sovereign_tenant_header(tenant_data: Mapping[str, Any]) -> None:
    import base64

    tenant_slug = str(tenant_data.get("tenant_slug") or "").strip().lower()
    institution_name = str(
        tenant_data.get("full_corporation_name") or tenant_slug or "Client Institution"
    ).strip()
    safe_name = html.escape(institution_name)
    initials = (
        "".join(part[0] for part in institution_name.split()[:3] if part and part[0].isalnum()).upper()
        or "NV"
    )
    logo_html = (
        f"<div class='sovereign-tenant-crest' title='{safe_name}'>{html.escape(initials)}</div>"
    )
    logo_filename = str(tenant_data.get("logo_path") or "").strip()
    logo_b64_raw = str(tenant_data.get("logo_base64") or "").strip()
    logo_directory = _tenant_logo_directory()
    candidate_names = [logo_filename] if logo_filename else []
    if tenant_slug:
        candidate_names.extend(
            [
                f"{tenant_slug}.png",
                f"{tenant_slug}.jpg",
                f"{tenant_slug}.jpeg",
                f"{tenant_slug}.webp",
            ]
        )
    resolved_data_uri = ""
    for cname in candidate_names:
        if not cname or Path(cname).name != cname:
            continue
        logo_path = logo_directory / cname
        try:
            if not logo_path.is_symlink() and logo_path.is_file():
                if logo_path.resolve().parent != logo_directory.resolve():
                    raise RuntimeError("Tenant logo resolves outside its configured directory.")
                ext = logo_path.suffix.lower().lstrip(".")
                mime = (
                    "image/jpeg"
                    if ext in ("jpg", "jpeg")
                    else ("image/webp" if ext == "webp" else "image/png")
                )
                b64_logo = base64.b64encode(logo_path.read_bytes()).decode("ascii")
                resolved_data_uri = f"data:{mime};base64,{b64_logo}"
                break
        except (OSError, RuntimeError):
            logging.exception("Could not verify the tenant logo for %s.", tenant_slug)
            st.warning("The institution logo could not be loaded.")
            break
    if not resolved_data_uri and logo_b64_raw:
        resolved_data_uri = (
            logo_b64_raw
            if logo_b64_raw.startswith("data:image/")
            else f"data:image/png;base64,{logo_b64_raw}"
        )
    if resolved_data_uri:
        logo_html = (
            f"<div class='sovereign-tenant-logo-box'>"
            f"<img src='{resolved_data_uri}' alt='{safe_name} official logo' class='sovereign-tenant-logo' />"
            f"</div>"
        )

    st.markdown(
        """
        <style>
        @keyframes nv-banner-pan {
            0% { transform: translateX(-115%) skewX(-22deg); opacity: 0; }
            18% { opacity: 0.9; }
            82% { opacity: 0.9; }
            100% { transform: translateX(240%) skewX(-22deg); opacity: 0; }
        }
        .sovereign-tenant-banner {
            position: relative;
            overflow: hidden;
            background:
                linear-gradient(120deg, rgba(56, 189, 248, 0.14) 0%, transparent 38%),
                linear-gradient(135deg, #071426 0%, #0f2744 55%, #163458 100%);
            border: 1px solid rgba(56, 189, 248, 0.45);
            border-left: 4px solid #38bdf8;
            border-radius: 3px 14px 3px 14px;
            box-shadow: 0 14px 36px rgba(2, 12, 27, 0.42), inset 0 1px 0 rgba(125, 211, 252, 0.25);
            margin: 0.5rem 0 1.5rem;
            padding: 1.5rem 1.85rem;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 1.5rem;
            flex-wrap: wrap;
        }
        .sovereign-tenant-banner::after {
            content: "";
            position: absolute;
            top: -20%;
            bottom: -20%;
            left: 0;
            width: 34%;
            background: linear-gradient(
                90deg,
                transparent 0%,
                rgba(56, 189, 248, 0.06) 25%,
                rgba(125, 211, 252, 0.24) 50%,
                rgba(56, 189, 248, 0.06) 75%,
                transparent 100%
            );
            animation: nv-banner-pan 5.5s cubic-bezier(0.22, 1, 0.36, 1) infinite;
            pointer-events: none;
        }
        @media (prefers-reduced-motion: reduce) {
            .sovereign-tenant-banner::after {
                animation: none !important;
                display: none !important;
            }
        }
        .sovereign-tenant-banner-main {
            position: relative;
            z-index: 1;
            flex: 1 1 340px;
            min-width: 0;
        }
        .sovereign-tenant-logo-box {
            position: relative;
            z-index: 1;
            flex: 0 0 auto;
            background: linear-gradient(180deg, #ffffff 0%, #f8fafc 100%);
            border: 2px solid rgba(56, 189, 248, 0.55);
            border-radius: 14px;
            box-shadow: 0 8px 22px rgba(2, 12, 27, 0.32);
            padding: 0.65rem 0.85rem;
            display: flex;
            align-items: center;
            justify-content: center;
            min-width: 112px;
            min-height: 88px;
        }
        .sovereign-tenant-logo {
            display: block;
            max-width: 156px;
            max-height: 86px;
            width: auto;
            height: auto;
            object-fit: contain;
        }
        .sovereign-tenant-crest {
            flex: 0 0 auto;
            width: 82px;
            height: 82px;
            border-radius: 16px;
            background: linear-gradient(135deg, rgba(56, 189, 248, 0.22), rgba(250, 204, 21, 0.22));
            border: 1.5px solid rgba(250, 204, 21, 0.55);
            color: #FACC15;
            font-size: 1.5rem;
            font-weight: 850;
            letter-spacing: 0.06em;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        .sovereign-tenant-name {
            color: #F8FAFC;
            font-size: clamp(1.5rem, 3vw, 2.35rem);
            font-weight: 850;
            letter-spacing: 0.01em;
            line-height: 1.2;
            margin: 0 0 0.45rem;
            overflow-wrap: anywhere;
        }
        .sovereign-tenant-subtitle {
            color: #BAE6FD;
            font-size: 1rem;
            font-weight: 600;
            margin: 0 0 1rem;
        }
        .sovereign-compliance-badge {
            border: 1px solid rgba(250, 204, 21, 0.55);
            background: rgba(15, 23, 42, 0.55);
            border-radius: 999px;
            color: #FDE68A;
            display: inline-block;
            font-size: 0.82rem;
            font-weight: 750;
            line-height: 1.4;
            padding: 0.4rem 0.85rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )
    st.markdown(
        f"""
        <section class="sovereign-tenant-banner">
            <div class="sovereign-tenant-banner-main">
                <h1 class="sovereign-tenant-name">{safe_name}</h1>
                <p class="sovereign-tenant-subtitle">
                    Sovereign Enterprise Intake &amp; Governance Portal
                </p>
                <span class="sovereign-compliance-badge">
                    NEXUSVAULT_TECH Sovereign Enterprise Engine &bull; NITDA / NDPA Compliant
                </span>
            </div>
            {logo_html}
        </section>
        """,
        unsafe_allow_html=True,
    )

    if not tenant_slug:
        return
    open_key = _tenant_key(tenant_slug, "audit", "open")
    st.button(
        "Activity Log / Ctrl+H",
        key=_tenant_key(tenant_slug, "audit", "toggle"),
        on_click=_toggle_tenant_audit,
        args=(tenant_slug, open_key),
        help="Open or close this organization's plain-language activity record.",
    )
    st.markdown(
        """
        <script>
        (() => {
            const parentDocument = window.parent.document;
            if (parentDocument.__nexusVaultAuditShortcutInstalled) return;
            parentDocument.__nexusVaultAuditShortcutInstalled = true;
            parentDocument.addEventListener("keydown", (event) => {
                if (!(event.ctrlKey || event.metaKey) ||
                    event.key.toLowerCase() !== "h") return;
                event.preventDefault();
                const auditButton = Array.from(
                    parentDocument.querySelectorAll("button")
                ).find((button) =>
                    button.innerText.trim() === "Activity Log / Ctrl+H"
                );
                if (auditButton) auditButton.click();
            }, true);
        })();
        </script>
        """,
        unsafe_allow_html=True,
    )
    _render_tenant_audit_drawer(tenant_slug)


# === AUTO_SANITIZE_STALE_FORM_STATE_START ===
def _sanitize_stale_streamlit_form_state() -> None:
    try:
        from streamlit.delta_generator_ext import context_dg_stack
        for stack_dg in list(context_dg_stack.get()):
            if stack_dg is not None and getattr(stack_dg, "_form_data", None) is not None:
                try:
                    setattr(stack_dg, "_form_data", None)
                except Exception:
                    pass
    except Exception:
        pass

    try:
        from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
        ctx = get_script_run_ctx()
    except Exception:
        ctx = None

    if ctx is not None:
        for attr in ("form_id_stack", "_form_id_stack", "current_form_id", "_current_form_id"):
            val = getattr(ctx, attr, None)
            if isinstance(val, list):
                val.clear()
            elif val is not None:
                try:
                    setattr(ctx, attr, "" if isinstance(val, str) else None)
                except Exception:
                    pass

    visited = set()
    queue = [st, getattr(st, "main", None), getattr(st, "_main", None), getattr(st, "sidebar", None), getattr(st, "_sidebar", None)]
    while queue:
        dg = queue.pop(0)
        if dg is None or id(dg) in visited:
            continue
        visited.add(id(dg))

        for attr in ("_form_id", "form_id"):
            if hasattr(dg, attr):
                try:
                    if getattr(dg, attr):
                        setattr(dg, attr, "")
                except Exception:
                    pass

        if hasattr(dg, "_is_in_form"):
            try:
                setattr(dg, "_is_in_form", False)
            except Exception:
                pass

        if hasattr(dg, "_form_data"):
            try:
                setattr(dg, "_form_data", None)
            except Exception:
                pass

        for parent_attr in ("_parent", "_root_dg", "_main_dg"):
            parent_dg = getattr(dg, parent_attr, None)
            if parent_dg is not None and id(parent_dg) not in visited:
                queue.append(parent_dg)


def _render_home() -> None:
    _restore_client_locale()
    inject_sovereign_workspace_css()
    render_quick_theme_picker("onboarding")
    st.session_state["_primary_workspace"] = "Onboarding Portal"
    st.session_state["_primary_workspace_selection"] = "Onboarding Portal"
    from legal_compliance import render_legal_footer
    if "custom_portal_heading" not in st.session_state:
        st.session_state["custom_portal_heading"] = "AGENTIC AI PROPOSAL & KYC INTAKE PORTAL"

    if st.session_state.get("onboarding_submitted", False):
        st.session_state.pop("onboarding_success_message", None)
        tenant_id = str(st.session_state.get("onboarded_tenant_id", ""))
        if not tenant_id:
            logging.error("Onboarded tenant lifecycle ID is missing from the session.")
            st.error("Unable to load the onboarding lifecycle status.")
            return

        database = NexusDatabaseAdapter()
        engine = NexusTenantLifecycleEngine(database)
        tenant_row = database.get_tenant(tenant_id)
        if tenant_row is None:
            logging.error("Onboarded tenant %s was not found in nv_tenants.", tenant_id)
            st.error("Unable to load the onboarding lifecycle status.")
            return

        _raw_slug = str(st.session_state.get("onboarded_tenant_slug") or tenant_row["slug"]).strip().lower(); _reg_row = db.get_tenant_by_slug(_raw_slug) if _raw_slug else None; _org_norm = str(tenant_row.get("org_name") or "").strip().casefold(); _matched_reg = next((r for r in (db.list_tenants() if _reg_row is None else []) if not r.get("is_deleted") and str(r.get("full_corporation_name") or "").strip().casefold() == _org_norm and _org_norm), None) if _reg_row is None else _reg_row; tenant_slug = str((_matched_reg or {}).get("tenant_slug") or _raw_slug).strip().lower()
        st.session_state["tenant_slug"] = tenant_slug
        st.session_state["onboarding_success"] = True
        vendor_url = _tenant_portal_url("vendor", tenant_slug, "unsolicited")
        org_url = _tenant_portal_url("internal", tenant_slug)
        tenant_status = str(tenant_row["status"]).strip().upper()
        _awaiting_sub_choice = bool(st.session_state.get("show_tenant_checkout")) or tenant_status in {"PENDING_ACTIVATION", "PAYMENT_PENDING"}
        _later_chosen = bool(st.session_state.get("onboarding_later_option_selected")) or tenant_status in {"DEMO_ACTIVE", "SUBSCRIBED", "ACTIVE"}
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        # Consolidated into unified onboarding card in src/tenant_banner.py
        if st.button("Later Option - Generate Tenant Slug & Portal URLs Now", key="onboarding_later_option_btn", use_container_width=True):
            try:
                if tenant_status == "PAYMENT_PENDING":
                    engine.choose_subscription(tenant_id, commence_now=False)
            except Exception:
                logging.exception("Deferred subscription choice failed for tenant %s.", tenant_id)
            st.session_state["onboarding_later_option_selected"] = True
            st.session_state["show_tenant_checkout"] = False
            st.rerun()
        render_tenant_banner(tenant_row, engine)
        if tenant_status == "DEMO_ACTIVE":
            st.markdown(
                textwrap.dedent(
                    r"""
                    <div style="background: linear-gradient(135deg, #064e3b 0%, #0f172a 100%); border: 1px solid #10b981; border-left: 5px solid #34d399; border-radius: 12px; padding: 24px; color: #f8fafc; margin-top: 16px; margin-bottom: 16px;">
                        <h3 style="color: #f8fafc; margin: 0 0 12px 0;">Organisational Profile Provisioned - 14-Day Free Trial Initiated</h3>
                        <p style="color: #f8fafc; margin: 0; line-height: 1.7;">
                            Your organisational credentials have been recorded. You may proceed to conclude the subscription process now or continue later to initiate the 14-day trial. Retain your dedicated <strong>Organisational URL</strong> below and review these operational activation rules:
                        </p>
                    </div>
                    """
                ).strip(),
                unsafe_allow_html=True,
            )
            st.markdown(
                textwrap.dedent(
                    r"""
                    <div style="background: linear-gradient(135deg, #064e3b 0%, #0f172a 100%); border: 1px solid #10b981; border-left: 5px solid #34d399; border-radius: 12px; padding: 24px; color: #f8fafc; margin-top: 16px; margin-bottom: 16px;">
                        <ol style="color: #f8fafc; margin: 0; padding-left: 20px; line-height: 1.7;">
                            <li><strong>Unsolicited Proposals &amp; Vendors Portal:</strong> Your public portal for receiving, indexing, and standardizing unsolicited proposals and vendor pre-qualifications goes live immediately upon onboarding—automatically starting a <strong>14-day access trial</strong> when you choose <strong>Subscribe Later</strong>, or running continuously under an active subscription.</li>
                            <li><strong>Solicited Tenders Portal:</strong> Your formal competitive tender submission gateway is provisioned at onboarding (covered by the <strong>14-day access trial</strong> on <strong>Subscribe Later</strong>) and becomes active once you input specific tender parameters and activate them within your <strong>Internal Administrative Workspace</strong>.</li>
                            <li><strong>Desk Officer &amp; Registry Workspace:</strong> Your intake, indexing, and vetting workspace for solicited tenders and unsolicited submissions becomes active immediately upon onboarding—automatically starting the <strong>14-day access trial</strong> when you click <strong>Subscribe Later</strong>, while formal committee and executive evaluation remain separated by role gates.</li>
                        </ol>
                    </div>
                    """
                ).strip(),
                unsafe_allow_html=True,
            )
        if _later_chosen and tenant_status != "PENDING_ACTIVATION":
            _slug_bundle = _build_onboarding_slug_summary(tenant_slug)
            _onboard_recipient = str(
                st.session_state.get("admin_email")
                or st.session_state.get("corp_email")
                or tenant_row.get("admin_email")
                or ""
            ).strip()
            if not st.session_state.get("onboarding_slug_email_sent", False):
                _sent_ok, _mail_status = _send_onboarding_slugs_email(
                    _onboard_recipient,
                    str(tenant_row.get("full_corporation_name") or st.session_state.get("corp_name") or tenant_slug),
                    tenant_slug,
                    _slug_bundle,
                )
                st.session_state["onboarding_slug_email_sent"] = True
                st.session_state["onboarding_slug_email_status"] = _mail_status
            _saved_mail_status = str(st.session_state.get("onboarding_slug_email_status") or "Recorded")
            st.markdown("#### Generated Tenant Slug & Portal URLs | Automatic Access Active")
            st.caption(
                f"Dispatch target: {_onboard_recipient or 'Not provided'} | Email status: {_saved_mail_status} | "
                "Solicited tenders are staged & published separately by the Client Tenant Admin."
            )
            st.markdown(f"**Tenant slug**\n\n`{tenant_slug}`")
            for _item in (
                _slug_bundle["desk_operator"],
                _slug_bundle["registry_desk"],
                _slug_bundle["unsolicited_vendors"],
                _slug_bundle["internal_admin"],
            ):
                st.markdown(f"**{_item['label']}** (*{_item['status']}*)")
                st.code(_item["url"], language="text")
        if st.button("Return to Onboarding Portal", use_container_width=True):
            st.session_state["onboarding_submitted"] = False
            st.rerun()
        return

    st.markdown(
        """
        <style>
            @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800;900&family=JetBrains+Mono:wght@400;500;700&display=swap');

            .stApp {
                background: var(--nv-picker-bg, radial-gradient(circle at 50% 0%, #0d1b2a 0%, #070d19 70%)) !important;
                color: #f8fafc !important;
                font-family: 'Plus Jakarta Sans', sans-serif !important;
            }

            .onboarding-title-banner {
                text-align: center;
                margin: 35px 0;
                padding: 16px;
                background: rgba(15, 23, 42, 0.6);
                border: 1px solid rgba(56, 189, 248, 0.3);
                border-radius: 12px;
                box-shadow: 0 4px 20px rgba(0, 0, 0, 0.4);
            }

            .onboarding-title-banner h2 {
                color: #38bdf8 !important;
                font-size: 28px !important;
                font-weight: 900 !important;
                letter-spacing: 2px !important;
                text-transform: uppercase !important;
                margin: 0 !important;
                text-shadow: 0 0 15px rgba(56, 189, 248, 0.4);
            }

            .section-hdr {
                color: #38bdf8 !important;
                font-size: 20px !important;
                font-weight: 800 !important;
                letter-spacing: 0.3px !important;
                border-left: 4px solid #38bdf8;
                padding-left: 12px;
                margin: 22px 0 16px;
                text-shadow: 0 0 12px rgba(56, 189, 248, 0.2);
            }

            label, div[data-baseweb="select"] span {
                color: #f8fafc !important;
                font-family: 'Plus Jakarta Sans', sans-serif !important;
                font-weight: 600 !important;
            }

            div[data-baseweb="select"] > div {
                background-color: rgba(15, 23, 42, 0.75) !important;
                border: 1px solid rgba(255, 255, 255, 0.1) !important;
                color: #FF5C8A !important;
                border-radius: 10px !important;
                backdrop-filter: blur(10px) !important;
            }

            .marquee-container {
                margin: 20px 0 15px;
                overflow: hidden;
                white-space: nowrap;
                background: rgba(15, 23, 42, 0.85);
                border: 1px solid rgba(56, 189, 248, 0.3);
                border-radius: 8px;
                padding: 10px 0;
            }

            .marquee-text {
                display: inline-block;
                padding-left: 100%;
                animation: marquee 18s linear infinite;
                color: #FF5C8A;
                font-weight: 900;
                font-size: 20px;
                letter-spacing: 1px;
            }

            @keyframes marquee {
                0% { transform: translate(0, 0); }
                100% { transform: translate(-100%, 0); }
            }
        </style>
        """,
        unsafe_allow_html=True,
    )

    safe_heading = html.escape(str(st.session_state["custom_portal_heading"]))
    _repo_root = Path(__file__).resolve().parent
    _logo_path = _repo_root / "assets" / "nexusvault_logo.png"
    if not _logo_path.is_file():
        _logo_path = Path.home() / "Desktop" / "MY LOGO.JPG"
    try:
        from src.international_staging import AU_AFRICA_FALLBACK_SPECS, COUNTRY_PROFILES, get_country_profile, normalize_country_code
        from src.locale_profile import get_regulatory_context as _get_reg_ctx
        _query_country = ""
        try:
            _qp = getattr(st, "query_params", None)
            if _qp is not None:
                _query_country = str(_qp.get("country") or "")
        except Exception:
            _query_country = ""
        _country_codes = sorted(
            set(COUNTRY_PROFILES.keys()) | set(AU_AFRICA_FALLBACK_SPECS.keys()),
            key=lambda code: str(getattr(get_country_profile(code, fallback="NG"), "name", code) or code).casefold(),
        )
        _default_cc = normalize_country_code(st.session_state.get("active_country_code") or _query_country or "NG", fallback="NG")
        if _default_cc not in _country_codes:
            _default_cc = "NG" if "NG" in _country_codes else _country_codes[0]
        _pending_country_code = st.session_state.pop(
            "_pending_onboarding_country_code",
            None,
        )
        if _pending_country_code in _country_codes:
            _default_cc = _pending_country_code
            st.session_state["nv_onboarding_country_select"] = _pending_country_code
        if not st.session_state.get("onboarding_review_mode", False):
            _col_spacer, _col_country = st.columns([2.1, 2.65])
            with _col_country:
                with st.container(border=True):
                    st.markdown("**COUNTRY REFERENCE** *(A-Z Selector)*")
                    _selected_cc = st.selectbox(
                        "COUNTRY REFERENCE",
                        options=_country_codes,
                        index=_country_codes.index(_default_cc),
                        format_func=lambda code: f"{getattr(get_country_profile(code, fallback='NG'), 'name', code)} ({code} | {getattr(get_country_profile(code, fallback='NG'), 'currency_code', 'NGN')})",
                        key="nv_onboarding_country_select",
                        label_visibility="collapsed",
                        help="Select jurisdiction to automatically generate currency, default language, statutory IDs, and procurement stage profile.",
                    )
                    _preview_prof = get_country_profile(_selected_cc, fallback="NG")
                    _preview_lang = getattr(_preview_prof, "default_language", None) or st.session_state.get("active_language_code", "en-NG")
                    _preview_regime = getattr(_preview_prof, "procurement_regime", None) or st.session_state.get("active_procurement_regime", "Standard Sovereign Intake")
                    _preview_ids = ", ".join(getattr(_preview_prof, "statutory_ids", None) or getattr(_preview_prof, "id_types", None) or ["CAC / TIN / Statutory ID"])
                    st.caption(f"Currency: {getattr(_preview_prof, 'currency_code', 'NGN')} | Lang: {_preview_lang} | IDs: {_preview_ids} | Stage: {_preview_regime}")
        else:
            _selected_cc = st.session_state.get("nv_onboarding_country_select") or _default_cc
        _prev_cc = st.session_state.get("active_country_code")
        _country_profile = get_country_profile(_selected_cc, fallback="NG")
        st.session_state["active_country_code"] = _country_profile.code
        st.session_state["active_currency_code"] = _country_profile.currency_code
        st.session_state["active_country_name"] = _country_profile.name
        st.session_state["active_procurement_regime"] = _country_profile.procurement_regime
        st.session_state["country_code"] = _country_profile.code
        st.session_state["currency_code"] = _country_profile.currency_code
        if _prev_cc != _country_profile.code or "active_language_code" not in st.session_state:
            _resolved_country_language = _resolve_country_language(
                country_code=_country_profile.code,
                country_name=_country_profile.name,
                fallback_lang=_country_profile.default_language,
            )
            st.session_state["active_language_code"] = _resolved_country_language
            st.session_state["language_code"] = _resolved_country_language
        if _prev_cc != _country_profile.code or "active_regulatory_context" not in st.session_state:
            st.session_state["active_regulatory_context"] = _get_reg_ctx(_country_profile.code)
        st.session_state["language_code"] = (
            st.session_state.get("active_language_code")
            or _country_profile.default_language
        )
    except Exception:
        _country_profile = None
    _banner_prefix = "🛡️"
    if _logo_path.is_file():
        import base64 as _b64_mod
        _mime = "image/png" if _logo_path.suffix.lower() == ".png" else "image/jpeg"
        _logo_b64 = _b64_mod.b64encode(_logo_path.read_bytes()).decode("ascii")
        _banner_prefix = (
            f'<img src="data:{_mime};base64,{_logo_b64}" '
            f'alt="NexusVault Logo" '
            f'class="nv-hero-logo" style="display: block; width: auto; max-width: 240px; height: auto; max-height: 44px; '
            f'object-fit: contain; background: transparent; border: none; padding: 0; '
            f'filter: drop-shadow(0 2px 8px rgba(56, 189, 248, 0.22));" />'
        )
    _hero_lang = str(st.session_state.get("active_language_code") or (getattr(_country_profile, "default_language", "en") if "_country_profile" in locals() and _country_profile is not None else "en")).lower()
    _active_hero_cc = st.session_state.get("active_country_code") or (getattr(_country_profile, "code", "NG") if "_country_profile" in locals() and _country_profile is not None else "NG")
    _hero_cc_norm = str(_active_hero_cc or "NG").strip().upper()
    if _hero_cc_norm == "NG":
        _hero_subtitle = "Configure organizational scope and deploy a transparent, auditable proposal and KYC intake gateway."
    else:
        try:
            from src.i18n_staging import get_text as _hero_get_text
            _hero_subtitle = _hero_get_text("hero_subtitle", _hero_lang)
        except Exception:
            _hero_subtitle = "Configure organizational scope and deploy a transparent, auditable proposal and KYC intake gateway."
    try:
        from gallery import render_hero_jurisdiction_strip as _nv_render_hero_flags
        _hero_flag_strip = _nv_render_hero_flags(_hero_cc_norm, base_code="NG", include_base=True)
    except Exception:
        _hero_flag_strip = ""
    _hero_strip_block = (
        f"{_hero_flag_strip}"
        if _hero_flag_strip
        else ""
    )
    _hero_badge_label = html.escape(
        _country_profile.compliance_badge
        if _country_profile is not None
        else "NITDA / NDPA Aligned"
    )
    try:
        from gallery import _COUNTRY_SVG_BADGES as _nv_svg_badges, COUNTRY_FLAG_EMOJI as _nv_flag_emojis
    except Exception:
        _nv_svg_badges, _nv_flag_emojis = {}, {}
    _hero_country_name = html.escape(
        str(getattr(_country_profile, "name", "") or st.session_state.get("active_country_name") or _hero_cc_norm).strip()
    )
    _hero_country_flag_svg = _nv_svg_badges.get(_hero_cc_norm)
    if not _hero_country_flag_svg:
        _emoji_flag = _nv_flag_emojis.get(_hero_cc_norm) or html.escape(_hero_cc_norm)
        _hero_country_flag_svg = f'<span style="font-size: 18px; line-height: 1; flex-shrink: 0;">{_emoji_flag}</span>'
    if _hero_cc_norm == "NG":
        safe_heading = "AGENTIC AI PROPOSAL &amp; KYC INTAKE PORTAL"
        _hero_country_line_1 = "FEDERAL REPUBLIC"
        _hero_country_line_2 = "OF NIGERIA"
    else:
        _hero_country_line_1 = html.escape(_hero_cc_norm)
        _hero_country_line_2 = _hero_country_name.upper()
    _hero_seg1_ack_block = ""
    _hero_html = "\n".join(
        line.lstrip()
        for line in f"""
<style>
@keyframes nv-banner-pan {{
0% {{ transform: translateX(-115%) skewX(-22deg); opacity: 0; }}
18% {{ opacity: 0.9; }}
82% {{ opacity: 0.9; }}
100% {{ transform: translateX(240%) skewX(-22deg); opacity: 0; }}
}}
.nv-hero-card {{
position: relative;
overflow: hidden;
background:
linear-gradient(120deg, rgba(56, 189, 248, 0.14) 0%, transparent 38%),
linear-gradient(135deg, #091322 0%, #0f1c30 58%, #070e1a 100%) !important;
backdrop-filter: blur(14px);
padding: 15px 96px 15px 24px;
border-radius: 3px 14px 3px 14px;
border: 1px solid rgba(56, 189, 248, 0.45);
border-left: 4px solid #38bdf8;
box-shadow: 0 10px 28px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(125, 211, 252, 0.25);
margin-bottom: 14px;
}}
.nv-hero-card::after {{
content: "";
position: absolute;
top: -20%;
bottom: -20%;
left: 0;
width: 34%;
background: linear-gradient(
90deg,
transparent 0%,
rgba(56, 189, 248, 0.06) 25%,
rgba(125, 211, 252, 0.24) 50%,
rgba(56, 189, 248, 0.06) 75%,
transparent 100%
);
animation: nv-banner-pan 5.5s cubic-bezier(0.22, 1, 0.36, 1) infinite;
pointer-events: none;
}}
@media (prefers-reduced-motion: reduce) {{
.nv-hero-card::after {{
animation: none !important;
display: none !important;
}}
}}
</style>
<div class="nv-hero-card">
{_hero_seg1_ack_block}
<div style="position: relative; z-index: 1; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; min-width: 0;">
<div class="nv-hero-main" style="flex: 1 1 300px; min-width: 0; max-width: 100%;">
<div style="display: flex; align-items: center; gap: 12px; flex-wrap: wrap; margin-bottom: 5px;">
<div class="nv-hero-logo-wrap" style="display: inline-flex; align-items: center; max-width: 240px; min-width: 0;">
{_banner_prefix}
</div>
<span style="font-size: 10.5px; font-weight: 800; letter-spacing: 0.9px; text-transform: uppercase; color: #7dd3fc; background: rgba(14, 165, 233, 0.16); border: 1px solid rgba(56, 189, 248, 0.5); border-radius: 4px; padding: 2px 9px;">
{_hero_badge_label}
</span>
</div>
{_hero_strip_block}
<h1 class="nv-hero-title" style="color: #f8fafc !important; margin: 0 0 3px 0; font-size: 19.5px; font-weight: 900; letter-spacing: 0.8px; line-height: 1.22; font-family: 'Plus Jakarta Sans', sans-serif; text-shadow: 0 2px 12px rgba(56, 189, 248, 0.25); display: block !important;">
{safe_heading}
</h1>
<p style="color: #cbd5e1 !important; margin: 0; font-size: 12.5px; font-weight: 500; line-height: 1.4; font-family: 'Plus Jakarta Sans', sans-serif;">
{html.escape(_hero_subtitle)}
</p>
</div>
<div style="position: absolute; top: 12px; right: 14px; z-index: 2; display: flex; align-items: center; background: rgba(15, 23, 42, 0.8); border: 1px solid rgba(56, 189, 248, 0.45); border-radius: 10px; padding: 7px 12px; gap: 9px;">
{_hero_country_flag_svg}
<div style="line-height: 1.15;">
<div style="color: #f8fafc; font-size: 10px; font-weight: 700; letter-spacing: 0.3px; font-family: 'Plus Jakarta Sans', sans-serif;">{_hero_country_line_1}</div>
<div style="color: #38bdf8; font-size: 9px; font-weight: 700; letter-spacing: 0.4px; font-family: 'Plus Jakarta Sans', sans-serif;">{_hero_country_line_2}</div>
</div>
</div>
</div>
</div>
""".splitlines()
    )
    if not (bool(st.session_state.get("onboarding_review_mode", False)) and not bool(st.session_state.get("onboarding_submitted", False))): st.markdown(_hero_html, unsafe_allow_html=True)
    if _country_profile is not None:
        try:
            from src.i18n_staging import get_text as _i18n_text, is_rtl_language as _i18n_rtl
        except Exception:
            _i18n_text = None
            _i18n_rtl = None
        try:
            from src.procurement_staging import summarize_thresholds as _proc_thresholds
        except Exception:
            _proc_thresholds = None

        _raw_lang = str(st.session_state.get("active_language_code") or _country_profile.default_language).lower()
        _lang_now = html.escape(_raw_lang.upper())
        _dir_attr = ' dir="rtl"' if (_i18n_rtl is not None and _i18n_rtl(_raw_lang)) else ""

        def _lbl(key: str, default_en: str) -> str:
            if _i18n_text is not None:
                return html.escape(_i18n_text(key, _raw_lang))
            return html.escape(default_en)

        _stages_preview = html.escape(" -> ".join(_country_profile.intake_stages))
        _thresh_info = ""
        if _proc_thresholds is not None:
            _t = _proc_thresholds(_country_profile.code)
            _thresh_info = f" &nbsp;|&nbsp; <strong style='color:#38bdf8;'>{_lbl("thresholds_label", "Thresholds")}:</strong> {html.escape(_t['direct_limit'])} / {html.escape(_t['competitive_limit'])}"

        st.markdown(
            f"""
            <div{_dir_attr} style="display:flex;flex-wrap:wrap;gap:10px;align-items:center;justify-content:space-between;
                        background:rgba(15,23,42,0.72);border:1px solid rgba(56,189,248,0.28);
                        border-left:4px solid #38bdf8;border-radius:3px 10px 3px 10px;
                        padding:9px 14px;margin:0 0 12px 0;font-size:12px;color:#cbd5e1;">
                <div>
                    <strong style="color:#7dd3fc;">{_lbl("jurisdiction_label", "Jurisdiction")}:</strong> {html.escape(_country_profile.name)} ({html.escape(_country_profile.code)}) &nbsp;|&nbsp;
                    <strong style="color:#7dd3fc;">{_lbl("currency_label", "Currency")}:</strong> {html.escape(_country_profile.currency_code)} ({html.escape(_country_profile.currency_symbol.strip())}) &nbsp;|&nbsp;
                    <strong style="color:#7dd3fc;">{_lbl("language_label", "Language")}:</strong> {_lang_now} &nbsp;|&nbsp;
                    <strong style="color:#7dd3fc;">{_lbl("ids_label", "IDs")}:</strong> {html.escape(_country_profile.corporate_id_label)} / {html.escape(_country_profile.tax_id_label)}
                </div>
                <div style="color:#94a3b8;font-size:11px;">
                    <strong style="color:#38bdf8;">{_lbl("stage_gate_label", "Stage Gate")}:</strong> {_stages_preview}{_thresh_info}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
    st.session_state.setdefault("onboarding_showcase_tab", None)

    def _toggle_onboarding_showcase(target_tab: str) -> None:
        current = st.session_state.get("onboarding_showcase_tab")
        st.session_state["onboarding_showcase_tab"] = None if current == target_tab else target_tab

    def _close_onboarding_showcase() -> None:
        st.session_state["onboarding_showcase_tab"] = None

    def _clear_stale_form_context() -> None:
        try:
            from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx

            ctx = get_script_run_ctx()
        except Exception:
            ctx = None

        candidates = [st, getattr(st, "main", None), getattr(st, "sidebar", None)]
        if ctx is not None:
            for attr in ("form_id_stack", "_form_id_stack", "current_form_id", "_current_form_id"):
                val = getattr(ctx, attr, None)
                if isinstance(val, list):
                    val.clear()
                elif val is not None:
                    try:
                        setattr(ctx, attr, None if not isinstance(val, str) else "")
                    except Exception:
                        pass

        for dg in candidates:
            if dg is None:
                continue
            for attr in ("_form_id", "form_id", "_is_in_form"):
                if hasattr(dg, attr):
                    try:
                        cur = getattr(dg, attr)
                        if isinstance(cur, bool):
                            setattr(dg, attr, False)
                        elif cur is not None:
                            setattr(dg, attr, None)
                    except Exception:
                        pass

    _clear_stale_form_context()

    _sanitize_stale_streamlit_form_state()
    _active_showcase = st.session_state.get("onboarding_showcase_tab")
    _sc_cc = str(st.session_state.get("active_country_code") or st.session_state.get("country_code") or (getattr(_country_profile, "code", "NG") if "_country_profile" in locals() and _country_profile is not None else "NG")).strip().upper()
    _sc_raw_lang = str(st.session_state.get("active_language_code") or "en").strip().lower()
    if _sc_cc == "NG":
        _sc_lang = "en"
        if st.session_state.get("active_language_code") == "ar":
            st.session_state["active_language_code"] = "en"
        if st.session_state.get("language_code") == "ar":
            st.session_state["language_code"] = "en"
    else:
        _sc_lang = _sc_raw_lang or "en"
    try:
        from src.i18n_staging import get_text as _sc_get_text
    except Exception:
        _sc_get_text = globals().get("get_text") if callable(globals().get("get_text")) else None
    def _sc_txt(k: str, fb: str) -> str:
        if callable(_sc_get_text):
            try:
                from src.i18n_staging import TRANSLATIONS as _nv_tr, normalize_language_code as _nv_norm_lang
                _nl = _nv_norm_lang(_sc_lang)
                if k in _nv_tr.get(_nl, {}):
                    return html.escape(str(_sc_get_text(k, _nl)))
            except Exception:
                pass
        return html.escape(fb)
    _sc_raw = lambda k, fb: str(_sc_get_text(k, _sc_lang)) if callable(_sc_get_text) else fb
    if "nv_active_box" not in st.session_state:
        st.session_state["nv_active_box"] = None

    _nv_box_specs = [
        ("purpose", "nv_box_purpose", _sc_raw("about_org_button_label", "THE CORE PURPOSE OF THIS PORTAL"), "#1d4ed8", "#38bdf8"),
        ("benefits", "nv_box_benefits", _sc_raw("benefits_button_label", "POTENTIAL INSTITUTIONAL BENEFITS OF DEPLOYING THIS PORTAL"), "#047857", "#34d399"),
        ("guide", "nv_box_guide", _sc_raw("onboarding_guide_button_label", "GUIDE TO ONBOARDING YOUR INSTITUTIONS"), "#b45309", "#fbbf24"),
        ("security", "nv_box_security", _sc_raw("security_tab_button_label", "CYBER SECURITY GUAGE"), "#991b1b", "#f87171"),
    ]
    _active_box = st.session_state.get("nv_active_box")

    _box_css_parts = []
    for _b_key, _b_widget_key, _b_label, _b_bg, _b_accent in _nv_box_specs:
        _is_sel = _active_box == _b_key
        _border_style = "2px solid #fde047" if _is_sel else f"1px solid {_b_accent}"
        _shadow_style = "0 0 0 2px rgba(253, 224, 71, 0.35)" if _is_sel else "none"
        _opacity_val = "1.0" if _is_sel else "0.85"
        _box_css_parts.append(
            f"""
            .st-key-{_b_widget_key} button {{
                background: {_b_bg} !important;
                color: #ffffff !important;
                border: {_border_style} !important;
                border-radius: 10px !important;
                padding: 8px 10px !important;
                min-height: 44px !important;
                font-weight: 900 !important;
                font-size: 0.86rem !important; text-transform: uppercase !important;
                box-shadow: {_shadow_style} !important;
                opacity: {_opacity_val} !important;
                transition: transform 0.15s ease, border-color 0.15s ease, opacity 0.15s ease !important;
            }}
            .st-key-{_b_widget_key} button p, .st-key-{_b_widget_key} button span, .st-key-{_b_widget_key} button div {{ color: #ffffff !important; font-weight: 900 !important; text-transform: uppercase !important; }}
            .st-key-{_b_widget_key} button:hover {{
                opacity: 1.0 !important;
                transform: translateY(-1px) !important;
                border-color: #fde047 !important;
            }}
            """
        )

    st.markdown("<style>" + "".join(_box_css_parts) + "@keyframes nvPanelFadeIn{from{opacity:0;transform:translateY(6px);}to{opacity:1;transform:translateY(0);}}.nv-panel-fade{animation:nvPanelFadeIn 0.28s ease-out;}" + "</style>", unsafe_allow_html=True)

    st.markdown("<div id=\"nv-top-anchor\"></div>", unsafe_allow_html=True)
    _scroll_nonce = int(st.session_state.get("nv_scroll_top_nonce") or 0)
    _last_scrolled_nonce = int(st.session_state.get("nv_last_scrolled_nonce") or 0)
    if _scroll_nonce > _last_scrolled_nonce:
        st.session_state["nv_last_scrolled_nonce"] = _scroll_nonce
        import streamlit.components.v1 as _nv_components_v1
        _nv_components_v1.html(
            f"""<script>(function(){{
                function resetScrollTop() {{
                    let win = window;
                    let doc = document;
                    try {{
                        if (window.parent && window.parent !== window && window.parent.document) {{
                            win = window.parent;
                            doc = window.parent.document;
                        }}
                    }} catch (e) {{}}
                    const targets = [
                        win,
                        doc.documentElement,
                        doc.body,
                        doc.querySelector("[data-testid=\"stAppViewContainer\"]"),
                        doc.querySelector("[data-testid=\"stMain\"]"),
                        doc.querySelector("[data-testid=\"stMainBlockContainer\"]"),
                        doc.querySelector("section.main"),
                        doc.querySelector(".main"),
                        doc.querySelector(".stApp"),
                    ];
                    const prevAnchors = [];
                    for (const el of targets) {{
                        if (!el || !el.style) continue;
                        prevAnchors.push([el, el.style.overflowAnchor]);
                        try {{ el.style.overflowAnchor = "none"; }} catch (e) {{}}
                    }}
                    for (const el of targets) {{
                        if (!el) continue;
                        try {{ if (typeof el.scrollTo === "function") el.scrollTo({{top: 0, left: 0, behavior: "instant"}}); }} catch (e) {{}}
                        try {{ el.scrollTop = 0; }} catch (e) {{}}
                    }}
                    try {{
                        const anchor = doc.getElementById("nv-top-anchor");
                        if (anchor && typeof anchor.scrollIntoView === "function") {{
                            anchor.scrollIntoView({{behavior: "instant", block: "start"}});
                        }}
                    }} catch (e) {{}}
                    for (const [el, prev] of prevAnchors) {{
                        try {{ el.style.overflowAnchor = prev; }} catch (e) {{}}
                    }}
                }}
                resetScrollTop();
                requestAnimationFrame(resetScrollTop);
                setTimeout(resetScrollTop, 60);
                setTimeout(resetScrollTop, 200);
                setTimeout(resetScrollTop, 450);
            }})();</script><!-- nonce={_scroll_nonce} -->""",
            height=1,
            width=0,
        )
    if not (bool(st.session_state.get("onboarding_review_mode", False)) and not bool(st.session_state.get("onboarding_submitted", False))): st.markdown(
        '<div class="nv-panel-fade" style="margin: clamp(14px, 2vw, 24px) auto clamp(10px, 1.4vw, 16px) auto; padding: 6px 12px; text-align: center; font-weight: 900; font-size: clamp(0.82rem, 1.15vw, 0.98rem); letter-spacing: 0.08em; text-transform: uppercase; color: #22c55e;">' + _sc_txt("onboarding_tabs_scope_prompt", "CLICK THROUGH EACH OF THE 4 TABS AND GET THE SCOPE BEFORE PROCEEDING.") + '</div>',
        unsafe_allow_html=True,
    )
    _box_cols = None if (bool(st.session_state.get("onboarding_review_mode", False)) and not bool(st.session_state.get("onboarding_submitted", False))) else st.columns(4, gap="small")
    for _idx, (_b_key, _b_widget_key, _b_label, _b_bg, _b_accent) in enumerate(_nv_box_specs):
        if _box_cols is not None:
            _prefix = "\u25b8 " if _active_box == _b_key else ""
            if st.button(f"{_prefix}{_b_label}", key=_b_widget_key, use_container_width=True):
                _next_box = None if st.session_state.get("nv_active_box") == _b_key else _b_key
                st.session_state["nv_active_box"] = _next_box
                st.session_state["nv_scroll_top_nonce"] = int(st.session_state.get("nv_scroll_top_nonce") or 0) + 1
                _active_box = _next_box
    if _active_box == "purpose":
        _about_heading = _sc_txt("about_org_heading", "The Core Essence Of NexusVault AGENTIC AI PROPOSAL & KYC INTAKE PORTAL")
        _about_body = _sc_raw("about_org_body", "<strong>NexusVault: Agentic AI Proposal &amp; KYC Intake Portal</strong> is a first-of-its-kind global portal designed to streamline how institutions receive solicited tenders and unsolicited proposals, verify entity identity and compliance (KYC), and conduct transparent evaluation from intake to award within a single, sovereign, and auditable gateway. Built with international governance standards and engineered with deep roots in Nigeria's public and institutional procurement landscape, the portal replaces what often takes weeks of manual review and heavy paperwork with a streamlined, verifiable digital workflow-simplified with automated intake, guided compliance checks, and clear audit trails.<br><br>Across both global and Nigerian operating environments, institutions face familiar vulnerabilities when proposal intake and vendor vetting rely on scattered emails, physical files, and disconnected spreadsheets: weeks lost to sorting documents and chasing missing records, inconsistent compliance checks, hidden conflicts of interest, and difficulty reconstructing how decisions were made. In Nigeria, where public and institutional stewardship demands strict alignment with Bureau of Public Procurement (BPP) principles, statutory entity credentials, and digital data-protection expectations, credibility depends on clear rules and verifiable proof at every stage. At the same time, cross-border agencies, donor-backed initiatives, and multi-jurisdictional enterprises require adaptable country profiles, clear multi-language interfaces, and standardized integrity controls that travel across borders without losing local compliance.<br><br>At the heart of the portal is an agentic AI and deterministic integrity workflow designed to streamline complex reviews while strengthening-never bypassing-institutional oversight. As proposals and KYC records enter the system, structured validation helps organize statutory and corporate credentials, flag missing items or expiries, surface potential beneficial-ownership or director overlaps across submissions, and highlight arithmetic or unit-price anomalies in commercial schedules. Evaluation committees and authorized administrators retain full decision authority, reviewing clear evidence, documented criteria, conflict-of-interest attestations, and immutable audit trails that protect fair competition, deter procurement leakage, and build lasting public and partner trust.<br><br>Institutions can participate directly by subscribing through the portal's structured onboarding lay-down process-configuring their jurisdiction, entity category, governance rules, and dedicated workspace step by step before going live. Whether used by a Nigerian ministry, agency, legislative body, or university-or adapted for international partners and multi-country deployments-the core purpose of this portal remains constant: to streamline what once took weeks of heavy paperwork and fragmented review into a transparent, defensible process where every proposal, every KYC check, and every evaluation milestone earns institutional trust.")
        _active_country_name = str(getattr(_country_profile, "name", "") or st.session_state.get("active_country_name") or "Nigeria").strip() or "Nigeria"
        if _active_country_name.lower() != "nigeria":
            _about_body = _about_body.replace("Nigerian", _active_country_name).replace("Nigeria", _active_country_name)
        _about_mission_title = _sc_txt("about_org_mission_title", "Sovereign Procurement &amp; Agentic AI Intelligence:")
        _about_mission_body = _sc_txt("about_org_mission_body", "Replaces manual, paper-heavy intake and evaluation workflows with autonomous AI due diligence, structured compliance vetting, and objective committee scoring matrices.")
        _about_arch_title = _sc_txt("about_org_architecture_title", "Sovereign Architecture &amp; Multi-Tenant Isolation:")
        _about_arch_body = _sc_txt("about_org_architecture_body", "Designed for government ministries, statutory agencies, public utilities, and enterprise tenants with isolated workspaces, localized statutory profiles, and role-gated execution.")
        _about_gov_title = _sc_txt("about_org_governance_title", "Cryptographic Auditability &amp; Transparent Awards:")
        _about_gov_body = _sc_txt("about_org_governance_body", "Enforces upfront selection criteria, anti-tampering controls, documented committee award justifications, and end-to-end audit trails across every procurement stage.")
        st.markdown(
            """
            <div style="background: linear-gradient(135deg, #0f172a 0%, #1e1b4b 100%); border-left: 4px solid #38bdf8; border-radius: 12px; padding: 24px; color: #f8fafc; margin: 12px 0 20px 0;">
                <h3 style="color: #ffffff; font-weight: 900 !important; text-transform: uppercase !important; margin: 0 0 12px 0;">__ABOUT_HEADING__</h3>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    __ABOUT_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__ABOUT_MISSION_TITLE__</strong> __ABOUT_MISSION_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__ABOUT_ARCH_TITLE__</strong> __ABOUT_ARCH_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__ABOUT_GOV_TITLE__</strong> __ABOUT_GOV_BODY__<br><br><strong style="color: #fde047;">About Us &amp; Contact Desk:</strong> 2026 NexusVault Digital Technologies | No 2, Lavista Court Estate, Lokogoma, FCT, Abuja | NDPA 2023 Compliant | Data Protection Desk: Nexusvaultdigitaltechnologies@gmail.com
                </p>
            </div>
            """
            .replace("__ABOUT_HEADING__", _about_heading)
            .replace("__ABOUT_BODY__", _about_body)
            .replace("__ABOUT_MISSION_TITLE__", _about_mission_title)
            .replace("__ABOUT_MISSION_BODY__", _about_mission_body)
            .replace("__ABOUT_ARCH_TITLE__", _about_arch_title)
            .replace("__ABOUT_ARCH_BODY__", _about_arch_body)
            .replace("__ABOUT_GOV_TITLE__", _about_gov_title)
            .replace("__ABOUT_GOV_BODY__", _about_gov_body),
            unsafe_allow_html=True,
        )
        if st.button(_sc_raw("close_purpose_label", "CLICK TO HOME"), key="nv_close_box_purpose"):
            st.session_state["nv_active_box"] = None
            st.session_state["nv_scroll_top_nonce"] = int(st.session_state.get("nv_scroll_top_nonce") or 0) + 1
            st.rerun()

    elif _active_box == "benefits":
        _benefits_heading = _sc_txt("benefits_heading", "Potential Benefits of the NexusVault Platform to Institutions")
        _benefit_volume_title = _sc_txt("benefit_volume_title", "Expanded Vendor Volume & Revenue Generation Potential:")
        _benefit_volume_body = _sc_txt("benefit_volume_body", "By simplifying digital submission and removing geographic barriers, heavy courier costs, and physical access hurdles, the portal enables broader vendor participation from anywhere-increasing bidding volume, competitive tension, and revenue generation potential for the institution.")
        _benefit_reputation_title = _sc_txt("benefit_reputation_title", "Enhanced Organizational Reputation & Digital Leadership:")
        _benefit_reputation_body = _sc_txt("benefit_reputation_body", "Launching an innovative, transparent digital bidding and proposal portal elevates institutional credibility, signals modern governance reform, and builds public and vendor trust.")
        _benefit_governance_title = _sc_txt("benefit_governance_title", "Streamlined Operations, Compliance & Auditability:")
        _benefit_governance_body = _sc_txt("benefit_governance_body", "Automated statutory document checks, anti-tampering controls, and structured evaluation workflows cut manual paperwork delays while creating a defensible audit trail across every stage.")
        _benefit_compliance_title = _sc_txt("benefit_compliance_title", "KYC & Anti-Duplication Safeguards:")
        _benefit_compliance_body = _sc_txt("benefit_compliance_body", "Automated entity checks and structured documentation help prevent duplicate submissions and compliance gaps.")
        _benefit_transparency_title = _sc_txt("benefit_transparency_title", "Elimination of Collusion, Bid-Rigging & Off-Channel Leakage:")
        _benefit_transparency_body = _sc_txt("benefit_transparency_body", "Standardized intake, timestamped submissions, and upfront published selection criteria reduce discretionary back-channeling and procurement leakage.")
        _benefit_routing_title = _sc_txt("benefit_routing_title", "Agentic AI Departmental Routing by Subject Heading:")
        _benefit_routing_body = _sc_txt("benefit_routing_body", "Automatically classifies and routes incoming proposals across the institution's departmental hierarchy based on subject headings-eliminating manual registry sorting, misdirected files, and administrative dispatch delays.")
        _benefit_audit_title = _sc_txt("benefit_audit_title", "Deterministic Bid-Integrity & Commercial Schedule Auditing:")
        _benefit_audit_body = _sc_txt("benefit_audit_body", "Flags missing or expired compliance certificates, surfaces cross-bid beneficial-ownership or director overlaps, and audits Bill of Quantities (BoQ) figures for arithmetic mismatches and unit-price outliers before committee evaluation.")
        _benefit_isolation_title = _sc_txt("benefit_isolation_title", "Sovereign Multi-Tenant Isolation & White-Label Autonomy:")
        _benefit_isolation_body = _sc_txt("benefit_isolation_body", "Provides each ministry, agency, legislature, university, NGO, or enterprise with a dedicated, isolated workspace, custom institutional branding, role-gated access, and 100% sovereign ownership of data, workflows, and audit trails.")
        _benefit_overhead_title = _sc_txt("benefit_overhead_title", "Lower Administrative & Paper-Handling Overhead:")
        _benefit_overhead_body = _sc_txt("benefit_overhead_body", "Issues automatic tracking IDs with SMS or email acknowledgments across intake channels, reducing printing, physical filing, courier follow-ups, and manual status inquiries.")
        _benefit_global_title = _sc_txt("benefit_global_title", "Multi-Jurisdictional & Multi-Language Global Readiness:")
        _benefit_global_body = _sc_txt("benefit_global_body", "Supports Nigerian statutory and public-procurement alignment alongside adaptable country profiles, currencies, and multi-language interfaces for cross-border agencies, donor-backed programs, and international deployments.")
        _benefit_memory_title = _sc_txt("benefit_memory_title", "Defensible Institutional Memory & Dispute Resilience:")
        _benefit_memory_body = _sc_txt("benefit_memory_body", "Preserves submission timestamps, compliance records, and committee evaluation history in a single audit trail that supports oversight reviews and vendor debriefs.")
        st.markdown(
            """
            <div class="nv-panel-fade" style="background: linear-gradient(135deg, #0f172a 0%, #064e3b 100%); border-left: 4px solid #34d399; border-radius: 12px; padding: 24px; color: #f8fafc; margin: 12px 0 20px 0;">
                <h3 style="color: #ffffff; font-weight: 900 !important; text-transform: uppercase !important; margin: 0 0 12px 0;">__BENEFITS_HEADING__</h3>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_VOLUME_TITLE__</strong> __BENEFIT_VOLUME_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_REPUTATION_TITLE__</strong> __BENEFIT_REPUTATION_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_GOVERNANCE_TITLE__</strong> __BENEFIT_GOVERNANCE_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_COMPLIANCE_TITLE__</strong> __BENEFIT_COMPLIANCE_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_TRANSPARENCY_TITLE__</strong> __BENEFIT_TRANSPARENCY_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_ROUTING_TITLE__</strong> __BENEFIT_ROUTING_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_AUDIT_TITLE__</strong> __BENEFIT_AUDIT_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_ISOLATION_TITLE__</strong> __BENEFIT_ISOLATION_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_OVERHEAD_TITLE__</strong> __BENEFIT_OVERHEAD_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_GLOBAL_TITLE__</strong> __BENEFIT_GLOBAL_BODY__
                </p>
                <p style="color: #f8fafc; margin: 0; line-height: 1.7;">
                    <strong style="color: #fde047;">__BENEFIT_MEMORY_TITLE__</strong> __BENEFIT_MEMORY_BODY__
                </p>
            </div>
            """
            .replace("__BENEFITS_HEADING__", _benefits_heading)
            .replace("__BENEFIT_VOLUME_TITLE__", _benefit_volume_title)
            .replace("__BENEFIT_VOLUME_BODY__", _benefit_volume_body)
            .replace("__BENEFIT_REPUTATION_TITLE__", _benefit_reputation_title)
            .replace("__BENEFIT_REPUTATION_BODY__", _benefit_reputation_body)
            .replace("__BENEFIT_GOVERNANCE_TITLE__", _benefit_governance_title)
            .replace("__BENEFIT_GOVERNANCE_BODY__", _benefit_governance_body)
            .replace("__BENEFIT_COMPLIANCE_TITLE__", _benefit_compliance_title)
            .replace("__BENEFIT_COMPLIANCE_BODY__", _benefit_compliance_body)
            .replace("__BENEFIT_TRANSPARENCY_TITLE__", _benefit_transparency_title)
            .replace("__BENEFIT_TRANSPARENCY_BODY__", _benefit_transparency_body)
            .replace("__BENEFIT_ROUTING_TITLE__", _benefit_routing_title)
            .replace("__BENEFIT_ROUTING_BODY__", _benefit_routing_body)
            .replace("__BENEFIT_AUDIT_TITLE__", _benefit_audit_title)
            .replace("__BENEFIT_AUDIT_BODY__", _benefit_audit_body)
            .replace("__BENEFIT_ISOLATION_TITLE__", _benefit_isolation_title)
            .replace("__BENEFIT_ISOLATION_BODY__", _benefit_isolation_body)
            .replace("__BENEFIT_OVERHEAD_TITLE__", _benefit_overhead_title)
            .replace("__BENEFIT_OVERHEAD_BODY__", _benefit_overhead_body)
            .replace("__BENEFIT_GLOBAL_TITLE__", _benefit_global_title)
            .replace("__BENEFIT_GLOBAL_BODY__", _benefit_global_body)
            .replace("__BENEFIT_MEMORY_TITLE__", _benefit_memory_title)
            .replace("__BENEFIT_MEMORY_BODY__", _benefit_memory_body),
            unsafe_allow_html=True,
        )
        if st.button(_sc_raw("close_benefits_label", "CLICK TO HOME"), key="nv_close_box_benefits"):
            st.session_state["nv_active_box"] = None
            st.session_state["nv_scroll_top_nonce"] = int(st.session_state.get("nv_scroll_top_nonce") or 0) + 1
            st.rerun()

    elif _active_box == "guide":
        st.markdown(
            f"""
            <div style="background: linear-gradient(135deg, #0f172a 0%, #451a03 100%); border-left: 4px solid #fbbf24; border-radius: 12px; padding: 24px; color: #f8fafc; margin: 12px 0 20px 0;">
                <h3 style="color: #ffffff; font-weight: 900 !important; text-transform: uppercase !important; margin: 0 0 12px 0;">{_sc_txt("guide_heading", "GUIDE TO ONBOARDING YOUR INSTITUTION")}</h3>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("guide_item_1_title", "1. Structured Onboarding Lay-Down & Workspace Setup:")}</strong> {_sc_txt("guide_item_1_body", "Complete the onboarding form below by selecting your country/jurisdiction profile, institutional classification (such as Ministry, Statutory Agency, Legislative Body, University, NGO, or Enterprise), governance/statutory rules, custom branding, and portal title-with draft saving and review verification before submission.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_raw("guide_item_2_title", "2. Institutional Branding, Logo &amp; Non-Interference with <code>www</code> Domain:")}</strong> {_sc_raw("guide_item_2_body", "Your workspace reflects your institution's identity including its official logo. This portal does not and will not in any way interfere with your <code>www</code> institutional domain, website hosting, or existing web presence-it is not a general website, but a specially built platform engineered specifically to handle and streamline proposal intake, KYC verification, and evaluation workflows.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("guide_item_3_title", "3. Dedicated Internal Admin Setup:")}</strong> {_sc_txt("guide_item_3_body", "Once activated, your institution receives a sovereign Internal Admin command center to configure procurement rules, publish solicited tenders, define evaluation committees, assign departmental structures, and oversee governance policies.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("guide_item_4_title", "4. Agentic AI Automatic Departmental Routing by Subject Heading:")}</strong> {_sc_txt("guide_item_4_body", "Rather than relying on manual desk dispatch, the portal's Agentic AI automatically reads each incoming proposal's subject heading and routes it straight to the matching level across your institution's departmental hierarchy for structured review.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("guide_item_5_title", "5. Solicited Tenant Links vs. Desk Operator Unsolicited Intake:")}</strong> {_sc_raw("guide_item_5_body", "Desk Operators have nothing to do with solicited vendors-solicited bidders must route exclusively through the client's official tenant links published in newspapers or other media platforms. Desk Officers only receive <strong>unsolicited proposals</strong> (digitizing them via scanner, phone/mobile capture, or walk-in intake). When a Desk Officer clicks <strong>Submit</strong>, the system automatically generates a tracking reference ID number, sends an automatic SMS and email acknowledgment to the vendor, and cross-references that tracking ID to the stored proposal file-without manual routing authority, policy-edit rights, or evaluation/scoring access.")}
                </p>
                <p style="color: #f8fafc; margin: 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("guide_item_6_title", "6. Absolute Institutional Ownership & Sovereign Isolation:")}</strong> {_sc_txt("guide_item_6_body", "Upon activation, your institution holds 100% sovereign ownership of its isolated tenant workspace, branding, vendor registry, evaluation records, award justifications, and immutable audit trails-completely separated from other tenants.")}
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button(_sc_raw("close_guide_label", "CLICK TO HOME"), key="nv_close_box_guide"):
            st.session_state["nv_active_box"] = None
            st.session_state["nv_scroll_top_nonce"] = int(st.session_state.get("nv_scroll_top_nonce") or 0) + 1
            st.rerun()

    elif _active_box == "security":
        st.markdown(
            f"""
            <div style="background: linear-gradient(135deg, #0f172a 0%, #450a0a 100%); border-left: 4px solid #f87171; border-radius: 12px; padding: 24px; color: #f8fafc; margin: 12px 0 20px 0;">
                <h3 style="color: #ffffff; font-weight: 900 !important; text-transform: uppercase !important; margin: 0 0 12px 0;">{_sc_txt("security_heading", "CYBER SECURITY GUAGE")}</h3>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_1_title", "1. Anti-Spoofing, Official Tenant Link Binding & Domain Protection:")}</strong> {_sc_raw("security_item_1_body", "Online solicited bids route through dedicated client tenant links published in newspapers and official media rather than unverified endpoints. Request/tenant context checks and strict host/origin validation guard against spoofed submissions and cross-site request forgery, while keeping your existing <code>www</code> institutional domain untouched.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_2_title", "2. Brute-Force, Credential Stuffing & Automated Bot Defenses:")}</strong> {_sc_txt("security_item_2_body", "Rate limiting, request throttling, progressive backoff/lockout controls, and session/state checks neutralize automated brute-force guessing, credential stuffing, and scripted flood attempts against intake or verification endpoints.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_3_title", "3. Bid Integrity, Replay Resistance & Commercial Schedule Audits:")}</strong> {_sc_txt("security_item_3_body", "Unique tracking reference IDs, timestamped intake logs, and deterministic integrity checks-flagging missing/expired statutory records, cross-bid beneficial-ownership/director overlaps, and BoQ arithmetic or unit-price outliers-protect submitted bids against silent tampering or post-hoc alteration.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_4_title", "4. Input Sanitization, Upload Validation & Injection Hardening:")}</strong> {_sc_txt("security_item_4_body", "HTML/script escaping, field/schema checks, and controlled file handling defend against cross-site scripting (XSS), malformed payloads, and injection tactics across proposal titles, vendor metadata, and schedules.")}
                </p>
                <p style="color: #f8fafc; margin: 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_5_title", "5. Zero-Trust Tenant Isolation & Role Separation:")}</strong> {_sc_txt("security_item_5_body", "Strict multi-tenant isolation separates institutional workspaces, while least-privilege boundaries separate Internal Admin governance, Desk Officer unsolicited physical/scanned intake, Agentic AI subject-heading routing, and Evaluation Committee scoring-preventing unauthorized access or single-point manipulation.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_6_title", "6. Cryptographic Hash Chains & Tamper-Evident Sequencing:")}</strong> {_sc_txt("security_item_6_body", "Submission events, state transitions, and compliance verifications link via cryptographic hashes so any alteration or deletion breaks chain verification.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_7_title", "7. WORM (Write-Once-Read-Many) Retention & Immutable Records:")}</strong> {_sc_txt("security_item_7_body", "Tender submissions, statutory attestations, and audit snapshots enforce write-once-read-many retention policies to prevent overwriting or silent backdating.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_8_title", "8. Multi-Factor Authentication (MFA) & Privileged Step-Up:")}</strong> {_sc_txt("security_item_8_body", "Administrative console actions, committee sign-offs, and sensitive configuration changes require multi-factor verification and session step-up checks.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_9_title", "9. Manual Departmental Routing & Triage Override:")}</strong> {_sc_txt("security_item_9_body", "Unclassified, disputed, or high-sensitivity submissions support manual departmental routing and supervisory triage so edge cases never stall or misroute.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_10_title", "10. Committee Conflict-of-Interest (COI) Attestation Gates:")}</strong> {_sc_txt("security_item_10_body", "Evaluators and reviewers must complete explicit conflict-of-interest declarations before accessing proposal scores, bidder identities, or award recommendations.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_11_title", "11. Encryption in Transit & At Rest:")}</strong> {_sc_txt("security_item_11_body", "Transport-layer encryption protects all client-server traffic while stored submission payloads, credentials, and compliance records remain encrypted at rest.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_12_title", "12. End-to-End Audit Trails & Non-Repudiation:")}</strong> {_sc_txt("security_item_12_body", "Every intake, routing decision, compliance check, and committee review logs actor identity, timestamp, and action metadata for defensible oversight.")}
                </p>
                <p style="color: #f8fafc; margin: 0 0 12px 0; line-height: 1.7;">
                    <strong style="color: #fde047;">{_sc_txt("security_item_13_title", "13. Anomaly Detection, Rate Guardrails & Incident Containment:")}</strong> {_sc_txt("security_item_13_body", "Automated anomaly signals, request guardrails, and rapid tenant/session containment isolate suspicious activity without disrupting legitimate institutional intake.")}
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button(_sc_raw("close_security_label", "CLICK TO HOME"), key="nv_close_box_security"):
            st.session_state["nv_active_box"] = None
            st.session_state["nv_scroll_top_nonce"] = int(st.session_state.get("nv_scroll_top_nonce") or 0) + 1
            st.rerun()


    review_active = bool(
        st.session_state.get("onboarding_review_mode", False)
        and not st.session_state.get("onboarding_submitted", False)
    )
    submitted = False
    preview_before_submit = False
    confirm_final_onboard = False
    uploaded_logo = None
    if review_active:
        uploaded_logo = st.session_state.get("onboarding_draft_logo")
        _draft = dict(st.session_state.get("onboarding_draft_payload") or {})
        st.subheader("Review Organizational Credentials Before Final Submission")
        _summary_rows = [
            {"Field": "Organizational Entity Name", "Value": str(_draft.get("org", ""))},
            {"Field": "Entity Category", "Value": str(_draft.get("entity_type", ""))},
            {"Field": "Official Dispatch Email", "Value": str(_draft.get("email", ""))},
            {"Field": "Official Phone / SMS Gateway Contact", "Value": str(_draft.get("phone", ""))},
            {"Field": "Institutional Headquarters Address", "Value": str(_draft.get("address", ""))},
            {"Field": "Executive Chief Notification Node", "Value": str(_draft.get("admin_email", ""))},
            {"Field": "Custom Portal Banner Title", "Value": str(_draft.get("custom_title", ""))},
            {"Field": "Sub-Package", "Value": str(_draft.get("sub_package", ""))},
            {
                "Field": "Tenant UI Theme",
                "Value": db.TENANT_UI_THEMES.get(
                    db.normalize_tenant_ui_theme(_draft.get("ui_theme")),
                    db.TENANT_UI_THEMES[db.DEFAULT_TENANT_UI_THEME],
                ),
            },
            {"Field": "Institutional Logo", "Value": (getattr(uploaded_logo, "name", None) or ("Attached" if uploaded_logo else "None"))},
        ]
        st.table([{k: (str(v).strip() or "-") for k, v in r.items()} for r in _summary_rows])
        _b = (
            uploaded_logo.getvalue()
            if hasattr(uploaded_logo, "getvalue")
            else (bytes(uploaded_logo) if isinstance(uploaded_logo, (bytes, bytearray)) else b"")
        )
        if _b:
            _b64 = (globals().get("base64") or __import__("base64")).b64encode(_b).decode("ascii")
            st.markdown(
                f"<div style='margin:8px 0 14px;'><img src='data:image/png;base64,{_b64}' alt='Staged institutional logo' style='max-height:96px;border-radius:8px;border:1px solid rgba(148,163,184,0.35);'/></div>",
                unsafe_allow_html=True,
            )
        _rev_col_edit, _rev_col_confirm = st.columns(2)
        with _rev_col_edit:
            if st.button("Edit Organizational Credentials", key="nv_edit_onboarding_credentials_btn", use_container_width=True):
                st.session_state["onboarding_review_mode"] = False
                st.session_state["onboarding_draft_payload"] = dict(_draft)
                st.session_state["onboarding_restore_edit_seed"] = True
                for _k, _v in _draft.items():
                    if _v is not None:
                        st.session_state[f"onboarding_edit_{_k}"] = _v
                st.session_state["nv_onboarding_seed_nonce"] = int(st.session_state.get("nv_onboarding_seed_nonce") or 0) + 1
                st.rerun()
        with _rev_col_confirm:
            if st.button("Confirm & Submit", key="nv_confirm_onboarding_submit_btn", use_container_width=True):
                confirm_final_onboard = True
                st.session_state["onboarding_review_mode"] = False

    if not review_active:
        _mode_key = "nv_onboarding_tenant_mode"
        _nonce_key = "nv_onboarding_seed_nonce"
        if _mode_key not in st.session_state:
            st.session_state[_mode_key] = (
                "Returning Incomplete Client Tenant"
                if st.session_state.get("onboarding_draft_payload")
                else "Fresh Client Tenant",
            )
        _prev_mode = st.session_state.get(_mode_key)
        _onboard_mode = st.radio(
            "Client Tenant Onboarding Mode",
            ["Fresh Client Tenant", "Returning Incomplete Client Tenant"],
            horizontal=True,
            key=_mode_key,
        )
        if _onboard_mode != _prev_mode:
            if _onboard_mode == "Fresh Client Tenant" and not st.session_state.get("onboarding_restore_edit_seed", False):
                st.session_state.pop("onboarding_draft_payload", None)
                st.session_state.pop("_draft_last_saved", None)
                st.session_state.pop("onboarding_restore_edit_seed", None)
                st.session_state.pop("onboarding_legal_consent_verified", None)
                st.session_state["nv_onboarding_legal_consent_chk"] = False
                for _ek in [k for k in list(st.session_state.keys()) if str(k).startswith("onboarding_edit_")]:
                    st.session_state.pop(_ek, None)
                st.session_state["onboarding_review_mode"] = False
                _dm_clear_draft("corporate_onboarding", scope_id="onboarding_portal")
                _db_clear_working_state("draft::corporate_onboarding")
            elif not st.session_state.get("onboarding_draft_payload"):
                _saved_draft = _dm_get_draft("corporate_onboarding", scope_id="onboarding_portal")
                if isinstance(_saved_draft, dict) and _saved_draft:
                    st.session_state["onboarding_draft_payload"] = _saved_draft
                    st.session_state["_draft_last_saved"] = _saved_draft.get("last_saved", "")
            st.session_state[_nonce_key] = int(st.session_state.get(_nonce_key) or 0) + 1
            st.rerun()
        _seed_nonce = int(st.session_state.get(_nonce_key) or 0)
        if _onboard_mode == "Returning Incomplete Client Tenant":
            if not st.session_state.get("onboarding_draft_payload"):
                _saved_draft = _dm_get_draft("corporate_onboarding", scope_id="onboarding_portal")
                if isinstance(_saved_draft, dict) and _saved_draft:
                    st.session_state["onboarding_draft_payload"] = _saved_draft
                    st.session_state["_draft_last_saved"] = _saved_draft.get("last_saved", "")
            _lk_col_in, _lk_col_btn = st.columns([3, 1])
            with _lk_col_in:
                _lookup_query = st.text_input(
                    "Saved Tenant Slug or Admin Email",
                    value=str(st.session_state.get("nv_returning_tenant_lookup") or ""),
                    placeholder="e.g., agency_a1b2c3d4 or admin@institution.org",
                    key="nv_returning_tenant_lookup_input",
                )
            with _lk_col_btn:
                st.markdown("<div style=\"height: 1.72rem;\"></div>", unsafe_allow_html=True)
                _lookup_clicked = st.button("Load Draft / Tenant", key="nv_returning_tenant_lookup_btn", use_container_width=True)
            if _lookup_clicked:
                _q_raw = str(_lookup_query or "").strip()
                _q_low = _q_raw.lower()
                st.session_state["nv_returning_tenant_lookup"] = _q_raw
                _hydrated = None
                if _q_low:
                    _ws_locale = _db_load_working_state_with_locale(
                        f"workspace::{_q_low}"
                    )
                    _ws_state = (
                        _ws_locale.get("state")
                        if isinstance(_ws_locale, dict)
                        else None
                    )
                    if not isinstance(_ws_state, dict):
                        _ws_state = _db_load_working_state(f"workspace::{_q_low}")
                    if isinstance(_ws_state, dict):
                        _apply_locale_to_session(
                            country_code=(
                                (_ws_locale or {}).get("country_code")
                                or _ws_state.get("active_country_code")
                                or _ws_state.get("country_code")
                            ),
                            currency_code=(
                                (_ws_locale or {}).get("currency_code")
                                or _ws_state.get("active_currency_code")
                                or _ws_state.get("currency_code")
                            ),
                            language_code=(
                                (_ws_locale or {}).get("language_code")
                                or _ws_state.get("active_language_code")
                                or _ws_state.get("language_code")
                            ),
                            country_name=_ws_state.get("active_country_name"),
                            force=True,
                            pending_country_selection=True,
                        )
                    if isinstance(_ws_state, dict) and isinstance(_ws_state.get("onboarding_draft_payload"), dict):
                        _hydrated = dict(_ws_state["onboarding_draft_payload"])
                if _hydrated is None and _q_low:
                    try:
                        _t_rec = db.get_tenant_by_slug(_q_low) if hasattr(db, "get_tenant_by_slug") else None
                        if not isinstance(_t_rec, dict) and hasattr(db, "list_tenants"):
                            for _cand in (db.list_tenants() or []):
                                if not isinstance(_cand, dict):
                                    continue
                                _c_slug = str(_cand.get("tenant_slug") or _cand.get("slug") or "").strip().lower()
                                _c_mail = str(_cand.get("admin_email") or "").strip().lower()
                                if _q_low in {_c_slug, _c_mail}:
                                    _t_rec = _cand
                                    break
                        if isinstance(_t_rec, dict) and _t_rec:
                            _apply_locale_to_session(
                                country_code=(
                                    _t_rec.get("country_code")
                                    or _t_rec.get("registered_country_code")
                                ),
                                currency_code=_t_rec.get("currency_code"),
                                language_code=_t_rec.get("language_code"),
                                country_name=(
                                    _t_rec.get("country_name")
                                    or _t_rec.get("registered_country")
                                ),
                                force=True,
                                pending_country_selection=True,
                            )
                            _hydrated = {
                                "entity_type": str(_t_rec.get("institution_category") or _t_rec.get("entity_type") or ""),
                                "org": str(_t_rec.get("full_corporation_name") or _t_rec.get("org_name") or ""),
                                "email": str(_t_rec.get("admin_email") or ""),
                                "phone": str(_t_rec.get("admin_phone") or ""),
                                "address": str(_t_rec.get("headquarters_address") or _t_rec.get("address") or ""),
                                "admin_email": str(_t_rec.get("admin_email") or ""),
                                "custom_title": str(_t_rec.get("custom_portal_heading") or st.session_state.get("custom_portal_heading") or ""),
                                "sub_package": str(_t_rec.get("sub_package") or ""),
                                "ui_theme": db.normalize_tenant_ui_theme(_t_rec.get("ui_theme")),
                            }
                    except Exception as _lk_exc:
                        logging.exception("Returning tenant lookup failed for %s.", _q_raw)
                        st.warning(f"Could not query saved tenant records: {_lk_exc}")
                if isinstance(_hydrated, dict) and any(str(_hydrated.get(k) or "").strip() for k in ("org", "email", "admin_email")):
                    st.session_state["onboarding_draft_payload"] = {**dict(st.session_state.get("onboarding_draft_payload") or {}), **{k: v for k, v in _hydrated.items() if str(v or "").strip() or k not in dict(st.session_state.get("onboarding_draft_payload") or {})}}
                    st.session_state[_nonce_key] = int(st.session_state.get(_nonce_key) or 0) + 1
                    _persist_client_working_environment()
                    st.success(f"Loaded record for '{_q_raw}' into onboarding form.")
                    st.rerun()
                else:
                    st.warning("No matching incomplete draft or tenant record found for that slug or admin email.")
            _last_saved = str(st.session_state.get("_draft_last_saved") or "").strip()
            if st.session_state.get("onboarding_draft_payload"):
                _stamp = f" (Last saved: {_last_saved})" if _last_saved else ""
                st.info(f"Resuming saved incomplete client tenant draft{_stamp}. Complete any remaining fields below.")
            else:
                st.info("No saved incomplete client tenant draft found yet. Enter a slug/email above or fill out the form below.")
            _draft_seed = dict(st.session_state.get("onboarding_draft_payload") or {})
        else:
            _draft_seed = dict(st.session_state.get("onboarding_draft_payload") or {})
        _onboard_profile = _country_profile if "_country_profile" in locals() and _country_profile is not None else get_country_profile(st.session_state.get("active_country_code") or "NG", fallback="NG")
        _onboard_lang = _resolve_country_language(
            country_code=(
                st.session_state.get("active_country_code")
                or getattr(_onboard_profile, "code", None)
            ),
            country_name=getattr(_onboard_profile, "name", None),
            fallback_lang=(
                st.session_state.get("active_language_code")
                or getattr(_onboard_profile, "default_language", "en")
            ),
        )

        def _otxt(key: str, fallback_en: str) -> str:
            if "_i18n_text" in globals() and callable(globals()["_i18n_text"]):
                return str(globals()["_i18n_text"](key, _onboard_lang))
            try:
                from src.i18n_staging import get_text as _staging_get_text
                return str(_staging_get_text(key, _onboard_lang))
            except Exception:
                return fallback_en

        _profile_cats = list(getattr(_onboard_profile, "entity_categories", ()) or ())
        _localized_cats = None
        if not (str(getattr(_onboard_profile, "code", "")).upper() == "NG" and _onboard_lang == "en" and _profile_cats):
            try:
                from src.i18n_staging import TRANSLATIONS as _i18n_map
                _cand_cats = _i18n_map.get(_onboard_lang, {}).get("entity_categories")
                if isinstance(_cand_cats, (list, tuple)) and _cand_cats:
                    _localized_cats = list(_cand_cats)
            except Exception:
                _localized_cats = None
        _entity_options = _profile_cats if (str(getattr(_onboard_profile, "code", "")).upper() == "NG" and _onboard_lang == "en" and _profile_cats) else (_localized_cats if _localized_cats is not None else _profile_cats)
        try:
            import entity_categories as _ec_ui
            _ec_country = str(
                st.session_state.get("nv_onboarding_country_select")
                or getattr(_onboard_profile, "code", "")
                or "NG"
            ).strip().upper() or "NG"
            if st.session_state.get("nv_onboard_last_country_code") not in (None, _ec_country):
                st.session_state.pop("nv_onboard_specific_office_code", None)
            st.session_state["nv_onboard_last_country_code"] = _ec_country
            if str(_onboard_lang or "en").lower().startswith("en"):
                _ec_labels = _ec_ui.get_entity_category_labels(_ec_country)
                _merged_opts = list(_ec_labels)
                for _opt in (_entity_options or []):
                    if _opt not in _merged_opts:
                        _merged_opts.append(_opt)
                if _merged_opts:
                    _entity_options = _merged_opts
        except Exception:
            pass
        if not _entity_options:
            _entity_options = [
                "Public University / Polytechnic / Research Institute (Academic Sector)",
                "Multinational Funder / UN Agency / International NGO (Humanitarian Sector)",
                "National Assembly / Parliament / Legislative Directorate",
                "Federal Ministry, Department, or Agency (MDA)",
                "State Ministry, Department, or Agency (MDA)",
                "Private Limited Company / Enterprise (Commercial Sector)",
                "Non-Profit Foundation / Civil Society Organization",
            ]
        _entity_idx = (
            _entity_options.index(_draft_seed["entity_type"])
            if _draft_seed.get("entity_type") in _entity_options
            else 0
        )
        _tier_options = list(getattr(_onboard_profile, "admin_tiers", ()) or ())
        if not _tier_options:
            _tier_options = [
                "Sovereign Legislative & Statutory Node",
                "Custom Government Parastatal Node",
                "Enterprise Commercial Node",
                "NGO & Donor Grant Node",
                "Sovereign Academic Research Node",
            ]
        _live_ent_key = f"nv_onboard_entity_type_{_seed_nonce}"
        _seed_entity_val = str(
            st.session_state.get(_live_ent_key)
            or _draft_seed.get("entity_type")
            or st.session_state.get("onboarding_edit_entity_type")
            or st.session_state.get("entity_type")
            or ""
        ).strip().lower()
        _auto_tier_candidate = ""
        if _tier_options:
            if any(k in _seed_entity_val for k in ("university", "polytechnic", "research", "academic")):
                _auto_tier_candidate = next((t for t in _tier_options if "academic" in t.lower() or "research" in t.lower()), "")
            elif any(k in _seed_entity_val for k in ("ngo", "funder", "humanitarian", "foundation", "civil society")):
                _auto_tier_candidate = next((t for t in _tier_options if "ngo" in t.lower() or "grant" in t.lower() or "donor" in t.lower()), "")
            elif any(k in _seed_entity_val for k in ("parliament", "legislative", "assembly", "directorate")):
                _auto_tier_candidate = next((t for t in _tier_options if "legislative" in t.lower() or "statutory" in t.lower()), "")
            elif any(k in _seed_entity_val for k in ("ministry", "agency", "mda", "parastatal", "state ")):
                _auto_tier_candidate = next((t for t in _tier_options if "government" in t.lower() or "parastatal" in t.lower() or "sovereign" in t.lower()), "")
            elif any(k in _seed_entity_val for k in ("company", "enterprise", "commercial", "private limited")):
                _auto_tier_candidate = next((t for t in _tier_options if "enterprise" in t.lower() or "commercial" in t.lower()), "")
        _prev_auto_tier = str(st.session_state.get("nv_onboard_detected_tier") or "")
        _tier_manual_override = bool(st.session_state.get("nv_onboard_tier_manual_override", False))
        _tier_key_cur = f"nv_onboard_sub_package_{_seed_nonce}"
        if _auto_tier_candidate in _tier_options and _auto_tier_candidate != _prev_auto_tier:
            st.session_state["nv_onboard_tier_manual_override"] = False
            _tier_manual_override = False
            st.session_state[_tier_key_cur] = _auto_tier_candidate
            st.session_state["nv_onboard_selected_tier"] = _auto_tier_candidate
        if _tier_manual_override and st.session_state.get("nv_onboard_selected_tier") in _tier_options:
            _preferred_tier = st.session_state["nv_onboard_selected_tier"]
            st.session_state[_tier_key_cur] = _preferred_tier
        elif _auto_tier_candidate in _tier_options:
            _preferred_tier = _auto_tier_candidate
            st.session_state[_tier_key_cur] = _preferred_tier
        elif _tier_key_cur in st.session_state and st.session_state[_tier_key_cur] in _tier_options:
            _preferred_tier = st.session_state[_tier_key_cur]
        elif _draft_seed.get("sub_package") in _tier_options:
            _preferred_tier = _draft_seed["sub_package"]
            st.session_state[_tier_key_cur] = _preferred_tier
        else:
            _preferred_tier = _tier_options[0] if _tier_options else ""
        st.session_state["nv_onboard_detected_tier"] = _auto_tier_candidate or (_tier_options[0] if _tier_options else "")
        _tier_idx = _tier_options.index(_preferred_tier) if (_preferred_tier in _tier_options) else 0
        _theme_options = tuple(db.TENANT_UI_THEMES)
        _theme_seed = db.normalize_tenant_ui_theme(_draft_seed.get("ui_theme"))
        _theme_idx = _theme_options.index(_theme_seed)
        _onboarding_process_label = html.escape(_otxt("onboarding_process_banner_label", "ONBOARDING PROCESS"))
        st.markdown(f'<div class="nv-panel-fade" style="background: #000000; border: 1px solid rgba(251, 191, 36, 0.45); border-left: 5px solid #fbbf24; border-radius: 10px; padding: 14px 20px; margin: 20px 0 22px 0; text-align: center; font-weight: 800; font-size: 1.02rem; line-height: 1.45; letter-spacing: 0.1em; color: #fde047;"><span style="margin-right: 12px;">👉</span>{_onboarding_process_label}<span style="margin-left: 12px;">👇</span></div>', unsafe_allow_html=True)
        _step1_title = _otxt("onboarding_step1_heading", "Step 1: Organizational Classification & Domain Setup")
        _entity_cat_label = _otxt("entity_category_label", "Select Organization / Entity Category*")
        _org_name_label = _otxt("org_name_label", "Organizational Entity Name*")
        _dispatch_email_label = _otxt("dispatch_email_label", "Official Dispatch Email*")
        _phone_contact_label = _otxt("phone_contact_label", "Official Phone / SMS Gateway Contact*")
        _hq_address_label = _otxt("hq_address_label", "Institutional Headquarters Address*")
        _admin_email_label = _otxt("admin_email_label", "Executive Chief Notification Node (EG, Director, Perm Sec. etc.)")
        _step2_title = _otxt("onboarding_step2_heading", "Step 2: Branding & Custom Portal Heading")
        _custom_title_label = _otxt("custom_title_label", "Custom Portal Banner Title")
        _tier_label = _otxt("tier_label", "SaaS Sovereign Tier*")
        _logo_upload_label = _otxt("logo_upload_label", "Upload Official Institutional Branding Logo (PNG/JPG)")

        _example_org = str(getattr(_onboard_profile, "example_org", "") or "Federal Ministry of Technology")
        _example_email = str(getattr(_onboard_profile, "example_email", "") or "contact@entity.gov.ng")
        _example_phone = str(getattr(_onboard_profile, "example_phone", "") or "+234 803 000 0000")
        _example_address = str(getattr(_onboard_profile, "example_address", "") or "Central Area, Abuja")

        from legal_compliance import log_legal_consent, show_privacy_dialog, show_tos_dialog
        _leg_c1, _leg_c2, _leg_c3 = st.columns([1.25, 1.35, 2.4])
        with _leg_c1:
            if st.button("Read Privacy Notice", key="nv_onboard_priv_btn", use_container_width=True):
                show_privacy_dialog()
        with _leg_c2:
            if st.button("Read Terms of Service", key="nv_onboard_tos_btn", use_container_width=True):
                show_tos_dialog()
        st.session_state.pop("onboarding_restore_edit_seed", None)
        with st.form("corporate_onboarding_form"):
            st.markdown(
                f"<div class='section-hdr'>{_step1_title}</div>"
                "<style>"
                "[data-testid=\"stForm\"] [data-testid=\"stSelectbox\"]:has([aria-label*=\"Select Organization / Entity Category*\"]) label,"
                "[data-testid=\"stForm\"] [data-testid=\"stSelectbox\"]:has([aria-label*=\"Select Organization / Entity Category*\"]) label p {"
                "  color: #FACC15 !important;"
                "  font-weight: 700 !important;"
                "}"
                "[data-testid=\"stForm\"] input,"
                "[data-testid=\"stForm\"] textarea,"
                "[data-testid=\"stForm\"] [data-baseweb=\"select\"] > div,"
                "[data-testid=\"stForm\"] [data-baseweb=\"input\"] > div {"
                "  background-color: #000000 !important;"
                "  border-color: #475569 !important;"
                "}"
                "[data-testid=\"stForm\"] input:focus,"
                "[data-testid=\"stForm\"] textarea:focus,"
                "[data-testid=\"stForm\"] [data-baseweb=\"select\"] > div:focus-within,"
                "[data-testid=\"stForm\"] [data-baseweb=\"input\"] > div:focus-within {"
                "  background-color: #000000 !important;"
                "  border-color: #FACC15 !important;"
                "}"
                "</style>",
                unsafe_allow_html=True,
            )
            entity_type = st.selectbox(
                _entity_cat_label,
                _entity_options,
                index=_entity_idx,
                help=_get_help_text("entity_type"),
                key=f"nv_onboard_entity_type_{_seed_nonce}",
            )
            try:
                import entity_categories as _ec_office_ui
                _office_opts = _ec_office_ui.get_specific_office_options(_ec_country, entity_type)
                if _office_opts:
                    _office_codes = [c for c, _ in _office_opts]
                    _office_labels = {c: lbl for c, lbl in _office_opts}
                    _saved_code = str(
                        st.session_state.get("nv_onboard_specific_office_code")
                        or (st.session_state.get("onboarding_draft_payload") or {}).get("specific_office_code")
                        or _office_codes[0]
                    ).strip()
                    _office_idx = _office_codes.index(_saved_code) if _saved_code in _office_codes else 0
                    _selected_office_code = st.selectbox(
                        "Specific Extra-Ministerial Office / Commission",
                        _office_codes,
                        index=_office_idx,
                        format_func=lambda _c: _office_labels.get(_c, _c),
                        key=f"nv_onboard_specific_office_{_seed_nonce}",
                    )
                    st.session_state["nv_onboard_specific_office_code"] = _selected_office_code
                    _office_meta = _ec_office_ui.resolve_entity_category_metadata(
                        _ec_country, entity_type, _selected_office_code
                    )
                    st.caption(
                        f"Authority Tier: {_office_meta.get('entity_tier', 'memd_extra_ministerial')} | Code: {_office_meta.get('entity_category_code', '')} ({_selected_office_code})"
                    )
                else:
                    st.session_state.pop("nv_onboard_specific_office_code", None)
            except Exception:
                pass

            col_a, col_b = st.columns(2)
            with col_a:
                corp_name = st.text_input(
                    _org_name_label,
                    value=str(_draft_seed.get("org") or ""),
                    placeholder=f"e.g., {_example_org}",
                    help=_get_help_text("organization_name"),
                    key=f"nv_onboard_org_{_seed_nonce}",
                )
                corp_email = st.text_input(
                    _dispatch_email_label,
                    value=str(_draft_seed.get("email") or ""),
                    placeholder=_example_email,
                    help=_get_help_text("corporate_email"),
                    key=f"nv_onboard_email_{_seed_nonce}",
                )

            with col_b:
                corp_phone = st.text_input(
                    _phone_contact_label,
                    value=str(_draft_seed.get("phone") or ""),
                    placeholder=_example_phone,
                    help=_get_help_text("contact_phone"),
                    key=f"nv_onboard_phone_{_seed_nonce}",
                )
                corp_address = st.text_input(
                    _hq_address_label,
                    value=str(_draft_seed.get("address") or ""),
                    placeholder=_example_address,
                    help=_get_help_text("organization_address"),
                    key=f"nv_onboard_address_{_seed_nonce}",
                )
                admin_email = st.text_input(
                    _admin_email_label,
                    value=str(_draft_seed.get("admin_email") or ""),
                    placeholder="executive-office@entity.org",
                    help=_get_help_text("admin_email"),
                    key=f"nv_onboard_admin_email_{_seed_nonce}",
                )

            st.markdown(
                f"<div class='section-hdr'>{_step2_title}</div>",
                unsafe_allow_html=True,
            )
            col_c, col_d = st.columns(2)
            with col_c:
                custom_title_input = st.text_input(
                    _custom_title_label,
                    value=str(_draft_seed.get("custom_title") or st.session_state["custom_portal_heading"]),
                    help=_get_help_text("custom_title"),
                    key=f"nv_onboard_custom_title_{_seed_nonce}",
                )
                sub_package = st.selectbox(
                    _tier_label,
                    _tier_options,
                    index=_tier_idx,
                    help=_get_help_text("subscription_tier"),
                    key=f"nv_onboard_sub_package_{_seed_nonce}",
                )
                if sub_package != st.session_state.get("nv_onboard_detected_tier"):
                    st.session_state["nv_onboard_tier_manual_override"] = True
                st.session_state["nv_onboard_selected_tier"] = sub_package
            with col_d:
                uploaded_logo = st.file_uploader(
                    _logo_upload_label,
                    type=["png", "jpg", "jpeg"],
                    key=f"nv_onboard_logo_{_seed_nonce}",
                    help=_get_help_text("institutional_logo"),
                )
                if uploaded_logo is not None:
                    _raw_logo = uploaded_logo.getvalue()
                    if _raw_logo:
                        st.session_state["onboarding_draft_logo"] = _StagedLogoUpload(
                            getattr(uploaded_logo, "name", "logo.png"),
                            _raw_logo,
                            getattr(uploaded_logo, "type", "image/png") or "image/png",
                        )
                ui_theme = st.selectbox(
                    "Tenant UI theme",
                    options=_theme_options,
                    index=_theme_idx,
                    format_func=lambda theme: db.TENANT_UI_THEMES[theme],
                    key=f"nv_onboard_ui_theme_{_seed_nonce}",
                    help="Choose the visual theme for this tenant's internal workspace.",
                )

            st.markdown('<div class="nv-review-verify-wrap">', unsafe_allow_html=True)
            _cb_col, _q_col = st.columns([0.82, 0.18])
            with _cb_col:
                preview_before_submit = st.checkbox(
                    "\U0001F50D **Review & Verify Credentials on Summary Card Before Final Commit** *(Uncheck to Submit Immediately)*",
                    value=False,
                )
            with _q_col:
                with st.popover("? Why this?", use_container_width=True):
                    st.markdown(
                        "**Why this checkbox exists:**\n\n"
                        "- **Checked:** Opens a full summary card of your organizational node, domain scope, and compliance/credential entries so you can double-check accuracy before final commit.\n"
                        "- **Unchecked:** Submits your onboarding details straight through for approval and activation."
                    )
            st.markdown('</div>', unsafe_allow_html=True)
            desk_gate_pw_input = st.text_input(
                "Registry / Front-Desk Gate Password (min. 10 chars; optional to use default)",
                type="password",
                key=f"nv_onboard_desk_pw_{_seed_nonce}",
            )
            desk_gate_pw_confirm = st.text_input(
                "Confirm Registry / Front-Desk Gate Password",
                type="password",
                key=f"nv_onboard_desk_pw_confirm_{_seed_nonce}",
            )
            admin_gate_pw_input = st.text_input(
                "Internal Executive Admin Gate Password (min. 10 chars; optional to use default)",
                type="password",
                key=f"nv_onboard_admin_pw_{_seed_nonce}",
            )
            admin_gate_pw_confirm = st.text_input(
                "Confirm Internal Executive Admin Gate Password",
                type="password",
                key=f"nv_onboard_admin_pw_confirm_{_seed_nonce}",
            )
            _admin_live_pw = str(st.session_state.get(f"nv_onboard_admin_pw_{_seed_nonce}", "") or "")
            _admin_live_chk = str(st.session_state.get(f"nv_onboard_admin_pw_confirm_{_seed_nonce}", "") or "")
            if len(_admin_live_chk) >= 3 and not _admin_live_pw.startswith(_admin_live_chk): st.warning("Confirm Internal Executive Admin Gate Password does not match.")
            _desk_live_pw = str(st.session_state.get(f"nv_onboard_desk_pw_{_seed_nonce}", "") or "")
            _desk_live_chk = str(st.session_state.get(f"nv_onboard_desk_pw_confirm_{_seed_nonce}", "") or "")
            if len(_desk_live_chk) >= 3 and not _desk_live_pw.startswith(_desk_live_chk): st.warning("Confirm Registry / Front-Desk Gate Password does not match.")
            legal_consent_accepted = st.checkbox(
                "I have read and agree to the NexusVault Terms of Service and NDPA Privacy Notice (v1.0-2026), and consent to sovereign processing of my submission records.",
                value=bool(st.session_state.get("onboarding_legal_consent_verified", False)),
                key="nv_onboarding_legal_consent_chk",
            )
            submitted = st.form_submit_button(
                "Submit Organizational Node for Approval and Activation",
                use_container_width=True,
            )
            if submitted:
                st.session_state["onboarding_legal_consent_verified"] = bool(legal_consent_accepted)
                _live_draft_snapshot = {
                    "entity_type": entity_type,
                    "org": corp_name.strip(),
                    "email": corp_email.strip(),
                    "phone": corp_phone.strip(),
                    "address": corp_address.strip(),
                    "admin_email": admin_email.strip(),
                    "custom_title": custom_title_input.strip(),
                    "sub_package": sub_package,
                    "ui_theme": db.normalize_tenant_ui_theme(ui_theme),
                }
                st.session_state["onboarding_draft_payload"] = {**dict(st.session_state.get("onboarding_draft_payload") or {}), **{k: v for k, v in _live_draft_snapshot.items() if str(v or "").strip() or k == "ui_theme"}}
                _persist_client_working_environment(_live_draft_snapshot)
                if legal_consent_accepted:
                    st.session_state["nv_onboard_seg1_completed"] = True
                    st.session_state["nv_onboard_next_stage_unlocked"] = True
                    if preview_before_submit:
                        st.session_state["onboarding_review_mode"] = True
                        st.rerun()
                    st.session_state["onboarding_review_mode"] = False
    if "legal_consent_accepted" not in locals():
        legal_consent_accepted = bool(
            st.session_state.get("nv_onboarding_legal_consent_chk", False)
            or st.session_state.get("onboarding_legal_consent_verified", False)
        )
    else:
        legal_consent_accepted = bool(legal_consent_accepted or st.session_state.get("onboarding_legal_consent_verified", False))
    if "entity_type" not in locals(): entity_type = str((st.session_state.get("onboarding_draft_payload") or {}).get("entity_type") or st.session_state.get("entity_type") or "")
    if "admin_email" not in locals(): admin_email = str((st.session_state.get("onboarding_draft_payload") or {}).get("admin_email") or st.session_state.get("admin_email") or "")
    if "custom_title_input" not in locals(): custom_title_input = str((st.session_state.get("onboarding_draft_payload") or {}).get("custom_title") or st.session_state.get("custom_portal_heading") or "")
    if "sub_package" not in locals(): sub_package = str((st.session_state.get("onboarding_draft_payload") or {}).get("sub_package") or st.session_state.get("sub_package") or "")
    if "ui_theme" not in locals():
        ui_theme = db.normalize_tenant_ui_theme(
            (st.session_state.get("onboarding_draft_payload") or {}).get("ui_theme")
        )
    if submitted or confirm_final_onboard:
        if confirm_final_onboard and st.session_state.get("onboarding_draft_payload"):
            _d = st.session_state["onboarding_draft_payload"]
            org = _d["org"]
            email = _d["email"]
            phone = _d["phone"]
            address = _d["address"]
            entity_type = _d["entity_type"]
            admin_email = _d["admin_email"]
            custom_title_input = _d["custom_title"]
            sub_package = _d["sub_package"]
            ui_theme = db.normalize_tenant_ui_theme(_d.get("ui_theme"))
        else:
            org = corp_name.strip()
            email = corp_email.strip()
            phone = corp_phone.strip()
            address = corp_address.strip()
        if "_seed_nonce" not in locals():
            _seed_nonce = int(st.session_state.get("nv_onboarding_seed_nonce") or 0)
        _desk_pw_val = str(st.session_state.get(f"nv_onboard_desk_pw_{_seed_nonce}", "") or "").strip()
        _desk_pw_chk = str(st.session_state.get(f"nv_onboard_desk_pw_confirm_{_seed_nonce}", "") or "").strip()
        _admin_pw_val = str(st.session_state.get(f"nv_onboard_admin_pw_{_seed_nonce}", "") or "").strip()
        _admin_pw_chk = str(st.session_state.get(f"nv_onboard_admin_pw_confirm_{_seed_nonce}", "") or "").strip()
        if not org or not email or not phone or not address:
            st.error(
                "⚠️ Please fill in all required organizational entity fields "
                "marked with an asterisk (*)."
            )
        elif (_desk_pw_val or _desk_pw_chk) and _desk_pw_val != _desk_pw_chk:
            st.error("Registry / Front-Desk Gate Password and confirmation do not match.")
        elif _desk_pw_val and len(_desk_pw_val) < 10:
            st.error("Registry / Front-Desk Gate Password must be at least 10 characters.")
        elif (_admin_pw_val or _admin_pw_chk) and _admin_pw_val != _admin_pw_chk:
            st.error("Internal Executive Admin Gate Password and confirmation do not match.")
        elif _admin_pw_val and len(_admin_pw_val) < 10:
            st.error("Internal Executive Admin Gate Password must be at least 10 characters.")
        elif not legal_consent_accepted:
            st.error("Please check the NDPA Privacy Notice and Terms of Service consent box before submitting.")
        elif submitted and preview_before_submit and not confirm_final_onboard:
            st.session_state["onboarding_draft_payload"] = {
                "entity_type": entity_type,
                "org": org,
                "email": email,
                "admin_email": admin_email.strip() or email,
                "phone": phone,
                "address": address,
                "custom_title": custom_title_input.strip(),
                "sub_package": sub_package,
                "ui_theme": db.normalize_tenant_ui_theme(ui_theme),
            }
            st.session_state["onboarding_draft_logo"] = uploaded_logo
            st.session_state["onboarding_legal_consent_verified"] = bool(legal_consent_accepted)
            st.session_state["onboarding_review_mode"] = True
            st.rerun()
        else:
            st.session_state["onboarding_review_mode"] = False
            client_id = str(uuid.uuid4())[:8]
            slug_prefix = re.sub(r"[^a-zA-Z0-9]", "", org.lower())[:15] or "tenant"
            tenant_slug = f"{slug_prefix}_{client_id}"
            logo_filename = ""
            logo_file_path: Path | None = None
            try:
                _effective_logo = uploaded_logo or st.session_state.get("onboarding_draft_logo")
                if _effective_logo is not None:
                    logo_filename = _store_tenant_logo(tenant_slug, _effective_logo)
                    logo_file_path = _tenant_logo_directory() / logo_filename
                _onboard_country_code = (
                    str(st.session_state.get("nv_onboarding_country_select")
                        or st.session_state.get("selected_country_code")
                        or st.session_state.get("active_country_code")
                        or st.session_state.get("country_code")
                        or "NG"
                    ).strip().upper() or "NG"
                )
                try:
                    from src.international_staging import get_country_profile
                    _onboard_profile = get_country_profile(_onboard_country_code, fallback="NG")
                except Exception:
                    _onboard_profile = None
                _onboard_currency_code = (
                    str(st.session_state.get("active_currency_code")
                        or st.session_state.get("selected_currency_code")
                        or st.session_state.get("currency_code")
                        or getattr(_onboard_profile, "currency_code", "")
                        or "NGN"
                    ).strip().upper() or "NGN"
                )
                _onboard_language_code = _resolve_country_language(
                    country_code=_onboard_country_code,
                    country_name=getattr(_onboard_profile, "name", None),
                    fallback_lang=(
                        st.session_state.get("selected_language_code")
                        or st.session_state.get("active_language_code")
                        or st.session_state.get("language_code")
                        or getattr(_onboard_profile, "default_language", "en")
                    ),
                )
                _cand_email = str(email or admin_email or "").strip().casefold()
                _cand_phone = "".join(ch for ch in str(phone or "") if ch.isdigit()) or str(phone or "").strip().casefold()
                _cand_addr = str(address or "").strip().casefold()
                _cand_inst_addr = str((locals().get("institutional_address") or locals().get("org_address") or address or "")).strip().casefold()
                _prior_tenants = [r for r in (db.list_tenants() if hasattr(db,"list_tenants") else []) if isinstance(r,dict) and not r.get("is_deleted")]
                _auto_confirm_similar = bool(_prior_tenants) and all(_cand_email and _cand_email != str(r.get("admin_email") or r.get("email") or "").strip().casefold() and _cand_phone and _cand_phone != ("".join(ch for ch in str(r.get("admin_phone") or r.get("phone") or "") if ch.isdigit()) or str(r.get("admin_phone") or r.get("phone") or "").strip().casefold()) and _cand_addr and _cand_addr != str(r.get("address") or r.get("corp_address") or "").strip().casefold() and _cand_inst_addr and _cand_inst_addr != str(r.get("institutional_address") or r.get("org_address") or r.get("address") or "").strip().casefold() for r in _prior_tenants)
                _confirm_similar_name = bool(st.session_state.get("confirm_similar_tenant_name", False)) or _auto_confirm_similar
                _allow_resume_existing_org = bool(
                    st.session_state.get("resume_existing_tenant_org", False)
                )
                _entity_cat_meta = {}
                try:
                    import entity_categories as _ec_mod
                    _office_code_sel = str(
                        st.session_state.get("nv_onboard_specific_office_code")
                        or (st.session_state.get("onboarding_draft_payload") or {}).get("specific_office_code")
                        or ""
                    ).strip()
                    _entity_cat_meta = _ec_mod.resolve_entity_category_metadata(
                        _onboard_country_code,
                        entity_type,
                        _office_code_sel,
                    )
                except Exception:
                    _entity_cat_meta = {}
                db.create_tenant_onboarding(
                    {
                        "tenant_slug": tenant_slug,
                        "full_corporation_name": org,
                        "institution_category": entity_type,
                        "logo_path": logo_filename,
                        "cac_registration_number": "N/A",
                        "admin_email": admin_email.strip() or email,
                        "admin_phone": phone,
                        "country_code": _onboard_country_code,
                        "currency_code": _onboard_currency_code,
                        "language_code": _onboard_language_code,
                        "ui_theme": db.normalize_tenant_ui_theme(ui_theme),
                        "entity_category_code": _entity_cat_meta.get("entity_category_code", ""),
                        "specific_office_code": _entity_cat_meta.get("specific_office_code", ""),
                        "confirm_similar_name": _confirm_similar_name,
                        "allow_resume_existing_org": _allow_resume_existing_org,
                        "desk_gate_password": _desk_pw_val or None,
                        "admin_gate_password": _admin_pw_val or None,
                    }
                )
                lifecycle_database = NexusDatabaseAdapter()
                lifecycle_engine = NexusTenantLifecycleEngine(lifecycle_database)
                lifecycle_tenant = lifecycle_engine.register_tenant(
                    org,
                    admin_email.strip() or email,
                )
                st.session_state.pop("onboarding_draft_logo", None)
            except Exception as exc:
                logging.exception("Tenant onboarding failed.")
                if logo_file_path is not None:
                    try:
                        logo_file_path.unlink(missing_ok=True)
                    except OSError:
                        logging.exception(
                            "Could not remove the unregistered logo for tenant %s.",
                            tenant_slug,
                        )
                _err_msg = str(exc)
                if "Similar organization name(s) found:" in _err_msg:
                    st.session_state["similar_name_warning_msg"] = _err_msg
                    st.warning(_err_msg)
                    st.checkbox(
                        "I confirm this is a distinct organization and want to proceed.",
                        key="confirm_similar_tenant_name",
                    )
                elif "already exists (" in _err_msg and "already registered." not in _err_msg:
                    st.session_state["resume_existing_warning_msg"] = _err_msg
                    st.warning(_err_msg)
                    st.checkbox(
                        "Resume and update the existing matching organization record.",
                        key="resume_existing_tenant_org",
                    )
                else:
                    st.session_state.pop("similar_name_warning_msg", None)
                    st.session_state.pop("resume_existing_warning_msg", None)
                    st.error(f"Tenant onboarding failed: {exc}")
            else:
                st.session_state.pop("confirm_similar_tenant_name", None)
                st.session_state.pop("similar_name_warning_msg", None)
                st.session_state.pop("resume_existing_tenant_org", None)
                st.session_state.pop("resume_existing_warning_msg", None)
                st.session_state["entity_type"] = entity_type
                st.session_state["corp_name"] = org
                st.session_state["corp_email"] = email
                st.session_state["corp_phone"] = phone
                st.session_state["corp_address"] = address
                st.session_state["sub_package"] = sub_package
                st.session_state["admin_email"] = admin_email.strip() or email
                st.session_state["custom_portal_heading"] = custom_title_input.strip()
                st.session_state["country_code"] = _onboard_country_code
                st.session_state["currency_code"] = _onboard_currency_code
                st.session_state["language_code"] = _onboard_language_code
                st.session_state["active_country_code"] = _onboard_country_code
                st.session_state["active_currency_code"] = _onboard_currency_code
                st.session_state["active_language_code"] = _onboard_language_code
                _onboard_base_slug = str(tenant_slug or lifecycle_tenant.get("slug") or "").strip().lower()
                st.session_state["onboarded_tenant_slug"] = _onboard_base_slug
                st.session_state["onboarded_desk_slug"] = _onboard_base_slug
                st.session_state["onboarded_unsolicited_slug"] = _onboard_base_slug
                st.session_state["onboarded_admin_slug"] = _onboard_base_slug
                st.session_state["onboarding_slug_email_sent"] = False
                st.session_state["onboarded_tenant_id"] = lifecycle_tenant["tenant_id"]
                st.session_state["onboarding_submitted"] = True
                st.session_state.pop("onboarding_draft_payload", None)
                st.session_state.pop("_draft_last_saved", None)
                st.session_state.pop("onboarding_legal_consent_verified", None)
                st.session_state.pop("onboarding_draft_logo", None)
                _dm_clear_draft("corporate_onboarding", scope_id="onboarding_portal")
                _db_clear_working_state("draft::corporate_onboarding")
                _persist_client_working_environment()
                from legal_compliance import log_legal_consent
                log_legal_consent(admin_email.strip() or email, org, tenant_id=str(lifecycle_tenant.get("tenant_id") or tenant_slug))
                st.rerun()

    st.markdown(
        """
        <div class="marquee-container">
            <div class="marquee-text">
                CONSOLIDATING THE DIGITAL ECO-SYSTEM THROUGH INNOVATIVE TECHNOLOGIES
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    _render_onboarding_developer_helper_panel()
    st.markdown("---")
    st.markdown(
        "<div style='color: #00FF66; font-weight: bold; text-align: center;'>NEXUSVAULT_TECH Sovereign Enterprise Engine • NITDA / NDPA Compliant</div>",
        unsafe_allow_html=True,
    )
    render_legal_footer()


def _render_route_error(message: str) -> None:
    st.title("Access unavailable")
    st.error(message)
    st.caption("Use a valid tenant-issued link or contact your platform administrator.")


def _send_tenant_activation_notification(tenant: Mapping[str, Any]) -> bool:
    recipient = str(tenant.get("admin_email") or "").strip()
    tenant_slug = str(tenant.get("tenant_slug") or "").strip()
    institution_name = str(tenant.get("full_corporation_name") or tenant_slug).strip()
    if not recipient:
        logging.warning(
            "Tenant %s has no onboarding email for activation notification.",
            tenant_slug,
        )
        return False

    internal_url = _tenant_portal_url("internal", tenant_slug)
    vendor_url = _tenant_portal_url("vendor", tenant_slug, "unsolicited")
    subject = f"Institutional node activated: {institution_name}"
    body = (
        f"Hello {institution_name},\n\n"
        "Your NexusVault institutional node has been activated.\n"
        f"Tenant slug: {tenant_slug}\n"
        f"Internal portal: {internal_url}\n"
        f"Open unsolicited submissions: {vendor_url}\n\n"
        "For security, passwords and shared access keys are not included in email. "
        "Use the access credentials provided to your authorized administrators."
    )
    try:
        import notifications
    except ImportError:
        logging.exception(
            "Tenant activation mail service is unavailable for %s.",
            tenant_slug,
        )
        sent = False
    else:
        sent = notifications.send_email_notification(
            subject,
            body,
            recipient,
        )[0]

    try:
        db.log_tenant_activity(
            tenant_slug,
            "developer",
            (
                "tenant_activation_notification_sent"
                if sent
                else "tenant_activation_notification_failed"
            ),
            (
                "Institutional activation details were emailed to the onboarding "
                "contact."
                if sent
                else "Activation email was not delivered; manual follow-up is required."
            ),
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception(
            "Could not audit activation notification status for tenant %s.",
            tenant_slug,
        )
    return bool(sent)


def _build_onboarding_slug_summary(base_slug: str) -> dict[str, dict[str, str]]:
    clean_base = str(base_slug or "").strip().lower()
    return {
        "desk_operator": {
            "label": "Admin portal (admin)",
            "slug": clean_base,
            "url": _tenant_portal_url("internal", clean_base),
            "status": "Active (Automatic Access)",
        },
        "registry_desk": {
            "label": "Registry desk portal (admin/desk)",
            "slug": clean_base,
            "url": _tenant_portal_url("registry", clean_base),
            "status": "Active (Automatic Access)",
        },
        "unsolicited_vendors": {
            "label": "Unsolicited vendors portal (unsolicited)",
            "slug": clean_base,
            "url": _tenant_portal_url("vendor", clean_base, "unsolicited"),
            "status": "Active (Automatic Access)",
        },
        "internal_admin": {
            "label": "Solicited vendors portal (solicited)",
            "slug": clean_base,
            "url": _tenant_portal_url("vendor", clean_base, "solicited"),
            "status": "Active (Published Window Required)",
        },
    }


def _send_onboarding_slugs_email(
    recipient: str,
    institution_name: str,
    base_slug: str,
    slug_bundle: dict[str, dict[str, str]],
) -> tuple[bool, str]:
    clean_recipient = str(recipient or "").strip()
    if not clean_recipient:
        return False, "No recipient email address available."
    clean_base = str(base_slug or "").strip().lower()
    desk = slug_bundle["desk_operator"]
    unsolicited = slug_bundle["unsolicited_vendors"]
    admin = slug_bundle["internal_admin"]
    subject = f"Onboarding tenant slug ready (Automatic Access): {institution_name}"
    body = (
        f"Hello {institution_name},\n\n"
        "Your onboarding submission has been received and automatic portal access is active.\n"
        f"Tenant slug: {clean_base}\n\n"
        f"1. {desk['label']} [{desk['status']}]:\n"
        f"   {desk['url']}\n"
        f"2. {unsolicited['label']} [{unsolicited['status']}]:\n"
        f"   {unsolicited['url']}\n"
        f"3. {admin['label']} [{admin['status']}]:\n"
        f"   {admin['url']}\n\n"
        "Note: Solicited vendor tenders become active once staged and published by the Client Tenant Admin "
        "in the Internal Administrative Workspace. Console suspend/deactivate controls remain available while "
        "preserving tenant records and slug history. Passwords and shared access keys are never sent by email.\n"
    )
    try:
        import notifications
        result = notifications.send_email_notification(subject, body, clean_recipient)
        sent = bool(result[0]) if isinstance(result, (tuple, list)) and result else bool(result)
    except Exception as exc:
        logging.exception("Onboarding slug notification failed for %s: %s", base_slug, exc)
        return False, f"Notification skipped ({exc})"
    try:
        db.log_tenant_activity(
            base_slug,
            "onboarding",
            "onboarding_slugs_emailed" if sent else "onboarding_slugs_email_pending",
            f"Dispatched tenant slug {clean_base} to {clean_recipient} (Automatic Access Active).",
        )
    except Exception:
        logging.exception("Could not log onboarding slug email activity for %s.", base_slug)
    return sent, ("Sent" if sent else "Pending mail transport configuration")


def _render_onboarding_developer_helper_panel() -> None:
    """Allow onboarding users to submit an issue, complaint, or suggestion to the developer."""
    with st.expander(
        "Onboarding Helper Desk — Report an Issue, Complaint, or Suggestion, such is invaluable to us @ NexusVault.",
        expanded=False,
    ):
        st.caption(
            "Running into an onboarding snag, have a complaint, or want to suggest an improvement? "
            "Send a direct note to the Developer Console."
        )
        default_org = str(st.session_state.get("corp_name") or "").strip()
        default_email = str(
            st.session_state.get("admin_email") or st.session_state.get("corp_email") or ""
        ).strip()
        active_slug = str(
            st.session_state.get("onboarded_tenant_slug")
            or st.session_state.get("tenant_slug")
            or ""
        ).strip()

        with st.form(key="onboarding_developer_feedback_form", clear_on_submit=True):
            col_cat, col_urg = st.columns([3, 1])
            with col_cat:
                category_label = st.selectbox(
                    "Message type",
                    options=[
                        "Issue / Onboarding Help",
                        "Complaint",
                        "Suggestion",
                    ],
                    key="onb_help_category_select",
                )
            with col_urg:
                st.write("")
                is_urgent = st.checkbox(
                    "Urgent attention",
                    value=False,
                    key="onb_help_urgent_checkbox",
                )

            col_name, col_email = st.columns(2)
            with col_name:
                sender_name = st.text_input(
                    "Your name or organization (optional)",
                    value=default_org,
                    max_chars=160,
                    key="onb_help_sender_name",
                )
            with col_email:
                sender_email = st.text_input(
                    "Contact email (optional)",
                    value=default_email,
                    max_chars=200,
                    key="onb_help_sender_email",
                )

            message_body = st.text_area(
                "Describe your issue, complaint, or suggestion",
                max_chars=4000,
                height=110,
                placeholder="Share what happened, any complaint, or a feature/workflow suggestion...",
                key="onb_help_message_input",
            )
            submitted_help = st.form_submit_button(
                "Submit Onboarding Support Request",
                type="primary",
                use_container_width=True,
            )

        if submitted_help:
            category_map = {
                "Issue / Onboarding Help": "ISSUE",
                "Complaint": "COMPLAINT",
                "Suggestion": "SUGGESTION",
            }
            try:
                created = db.create_onboarding_support_ticket(
                    message=message_body,
                    category=category_map.get(category_label, "ISSUE"),
                    is_urgent=is_urgent,
                    tenant_slug=active_slug,
                    org_name=default_org or sender_name,
                    sender_name=sender_name,
                    sender_email=sender_email,
                )
            except (ValueError, sqlite3.Error, RuntimeError) as exc:
                st.error(f"Could not send message: {exc}")
            else:
                st.session_state["last_onboarding_ticket_code"] = created.get("ticket_code", "")
                st.rerun()

        last_code = st.session_state.get("last_onboarding_ticket_code")
        if isinstance(last_code, str) and last_code:
            st.success(
                f"Logged under reference **{html.escape(last_code)}**. "
                "It is now queued in the Developer Console for review, thanks for your time."
            )


def _render_developer_onboarding_envelope_panel() -> None:
    """High-contrast calm envelope alert and acknowledgment queue in Developer Console."""
    try:
        summary = db.get_onboarding_support_summary()
        tickets = db.list_onboarding_support_tickets(status_filter="OPEN", limit=25)
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Failed to load onboarding support tickets for Developer Console.")
        st.warning("Onboarding support queue is temporarily unavailable.")
        return

    urgent_open = summary["urgent_open_count"]
    open_total = summary["open_count"]

    if urgent_open > 0:
        accent_border = "#ef4444"
        badge_bg = "rgba(127, 29, 29, 0.45)"
        envelope_icon = "✉️"
        headline = f"URGENT ONBOARDING ALERT — {urgent_open} Urgent Open ({open_total} Total Open)"
        status_color = "#fca5a5"
    elif open_total > 0:
        accent_border = "#f59e0b"
        badge_bg = "rgba(120, 53, 15, 0.38)"
        envelope_icon = "✉️"
        headline = f"Onboarding Inbox — {open_total} Open Message(s)"
        status_color = "#fcd34d"
    else:
        accent_border = "rgba(56, 189, 248, 0.35)"
        badge_bg = "rgba(15, 23, 42, 0.85)"
        envelope_icon = "📭"
        headline = "Onboarding Inbox Clear — 0 Open Messages"
        status_color = "#7dd3fc"

    st.markdown(
        f"""
        <div style="
            background: {badge_bg};
            backdrop-filter: blur(12px);
            -webkit-backdrop-filter: blur(12px);
            border: 1.5px solid {accent_border};
            border-radius: 12px;
            padding: 0.95rem 1.2rem;
            margin: 0.5rem 0 1rem 0;
        ">
            <div style="display:flex;align-items:center;gap:0.65rem;font-weight:700;color:{status_color};font-size:1rem;">
                <span style="font-size:1.3rem;line-height:1;">{envelope_icon}</span>
                <span>{html.escape(headline)}</span>
            </div>
            <div style="color:#cbd5e1;font-size:0.85rem;margin-top:0.35rem;">
                Total logged: {summary["total_count"]} · Open: {open_total} · Acknowledged: {summary["acknowledged_count"]}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not tickets:
        return

    with st.expander(
        f"Review & Acknowledge Open Onboarding Messages ({len(tickets)})",
        expanded=urgent_open > 0,
    ):
        for item in tickets:
            tid = int(item["id"])
            code = html.escape(str(item.get("ticket_code") or ""))
            cat = html.escape(str(item.get("category") or "ISSUE"))
            is_urg = bool(item.get("is_urgent"))
            urg_tag = " · **URGENT**" if is_urg else ""
            sender = html.escape(
                str(item.get("sender_name") or item.get("org_name") or "Onboarding User")
            )
            created = html.escape(str(item.get("created_at") or ""))
            body = html.escape(str(item.get("message") or ""))

            st.markdown(
                f"**{code}** \u00b7 `{cat}`{urg_tag} - from **{sender}** ({created})\n\n> {body}"
            )
            if st.button(
                f"Acknowledge {item.get('ticket_code')}",
                key=f"ack_onboarding_ticket_{tid}",
                type="primary" if is_urg else "secondary",
            ):
                if db.acknowledge_onboarding_support_ticket(tid, acknowledged_by="developer_console"):
                    st.rerun()


def _render_platform_developer_console() -> None:
    _apply_solarized_dark_theme()
    st.markdown("## Sovereign Developer Command Console")
    st.markdown("Client tenant, archive, and platform broadcast management.")

    section = st.selectbox(
        "Platform operations",
        [
            "Tenant Activation",
            "Tenant Deactivation",
            "Tenant Deletion & Recycle Bin",
            "Slug & URL Registry",
            "Platform Broadcasts",
            "📋 Activity Audit Trail",
        ],
        key="developer_platform_section",
    )
    try:
        tenants = db.list_tenants() if section in {
            "Tenant Activation", "Tenant Deactivation", "Tenant Deletion & Recycle Bin",
            "Slug & URL Registry", "📋 Activity Audit Trail",
        } else []
        archived_tenants = (
            db.list_archived_tenants() if section == "Tenant Deletion & Recycle Bin" else []
        )
        recycle_bin_tenants = (
            db.list_recycle_bin_tenants() if section == "Tenant Deletion & Recycle Bin" else []
        )
        current_broadcast = (
            db.get_general_broadcast() if section == "Platform Broadcasts" else None
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Developer console data failed to load.")
        st.error("Developer console data is unavailable. Please try again later.")
        return

    _envelope_panel = globals().get("_render_developer_onboarding_envelope_panel")
    if callable(_envelope_panel):
        _envelope_panel()

    if section in {"Tenant Activation", "Tenant Deactivation"} and tenants:
        try:
            from role_gate_reset import render_write_only_role_gate_reset
            _slugs = [t.get("tenant_slug") or t.get("slug") for t in tenants if isinstance(t, dict)]
            _slugs = [s for s in _slugs if s]
            if _slugs:
                with st.expander("Break-Glass Role Gate Reset (NDPA Write-Only)", expanded=False):
                    _target_slug = st.selectbox("Tenant for Role Gate Reset", _slugs, key="rg_tenant_select")
                    render_write_only_role_gate_reset(
                        tenant_slug=_target_slug,
                        actor="platform_dev",
                        reset_fn=db.nexusvault_reset_role_gate_write_only,
                    )
        except Exception:
            logging.exception("Role gate reset panel failed to render.")
    if section == "Platform Broadcasts" and "developer_broadcast_message" not in st.session_state:
        st.session_state["developer_broadcast_message"] = (
            current_broadcast["message"] if current_broadcast else ""
        )

    activation_feedback = st.session_state.pop(
        "_developer_activation_feedback",
        None,
    )
    if isinstance(activation_feedback, tuple) and len(activation_feedback) == 2:
        feedback_level, feedback_message = activation_feedback
        if feedback_level == "success":
            st.success(feedback_message)
        else:
            st.warning(feedback_message)

    last_activated = st.session_state.get("_developer_last_activated_node")
    if isinstance(last_activated, dict) and last_activated.get("tenant_slug"):
        base_s = str(last_activated["tenant_slug"])
        desk_s = str(last_activated.get("desk_slug") or f"{base_s}-desk")
        admin_s = str(last_activated.get("admin_slug") or f"{base_s}-admin")
        vendor_s = str(last_activated.get("vendor_slug") or base_s)
        with st.container(border=True):
            st.markdown(
                f"### Activated Node Slugs & Gate Summary ? {last_activated.get('full_corporation_name') or base_s}"
            )
            st.caption(
                "Desk Operator and Admin use distinct gated slugs with salted password verification. "
                "Vendors use the canonical tenant slug on vendor intake routes (no staff role gate). "
                "Admin should rotate their gated password upon entry to revoke developer initial credentials."
            )
            col_d, col_a, col_v = st.columns(3)
            with col_d:
                st.write("**Desk Operator Slug**")
                st.code(desk_s, language="text")
            with col_a:
                st.write("**Admin Slug**")
                st.code(admin_s, language="text")
            with col_v:
                st.write("**Vendor Portal Slug**")
                st.code(vendor_s, language="text")

    if section == "Tenant Activation":
        activation_candidates = [
            tenant
            for tenant in tenants
            if str(tenant.get("status") or "").strip().upper()
            in {"PENDING", "PENDING ACTIVATION", "INACTIVE", "SUSPENDED"}
        ]
        if not activation_candidates:
            st.info("There are no pending or inactive institutional nodes.")
        for tenant in activation_candidates:
            slug = tenant["tenant_slug"]
            name = tenant.get("full_corporation_name") or slug
            status = tenant.get("status") or "Unknown"
            with st.expander(f"Tenant: {name} ({status})"):
                st.write(f"**Tenant slug:** `{slug}`")
                st.write(
                    "**Institution category:** "
                    f"{tenant.get('institution_category') or 'Not configured'}"
                )
                st.write(
                    "**Administrator contact:** "
                    f"{tenant.get('admin_email') or 'Not provided'} · "
                    f"{tenant.get('admin_phone') or 'Not provided'}"
                )
                if st.button(
                    "Activate Institutional Node",
                    key=f"activate_tenant_{slug}",
                    type="primary",
                ):
                    try:
                        activated = db.activate_tenant(slug)
                    except Exception as exc:
                        logging.exception("Tenant activation failed for slug %s.", slug)
                        st.error(f"Tenant {name} could not be activated: {exc}")
                    else:
                        if activated:
                            notification_sent = _send_tenant_activation_notification(
                                activated
                            )
                            st.session_state["_developer_last_activated_node"] = dict(
                                activated
                            )
                            st.session_state["_developer_activation_feedback"] = (
                                (
                                    "success",
                                    f"Tenant {name} activated and the "
                                    "activation details were emailed.",
                                )
                                if notification_sent
                                else (
                                    "warning",
                                    f"Tenant {name} activated, but the "
                                    "activation email was not delivered. "
                                    "Confirm SMTP settings and contact the "
                                    "onboarding administrator.",
                                )
                            )
                            st.rerun()
                        else:
                            st.error(
                                f"Tenant {name} is already active, deleted, "
                                "or no longer exists."
                            )

    if section == "Tenant Deactivation":
        active_tenants = [
            tenant
            for tenant in tenants
            if str(tenant.get("status") or "").strip().upper() in {"ACTIVE", "DEMO_ACTIVE"}
        ]
        if not active_tenants:
            st.info("There are no active institutional nodes to deactivate.")
        for tenant in active_tenants:
            slug = tenant["tenant_slug"]
            name = tenant.get("full_corporation_name") or slug
            with st.expander(f"{name} · {slug}"):
                st.warning("Deactivation immediately blocks all tenant portal access.")
                confirmed = st.checkbox(
                    f"Confirm immediate access revocation for {name}",
                    key=f"confirm_deactivate_tenant_{slug}",
                )
                if st.button(
                    "Deactivate Tenant",
                    key=f"deactivate_tenant_{slug}",
                    disabled=not confirmed,
                    type="primary",
                ):
                    try:
                        deactivated = db.deactivate_tenant(slug)
                    except Exception as exc:
                        logging.exception(
                            "Tenant deactivation failed for slug %s.", slug
                        )
                        st.error(f"Tenant {name} could not be deactivated: {exc}")
                    else:
                        if deactivated:
                            st.success(f"Tenant {name} access has been revoked.")
                            st.rerun()
                        else:
                            st.error(
                                f"Tenant {name} is no longer active or has been deleted."
                            )

    if section == "Tenant Deletion & Recycle Bin":
        st.markdown("### Tenant Deletion")
        for tenant in tenants:
            slug = tenant["tenant_slug"]
            name = tenant.get("full_corporation_name") or slug
            with st.expander(f"{name} · {slug}"):
                st.warning(
                    "This moves the tenant to the Recycle Bin and blocks access. "
                    "Tenant data is retained until permanent purge."
                )
                confirmed = st.checkbox(
                    f"Confirm moving {name} to the Recycle Bin",
                    key=f"confirm_soft_delete_tenant_{slug}",
                )
                if st.button(
                    "Move Tenant to Recycle Bin",
                    key=f"soft_delete_tenant_{slug}",
                    disabled=not confirmed,
                ):
                    try:
                        deleted = db.soft_delete_tenant(slug)
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception("Could not soft-delete tenant %s.", slug)
                        st.error(
                            f"Tenant {name} could not be moved to the Recycle Bin."
                        )
                    else:
                        if deleted:
                            st.success(f"Tenant {name} moved to the Recycle Bin.")
                            st.rerun()
                        else:
                            st.error(f"Tenant {name} no longer exists.")

        st.markdown("### Recycle Bin")
        soft_deleted_slugs = {
            str(tenant["tenant_slug"]) for tenant in recycle_bin_tenants
        }
        for tenant in recycle_bin_tenants:
            slug = str(tenant["tenant_slug"])
            name = tenant.get("full_corporation_name") or slug
            with st.expander(f"{name} · {slug} (deleted {tenant['deleted_at']})"):
                st.write(f"**Prior status:** `{tenant.get('status') or 'Unknown'}`")
                st.write(
                    "**Administrator contact:** "
                    f"{tenant.get('admin_email') or 'Not provided'} · "
                    f"{tenant.get('admin_phone') or 'Not provided'}"
                )
                if st.button(
                    "Restore Tenant",
                    key=f"restore_soft_deleted_tenant_{slug}",
                    type="primary",
                ):
                    try:
                        restored = db.restore_tenant(slug)
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception("Could not restore tenant %s.", slug)
                        st.error(f"Tenant {name} could not be restored.")
                    else:
                        if restored:
                            st.success(f"Tenant {name} restored with its prior status.")
                            st.rerun()
                        else:
                            st.error("Tenant is no longer in the Recycle Bin.")

                st.error(
                    "Permanent purge cannot be undone. This deletes tenant-scoped "
                    "database records and encrypted dossiers."
                )
                purge_checked = st.checkbox(
                    f"I understand this permanently deletes {name} and its data",
                    key=f"confirm_purge_soft_deleted_tenant_{slug}",
                )
                purge_slug = st.text_input(
                    f"Type tenant slug to confirm: {slug}",
                    key=f"confirm_purge_soft_deleted_tenant_slug_{slug}",
                )
                if st.button(
                    "Permanently Purge Tenant",
                    key=f"purge_soft_deleted_tenant_{slug}",
                    disabled=not (purge_checked and purge_slug.strip().lower() == slug),
                    type="primary",
                ):
                    try:
                        purged = db.purge_tenant_permanently(slug)
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception(
                            "Could not permanently purge tenant %s.", slug
                        )
                        st.error(f"Tenant {name} could not be permanently purged.")
                    else:
                        if not purged:
                            st.error("Tenant is no longer in the Recycle Bin.")
                        else:
                            try:
                                from sector_logic import purge_tenant_dossiers

                                removed_dossiers = purge_tenant_dossiers(slug)
                            except (OSError, RuntimeError, ValueError):
                                logging.exception(
                                    "Tenant %s database records were purged, but "
                                    "encrypted dossier cleanup failed.",
                                    slug,
                                )
                                st.error(
                                    "Tenant database records were purged, but "
                                    "encrypted dossier cleanup failed. Review server "
                                    "logs and remove the remaining files."
                                )
                            else:
                                st.success(
                                    f"Tenant {name} permanently purged, including "
                                    f"{removed_dossiers} encrypted dossier file(s)."
                                )
                                st.rerun()

        legacy_archives = [
            archived
            for archived in archived_tenants
            if str(archived["tenant_slug"]) not in soft_deleted_slugs
        ]
        if legacy_archives:
            st.markdown("### Legacy Archived Tenants")
            st.caption(
                "These entries predate soft deletion and are retained for "
                "backward-compatible restoration."
            )
        for archived in legacy_archives:
            tenant_data = archived["tenant_data"]
            slug = str(archived["tenant_slug"])
            name = tenant_data.get("full_corporation_name") or slug
            with st.expander(f"{name} · {slug} (legacy archive)"):
                st.json(tenant_data)
                if st.button(
                    "Restore Tenant",
                    key=f"restore_legacy_archived_tenant_{slug}",
                ):
                    try:
                        restored = db.restore_archived_tenant(slug)
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception("Could not restore legacy tenant %s.", slug)
                        st.error(f"Tenant {name} could not be restored.")
                    else:
                        if restored:
                            st.success(f"Tenant {name} restored.")
                            st.rerun()
                        else:
                            st.error("Archived tenant no longer exists.")
                purge_checked = st.checkbox(
                    f"I understand this permanently deletes {name} and its data",
                    key=f"confirm_legacy_purge_tenant_{slug}",
                )
                purge_slug = st.text_input(
                    f"Type tenant slug to confirm: {slug}",
                    key=f"confirm_legacy_purge_tenant_slug_{slug}",
                )
                if st.button(
                    "Permanently Purge Tenant",
                    key=f"purge_legacy_archived_tenant_{slug}",
                    disabled=not (purge_checked and purge_slug.strip().lower() == slug),
                    type="primary",
                ):
                    try:
                        purged = db.purge_archived_tenant(slug)
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception(
                            "Could not permanently purge legacy tenant %s.", slug
                        )
                        st.error(f"Tenant {name} could not be permanently purged.")
                    else:
                        if not purged:
                            st.error("Archived tenant no longer exists.")
                        else:
                            try:
                                from sector_logic import purge_tenant_dossiers

                                removed_dossiers = purge_tenant_dossiers(slug)
                            except (OSError, RuntimeError, ValueError):
                                logging.exception(
                                    "Legacy tenant %s was purged from the database, "
                                    "but encrypted dossier cleanup failed.",
                                    slug,
                                )
                                st.error(
                                    "Tenant database records were purged, but "
                                    "encrypted dossier cleanup failed. Review server "
                                    "logs and remove the remaining files."
                                )
                            else:
                                st.success(
                                    f"Tenant {name} permanently purged, including "
                                    f"{removed_dossiers} encrypted dossier file(s)."
                                )
                                st.rerun()

    if section == "Slug & URL Registry":
        st.markdown("### Production Tenant URL Registry")
        registry_rows = []
        for tenant in tenants:
            tenant_slug = str(tenant["tenant_slug"])
            status = str(tenant.get("status") or "Unknown")
            registry_rows.append(
                {
                    "Institution": tenant.get("full_corporation_name") or tenant_slug,
                    "Tenant slug": tenant_slug,
                    "Status": status,
                    "Admin portal (admin)": _tenant_portal_url("internal", tenant_slug),
                    "Unsolicited vendors portal (unsolicited)": _tenant_portal_url(
                        "vendor",
                        tenant_slug,
                        "unsolicited",
                    ),
                    "Solicited vendors portal (solicited)": _tenant_portal_url(
                        "vendor",
                        tenant_slug,
                        "solicited",
                    ),
                }
            )
        if registry_rows:
            st.dataframe(
                registry_rows,
                use_container_width=True,
                hide_index=True,
            )
            st.caption(
                "Copy any slug or full production URL with the copy control on its "
                "code block. Solicited links remain locked until a tender window is "
                "published and unexpired."
            )
            for row in registry_rows:
                with st.expander(
                    f"{row['Institution']} · {row['Tenant slug']} · {row['Status']}"
                ):
                    st.write("Tenant slug")
                    st.code(row["Tenant slug"], language="text")
                    for label in (
                        "Internal portal",
                        "Public unsolicited portal",
                        "Solicited portal (published window required)",
                    ):
                        st.write(label)
                        _row_val = row.get(label, "") if hasattr(row, "get") else (row[label] if (hasattr(row, "keys") and label in row.keys()) else ""); st.code("" if _row_val is None else str(_row_val), language="text")
        else:
            st.info("No tenant URLs are available to copy.")

    if section == "Platform Broadcasts":
        st.markdown("### Global Tenant Administrator Broadcast")
        st.caption(
            "Changes are saved automatically and appear on authenticated internal "
            "tenant dashboards. Leave the field blank to clear the broadcast."
        )
        st.text_area(
            "Broadcast message",
            key="developer_broadcast_message",
            max_chars=2_000,
            height=180,
            on_change=_persist_general_broadcast,
        )
        if current_broadcast is not None:
            st.caption(
                f"Currently published · Updated {current_broadcast['updated_at']}"
            )

    if section == "📋 Activity Audit Trail":
        st.markdown("### Client Tenant Activity & Audit Trail")
        try:
            tenant_slugs = sorted(
                {tenant["tenant_slug"] for tenant in tenants}
                | set(db.get_tenant_activity_slugs())
            )
        except (sqlite3.Error, RuntimeError, ValueError):
            logging.exception("Could not load tenant activity filters.")
            st.error("Tenant activity filters are unavailable.")
            return
        selected_tenant = st.selectbox(
            "Filter by Client Tenant slug",
            ["All tenants", *tenant_slugs],
            key="tenant_activity_filter",
        )
        activity_tenant = None if selected_tenant == "All tenants" else selected_tenant
        try:
            total, latest_activities = db.get_tenant_activity_page(
                activity_tenant, limit=3
            )
            total_pages = max(1, (total + 49) // 50)
            page_key = f"tenant_activity_page_{selected_tenant}"
            if st.session_state.get(page_key, 1) > total_pages:
                st.session_state[page_key] = total_pages
            page = int(st.number_input(
                "Activity page",
                min_value=1,
                max_value=total_pages,
                value=1,
                key=page_key,
            ))
            _, activities = db.get_tenant_activity_page(
                activity_tenant, limit=50, offset=(page - 1) * 50
            )
        except (sqlite3.Error, RuntimeError, ValueError):
            logging.exception("Could not load tenant activity history.")
            st.error("Tenant activity history is unavailable.")
            return

        total_col, recent_col = st.columns(2)
        total_col.metric("Total logged actions", total)
        latest_timestamp = (
            f"{latest_activities[0]['date']} {latest_activities[0]['time']}"
            if latest_activities
            else "No activity"
        )
        recent_col.metric("Most recent activity", latest_timestamp)
        recent_timestamps = [
            f"{activity['date']} {activity['time']}" for activity in latest_activities
        ]
        st.caption(
            "Recent activity timestamps: "
            + (", ".join(recent_timestamps) if recent_timestamps else "None")
        )

        if not activities:
            st.info("No tenant activity has been logged for this selection.")
        else:
            st.dataframe(
                [
                    {
                        "Organization Slug": activity["tenant_slug"],
                        "Activity Summary": db.format_tenant_activity_nigerian(
                            activity["activity_type"], activity["description"]
                        )[0],
                        "Plain-Language Explanation": db.format_tenant_activity_nigerian(
                            activity["activity_type"], activity["description"]
                        )[1],
                        "Performed By": activity["performed_by"],
                        "Date": activity["date"],
                        "Time": activity["time"],
                        "Month": activity["month"],
                        "Year": activity["year"],
                    }
                    for activity in activities
                ],
                use_container_width=True,
            )


def _render_platform_support_feedback() -> None:
    _load_developer_ui()
    try:
        total, unanswered_count, _ = db.get_platform_support_ticket_page(limit=1)
        total_pages = max(1, (total + 49) // 50)
        page_key = "developer_support_page"
        if st.session_state.get(page_key, 1) > total_pages:
            st.session_state[page_key] = total_pages
        page = int(st.number_input(
            "Support history page",
            min_value=1,
            max_value=total_pages,
            value=1,
            key=page_key,
        ))
        _, unanswered_count, tickets = db.get_platform_support_ticket_page(
            limit=50, offset=(page - 1) * 50
        )
    except (sqlite3.Error, RuntimeError, ValueError):
        logging.exception("Developer support ticket data failed to load.")
        st.error("Support and feedback data is unavailable.")
        return

    st.caption(f"Showing page {page} of {total_pages} · {total} total inquiries")
    if _render_tenant_feedback_tab is not None:
        _render_tenant_feedback_tab(
            tickets,
            unanswered_count,
            respond_to_ticket=db.respond_to_tenant_support_ticket,
        )
        return

    if _DEVELOPER_UI_IMPORT_ERROR is not None:
        st.warning(
            "The enhanced feedback view is unavailable; using the platform "
            f"ticket view instead. {_DEVELOPER_UI_IMPORT_ERROR}"
        )
    if not tickets:
        st.info("No tenant support inquiries have been recorded.")
        return
    for ticket in tickets:
        with st.expander(
            f"{ticket['status']} · {ticket['org_name']} · "
            f"{ticket['created_at']}"
        ):
            st.markdown(f"**From:** {ticket['sender_email']}")
            st.markdown(f"**Inquiry:**\n\n> {ticket['message']}")
            if ticket["response"]:
                st.info(ticket["response"])
            elif _refresh_dev_session_auth():
                reply = st.text_area(
                    "Executive response",
                    key=f"platform_support_reply_{ticket['ticket_id']}",
                )
                if st.button(
                    "Send executive response",
                    key=f"platform_support_respond_{ticket['ticket_id']}",
                    disabled=not reply.strip(),
                ):
                    try:
                        responded = db.respond_to_tenant_support_ticket(
                            ticket["ticket_id"],
                            reply,
                        )
                    except (sqlite3.Error, RuntimeError, ValueError):
                        logging.exception(
                            "Could not respond to tenant support ticket %s.",
                            ticket["ticket_id"],
                        )
                        st.error("The executive response could not be recorded.")
                    else:
                        if responded:
                            st.success("Executive response recorded.")
                            st.rerun()
                        else:
                            st.warning(
                                "This inquiry has already been answered or removed."
                            )


def _render_executive_knowledge_base() -> None:
    st.markdown("## Executive Knowledge Base")
    if _DEVELOPER_KB_IMPORT_ERROR is not None:
        st.error(
            "The Executive Knowledge Base is unavailable: "
            f"{_DEVELOPER_KB_IMPORT_ERROR}"
        )
        return
    if not NEXUSVAULT_EXECUTIVE_KB:
        st.error("The Executive Knowledge Base contains no entries.")
        return

    topic = st.selectbox(
        "Select executive knowledge-base topic",
        list(NEXUSVAULT_EXECUTIVE_KB),
        key="executive_knowledge_base_topic",
    )
    topic_data = NEXUSVAULT_EXECUTIVE_KB[topic]
    if "documentation" in topic_data:
        render_executive_document(topic_data["documentation"])
    else:
        st.subheader(topic)
        st.caption(f"{topic_data['category']} · {topic_data['status_badge']}")
        st.markdown(topic_data["summary"])
        for index, qa in enumerate(topic_data["qa_pairs"], start=1):
            with st.expander(f"Q{index}: {qa['question']}"):
                st.markdown(qa["answer"])



def _render_dev_totp_enrollment_section() -> None:
    import secrets
    from src.utils import dev_2fa as mfa
    st.divider()
    st.markdown("### Two-Factor Authentication (TOTP & Recovery Codes)")
    user = str(st.session_state.get("dev_auth_user") or "platform_dev").strip().lower() or "platform_dev"
    rec = db.get_dev_auth_record(user)
    st.caption(f"Account: `{user}` | TOTP: `{'Enabled' if (rec and int(rec.get('totp_enabled') or 0) == 1) else 'Not Enabled'}`")
    if st.button("Generate New TOTP Secret", key="dev_totp_gen_btn"):
        st.session_state["dev_pending_totp_secret"] = mfa.generate_totp_secret()
        st.session_state["dev_pending_totp_user"] = user
        st.session_state.pop("dev_latest_recovery_codes", None)
        st.rerun()
    sec = str(st.session_state.get("dev_pending_totp_secret") or "").strip()
    if sec and st.session_state.get("dev_pending_totp_user") == user:
        st.text_input("otpauth URI", value=mfa.build_totp_uri(user, sec), key="dev_totp_uri_txt")
        st.code(sec, language="text")
        code_in = st.text_input("6-Digit Verification Code", max_chars=8, key="dev_totp_verify_in")
        if st.button("Verify & Enable TOTP", key="dev_totp_enable_btn"):
            ok, step = mfa.verify_totp_code(sec, code_in)
            if not ok or step is None:
                st.error("Invalid TOTP code. Check authenticator code and clock sync.")
            else:
                pw_seed = _configured_developer_password() or secrets.token_urlsafe(24)
                sh = (rec or {}).get("secret_hash") or db._hash_role_gate_password(pw_seed)
                did = db.upsert_dev_auth_account(user, sh, sec, dev_id=(rec or {}).get("dev_id"))
                codes = db.enable_dev_totp_and_codes(did, recovery_count=8)
                with db.get_connection() as conn:
                    conn.execute("UPDATE dev_console_auth SET last_totp_timestep = ? WHERE dev_id = ?", (step, did))
                db.log_dev_audit(did, "TOTP_ENROLLED", user)
                st.session_state["dev_latest_recovery_codes"] = codes
                for k in ("dev_pending_totp_secret", "dev_pending_totp_user", "dev_totp_verify_in"):
                    st.session_state.pop(k, None)
                st.rerun()
    shown = st.session_state.get("dev_latest_recovery_codes")
    if isinstance(shown, list) and shown:
        st.warning("Save these one-time recovery codes now. Shown only once.")
        st.code("\n".join(shown), language="text")
        if st.button("I Have Saved These Recovery Codes", key="dev_ack_codes_btn"):
            st.session_state.pop("dev_latest_recovery_codes", None)
            st.rerun()

def _apply_solarized_dark_theme() -> None:
    st.markdown(
        """
        <style>
        .stApp, [data-testid="stAppViewContainer"] {
            background-color: #002b36;
            color: #93a1a1;
            font-size: 14px;
        }
        [data-testid="stSidebar"] {
            background-color: #073642;
            border-right: 1px solid #2aa198;
        }
        [data-testid="stHeader"] {
            background-color: #002b36;
        }
        [data-testid="stMetric"], .stExpander, div[data-testid="stVerticalBlockBorderWrapper"] {
            background-color: #073642;
            border: 1px solid #268bd2;
            border-radius: 6px;
        }
        h1, h2, h3, h4, label, .stMarkdown p {
            color: #93a1a1;
        }
        code, pre {
            background-color: #073642;
            color: #2aa198;
        }
        .stButton > button[kind="primary"] {
            background-color: #2aa198;
            color: #002b36;
            border: none;
            font-weight: 600;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: #b58900;
            color: #002b36;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

def render_developer_console() -> None:
    if not _guard_session_interaction():
        st.rerun()
    if not _refresh_dev_session_auth():
        st.error("Developer authentication is required.")
        return
    _apply_solarized_dark_theme()

    workspace = st.selectbox(
        "Developer workspace",
        [
            "Developer Console",
            "Support & Feedback Gateway",
            "Executive Knowledge Base",
            "Tenant UI Slide Deck",
            "Executive Presentation Deck",
            "SaaS Master Console",
        ],
        key="developer_workspace_section",
    )
    if workspace == "Developer Console":
        _render_platform_developer_console()
        _render_dev_totp_enrollment_section()
        st.divider()
        _load_report_exporter()
        if render_report_export_widget is None:
            detail = (
                f" {_REPORT_EXPORTER_IMPORT_ERROR}"
                if _REPORT_EXPORTER_IMPORT_ERROR is not None
                else ""
            )
            st.error(f"The Executive Report Exporter is unavailable.{detail}")
        else:
            render_report_export_widget(tenant_slug=None)
        with st.container():
            _load_pdf_exporter()
            if render_pdf_export_widget is None:
                detail = (
                    f" {_PDF_EXPORTER_IMPORT_ERROR}"
                    if _PDF_EXPORTER_IMPORT_ERROR is not None
                    else ""
                )
                st.error(f"The Executive PDF Briefing exporter is unavailable.{detail}")
            else:
                render_pdf_export_widget(tenant_slug=None)
    elif workspace == "Support & Feedback Gateway":
        _render_platform_support_feedback()
    elif workspace == "Executive Knowledge Base":
        _load_developer_kb()
        _render_executive_knowledge_base()
    elif workspace == "Tenant UI Slide Deck":
        _load_developer_ui()
        if _render_seminar_training_suite is None:
            detail = (
                f" {_DEVELOPER_UI_IMPORT_ERROR}"
                if _DEVELOPER_UI_IMPORT_ERROR is not None
                else ""
            )
            st.error(f"The Tenant UI Slide Deck is unavailable.{detail}")
        else:
            _render_seminar_training_suite()
    elif workspace == "Executive Presentation Deck":
        _load_executive_deck()
        if render_executive_presentation_deck is None:
            detail = (
                f" {_EXECUTIVE_DECK_IMPORT_ERROR}"
                if _EXECUTIVE_DECK_IMPORT_ERROR is not None
                else ""
            )
            st.error(f"The Executive Presentation Deck is unavailable.{detail}")
        else:
            render_executive_presentation_deck()
    elif workspace == "SaaS Master Console":
        _load_master_console()
        if _render_developer_master_console is None:
            detail = (
                f" {_MASTER_CONSOLE_IMPORT_ERROR}"
                if _MASTER_CONSOLE_IMPORT_ERROR is not None
                else ""
            )
            st.error(f"The SaaS Master Console is unavailable.{detail}")
        else:
            _render_developer_master_console()


session_expired_notice = st.session_state.pop("session_expired_msg", None)
if isinstance(session_expired_notice, str) and session_expired_notice:
    st.warning(session_expired_notice)

if st.query_params.get("mode") == "dev" and _raw_portal is None:
    inject_sovereign_workspace_css()
    render_quick_theme_picker("dev_console")
    _sync_tenant_session(None, "dev")
    st.session_state.pop("dev_grant_input", None)
    st.session_state["_primary_workspace"] = "Developer Console"
    st.session_state["_primary_workspace_selection"] = "Developer Console"
    if "_sanitize_stale_streamlit_form_state" in globals() and callable(globals()["_sanitize_stale_streamlit_form_state"]):
        globals()["_sanitize_stale_streamlit_form_state"]()
    else:
        try:
            from streamlit.delta_generator_ext import context_dg_stack
            for _stack_dg in list(context_dg_stack.get()):
                if _stack_dg is not None and hasattr(_stack_dg, "_form_data"):
                    try:
                        setattr(_stack_dg, "_form_data", None)
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
            _ctx = get_script_run_ctx()
            if _ctx is not None:
                for _attr in ("form_id_stack", "_form_id_stack"):
                    _stack = getattr(_ctx, _attr, None)
                    if isinstance(_stack, list):
                        _stack.clear()
                for _attr in ("current_form_id", "_current_form_id"):
                    if hasattr(_ctx, _attr):
                        try:
                            setattr(_ctx, _attr, None)
                        except Exception:
                            pass
        except Exception:
            pass
    st.sidebar.radio(
        "Application Workspace",
        ["Onboarding Portal", "Developer Console"],
        key="_primary_workspace_selection",
        on_change=_handle_primary_workspace_change,
    )
    configured_password = _configured_developer_password()
    if not configured_password:
        st.error(
            "Developer access is unavailable: configure "
            "NEXUSVAULT_DEVELOPER_GRANT_PASSWORD."
        )
        st.stop()

    st.markdown("## NexusVault Developer Authentication")
    with st.container():
        if st.session_state.get("dev_auth_stage") != "mfa":
            st.text_input("Developer Username", value="platform_dev", key="dev_username_input")
            st.text_input("Enter Developer Grant Password", type="password", key="dev_password_input")
            st.button("Authenticate", on_click=_handle_developer_login)
        else:
            st.info("Step 2: Enter your 6-digit TOTP code, one-time recovery code, or challenge code.")
            st.text_input("MFA / Recovery / Challenge Code", type="password", key="dev_mfa_code_input")
            st.button("Verify Second Factor", on_click=_handle_developer_login)
            if st.button("Back to Password", key="dev_mfa_back_btn"):
                st.session_state.pop("dev_auth_stage", None)
                st.session_state.pop("dev_mfa_challenge_id", None)
                st.rerun()

    feedback = st.session_state.pop("dev_login_feedback", None)
    if feedback == "success":
        st.success("Developer access granted.")
    elif feedback == "mfa_required":
        st.info("Second-factor verification required to complete sign-in.")
    elif feedback == "locked":
        st.error("Developer authentication temporarily locked due to repeated failed attempts.")
    elif feedback == "audit_error":
        st.error("Developer access could not be verified and recorded.")
    elif feedback == "invalid":
        st.error("Invalid developer credentials.")

    if _refresh_dev_session_auth():
        if st.button("Lock Console", key="dev_lock_console_btn"):
            _lock_dev_console_session("manual_lock")
            st.rerun()
        render_developer_console()
        st.stop()
    else:
        st.warning("Restricted Developer Console. Please authenticate to continue.")
        st.stop()
else:
    for key in (
        "dev_authenticated",
        "dev_auth_expires_at",
        "dev_auth_stage",
        "dev_auth_user",
        "dev_mfa_challenge_id",
        "dev_password_input",
        "dev_mfa_code_input",
        "dev_grant_input",
        "dev_login_feedback",
    ):
        st.session_state.pop(key, None)
    try:
        _portal, _tenant_slug, _intake_type = _parse_route()
    except ValueError as exc:
        _sync_tenant_session(None, None)
        _render_route_error(str(exc))
    else:
        _sync_tenant_session(_tenant_slug, _portal)
        if _portal == "home":
            _render_home()
        else:
            try:
                db.init_db()
                _lookup_slug = str(_tenant_slug or "").strip().lower()
                _role_gate_err = None
                if _portal in {"frontdesk", "admin"}:
                    _resolved_base, _eff_gate_slug, _role_gate_err = _resolve_role_gate_route(
                        _lookup_slug, _portal
                    )
                    if _role_gate_err is not None or not _resolved_base:
                        _tenant = db.get_tenant_by_slug(_lookup_slug)
                        if _tenant is not None and str(_tenant.get("status", "")).strip().upper() in {"ACTIVE", "DEMO_ACTIVE"} and not bool(_tenant.get("is_deleted")):
                            _role_gate_err = None
                            _lookup_slug = str(_tenant.get("tenant_slug") or _lookup_slug).strip().lower()
                        else:
                            _tenant = None
                    else:
                        _lookup_slug = str(_resolved_base).strip().lower()
                        _tenant = db.get_tenant_by_slug(_lookup_slug)
                else:
                    _tenant = db.get_tenant_by_slug(_lookup_slug)
                    if _tenant is None and _lookup_slug:
                        for _sfx in ("-desk", "-admin", "-vendor", "-internal", "-registry"):
                            if _lookup_slug.endswith(_sfx) and len(_lookup_slug) > len(_sfx):
                                _tenant = db.get_tenant_by_slug(_lookup_slug[: -len(_sfx)])
                                if _tenant is not None:
                                    _lookup_slug = str(_tenant.get("tenant_slug") or _lookup_slug[: -len(_sfx)]).strip().lower()
                                    break
            except (sqlite3.Error, RuntimeError):
                logging.exception("Tenant lookup failed.")
                _render_route_error(
                    "Tenant access could not be verified. Please try again later."
                )
            else:
                if _role_gate_err is not None:
                    _sync_tenant_session(None, None)
                    _render_route_error(_role_gate_err)
                elif (
                    _tenant is None
                    or str(_tenant.get("status", "")).strip().upper() not in {"ACTIVE", "DEMO_ACTIVE"}
                    or bool(_tenant.get("is_deleted"))
                ):
                    _sync_tenant_session(None, None)
                    _render_route_error(
                        "The requested tenant was not found or is inactive."
                    )
                else:
                    render_sovereign_tenant_header(_tenant)
                    if _portal == "vendor":
                        _render_vendor_portal(_tenant_slug, _intake_type)
                    elif _portal == "internal":
                        _render_internal_portal(_tenant, _tenant_slug)
                    elif _portal == "frontdesk":
                        _render_frontdesk_portal(_tenant, _lookup_slug)
                    elif _portal == "registry":
                        _render_registry_portal(_tenant, _tenant_slug)
                    elif _portal == "admin":
                        _render_master_admin_portal(_tenant, _lookup_slug)

from src.dossier_summary import build_dossier_executive_summary_prompt
from src.locale_profile import LocaleProfile, resolve_locale_profile


def get_active_locale_profile(
    country_scope: str | None,
    ui_lang: str = "en",
) -> LocaleProfile:
    return resolve_locale_profile(country_scope=country_scope, ui_lang=ui_lang)


def run_dossier_ocr(image: Image.Image, profile: LocaleProfile) -> str:
    import pytesseract

    try:
        return pytesseract.image_to_string(image, lang=profile.tesseract_lang).strip()
    except pytesseract.TesseractNotFoundError:
        return "[OCR unavailable: Tesseract binary not installed or not in PATH]"


def generate_dossier_summary(
    dossier_image: Image.Image,
    country_scope: str | None,
    ui_lang: str,
    llm_complete_fn,
    max_words: int = 350,
) -> tuple[str, str, LocaleProfile]:
    profile = get_active_locale_profile(country_scope=country_scope, ui_lang=ui_lang)
    extracted_text = run_dossier_ocr(dossier_image, profile)
    prompt = build_dossier_executive_summary_prompt(
        dossier_text=extracted_text,
        profile=profile,
        max_words=max_words,
    )
    summary = llm_complete_fn(prompt)
    return extracted_text, summary, profile


def render_dossier_summary_panel(
    llm_complete_fn,
    country_scope: str | None = None,
    ui_lang: str = "en",
    max_words: int = 350,
    key_prefix: str = "dossier_summary",
) -> None:
    import io
    import streamlit as st

    uploaded_file = st.file_uploader(
        "Upload dossier image (PNG, JPG, JPEG, WEBP)",
        type=["png", "jpg", "jpeg", "webp"],
        key=f"{key_prefix}_uploader",
    )
    if uploaded_file is None:
        st.session_state.pop(f"{key_prefix}_result", None)
        return

    file_bytes = uploaded_file.getvalue()
    file_sig = (uploaded_file.name, len(file_bytes), country_scope, ui_lang, max_words)

    if st.button("Extract & Summarize Dossier", key=f"{key_prefix}_run_btn"):
        with st.spinner("Running OCR and generating executive summary..."):
            pil_image = Image.open(io.BytesIO(file_bytes))
            extracted_text, summary, profile = generate_dossier_summary(
                dossier_image=pil_image,
                country_scope=country_scope,
                ui_lang=ui_lang,
                llm_complete_fn=llm_complete_fn,
                max_words=max_words,
            )
            st.session_state[f"{key_prefix}_result"] = {
                "sig": file_sig,
                "extracted_text": extracted_text,
                "summary": summary,
                "profile": profile,
            }

    cached = st.session_state.get(f"{key_prefix}_result")
    if cached and cached.get("sig") == file_sig:
        profile: LocaleProfile = cached["profile"]
        st.caption(
            f"Locale: {profile.country} | Language: {profile.output_language} | OCR: {profile.tesseract_lang}"
        )
        st.markdown("### Executive Summary")
        st.markdown(cached["summary"])
        with st.expander("Extracted OCR Text"):
            st.text_area(
                "OCR Output",
                value=cached["extracted_text"],
                height=180,
                key=f"{key_prefix}_ocr_box",
            )
