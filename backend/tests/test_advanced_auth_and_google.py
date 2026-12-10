from datetime import date
import sqlalchemy as sa
from extensions import db
from app.models.dairy import Customer, StaffProfile
from app.models.integration import AuditLog
from app.models.user import User
from app.services.bootstrap_service import bootstrap_initial_manager
from app.utils.passwords import hash_password


def _mock_google_verify(monkeypatch, claims: dict | Exception):
    from google.oauth2 import id_token

    def _fake_verify(token, request_obj, audience=None):
        if isinstance(claims, Exception):
            raise claims
        if audience and claims.get("aud") and claims["aud"] != audience:
            raise ValueError("Token has wrong audience.")
        return claims

    monkeypatch.setattr(id_token, "verify_oauth2_token", _fake_verify)


def test_multi_identifier_login_for_admin_staff_and_customer_with_validation(
    app, client, make_staff, make_customer
):
    # Provision Admin with username, email, and mobile number
    with app.app_context():
        admin_user = User(
            username="karthik_adm",
            display_name="Karthik Admin",
            email="karthik.admin@billmymilk.com",
            mobile_number="9900112233",
            role="admin",
            password_hash=hash_password("AdminPass123!"),
            must_change_password=False,
            is_active=True,
        )
        db.session.add(admin_user)
        db.session.commit()

    # Staff with username, email, phone
    staff, staff_pw = make_staff(
        full_name="Ravi Delivery",
        username="ravi_staff",
        phone="9911223344",
    )
    with app.app_context():
        staff_db_user = db.session.get(User, staff.user_id)
        staff_db_user.email = "ravi.staff@billmymilk.com"
        staff_db_user.mobile_number = "+919911223344"
        db.session.commit()

    # Customer with WhatsApp number & email
    cust, cust_pw = make_customer(
        full_name="Priya Sharma",
        whatsapp_number="9922334455",
        assigned_staff_id=staff.id,
    )
    with app.app_context():
        cust_db_user = db.session.get(User, cust.user_id)
        cust_db_user.email = "priya.cust@billmymilk.com"
        cust_db_user.mobile_number = "+919922334455"
        db.session.commit()

    cases = [
        ("admin", "karthik_adm", "karthik.admin@billmymilk.com", "9900112233", "AdminPass123!"),
        ("staff", "ravi_staff", "ravi.staff@billmymilk.com", "9911223344", staff_pw),
        ("customer", "9922334455", "priya.cust@billmymilk.com", "9922334455", cust_pw),
    ]

    req_idx = 0
    for expected_role, uname, email, phone_10, pw in cases:
        for ident_type, ident_val in [
            ("username", f"  {uname}  "),
            ("email", email.upper()),
            ("whatsapp", phone_10),
        ]:
            req_idx += 1
            resp = client.post(
                "/api/v1/auth/login",
                json={
                    "identifier_type": ident_type,
                    "identifier": ident_val,
                    "password": pw,
                    "portal": "standard",
                },
                environ_base={"REMOTE_ADDR": f"10.20.0.{req_idx}"},
            )
            assert resp.status_code == 200, (expected_role, ident_type, resp.get_json())
            data = resp.get_json()["data"]
            assert data["user"]["role"] == expected_role
            assert data["access_token"]

    # Username mode rejects '@' / email-format input
    for bad_username in ["karthik@gmail.com", "@karthik", "priya.cust@billmymilk.com"]:
        req_idx += 1
        bad_u = client.post(
            "/api/v1/auth/login",
            json={
                "identifier_type": "username",
                "identifier": bad_username,
                "password": cust_pw,
            },
            environ_base={"REMOTE_ADDR": f"10.20.0.{req_idx}"},
        )
        assert bad_u.status_code == 422, (bad_username, bad_u.get_json())
        assert "not an email address" in str(bad_u.get_json())

    # Email validation errors (including missing domain, trailing dot, double @, spaces, double dots)
    for bad_email in [
        "usergmail.com",
        "user@",
        "@gmail.com",
        "user@gmail",
        "user@gmail.",
        "user@@gmail.com",
        "user @gmail.com",
        "user..test@gmail.com",
        "user@gmail..com",
    ]:
        req_idx += 1
        bad_e = client.post(
            "/api/v1/auth/login",
            json={
                "identifier_type": "email",
                "identifier": bad_email,
                "password": cust_pw,
            },
            environ_base={"REMOTE_ADDR": f"10.20.0.{req_idx}"},
        )
        assert bad_e.status_code == 422, (bad_email, bad_e.get_json())

    # WhatsApp API boundary strictly requires exactly 10 numeric digits (rejects +91, 9 digits, 11 digits, alphas)
    for bad_phone in ["987654321", "98765432101", "98765abc10", "+919922334455", "+91 99223 34455"]:
        req_idx += 1
        bad_p = client.post(
            "/api/v1/auth/login",
            json={
                "identifier_type": "whatsapp",
                "identifier": bad_phone,
                "password": cust_pw,
            },
            environ_base={"REMOTE_ADDR": f"10.20.0.{req_idx}"},
        )
        assert bad_p.status_code == 422, (bad_phone, bad_p.get_json())


