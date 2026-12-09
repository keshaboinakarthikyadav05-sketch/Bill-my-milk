from datetime import date
from decimal import Decimal
import sqlalchemy as sa
from extensions import db
from app.models.dairy import (
    Customer,
    StaffDailyRouteCompletion,
    StaffDailyRouteItem,
    StaffDailyRouteRun,
)
from app.models.delivery import DailyConsumption
from app.models.billing import MonthlyBill, Payment
from app.services.bootstrap_service import bootstrap_initial_manager
from tests.conftest import login_and_get_headers


def _setup_staff_with_customers(make_staff, make_customer, *, count: int = 5):
    staff, staff_pw = make_staff(full_name="Ravi Route", username="ravi_route", phone="9333300001")
    customers = []
    names = ["Customer A", "Customer B", "Customer C", "Customer D", "Customer X"]
    for idx in range(count):
        label = names[idx] if idx < len(names) else f"Customer {idx + 1}"
        cust, _ = make_customer(
            full_name=label,
            whatsapp_number=f"98333000{idx + 1:02d}",
            price_per_litre="65.00",
            service_start_date=date(2026, 1, 1),
            morning_enabled=True,
            evening_enabled=True,
            assigned_staff_id=staff.id,
        )
        customers.append(cust)
    return staff, staff_pw, customers


def test_staff_route_create_insert_between_reorder_and_persistence(
    app, client, make_staff, make_customer
):
    # Verify existing Manager bootstrap & login continue working cleanly
    with app.app_context():
        app.config["MANAGER_INITIAL_NAME"] = "Bill My Milk Manager"
        app.config["MANAGER_INITIAL_USERNAME"] = "Dairy@gmail.com"
        app.config["MANAGER_INITIAL_EMAIL"] = "Dairy@gmail.com"
        app.config["MANAGER_INITIAL_PASSWORD"] = "BootstrapMgr#9908"
        bootstrap_initial_manager(strict=True)

    mgr_login = client.post(
        "/api/v1/auth/manager/login",
        json={"username": "Dairy@gmail.com", "password": "BootstrapMgr#9908"},
    )
    assert mgr_login.status_code == 200
    assert mgr_login.get_json()["data"]["user"]["role"] == "manager"

    staff, staff_pw, customers = _setup_staff_with_customers(make_staff, make_customer, count=5)
    cust_a, cust_b, cust_c, cust_d, cust_x = customers

    staff_headers, _ = login_and_get_headers(client, "ravi_route", staff_pw)

    # Create initial regular daily route: A, B, C, D
    for cust in [cust_a, cust_b, cust_c, cust_d]:
        resp = client.post(
            "/api/v1/staff-portal/route/items",
            headers=staff_headers,
            json={"customer_id": str(cust.id)},
        )
        assert resp.status_code == 201, resp.get_json()

    # Duplicate customer in same route is rejected without creating duplicate row
    dup_resp = client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": str(cust_b.id), "position": 1},
    )
    assert dup_resp.status_code == 409
    assert dup_resp.get_json()["code"] == "ROUTE_DUPLICATE_CUSTOMER"

    # Insert Customer X between Customer B (pos 2) and Customer C (pos 3) -> position 3
    insert_resp = client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={
            "customer_id": str(cust_x.id),
            "position": 3,
            "notes": "Morning bottle near main gate",
        },
    )
    assert insert_resp.status_code == 201, insert_resp.get_json()
    inserted_items = insert_resp.get_json()["data"]["items"]
    assert [row["customer"]["full_name"] for row in inserted_items] == [
        "Customer A",
        "Customer B",
        "Customer X",
        "Customer C",
        "Customer D",
    ]
    assert [row["sequence_number"] for row in inserted_items] == [1, 2, 3, 4, 5]

    # Verify available customers endpoint flags already-added customers accurately
    avail = client.get("/api/v1/staff-portal/route/available-customers", headers=staff_headers)
    assert avail.status_code == 200
    assert all(row["in_route"] is True for row in avail.get_json()["data"])

    # Reorder: D, B, X, A, C
    id_by_name = {row["customer"]["full_name"]: row["id"] for row in inserted_items}
    new_order_ids = [
        id_by_name["Customer D"],
        id_by_name["Customer B"],
        id_by_name["Customer X"],
        id_by_name["Customer A"],
        id_by_name["Customer C"],
    ]
    reorder_resp = client.put(
        "/api/v1/staff-portal/route/reorder",
        headers=staff_headers,
        json={"item_ids": new_order_ids},
    )
    assert reorder_resp.status_code == 200, reorder_resp.get_json()
    reordered = reorder_resp.get_json()["data"]["items"]
    assert [row["customer"]["full_name"] for row in reordered] == [
        "Customer D",
        "Customer B",
        "Customer X",
        "Customer A",
        "Customer C",
    ]

    # Logout and fresh login -> updated regular order persists across sessions & working days
    logout_resp = client.post("/api/v1/auth/logout", headers=staff_headers)
    assert logout_resp.status_code == 200

    relogin_headers, _ = login_and_get_headers(client, "ravi_route", staff_pw)
    for query_date in ["2026-12-10", "2026-12-11"]:
        fetched = client.get(
            f"/api/v1/staff-portal/route?date={query_date}",
            headers=relogin_headers,
        )
        assert fetched.status_code == 200
        fetched_items = fetched.get_json()["data"]["items"]
        assert [row["customer"]["full_name"] for row in fetched_items] == [
            "Customer D",
            "Customer B",
            "Customer X",
            "Customer A",
            "Customer C",
        ]
        assert [row["sequence_number"] for row in fetched_items] == [1, 2, 3, 4, 5]


