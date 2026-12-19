"""
NexusVault Tenant Self-Service Settings & Governance Boundaries.

Provides a bounded, audited dropdown panel for authenticated Client Tenant
Executive Admins while strictly locking platform-level identity, routing,
billing/tier, encryption, and lockout controls to the Developer Console.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from contextlib import closing
import html
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional

import streamlit as st

TENANT_EDITABLE_BRANDING_KEYS = frozenset({
    "banner_title",
    "banner_subtitle",
    "ui_theme",
    "footer_contact",
})
TENANT_EDITABLE_COPY_KEYS = frozenset({
    "welcome_instructions",
    "confirmation_message",
    "checklist_hint",
    "submission_window_status",
    "submission_window_notice",
})
TENANT_EDITABLE_CONTACT_KEYS = frozenset({
    "dispatch_email",
    "executive_alert_node",
    "official_phone",
    "headquarters_address",
})

TENANT_LOCKED_KEYS = frozenset({
    "tenant_slug",
    "client_id",
    "institution_category",
    "sub_package",
    "is_approved",
    "lockout_status",
    "portal_url",
    "encryption_key",
})

MAX_LOGO_BYTES = 10 * 1024 * 1024
MIN_PASSWORD_LENGTH = 10
ALLOWED_SUBMISSION_STATUSES = ("Accepting Submissions", "Under Review", "Closed")
DEFAULT_THEMES = (
    "Executive Midnight",
    "Sovereign Gold",
    "Institutional Slate",
    "Civic Emerald",
)


def _default_db_path() -> Path:
    return Path(os.environ.get("NEXUSVAULT_DB_PATH", "nexus_sovereign.db"))


def ensure_tenant_settings_schema(db_path: Optional[Path] = None) -> None:
    target = Path(db_path) if db_path else _default_db_path()
    with closing(sqlite3.connect(str(target))) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tenant_self_service_settings (
                tenant_slug TEXT PRIMARY KEY,
                settings_json TEXT NOT NULL DEFAULT '{}',
                logo_filename TEXT,
                updated_by TEXT,
                updated_at TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tenant_settings_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tenant_slug TEXT NOT NULL,
                actor TEXT NOT NULL,
                section TEXT NOT NULL,
                changed_keys_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
            """
        )
        conn.commit()


def load_tenant_settings(tenant_slug: str, db_path: Optional[Path] = None) -> Dict[str, Any]:
    ensure_tenant_settings_schema(db_path)
    target = Path(db_path) if db_path else _default_db_path()
    with closing(sqlite3.connect(str(target))) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT settings_json, logo_filename, updated_by, updated_at "
            "FROM tenant_self_service_settings WHERE tenant_slug = ?",
            (tenant_slug,),
        ).fetchone()
    if not row:
        return {"settings": {}, "logo_filename": None, "updated_by": None, "updated_at": None}
    try:
        parsed = json.loads(row["settings_json"] or "{}")
        if not isinstance(parsed, dict):
            parsed = {}
    except Exception:
        parsed = {}
    return {
        "settings": parsed,
        "logo_filename": row["logo_filename"],
        "updated_by": row["updated_by"],
        "updated_at": row["updated_at"],
    }