def test_google_auth_all_roles_manager_isolation_and_session_lifecycle(
    app, client, monkeypatch, make_staff, make_customer
):
    app.config["GOOGLE_CLIENT_ID"] = "test-google-client-id.apps.googleusercontent.com"

    with app.app_context():
        app.config["MANAGER_INITIAL_NAME"] = "Bill My Milk Manager"
        app.config["MANAGER_INITIAL_USERNAME"] = "Dairy@gmail.com"
        app.config["MANAGER_INITIAL_EMAIL"] = "Dairy@gmail.com"
        app.config["MANAGER_INITIAL_PASSWORD"] = "ManagerPass#9908"
        bootstrap_initial_manager(strict=True)

        adm = User(
            username="adm_google",
            display_name="Google Admin",
            email="adm.google@billmymilk.com",
            role="admin",
            password_hash=hash_password("AdminPass123!"),
            must_change_password=False,
            is_active=True,
        )
        db.session.add(adm)
        db.session.commit()

    staff, _ = make_staff(full_name="Staff Google", username="staff_google", phone="9933445566")
    cust, _ = make_customer(
        full_name="Customer Google",
        whatsapp_number="9944556677",
        assigned_staff_id=staff.id,
    )
    with app.app_context():
        su = db.session.get(User, staff.user_id)
        su.email = "staff.google@billmymilk.com"
        cu = db.session.get(User, cust.user_id)
        cu.email = "cust.google@billmymilk.com"
        db.session.commit()

    # Manager login still works on dedicated Manager Portal, and Manager CANNOT use Google login
    mgr_login = client.post(
        "/api/v1/auth/manager/login",
        json={"username": "Dairy@gmail.com", "password": "ManagerPass#9908"},
    )
    assert mgr_login.status_code == 200

    _mock_google_verify(
        monkeypatch,
        {
            "sub": "google-sub-mgr",
            "email": "Dairy@gmail.com",
            "email_verified": True,
            "iss": "https://accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    mgr_google = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert mgr_google.status_code == 403
    assert mgr_google.get_json()["code"] == "MANAGER_PORTAL_REQUIRED"

    # Admin, Staff, and Customer Google Sign-In link sub & issue refresh cookies + CSRF
    for expected_role, sub, email in [
        ("admin", "google-sub-admin-1", "adm.google@billmymilk.com"),
        ("staff", "google-sub-staff-1", "staff.google@billmymilk.com"),
        ("customer", "google-sub-cust-1", "cust.google@billmymilk.com"),
    ]:
        _mock_google_verify(
            monkeypatch,
            {
                "sub": sub,
                "email": email,
                "email_verified": True,
                "iss": "https://accounts.google.com",
                "aud": "test-google-client-id.apps.googleusercontent.com",
            },
        )
        # Attempt role escalation payload field -> strictly rejected by schema
        esc = client.post(
            "/api/v1/auth/google",
            json={"credential": "header.payload.signature-token-value", "role": "admin"},
        )
        assert esc.status_code == 422

        g_resp = client.post(
            "/api/v1/auth/google",
            json={"credential": "header.payload.signature-token-value"},
        )
        assert g_resp.status_code == 200, (expected_role, g_resp.get_json())
        payload = g_resp.get_json()["data"]
        assert payload["user"]["role"] == expected_role
        assert payload["user"]["google_linked"] is True

        # Verify refresh + logout revocation cycle works cleanly for Google session
        csrf = payload["csrf_token"]
        access = payload["access_token"]
        ref = client.post("/api/v1/auth/refresh", headers={"X-CSRF-TOKEN": csrf})
        assert ref.status_code == 200
        assert ref.get_json()["data"]["user"]["role"] == expected_role

        out = client.post(
            "/api/v1/auth/logout",
            headers={"Authorization": f"Bearer {ref.get_json()['data']['access_token']}"},
        )
        assert out.status_code == 200

        revoked_me = client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {access}"},
        )
        assert revoked_me.status_code == 401

    # Verify audit log recorded google_linked and google_login
    with app.app_context():
        actions = set(db.session.scalars(sa.select(AuditLog.action)).all())
        assert "auth.google_linked" in actions
        assert "auth.google_login" in actions


def test_google_auth_security_edges_and_duplicate_protection(
    app, client, admin_headers, monkeypatch, make_staff, make_customer
):
    app.config["GOOGLE_CLIENT_ID"] = "test-google-client-id.apps.googleusercontent.com"

    cust_no_email, cust_pw = make_customer(
        full_name="No Email Cust",
        whatsapp_number="9955667788",
    )
    cust_linked, _ = make_customer(
        full_name="Linked Cust",
        whatsapp_number="9966778899",
    )
    cust_other, _ = make_customer(
        full_name="Other Cust",
        whatsapp_number="9977889900",
    )
    inactive_staff, _ = make_staff(
        full_name="Inactive Staff",
        username="inactive_stf",
        phone="9988990011",
    )
    with app.app_context():
        cu_linked = db.session.get(User, cust_linked.user_id)
        cu_linked.email = "linked@billmymilk.com"
        cu_linked.google_sub = "existing-sub-123"

        cu_other = db.session.get(User, cust_other.user_id)
        cu_other.email = "other@billmymilk.com"

        su_inact = db.session.get(User, inactive_staff.user_id)
        su_inact.email = "inactive@billmymilk.com"
        su_inact.is_active = False
        db.session.commit()

    # 1. Unverified Google email rejected
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "sub-unverified",
            "email": "linked@billmymilk.com",
            "email_verified": False,
            "iss": "accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    r_unv = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_unv.status_code == 403
    assert r_unv.get_json()["code"] == "GOOGLE_EMAIL_UNVERIFIED"

    # 2. Invalid token rejected
    _mock_google_verify(monkeypatch, ValueError("Wrong number of segments in token"))
    r_inv = client.post(
        "/api/v1/auth/google",
        json={"credential": "invalid-google-credential-string"},
    )
    assert r_inv.status_code == 401
    assert r_inv.get_json()["code"] == "INVALID_GOOGLE_TOKEN"

    # 3. Expired token rejected
    _mock_google_verify(monkeypatch, ValueError("Token expired, 100 > 50"))
    r_exp = client.post(
        "/api/v1/auth/google",
        json={"credential": "expired-google-credential-string"},
    )
    assert r_exp.status_code == 401
    assert r_exp.get_json()["code"] == "GOOGLE_TOKEN_EXPIRED"

    # 4. Wrong Google Client ID (audience mismatch) rejected
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "sub-wrong-aud",
            "email": "linked@billmymilk.com",
            "email_verified": True,
            "iss": "accounts.google.com",
            "aud": "different-client-id.apps.googleusercontent.com",
        },
    )
    r_aud = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_aud.status_code == 401

    # 5. Inactive account denied
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "sub-inactive",
            "email": "inactive@billmymilk.com",
            "email_verified": True,
            "iss": "accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    r_inact = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_inact.status_code == 403
    assert r_inact.get_json()["code"] == "ACCOUNT_INACTIVE"

    # 6. Unknown Google account rejected (and never auto-created!)
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "sub-stranger",
            "email": "stranger@gmail.com",
            "email_verified": True,
            "iss": "accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    r_unk = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_unk.status_code == 404
    assert r_unk.get_json()["code"] == "GOOGLE_ACCOUNT_NOT_FOUND"
    with app.app_context():
        assert (
            db.session.scalar(
                sa.select(User).where(sa.func.lower(User.email) == "stranger@gmail.com")
            )
            is None
        )

    # 7. Existing linked sub with conflicting email rejected
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "existing-sub-123",
            "email": "different@billmymilk.com",
            "email_verified": True,
            "iss": "accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    r_conf = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_conf.status_code == 403
    assert r_conf.get_json()["code"] == "GOOGLE_EMAIL_MISMATCH"

    # 8. Different Google sub trying to hijack linked account rejected
    _mock_google_verify(
        monkeypatch,
        {
            "sub": "attacker-sub-999",
            "email": "linked@billmymilk.com",
            "email_verified": True,
            "iss": "accounts.google.com",
            "aud": "test-google-client-id.apps.googleusercontent.com",
        },
    )
    r_hijack = client.post(
        "/api/v1/auth/google",
        json={"credential": "header.payload.signature-token-value"},
    )
    assert r_hijack.status_code == 409
    assert r_hijack.get_json()["code"] == "GOOGLE_ACCOUNT_CONFLICT"

    # 9. Customer with no registered email gets exact administrator guidance on /auth/google/link
    no_email_login = client.post(
        "/api/v1/auth/login",
        json={"identifier_type": "whatsapp", "identifier": "9955667788", "password": cust_pw},
    )
    assert no_email_login.status_code == 200
    no_email_hdr = {"Authorization": f"Bearer {no_email_login.get_json()['data']['access_token']}"}
    link_no_email = client.post(
        "/api/v1/auth/google/link",
        headers=no_email_hdr,
        json={"credential": "header.payload.signature-token-value"},
    )
    assert link_no_email.status_code == 400
    assert "does not have a registered email address" in link_no_email.get_json()["error"]

    # 10. Duplicate phone across staff & customer creation is rejected cleanly
    dup_staff = client.post(
        "/api/v1/staff",
        headers=admin_headers,
        json={
            "full_name": "Dup Phone Staff",
            "username": "dup_phone_staff",
            "phone": "9955667788",
            "joining_date": date(2026, 1, 1).isoformat(),
        },
    )
    assert dup_staff.status_code == 422
    assert "already registered" in dup_staff.get_json()["error"]
