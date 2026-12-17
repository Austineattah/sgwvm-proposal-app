from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import html
from pathlib import Path
import sqlite3
from typing import Any

from src.nexus_tenant_engine import NexusTenantLifecycleEngine, TenantStatus
from src.tenant_checkout import render_tenant_checkout


def _coerce_status(raw: Any) -> TenantStatus:
    if isinstance(raw, TenantStatus):
        return raw
    try:
        return TenantStatus(str(raw).strip().upper())
    except ValueError:
        return TenantStatus.PENDING_ACTIVATION


def _parse_iso(ts: Any) -> datetime | None:
    if not ts:
        return None
    if isinstance(ts, datetime):
        return ts if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _format_remaining(demo_expires_at: Any, now: datetime | None = None) -> str:
    expiry = _parse_iso(demo_expires_at)
    if expiry is None:
        return "14-day evaluation window active"
    current = now or datetime.now(timezone.utc)
    delta = expiry - current
    total_seconds = int(delta.total_seconds())
    if total_seconds <= 0:
        return "Evaluation window elapsed"
    days = total_seconds // 86400
    hours = (total_seconds % 86400) // 3600
    if days >= 1:
        return f"{days}d {hours}h remaining"
    minutes = (total_seconds % 3600) // 60
    return f"{hours}h {minutes}m remaining"


