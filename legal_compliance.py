from contextlib import closing
import sqlite3
from datetime import datetime, timezone
import streamlit as st

POLICY_VERSION = "v1.0-2026"
COMPANY_ADDRESS = "No 2, Lavista Court Estate, Lokogoma, FCT, Abuja"
CONTACT_EMAIL = "Nexusvaultdigitaltechnologies@gmail.com"


def init_consent_audit_table(db_path: str = "nexus_sovereign.db") -> None:
    """Create the NDPA consent audit table if it does not already exist."""
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS legal_consent_audit (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_email TEXT NOT NULL,
                    organization_name TEXT,
                    tenant_id TEXT DEFAULT 'PUBLIC_ONBOARDING',
                    policy_version TEXT NOT NULL,
                    privacy_accepted INTEGER NOT NULL,
                    tos_accepted INTEGER NOT NULL,
                    accepted_at_utc TEXT NOT NULL
                )
                """
            )
            existing_cols = {row[1] for row in conn.execute("PRAGMA table_info(legal_consent_audit)").fetchall()}
            for col_name, col_def in [
                ("country_code", "TEXT DEFAULT 'NG'"),
                ("language_code", "TEXT DEFAULT 'en'"),
                ("regulatory_context", "TEXT DEFAULT 'Nigerian Sovereign (NDPA 2023 / NITDA / GAID)'"),
            ]:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE legal_consent_audit ADD COLUMN {col_name} {col_def}")


def _resolve_consent_locale(
    country_code: str | None = None,
    language_code: str | None = None,
    regulatory_context: str | None = None,
) -> tuple[str, str, str]:
    from src.international_staging import get_country_profile, normalize_country_code
    from src.locale_profile import get_regulatory_context

    raw_country = country_code
    if not raw_country:
        for key in ("active_country_code", "selected_country_code", "onboarding_country_code", "country_code"):
            val = st.session_state.get(key)
            if val:
                raw_country = str(val)
                break
    resolved_country = normalize_country_code(raw_country or "NG", fallback="NG")
    profile = get_country_profile(resolved_country)

    resolved_lang = str(language_code or st.session_state.get("active_language_code") or profile.default_language or "en").strip().lower()
    resolved_reg = str(regulatory_context or st.session_state.get("active_regulatory_context") or "").strip()
    if not resolved_reg:
        resolved_reg = get_regulatory_context(resolved_country)
    return resolved_country, resolved_lang, resolved_reg


def log_legal_consent(
    user_email: str,
    organization_name: str = "",
    tenant_id: str = "PUBLIC_ONBOARDING",
    db_path: str = "nexus_sovereign.db",
    country_code: str | None = None,
    language_code: str | None = None,
    regulatory_context: str | None = None,
) -> None:
    """Record timestamped NDPA Privacy & Terms of Service acceptance with locale metadata."""
    init_consent_audit_table(db_path)
    ts_utc = datetime.now(timezone.utc).isoformat()
    resolved_country, resolved_lang, resolved_reg = _resolve_consent_locale(
        country_code=country_code,
        language_code=language_code,
        regulatory_context=regulatory_context,
    )
    with closing(sqlite3.connect(db_path)) as conn:
        with conn:
            conn.execute(
                """
                INSERT INTO legal_consent_audit (
                    user_email, organization_name, tenant_id,
                    policy_version, privacy_accepted, tos_accepted, accepted_at_utc,
                    country_code, language_code, regulatory_context
                ) VALUES (?, ?, ?, ?, 1, 1, ?, ?, ?, ?)
                """,
                (
                    user_email.strip().lower(),
                    organization_name.strip(),
                    tenant_id,
                    POLICY_VERSION,
                    ts_utc,
                    resolved_country,
                    resolved_lang,
                    resolved_reg,
                ),
            )


def _resolve_dialog_jurisdiction() -> tuple[str, str, str, str]:
    from src.international_staging import get_country_profile

    code, lang, reg_ctx = _resolve_consent_locale()
    profile = get_country_profile(code, fallback="NG")
    return profile.name, code, lang, reg_ctx


@st.dialog("NexusVault Privacy Notice", width="large")
def show_privacy_dialog() -> None:
    country_name, country_code, lang_code, reg_ctx = _resolve_dialog_jurisdiction()
    st.caption(
        f"Ref: NV-LEG-PRIV-2026-V1 | Version {POLICY_VERSION} | "
        f"Jurisdiction: {country_name} ({country_code}) | Lang: {lang_code.upper()}"
    )
    st.info(f"**Active Regulatory Context:** {reg_ctx}")
    st.markdown(
        f"""
        **1. Data Operator & Contact:** NexusVault Digital Technologies, {COMPANY_ADDRESS} (`{CONTACT_EMAIL}`).
        Subscribing MDAs, Legislative Organs, and Enterprise Tenants act as Data Controllers for their procurement/intake records in **{country_name} ({country_code})**.

        **2. Categories of Data Processed:** Account credentials, statutory registration and tax compliance references,
        uploaded proposal dossiers, payment/remittance reference numbers (`RRR` / local equivalents), and immutable security audit logs.

        **3. Lawful Basis & Governance:** Processed strictly for service execution, statutory procurement/KYB screening,
        public-interest governance auditability, and explicit user consent under **{reg_ctx}**.

        **4. Sovereign Residency & Cross-Border Controls:** Configured for **{country_name} ({country_code})** sovereign alignment
        with cryptographic Row-Level Isolation (`nexus_sovereign.db`), localized AI parsing, and cross-border safeguards under **{reg_ctx}**.

        **5. Data Subject Rights:** Contact `{CONTACT_EMAIL}` for access, correction, or statutory audit inquiries under **{reg_ctx}**.
        """
    )


@st.dialog("NexusVault Enterprise & User Terms of Service", width="large")
def show_tos_dialog() -> None:
    country_name, country_code, lang_code, reg_ctx = _resolve_dialog_jurisdiction()
    st.caption(
        f"Ref: NV-LEG-TOS-2026-V1 | Version {POLICY_VERSION} | "
        f"Jurisdiction: {country_name} ({country_code}) | Lang: {lang_code.upper()}"
    )
    st.info(f"**Active Regulatory Context:** {reg_ctx}")
    st.markdown(
        f"""
        **1. Scope of Platform:** Governs access to NexusVault digital intake (`NV-TND`, `NV-PHY`, `NV-UNSOL`),
        automated statutory/KYB pre-screening, payment/remittance verification, and Agentic AI summarization for **{country_name} ({country_code})**.

        **2. User Obligations:** Submitters warrant the authenticity of all corporate and statutory filings and must maintain
        credential confidentiality. Forged filings or attempts to bypass Row-Level Isolation are strictly prohibited.

        **3. Agentic AI Decision-Support Notice:** Automated 60-second executive briefs and compliance flags (including graceful
        offline fallback logs) are administrative aids. Final evaluation and award decisions rest solely with the Tenant Institution.

        **4. Fiscal Routing:** Applicable statutory or processing fees routed via payment/remittance rails are governed by the Tenant's
        solicitation terms and applicable financial/gateway rules in **{country_name} ({country_code})**.

        **5. Governing Law & Regulatory Framework:** Governed in alignment with **{reg_ctx}** and applicable statutory procurement/data-protection rules for **{country_name} ({country_code})**.
        """
    )


def render_onboarding_consent_gate(key_prefix: str = "onboard") -> bool:
    """Render modal triggers + mandatory unchecked consent checkbox above Submit."""
    col1, col2, _ = st.columns([1.25, 1.35, 2.4])
    with col1:
        if st.button("Read Privacy Notice", key=f"{key_prefix}_priv_btn", use_container_width=True):
            show_privacy_dialog()
    with col2:
        if st.button("Read Terms of Service", key=f"{key_prefix}_tos_btn", use_container_width=True):
            show_tos_dialog()

    return st.checkbox(
        f"I have read and agree to the NexusVault Terms of Service and NDPA Privacy Notice ({POLICY_VERSION}), "
        "and consent to sovereign processing of my submission records.",
        value=False,
        key=f"{key_prefix}_consent_chk",
    )


def render_legal_footer() -> None:
    """Render persistent legal & NDPA contact footer across views."""
    st.divider()
    st.caption(
        f"2026 NexusVault Digital Technologies  |  {COMPANY_ADDRESS}  |  "
        f"NDPA 2023 Compliant  |  Data Protection Desk: {CONTACT_EMAIL}"
    )
