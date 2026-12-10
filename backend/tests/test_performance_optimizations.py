from datetime import date
from decimal import Decimal
import logging
import sqlalchemy as sa
from sqlalchemy import event
from extensions import db


def test_request_timing_header_and_safe_perf_logging(client, admin_headers, caplog):
    with caplog.at_level(logging.INFO, logger="billmymilk.perf"):
        resp = client.get("/api/v1/health")
        assert resp.status_code == 200
        assert "X-Response-Time-Ms" in resp.headers
        assert float(resp.headers["X-Response-Time-Ms"]) >= 0.0

        login_resp = client.post(
            "/api/v1/auth/login",
            json={"username": "test_admin", "password": "AdminPass123!"},
        )
        assert login_resp.status_code == 200

    perf_records = [r for r in caplog.records if r.name == "billmymilk.perf"]
    assert len(perf_records) >= 2
    joined = "\n".join(r.getMessage() for r in perf_records)
    assert "GET" in joined and "/api/v1/health" in joined
    assert "POST" in joined and "/api/v1/auth/login" in joined
    # Verify sensitive secrets/tokens/PII never appear in performance logs
    assert "AdminPass123!" not in joined
    assert "Bearer " not in joined


def test_slow_request_threshold_logs_warning(app, client, caplog):
    original = app.config["SLOW_REQUEST_THRESHOLD_MS"]
    app.config["SLOW_REQUEST_THRESHOLD_MS"] = 0
    try:
        with caplog.at_level(logging.WARNING, logger="billmymilk.perf"):
            resp = client.get("/api/v1/health")
            assert resp.status_code == 200
        warnings = [
            r
            for r in caplog.records
            if r.name == "billmymilk.perf" and r.levelno == logging.WARNING
        ]
        assert len(warnings) >= 1
        assert "SLOW_REQUEST" in warnings[0].getMessage()
    finally:
        app.config["SLOW_REQUEST_THRESHOLD_MS"] = original


def test_bulk_serialization_keeps_sql_queries_bounded(
    app, client, admin_headers, make_staff, make_customer
):
    staff, _ = make_staff(full_name="Bulk Staff", username="bulk_staff", phone="9700000001")
    created_ids = []
    for idx in range(12):
        cust, _ = make_customer(
            full_name=f"Bulk Customer {idx:02d}",
            whatsapp_number=f"98700000{idx:02d}",
            price_per_litre="62.50",
            service_start_date=date(2026, 1, 1),
            morning_enabled=True,
            evening_enabled=False,
            assigned_staff_id=staff.id,
        )
        created_ids.append(str(cust.id))

    query_count = {"n": 0}
    with app.app_context():
        def _count(conn, cursor, statement, parameters, context, executemany):
            query_count["n"] += 1

        event.listen(db.engine, "before_cursor_execute", _count)
        try:
            query_count["n"] = 0
            cust_resp = client.get("/api/v1/customers?per_page=15", headers=admin_headers)
            assert cust_resp.status_code == 200
            assert len(cust_resp.get_json()["data"]) == 12
            # Previously 96+ queries for 15 customers; bulk loader stays <= 15
            assert query_count["n"] <= 15

            query_count["n"] = 0
            pend_resp = client.get(
                "/api/v1/deliveries/pending?session=morning", headers=admin_headers
            )
            assert pend_resp.status_code == 200
            assert pend_resp.get_json()["data"]["pending_count"] == 12
            assert query_count["n"] <= 12

            query_count["n"] = 0
            dash_resp = client.get("/api/v1/admin/dashboard", headers=admin_headers)
            assert dash_resp.status_code == 200
            dash_data = dash_resp.get_json()["data"]
            assert dash_data["customers"]["total"] == 12
            assert Decimal(dash_data["financials"]["total_outstanding"]) == Decimal("0.00")
            assert query_count["n"] <= 20
        finally:
            event.remove(db.engine, "before_cursor_execute", _count)