def render_tenant_banner(
    tenant: Mapping[str, Any],
    engine: NexusTenantLifecycleEngine,
) -> None:
    import streamlit as st

    tenant_id = str(tenant.get("tenant_id") or "").strip()
    if not tenant_id:
        st.warning("Tenant session context is missing an identifier.")
        return

    org_name = str(tenant.get("org_name") or "YOUR ORGANIZATION").strip()
    slug = str(tenant.get("slug") or "workspace").strip()
    admin_email = str(tenant.get("admin_email") or "").strip()
    status = _coerce_status(tenant.get("status"))

    # If user explicitly toggled the checkout view or is in PAYMENT_PENDING / EXPIRED with checkout active
    if st.session_state.get("show_tenant_checkout") or status == TenantStatus.PAYMENT_PENDING:
        render_tenant_checkout(tenant, engine)
        return

    if status == TenantStatus.PENDING_ACTIVATION:
        safe_org = html.escape(org_name)
        safe_email = html.escape(admin_email or "Not provided")
        st.markdown(
            f"""<div style="background:linear-gradient(135deg,#071324 0%,#0F2942 60%,#0A192F 100%);border:1.5px solid #38BDF8;border-left:6px solid #38BDF8;border-radius:16px;padding:1.85rem 2rem;margin:1rem 0 1.5rem 0;color:#FFFFFF;box-shadow:0 14px 34px rgba(2,8,23,0.45);">
                <div style="font-size:1.25rem;font-weight:800;letter-spacing:0.01em;color:#FFFFFF;margin-bottom:0.85rem;">Institutional Onboarding Confirmation</div>
                <p style="font-size:1rem;font-weight:500;line-height:1.75;color:#FFFFFF;margin:0 0 1rem 0;">Your organisational credentials for <strong style="color:#FFFFFF;">{safe_org}</strong> have been verified and onboarded. Complete this final step to activate your dedicated workspace.</p>
                <div style="font-size:0.96rem;line-height:1.7;color:#FFFFFF;padding:0.75rem 1rem;background:rgba(15,23,42,0.65);border-radius:10px;border:1px solid rgba(125,211,252,0.25);margin-bottom:1.25rem;">&bull; <strong>Registered Admin Login:</strong> <code style="color:#FFFFFF;">{safe_email}</code></div>
                <div style="font-size:1.05rem;font-weight:700;color:#FFFFFF;margin-bottom:0.85rem;">Proceed to conclude the subscription process now, or continue later to initiate the 14-day trial:</div>
                <div style="display:grid;gap:1rem;padding-top:0.85rem;border-top:1px solid rgba(148,163,184,0.3);font-size:0.95rem;line-height:1.75;color:#FFFFFF;">
                    <div style="padding:0.35rem 0;">&bull; <strong style="color:#FFFFFF;">Continue Later — Initiate 14-Day Trial:</strong> Your Organisation ID (Tenant Slug) and portal links will be generated immediately, allowing you to log in and explore the platform at no upfront cost. This launches a 14-day trial workspace with automated expiry reminders. Once the trial period ends without renewal, workspace access will be temporarily paused until subscription payment is completed.</div>
                    <div style="padding:0.35rem 0;">&bull; <strong style="color:#FFFFFF;">Proceed Now — Conclude Subscription Process:</strong> Bypass the trial and proceed directly to subscription checkout and activation. If your payment or subscription confirmation is still pending, you will be routed to complete checkout before full workspace access is unlocked.</div>
                </div>
            </div>""",
            unsafe_allow_html=True,
        )
        st.write("")
        col_yes, col_later = st.columns(2, gap="large")
        with col_yes:
            if st.button("Yes, Proceed", type="primary", use_container_width=True, key=f"btn_yes_proceed_{tenant_id}"):
                try:
                    engine.choose_subscribe(tenant_id)
                    st.session_state["show_tenant_checkout"] = True
                    st.rerun()
                except Exception as exc:
                    st.error(f"Unable to launch subscription gateway: {exc}")
        with col_later:
            if st.button("Later", use_container_width=True, key=f"btn_later_{tenant_id}"):
                try:
                    engine.choose_demo(tenant_id); _db_path = Path(__file__).resolve().parent.parent / "nexus_sovereign.db"; _conn = sqlite3.connect(str(_db_path)); _conn.execute("UPDATE tenants SET status = ? WHERE tenant_slug = ? AND is_deleted = 0 AND UPPER(TRIM(COALESCE(status, ''))) NOT IN ('ACTIVE', 'SUBSCRIBED')", ("DEMO_ACTIVE", slug)); _conn.commit(); _conn.close()
                    st.session_state["show_tenant_checkout"] = False
                    st.session_state["onboarding_success"] = True
                    st.session_state["tenant_slug"] = slug
                    st.rerun()
                except Exception as exc:
                    st.error(f"Unable to defer activation: {exc}")
        return

    if status == TenantStatus.DEMO_ACTIVE:
        remaining = _format_remaining(tenant.get("demo_expires_at"))
        st.markdown(
            f"""
            <div style="background:linear-gradient(135deg,#13222A 0%,#1B2E38 100%);
                        border:1px solid rgba(94,234,212,0.35);border-radius:14px;padding:1.35rem 1.55rem;
                        margin:0.75rem 0 1.15rem 0;color:#E2E8F0;
                        box-shadow:0 6px 20px rgba(15,23,42,0.18);">
                <div style="font-size:0.75rem;letter-spacing:0.14em;font-weight:800;color:#FBBF24;text-transform:uppercase;margin-bottom:0.45rem;">
                    WORKSPACE ACTIVATION DEFERRED &bull; {html.escape(org_name.upper())}
                </div>
                <div style="font-size:1.12rem;font-weight:800;line-height:1.5;letter-spacing:0.03em;color:#FFFFFF;text-transform:uppercase;">
                    YOUR ORGANIZATIONAL CREDENTIALS HAVE BEEN SUCCESSFULLY ONBOARDED.
                </div>
                <div style="margin-top:0.8rem;font-size:0.85rem;color:#FDE68A;line-height:1.6;">
                    <strong>RETURNING TENANT LOGIN CREDENTIALS:</strong><br/>
                    &bull; <strong>Organizational Slug:</strong> <code>{html.escape(slug)}</code><br/>
                    &bull; <strong>Registered Admin Email:</strong> <code>{html.escape(admin_email)}</code><br/>
                    &bull; <strong>Sandbox Evaluation Status:</strong> {html.escape(remaining)}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(
            """
            <style>
            @keyframes nvGuidelinePulse {
                0%, 100% {
                    transform: scale(1);
                    box-shadow: 0 0 0 0 rgba(251, 191, 36, 0.72), 0 6px 18px rgba(15, 23, 42, 0.28);
                    filter: brightness(1);
                }
                50% {
                    transform: scale(1.018);
                    box-shadow: 0 0 0 10px rgba(251, 191, 36, 0), 0 0 24px rgba(52, 211, 153, 0.55);
                    filter: brightness(1.08);
                }
            }
            div[data-testid="stElementContainer"]:has(button[kind="primary"]) button[kind="primary"],
            .stButton > button[kind="primary"] {
                animation: nvGuidelinePulse 2.1s ease-in-out infinite;
            }
            @media (prefers-reduced-motion: reduce) {
                div[data-testid="stElementContainer"]:has(button[kind="primary"]) button[kind="primary"],
                .stButton > button[kind="primary"] {
                    animation: none;
                }
            }
            </style>
            """,
            unsafe_allow_html=True,
        )
        if st.button(
            "PLEASE READ THIS GUIDELINES VERY CAREFULLY BEFORE PREOCEEDING",
            type="primary",
            key=f"btn_resume_sub_{tenant_id}",
        ):
            try:
                engine.choose_subscribe(tenant_id)
                st.session_state["show_tenant_checkout"] = True
                st.rerun()
            except Exception as exc:
                st.error(f"Unable to open subscription checkout: {exc}")
        return

    if status == TenantStatus.EXPIRED:
        st.markdown(
            f"""
            <div style="background:linear-gradient(135deg,#2A0E14 0%,#3F141D 100%);
                        border:1.5px solid #F43F5E;border-radius:14px;padding:1.4rem 1.55rem;
                        margin:0.75rem 0 1.25rem 0;color:#FFE4E6;">
                <div style="font-size:0.75rem;letter-spacing:0.14em;font-weight:800;color:#FB7185;text-transform:uppercase;margin-bottom:0.4rem;">
                    EVALUATION WINDOW EXPIRED &bull; {html.escape(org_name.upper())}
                </div>
                <div style="font-size:1.05rem;font-weight:800;color:#FFFFFF;text-transform:uppercase;">
                    YOUR ORGANIZATIONAL CREDENTIALS REQUIRE SUBSCRIPTION ACTIVATION TO UNLOCK WORKSPACE SLUG <code>{html.escape(slug)}</code>.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        if st.button(
            "PROCEED TO SUBSCRIPTION GATEWAY",
            type="primary",
            key=f"btn_expired_sub_{tenant_id}",
        ):
            try:
                engine.choose_subscribe(tenant_id)
                st.session_state["show_tenant_checkout"] = True
                st.rerun()
            except Exception as exc:
                st.error(f"Unable to open subscription checkout: {exc}")
        return

    if status == TenantStatus.SUBSCRIBED:
        receipt = st.session_state.get("checkout_settlement_receipt") or {}
        receipt_note = ""
        if receipt:
            receipt_note = (
                f" &nbsp;|&nbsp; <strong>Settlement Ref:</strong> <code>{html.escape(str(receipt.get('reference', 'VERIFIED')))}</code>"
                f" &nbsp;|&nbsp; <strong>Tier:</strong> {html.escape(str(receipt.get('tier', 'Enterprise')))}"
            )
        st.markdown(
            f"""
            <div style="background:linear-gradient(135deg,#06281E 0%,#0B3B2D 100%);
                        border:1.5px solid #10B981;border-radius:14px;padding:1.35rem 1.55rem;
                        margin:0.75rem 0 1.25rem 0;color:#ECFDF5;">
                <div style="font-size:0.75rem;letter-spacing:0.14em;font-weight:800;color:#34D399;text-transform:uppercase;margin-bottom:0.35rem;">
                    SUBSCRIBED &amp; ACTIVE SOVEREIGN WORKSPACE &bull; {html.escape(org_name.upper())}
                </div>
                <div style="font-size:1.02rem;font-weight:700;color:#FFFFFF;">
                    WORKSPACE SLUG <code>{html.escape(slug)}</code> IS FULLY ACTIVATED AND OPERATIONAL.{receipt_note}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