def save_tenant_settings(
    tenant_slug: str,
    updates: Mapping[str, Any],
    allowed_keys: frozenset[str],
    actor: str,
    section: str,
    logo_filename: Optional[str] = None,
    db_path: Optional[Path] = None,
) -> Dict[str, Any]:
    ensure_tenant_settings_schema(db_path)
    target = Path(db_path) if db_path else _default_db_path()

    rejected = [k for k in updates.keys() if k in TENANT_LOCKED_KEYS or k not in allowed_keys]
    if rejected:
        raise ValueError(f"Tenant admin is not permitted to edit locked field(s): {rejected}")

    current = load_tenant_settings(tenant_slug, db_path=target)
    merged = dict(current["settings"])
    changed_keys = []
    for k, v in updates.items():
        clean_v = str(v).strip() if v is not None else ""
        if merged.get(k) != clean_v:
            merged[k] = clean_v
            changed_keys.append(k)

    final_logo = logo_filename if logo_filename is not None else current.get("logo_filename")
    if logo_filename is not None and logo_filename != current.get("logo_filename"):
        changed_keys.append("logo_filename")

    now_iso = datetime.now(timezone.utc).isoformat()
    with closing(sqlite3.connect(str(target))) as conn:
        conn.execute(
            """
            INSERT INTO tenant_self_service_settings
                (tenant_slug, settings_json, logo_filename, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(tenant_slug) DO UPDATE SET
                settings_json = excluded.settings_json,
                logo_filename = excluded.logo_filename,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (tenant_slug, json.dumps(merged, ensure_ascii=False), final_logo, actor, now_iso),
        )
        if changed_keys:
            conn.execute(
                """
                INSERT INTO tenant_settings_audit_log
                    (tenant_slug, actor, section, changed_keys_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (tenant_slug, actor, section, json.dumps(changed_keys), now_iso),
            )
        conn.commit()
    return {"settings": merged, "logo_filename": final_logo, "changed_keys": changed_keys, "updated_at": now_iso}


def fetch_settings_audit_log(
    tenant_slug: str,
    limit: int = 25,
    db_path: Optional[Path] = None,
) -> list[Dict[str, Any]]:
    ensure_tenant_settings_schema(db_path)
    target = Path(db_path) if db_path else _default_db_path()
    with closing(sqlite3.connect(str(target))) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT actor, section, changed_keys_json, created_at "
            "FROM tenant_settings_audit_log "
            "WHERE tenant_slug = ? ORDER BY id DESC LIMIT ?",
            (tenant_slug, int(limit)),
        ).fetchall()
    return [dict(r) for r in rows]


def hash_gate_password(password: str, iterations: int = 200_000) -> str:
    salt = os.urandom(16).hex()
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), iterations)
    return f"pbkdf2_sha256${iterations}${salt}${dk.hex()}"


def verify_gate_password(password: str, stored_hash: str) -> bool:
    try:
        scheme, iters_s, salt, digest_hex = stored_hash.split("$", 3)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), int(iters_s))
        return hmac.compare_digest(dk.hex(), digest_hex)
    except Exception:
        return False


def safe_text(value: Any, max_len: int = 500) -> str:
    return html.escape(str(value or "").strip()[:max_len], quote=True)


def render_logo_preview_bytes(raw_bytes: bytes, alt: str = "Institutional logo") -> None:
    if not raw_bytes:
        return
    b64 = base64.b64encode(raw_bytes).decode("ascii")
    st.markdown(
        f"<div style='margin:8px 0 12px;'>"
        f"<img src='data:image/png;base64,{b64}' alt='{html.escape(alt, quote=True)}' "
        f"style='max-height:96px;border-radius:8px;border:1px solid rgba(148,163,184,0.35);'/>"
        f"</div>",
        unsafe_allow_html=True,
    )