def test_staff_route_remove_preserves_customer_deliveries_bills_and_payments(
    client, admin_headers, make_staff, make_customer
):
    staff, staff_pw, customers = _setup_staff_with_customers(make_staff, make_customer, count=2)
    cust_a, cust_b = customers
    staff_headers, _ = login_and_get_headers(client, "ravi_route", staff_pw)

    # Record existing milk delivery, finalized monthly bill, and payment for Customer A
    deliv_resp = client.post(
        "/api/v1/deliveries",
        headers=staff_headers,
        json={
            "customer_id": str(cust_a.id),
            "delivery_date": "2026-01-10",
            "session": "morning",
            "status": "delivered",
            "quantity_ml": 2000,
        },
    )
    assert deliv_resp.status_code == 201

    bill_resp = client.post(
        "/api/v1/billing/generate",
        headers=admin_headers,
        json={"customer_id": str(cust_a.id), "year": 2026, "month": 1, "finalize": True},
    )
    assert bill_resp.status_code == 201

    pay_resp = client.post(
        "/api/v1/payments",
        headers=admin_headers,
        json={
            "customer_id": str(cust_a.id),
            "amount": "50.00",
            "payment_date": "2026-01-20",
            "payment_method": "cash",
        },
    )
    assert pay_resp.status_code == 201

    # Add A and B to route
    client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": str(cust_a.id)},
    )
    add_b = client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": str(cust_b.id)},
    )
    item_a_id = next(
        row["id"] for row in add_b.get_json()["data"]["items"] if row["customer"]["id"] == str(cust_a.id)
    )

    # Remove Customer A from route
    del_resp = client.delete(f"/api/v1/staff-portal/route/items/{item_a_id}", headers=staff_headers)
    assert del_resp.status_code == 200, del_resp.get_json()
    remaining_items = del_resp.get_json()["data"]["items"]
    assert [row["customer"]["full_name"] for row in remaining_items] == ["Customer B"]
    assert remaining_items[0]["sequence_number"] == 1

    # Verify Customer A, delivery history, bill, and payment are completely untouched
    persisted_cust = db.session.get(Customer, cust_a.id)
    assert persisted_cust is not None
    assert persisted_cust.is_deleted is False
    assert persisted_cust.is_active is True
    assert (
        db.session.scalar(
            sa.select(sa.func.count(DailyConsumption.id)).where(
                DailyConsumption.customer_id == cust_a.id
            )
        )
        == 1
    )
    assert (
        db.session.scalar(
            sa.select(sa.func.count(MonthlyBill.id)).where(MonthlyBill.customer_id == cust_a.id)
        )
        == 1
    )
    assert (
        db.session.scalar(
            sa.select(sa.func.count(Payment.id)).where(Payment.customer_id == cust_a.id)
        )
        == 1
    )

    # Existing customer management, quick-entry route stats, and reports remain healthy
    avail_after = client.get(
        "/api/v1/staff-portal/route/available-customers", headers=staff_headers
    )
    by_id = {row["id"]: row for row in avail_after.get_json()["data"]}
    assert by_id[str(cust_a.id)]["in_route"] is False
    assert by_id[str(cust_b.id)]["route_position"] == 1


