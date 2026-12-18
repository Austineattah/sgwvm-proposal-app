import secrets
import string
import streamlit as st


def _generate_temp_password(length: int = 18) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%^&*"
    return "".join(secrets.choice(alphabet) for _ in range(length))


def render_write_only_role_gate_reset(
    tenant_slug: str,
    actor: str,
    reset_fn,
) -> None:
    st.subheader("Break-Glass Role Gate Reset (Write-Only)")
    st.caption(
        "NDPA safeguard: Existing credentials and dossiers are never read or displayed. "
        "Only a PBKDF2-SHA256 hash is stored, and the reset is recorded in the audit trail."
    )

    gate_key = f"rg_reset_pwd_{tenant_slug}"
    role_choice = st.selectbox(
        "Target Role Gate",
        options=[f"{tenant_slug}-desk", f"{tenant_slug}-admin"],
        key=f"rg_role_{tenant_slug}",
    )

    if st.button("Generate Temp Key", key=f"rg_gen_{tenant_slug}"):
        st.session_state[gate_key] = _generate_temp_password()
        st.rerun()

    with st.form(key=f"rg_form_{tenant_slug}", clear_on_submit=True):
        new_password = st.text_input(
            "New Role Gate Password (min 10 chars)",
            type="password",
            value=st.session_state.get(gate_key, ""),
        )
        reason = st.text_input(
            "Audit Reason / Ticket Reference",
            placeholder="e.g., INC-2026-042: Tenant admin requested lockout recovery",
        )
        force_rotation = st.checkbox(
            "Require tenant admin rotation on next sign-in",
            value=True,
        )
        attest = st.checkbox(
            "I confirm this is an authorized NDPA break-glass reset and will not log plaintext secrets."
        )
        submitted = st.form_submit_button("Overwrite Role Gate Hash", type="primary")

    if submitted:
        if not attest:
            st.error("Confirm the NDPA break-glass attestation before resetting.")
            return
        try:
            result = reset_fn(
                tenant_slug=tenant_slug,
                role_gate=role_choice,
                new_password=new_password,
                actor=actor,
                reason=reason,
                force_rotation=force_rotation,
            )
            st.session_state.pop(gate_key, None)
            st.success(
                f"Reset `{result['role_gate']}` at {result['updated_at']} "
                f"(hash fingerprint: `{result['hash_fingerprint']}`)."
            )
        except ValueError as exc:
            st.error(str(exc))