def render_tenant_workspace_settings(
    tenant_slug: str,
    actor: str,
    is_executive_authenticated: bool,
    tenant_meta: Optional[Mapping[str, Any]] = None,
    available_themes: Optional[tuple[str, ...]] = None,
    store_logo_fn: Optional[Callable[[str, Any], str]] = None,
    rotate_gate_password_fn: Optional[Callable[[str, str, str], bool]] = None,
    db_path: Optional[Path] = None,
) -> None:
    if not is_executive_authenticated:
        st.error("Executive Admin authentication is required to access Workspace Settings.")
        return
    if not tenant_slug or not isinstance(tenant_slug, str):
        st.warning("Active tenant context is missing.")
        return

    meta = dict(tenant_meta or {})
    record = load_tenant_settings(tenant_slug, db_path=db_path)
    cfg = record["settings"]
    themes = available_themes or DEFAULT_THEMES

    st.markdown("### Workspace Settings & Governance")
    section = st.selectbox(
        "Select configuration module",
        options=[
            "Branding & Theme",
            "Portal Copy & Intake Notices",
            "Contacts & Notifications",
            "Access & Passwords",
            "Audit & Identity (Read-Only)",
        ],
        key=f"nv_ws_settings_nav_{tenant_slug}",
    )

    if section == "Branding & Theme":
        with st.form(key=f"nv_ws_branding_{tenant_slug}"):
            uploaded = st.file_uploader(
                "Institutional Logo (PNG/JPG, max 10 MB)",
                type=["png", "jpg", "jpeg"],
                key=f"nv_ws_logo_{tenant_slug}",
            )
            if uploaded is not None:
                raw = uploaded.getvalue()
                if len(raw) > MAX_LOGO_BYTES:
                    st.error("Logo exceeds the 10 MB maximum limit.")
                else:
                    render_logo_preview_bytes(raw, alt="Staged institutional logo")

            banner_title = st.text_input("Portal Banner Title", value=cfg.get("banner_title", ""), max_chars=120)
            banner_subtitle = st.text_input("Portal Banner Subtitle", value=cfg.get("banner_subtitle", ""), max_chars=200)
            cur_theme = cfg.get("ui_theme", themes[0])
            ui_theme = st.selectbox("UI Color Theme", options=list(themes), index=list(themes).index(cur_theme) if cur_theme in themes else 0)
            footer_contact = st.text_input("Footer Helpdesk Line", value=cfg.get("footer_contact", ""), max_chars=160)
            if st.form_submit_button("Save Branding & Theme", use_container_width=True):
                new_logo_name = None
                if uploaded is not None:
                    raw = uploaded.getvalue()
                    if len(raw) > MAX_LOGO_BYTES:
                        st.error("Cannot save: logo exceeds 10 MB.")
                        return
                    if store_logo_fn is not None:
                        new_logo_name = store_logo_fn(tenant_slug, uploaded)
                save_tenant_settings(
                    tenant_slug=tenant_slug,
                    updates={
                        "banner_title": safe_text(banner_title, 120),
                        "banner_subtitle": safe_text(banner_subtitle, 200),
                        "ui_theme": ui_theme,
                        "footer_contact": safe_text(footer_contact, 160),
                    },
                    allowed_keys=TENANT_EDITABLE_BRANDING_KEYS,
                    actor=actor,
                    section="branding",
                    logo_filename=new_logo_name,
                    db_path=db_path,
                )
                st.success("Branding settings saved and audited.")

    elif section == "Portal Copy & Intake Notices":
        with st.form(key=f"nv_ws_copy_{tenant_slug}"):
            welcome = st.text_area("Welcome / Landing Instructions", value=cfg.get("welcome_instructions", ""), max_chars=1200, height=110)
            confirm_msg = st.text_area("Post-Submission Confirmation Message", value=cfg.get("confirmation_message", ""), max_chars=800, height=90)
            checklist_hint = st.text_input("Document Checklist Helper Hint", value=cfg.get("checklist_hint", ""), max_chars=300)
            cur_status = cfg.get("submission_window_status", ALLOWED_SUBMISSION_STATUSES[0])
            win_status = st.selectbox(
                "Submission Window Status",
                options=list(ALLOWED_SUBMISSION_STATUSES),
                index=list(ALLOWED_SUBMISSION_STATUSES).index(cur_status) if cur_status in ALLOWED_SUBMISSION_STATUSES else 0,
            )
            win_notice = st.text_input("Window Status Banner Notice", value=cfg.get("submission_window_notice", ""), max_chars=240)
            if st.form_submit_button("Save Portal Copy", use_container_width=True):
                save_tenant_settings(
                    tenant_slug=tenant_slug,
                    updates={
                        "welcome_instructions": safe_text(welcome, 1200),
                        "confirmation_message": safe_text(confirm_msg, 800),
                        "checklist_hint": safe_text(checklist_hint, 300),
                        "submission_window_status": win_status,
                        "submission_window_notice": safe_text(win_notice, 240),
                    },
                    allowed_keys=TENANT_EDITABLE_COPY_KEYS,
                    actor=actor,
                    section="portal_copy",
                    db_path=db_path,
                )
                st.success("Portal copy and intake notices updated.")

    elif section == "Contacts & Notifications":
        with st.form(key=f"nv_ws_contacts_{tenant_slug}"):
            dispatch_email = st.text_input("Official Dispatch / Reply-To Email", value=cfg.get("dispatch_email", ""), max_chars=160)
            exec_alert = st.text_input("Executive Alert Node (Email/SMS Target)", value=cfg.get("executive_alert_node", ""), max_chars=160)
            official_phone = st.text_input("Official Phone / SMS Contact", value=cfg.get("official_phone", ""), max_chars=40)
            hq_addr = st.text_area("Headquarters Address", value=cfg.get("headquarters_address", ""), max_chars=400, height=80)
            if st.form_submit_button("Save Contacts & Notifications", use_container_width=True):
                save_tenant_settings(
                    tenant_slug=tenant_slug,
                    updates={
                        "dispatch_email": safe_text(dispatch_email, 160),
                        "executive_alert_node": safe_text(exec_alert, 160),
                        "official_phone": safe_text(official_phone, 40),
                        "headquarters_address": safe_text(hq_addr, 400),
                    },
                    allowed_keys=TENANT_EDITABLE_CONTACT_KEYS,
                    actor=actor,
                    section="contacts",
                    db_path=db_path,
                )
                st.success("Contact and notification settings saved.")

    elif section == "Access & Passwords":
        st.caption(f"Passwords must be at least {MIN_PASSWORD_LENGTH} characters (stored as PBKDF2-SHA256).")
        with st.form(key=f"nv_ws_pw_{tenant_slug}"):
            role_target = st.selectbox(
                "Gate Role to Rotate",
                options=["admin", "desk"],
                format_func=lambda r: "Executive Admin Gate" if r == "admin" else "Front-Desk / Registry Gate",
            )
            new_pw = st.text_input("New Password", type="password", max_chars=128)
            confirm_pw = st.text_input("Confirm New Password", type="password", max_chars=128)
            if st.form_submit_button("Rotate Gate Password", use_container_width=True):
                if len(new_pw) < MIN_PASSWORD_LENGTH:
                    st.error(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
                elif new_pw != confirm_pw:
                    st.error("Password confirmation does not match.")
                elif rotate_gate_password_fn is None:
                    st.warning("Password rotation handler is not wired yet.")
                else:
                    ok = rotate_gate_password_fn(tenant_slug, role_target, new_pw)
                    if ok:
                        save_tenant_settings(
                            tenant_slug=tenant_slug,
                            updates={},
                            allowed_keys=frozenset(),
                            actor=actor,
                            section=f"password_rotate:{role_target}",
                            db_path=db_path,
                        )
                        st.success(f"{role_target.title()} gate password rotated and audited.")
                    else:
                        st.error("Unable to rotate password; please verify tenant gate status.")

    else:
        st.markdown("**Locked Platform Identity (Developer Console Managed)**")
        locked_rows = [
            {"Field": "Tenant Slug", "Value": tenant_slug},
            {"Field": "Portal URL", "Value": f"?portal=registry&tenant={tenant_slug}"},
            {"Field": "Institution Category", "Value": meta.get("institution_category", "-")},
            {"Field": "Subscription Tier", "Value": meta.get("sub_package", "-")},
            {"Field": "Last Settings Update", "Value": record.get("updated_at") or "-"},
            {"Field": "Updated By", "Value": record.get("updated_by") or "-"},
        ]
        st.table(locked_rows)

        st.markdown("**Recent Settings Audit Log**")
        logs = fetch_settings_audit_log(tenant_slug, limit=15, db_path=db_path)
        if logs:
            st.table(logs)
        else:
            st.caption("No self-service settings changes recorded yet.")