def test_staff_route_daily_start_completion_and_next_day_reset(
    client, admin_headers, make_staff, make_customer
):
    staff, staff_pw, customers = _setup_staff_with_customers(make_staff, make_customer, count=2)
    cust_a, cust_b = customers
    staff_headers, _ = login_and_get_headers(client, "ravi_route", staff_pw)

    client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": str(cust_a.id)},
    )
    client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": str(cust_b.id)},
    )

    day_one = "2026-12-08"
    day_two = "2026-12-09"

    # Record morning milk delivery and generate finalized bill for day_one so live delivery & dues appear on the route card
    assert (
        client.post(
            "/api/v1/deliveries",
            headers=staff_headers,
            json={
                "customer_id": str(cust_a.id),
                "delivery_date": day_one,
                "session": "morning",
                "status": "delivered",
                "quantity_ml": 1500,
            },
        ).status_code
        == 201
    )
    assert (
        client.post(
            "/api/v1/billing/generate",
            headers=admin_headers,
            json={"customer_id": str(cust_a.id), "year": 2026, "month": 12, "finalize": True},
        ).status_code
        == 201
    )

    # Start route on day_one (repeated Start Route calls do not create duplicate run records)
    s1 = client.post("/api/v1/staff-portal/route/start", headers=staff_headers, json={"date": day_one})
    s2 = client.post("/api/v1/staff-portal/route/start", headers=staff_headers, json={"date": day_one})
    assert s1.status_code == 200
    assert s2.status_code == 200
    assert (
        db.session.scalar(
            sa.select(sa.func.count(StaffDailyRouteRun.id)).where(
                StaffDailyRouteRun.staff_id == staff.id,
                StaffDailyRouteRun.route_date == date(2026, 12, 8),
            )
        )
        == 1
    )

    d1_data = s2.get_json()["data"]
    assert d1_data["run"]["status"] == "in_progress"
    assert d1_data["items"][0]["today_deliveries"]["morning"]["quantity_ml"] == 1500
    assert Decimal(d1_data["items"][0]["customer"]["outstanding_balance"]) == Decimal("97.50")

    # Complete stop 1 -> 50%, in_progress
    c1 = client.post(
        "/api/v1/staff-portal/route/completions",
        headers=staff_headers,
        json={"customer_id": str(cust_a.id), "date": day_one, "is_completed": True},
    )
    assert c1.status_code == 200
    assert c1.get_json()["data"]["summary"]["completed_stops"] == 1
    assert c1.get_json()["data"]["summary"]["completion_percentage"] == 50.0
    assert c1.get_json()["data"]["run"]["status"] == "in_progress"

    # Complete stop 2 -> 100%, completed
    c2 = client.post(
        "/api/v1/staff-portal/route/completions",
        headers=staff_headers,
        json={"customer_id": str(cust_b.id), "date": day_one, "is_completed": True},
    )
    assert c2.status_code == 200
    assert c2.get_json()["data"]["summary"]["completed_stops"] == 2
    assert c2.get_json()["data"]["summary"]["completion_percentage"] == 100.0
    assert c2.get_json()["data"]["run"]["status"] == "completed"

    # Uncheck stop 2 -> reverts back to in_progress cleanly without duplicating completion records
    c2_undo = client.post(
        "/api/v1/staff-portal/route/completions",
        headers=staff_headers,
        json={"customer_id": str(cust_b.id), "date": day_one, "is_completed": False},
    )
    assert c2_undo.status_code == 200
    assert c2_undo.get_json()["data"]["run"]["status"] == "in_progress"
    assert (
        db.session.scalar(
            sa.select(sa.func.count(StaffDailyRouteCompletion.id)).where(
                StaffDailyRouteCompletion.staff_id == staff.id,
                StaffDailyRouteCompletion.route_date == date(2026, 12, 8),
                StaffDailyRouteCompletion.customer_id == cust_b.id,
            )
        )
        == 1
    )

    # New working day resets completion status cleanly while preserving exact route sequence
    next_day = client.get(f"/api/v1/staff-portal/route?date={day_two}", headers=staff_headers)
    assert next_day.status_code == 200
    nd = next_day.get_json()["data"]
    assert nd["run"]["status"] == "not_started"
    assert nd["summary"]["completed_stops"] == 0
    assert nd["summary"]["pending_stops"] == 2
    assert [row["customer"]["full_name"] for row in nd["items"]] == ["Customer A", "Customer B"]
    assert all(row["is_completed"] is False for row in nd["items"])


def test_staff_route_security_isolation_and_rbac(
    client, admin_headers, make_staff, make_customer
):
    staff_a, pw_a = make_staff(full_name="Staff Alpha", username="alpha_staff", phone="9444400001")
    staff_b, pw_b = make_staff(full_name="Staff Beta", username="beta_staff", phone="9444400002")

    cust_a, cust_a_pw = make_customer(
        full_name="Alpha Customer",
        whatsapp_number="9844400001",
        assigned_staff_id=staff_a.id,
    )
    cust_b, _ = make_customer(
        full_name="Beta Customer",
        whatsapp_number="9844400002",
        assigned_staff_id=staff_b.id,
    )

    headers_a, _ = login_and_get_headers(client, "alpha_staff", pw_a)
    headers_b, _ = login_and_get_headers(client, "beta_staff", pw_b)
    headers_cust, _ = login_and_get_headers(client, "9844400001", cust_a_pw)

    # Staff A adds Alpha Customer
    add_a = client.post(
        "/api/v1/staff-portal/route/items",
        headers=headers_a,
        json={"customer_id": str(cust_a.id)},
    )
    assert add_a.status_code == 201
    item_a_id = add_a.get_json()["data"]["items"][0]["id"]

    # Unauthenticated and non-staff roles blocked
    assert client.get("/api/v1/staff-portal/route").status_code == 401
    assert client.get("/api/v1/staff-portal/route", headers=admin_headers).status_code == 403
    assert client.get("/api/v1/staff-portal/route", headers=headers_cust).status_code == 403

    # Parameter tampering with another staff_id blocked cleanly
    assert (
        client.get(
            f"/api/v1/staff-portal/route?staff_id={staff_a.id}", headers=headers_b
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/v1/staff-portal/route/start",
            headers=headers_b,
            json={"staff_id": str(staff_a.id)},
        ).status_code
        == 403
    )

    # Staff B cannot add Staff A's customer to Staff B's route
    assert (
        client.post(
            "/api/v1/staff-portal/route/items",
            headers=headers_b,
            json={"customer_id": str(cust_a.id)},
        ).status_code
        == 403
    )

    # Staff B cannot delete or reorder Staff A's route item
    assert (
        client.delete(
            f"/api/v1/staff-portal/route/items/{item_a_id}", headers=headers_b
        ).status_code
        == 403
    )
    assert (
        client.put(
            "/api/v1/staff-portal/route/reorder",
            headers=headers_b,
            json={"item_ids": [item_a_id]},
        ).status_code
        == 403
    )

    # Staff B cannot toggle completion for Staff A's customer
    assert (
        client.post(
            "/api/v1/staff-portal/route/completions",
            headers=headers_b,
            json={"customer_id": str(cust_a.id), "is_completed": True},
        ).status_code
        == 403
    )
    assert (
        db.session.scalar(
            sa.select(sa.func.count(StaffDailyRouteItem.id)).where(
                StaffDailyRouteItem.staff_id == staff_a.id
            )
        )
        == 1
    )
