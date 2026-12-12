from datetime import date
from decimal import Decimal
import sqlalchemy as sa
from extensions import db
from app.models.billing import MonthlyBill
from app.models.dairy import Customer
from app.models.delivery import DailyConsumption
from app.services.billing_service import generate_monthly_bill
from tests.conftest import login_and_get_headers


def test_admin_regular_quantity_and_strict_whatsapp_validation_preserves_history(
    app, client, admin_user, cow_milk_type, make_staff, make_customer
):
    admin_headers, _ = login_and_get_headers(client, "test_admin", "AdminPass123!")
    staff, staff_pw = make_staff(full_name="Suresh Staff", username="suresh_reg", phone="9411111111")

    # 1. Invalid WhatsApp numbers rejected strictly by ^[0-9]{10}$
    for bad_wa in ["987654321", "98765432101", "98765abc10", "+919876543210", "98765 43210", "98765-4321"]:
        bad_resp = client.post(
            "/api/v1/customers",
            headers=admin_headers,
            json={
                "full_name": "Bad Phone Customer",
                "whatsapp_number": bad_wa,
                "address": "Street 1",
                "milk_type_id": str(cow_milk_type.id),
                "regular_milk_quantity_litres": "1.5",
                "price_per_litre": "60.00",
                "service_start_date": "2026-03-01",
                "morning_enabled": True,
                "evening_enabled": False,
            },
        )
        assert bad_resp.status_code == 422, (bad_wa, bad_resp.get_json())

    # 2. Invalid regular quantity rejected (negative, zero, empty, non-numeric)
    for bad_qty in ["0", "-1.5", "", "abc", None]:
        bad_q_resp = client.post(
            "/api/v1/customers",
            headers=admin_headers,
            json={
                "full_name": "Bad Qty Customer",
                "whatsapp_number": "9422222222",
                "address": "Street 2",
                "milk_type_id": str(cow_milk_type.id),
                "regular_milk_quantity_litres": bad_qty,
                "price_per_litre": "60.00",
                "service_start_date": "2026-03-01",
                "morning_enabled": True,
                "evening_enabled": False,
            },
        )
        assert bad_q_resp.status_code == 422, (bad_qty, bad_q_resp.get_json())

    # 3. Create customer with valid 10-digit WhatsApp and 1.5 L regular quantity
    create_resp = client.post(
        "/api/v1/customers",
        headers=admin_headers,
        json={
            "full_name": "Meena Iyer",
            "whatsapp_number": "9433333333",
            "address": "42 Temple Road",
            "area": "North",
            "milk_type_id": str(cow_milk_type.id),
            "regular_milk_quantity_litres": "1.5",
            "price_per_litre": "60.00",
            "service_start_date": "2026-03-01",
            "assigned_staff_id": str(staff.id),
            "morning_enabled": True,
            "evening_enabled": True,
        },
    )
    assert create_resp.status_code == 201, create_resp.get_json()
    created_cust = create_resp.get_json()["data"]["customer"]
    assert created_cust["regular_milk_quantity_litres"] == "1.500"
    assert created_cust["regular_milk_quantity_ml"] == 1500
    cid = created_cust["id"]

    # Record historical delivery (1.0 L) and generate historical March 2026 bill
    del_resp = client.post(
        "/api/v1/deliveries",
        headers=admin_headers,
        json={
            "customer_id": cid,
            "delivery_date": "2026-03-05",
            "session": "morning",
            "status": "delivered",
            "quantity_ml": 1000,
        },
    )
    assert del_resp.status_code == 201, del_resp.get_json()
    with app.app_context():
        cust_obj = db.session.get(Customer, cid)
        bill = generate_monthly_bill(cust_obj, 2026, 3, actor_user_id=admin_user.id, finalize=True)
        bill_id = bill.id
        bill_total_before = bill.milk_charges

    # 4. Update existing customer's regular quantity from 1.5 L -> 2.0 L
    patch_resp = client.patch(
        f"/api/v1/customers/{cid}",
        headers=admin_headers,
        json={"regular_milk_quantity_litres": "2.0"},
    )
    assert patch_resp.status_code == 200, patch_resp.get_json()
    assert patch_resp.get_json()["data"]["regular_milk_quantity_litres"] == "2.000"

    # Historical delivery & March 2026 bill must remain untouched
    with app.app_context():
        hist_del = db.session.scalar(
            sa.select(DailyConsumption).where(
                DailyConsumption.customer_id == cid,
                DailyConsumption.delivery_date == date(2026, 3, 5),
            )
        )
        assert hist_del.quantity_ml == 1000
        persisted_bill = db.session.get(MonthlyBill, bill_id)
        assert persisted_bill is not None
        assert persisted_bill.milk_charges == bill_total_before == Decimal("60.00")

    # 5. Existing legacy customer without regular quantity configured -> None + bulk configure
    unconfigured_cust, _ = make_customer(
        full_name="Legacy Unconfigured",
        whatsapp_number="9444444444",
        assigned_staff_id=staff.id,
        morning_enabled=True,
    )
    get_unconf = client.get(f"/api/v1/customers/{unconfigured_cust.id}", headers=admin_headers)
    assert get_unconf.status_code == 200
    assert get_unconf.get_json()["data"]["regular_milk_quantity_litres"] is None

    bulk_resp = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={
            "updates": [
                {
                    "customer_id": str(unconfigured_cust.id),
                    "regular_milk_quantity_litres": "0.75",
                }
            ]
        },
    )
    assert bulk_resp.status_code == 200, bulk_resp.get_json()
    assert bulk_resp.get_json()["data"]["customers"][0]["regular_milk_quantity_litres"] == "0.750"

    # Updated regular quantities appear immediately in staff available-customers/route
    staff_headers, _ = login_and_get_headers(client, "suresh_reg", staff_pw)
    add_r = client.post(
        "/api/v1/staff-portal/route/items",
        headers=staff_headers,
        json={"customer_id": cid},
    )
    assert add_r.status_code == 201
    assert add_r.get_json()["data"]["items"][0]["customer"]["regular_milk_quantity_litres"] == "2.000"


def test_staff_route_fast_morning_evening_entries_and_progress_isolation(
    app, client, cow_milk_type, make_staff, make_customer
):
    admin_headers, _ = login_and_get_headers(client, "test_admin", "AdminPass123!")
    staff_a, pw_a = make_staff(full_name="Ravi Fast", username="ravi_fast", phone="9455555551")
    staff_b, pw_b = make_staff(full_name="Other Fast", username="other_fast", phone="9455555552")

    # Customer 1: configured 1.5 L via Admin API
    c1_resp = client.post(
        "/api/v1/customers",
        headers=admin_headers,
        json={
            "full_name": "Regular Cust",
            "whatsapp_number": "9466666601",
            "address": "House 1",
            "milk_type_id": str(cow_milk_type.id),
            "regular_milk_quantity_litres": "1.5",
            "price_per_litre": "60.00",
            "service_start_date": "2026-03-01",
            "assigned_staff_id": str(staff_a.id),
            "morning_enabled": True,
            "evening_enabled": True,
        },
    )
    c1_id = c1_resp.get_json()["data"]["customer"]["id"]

    # Customer 2 & 3 & 4 for testing ADD (750ml, 1.25L) and NOT_TAKEN and missing regular qty
    c2_resp = client.post(
        "/api/v1/customers",
        headers=admin_headers,
        json={
            "full_name": "Add Preset Cust",
            "whatsapp_number": "9466666602",
            "address": "House 2",
            "milk_type_id": str(cow_milk_type.id),
            "regular_milk_quantity_litres": "1.0",
            "price_per_litre": "60.00",
            "service_start_date": "2026-03-01",
            "assigned_staff_id": str(staff_a.id),
            "morning_enabled": True,
            "evening_enabled": True,
        },
    )
    c2_id = c2_resp.get_json()["data"]["customer"]["id"]

    c3_resp = client.post(
        "/api/v1/customers",
        headers=admin_headers,
        json={
            "full_name": "Custom Add Cust",
            "whatsapp_number": "9466666603",
            "address": "House 3",
            "milk_type_id": str(cow_milk_type.id),
            "regular_milk_quantity_litres": "2.0",
            "price_per_litre": "60.00",
            "service_start_date": "2026-03-01",
            "assigned_staff_id": str(staff_a.id),
            "morning_enabled": True,
            "evening_enabled": True,
        },
    )
    c3_id = c3_resp.get_json()["data"]["customer"]["id"]

    c4_unconf, _ = make_customer(
        full_name="Unconfigured Cust",
        whatsapp_number="9466666604",
        price_per_litre="60.00",
        service_start_date=date(2026, 3, 1),
        morning_enabled=True,
        evening_enabled=True,
        assigned_staff_id=staff_a.id,
    )

    headers_a, _ = login_and_get_headers(client, "ravi_fast", pw_a)
    headers_b, _ = login_and_get_headers(client, "other_fast", pw_b)

    for cid in [c1_id, c2_id, c3_id, str(c4_unconf.id)]:
        assert (
            client.post(
                "/api/v1/staff-portal/route/items",
                headers=headers_a,
                json={"customer_id": cid},
            ).status_code
            == 201
        )

    target_date = "2026-03-10"

    # 1. REGULAR missing on c4_unconf returns 422 REGULAR_QUANTITY_NOT_CONFIGURED
    missing_reg_resp = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": str(c4_unconf.id),
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "REGULAR",
        },
    )
    assert missing_reg_resp.status_code == 422
    assert missing_reg_resp.get_json()["code"] == "REGULAR_QUANTITY_NOT_CONFIGURED"

    # 2. Morning REGULAR on c1 (1.5 L saved by Admin)
    r1 = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c1_id,
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "REGULAR",
        },
    )
    assert r1.status_code == 201, r1.get_json()
    d1 = r1.get_json()["data"]["delivery"]
    assert d1["entry_type"] == "REGULAR"
    assert d1["quantity_ml"] == 1500
    assert d1["amount"] == "90.00"

    # Duplicate save on same customer/date/session returns 409 DUPLICATE_DELIVERY
    dup_r1 = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c1_id,
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "REGULAR",
        },
    )
    assert dup_r1.status_code == 409
    assert dup_r1.get_json()["code"] == "DUPLICATE_DELIVERY"

    # 3. Morning ADD 750 ml (0.75 L) on c2 — must not alter c2's regular quantity (1.0 L)
    r2 = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c2_id,
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "ADD",
            "quantity_litres": "0.75",
        },
    )
    assert r2.status_code == 201, r2.get_json()
    assert r2.get_json()["data"]["delivery"]["quantity_ml"] == 750
    assert r2.get_json()["data"]["delivery"]["entry_type"] == "ADD"
    assert r2.get_json()["data"]["delivery"]["amount"] == "45.00"
    with app.app_context():
        assert db.session.get(Customer, c2_id).regular_milk_quantity_litres == Decimal("1.000")

    # 4. Morning ADD custom 1.25 L on c3 (and reject negative/invalid)
    neg_add = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c3_id,
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "ADD",
            "quantity_litres": "-0.5",
        },
    )
    assert neg_add.status_code == 422

    r3 = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c3_id,
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "ADD",
            "quantity_litres": "1.25",
        },
    )
    assert r3.status_code == 201, r3.get_json()
    assert r3.get_json()["data"]["delivery"]["quantity_ml"] == 1250
    assert r3.get_json()["data"]["delivery"]["amount"] == "75.00"

    # 5. Morning NOT_TAKEN on c4_unconf -> zero ml, zero charge
    r4 = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": str(c4_unconf.id),
            "delivery_date": target_date,
            "session": "morning",
            "entry_type": "NOT_TAKEN",
        },
    )
    assert r4.status_code == 201, r4.get_json()
    d4 = r4.get_json()["data"]["delivery"]
    assert d4["status"] == "not_taken"
    assert d4["entry_type"] == "NOT_TAKEN"
    assert d4["quantity_ml"] == 0
    assert d4["amount"] == "0.00"

    # 6. Morning is 4/4 (100%) while Evening remains 0/4 (0%) — strictly independent!
    route_data = r4.get_json()["data"]["route"]
    assert route_data["session_summary"]["morning"]["saved_count"] == 4
    assert route_data["session_summary"]["morning"]["pending_count"] == 0
    assert route_data["session_summary"]["morning"]["progress_percentage"] == 100.0
    assert route_data["session_summary"]["evening"]["saved_count"] == 0
    assert route_data["session_summary"]["evening"]["pending_count"] == 4
    assert route_data["session_summary"]["evening"]["progress_percentage"] == 0.0

    # Evening REGULAR entry works independently of Morning
    ev_resp = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_a,
        json={
            "customer_id": c1_id,
            "delivery_date": target_date,
            "session": "evening",
            "entry_type": "REGULAR",
        },
    )
    assert ev_resp.status_code == 201, ev_resp.get_json()
    ev_route = ev_resp.get_json()["data"]["route"]
    assert ev_route["session_summary"]["evening"]["saved_count"] == 1
    assert ev_route["session_summary"]["evening"]["pending_count"] == 3
    assert ev_route["session_summary"]["evening"]["progress_percentage"] == 25.0

    # 7. Staff B cannot access Staff A's customer or route delivery endpoint
    unauth = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=headers_b,
        json={
            "customer_id": c2_id,
            "delivery_date": target_date,
            "session": "evening",
            "entry_type": "REGULAR",
        },
    )
    assert unauth.status_code == 403


def test_bulk_regular_quantity_all_scenarios_and_atomic_rollback(
    app, client, make_staff, make_customer
):
    admin_headers, _ = login_and_get_headers(client, "test_admin", "AdminPass123!")
    staff, staff_pw = make_staff(full_name="Bulk Tester", username="bulk_tester", phone="9477777771")

    customers = []
    for idx in range(5):
        cust, _ = make_customer(
            full_name=f"Bulk Customer {idx + 1}",
            whatsapp_number=f"947777780{idx + 1}",
            assigned_staff_id=staff.id,
            morning_enabled=True,
        )
        customers.append(cust)

    c1, c2, c3, c4, c5 = customers

    # TEST 1: Single unconfigured customer -> 1.5 L
    r1 = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={"updates": [{"customer_id": str(c1.id), "regular_milk_quantity_litres": "1.500"}]},
    )
    assert r1.status_code == 200, r1.get_json()
    assert r1.get_json()["data"]["updated_count"] == 1

    # TEST 2 & 3: Multiple customers (0.5, 0.75, 1.0, 1.25, 2.5) + update c1 from 1.5 -> 2.0 + alias regular_quantity
    r2 = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={
            "updates": [
                {"customer_id": str(c1.id), "regular_milk_quantity_litres": "0.5"},
                {"customer_id": str(c2.id), "regular_milk_quantity_litres": "0.75"},
                {"customer_id": str(c3.id), "regular_milk_quantity_litres": "1.0"},
                {"customer_id": str(c4.id), "regular_milk_quantity_litres": "1.25"},
                {"customer_id": str(c5.id), "regular_quantity": 2.5},
            ]
        },
    )
    assert r2.status_code == 200, r2.get_json()
    assert r2.get_json()["data"]["updated_count"] == 5

    # Update c1 from 0.5 -> 2.0 without creating duplicates
    r3 = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={"updates": [{"customer_id": str(c1.id), "regular_milk_quantity_litres": "2.0"}]},
    )
    assert r3.status_code == 200
    with app.app_context():
        assert db.session.scalar(sa.select(sa.func.count(Customer.id))) == 5
        assert db.session.get(Customer, c1.id).regular_milk_quantity_litres == Decimal("2.000")
        assert db.session.get(Customer, c2.id).regular_milk_quantity_litres == Decimal("0.750")
        assert db.session.get(Customer, c3.id).regular_milk_quantity_litres == Decimal("1.000")
        assert db.session.get(Customer, c4.id).regular_milk_quantity_litres == Decimal("1.250")
        assert db.session.get(Customer, c5.id).regular_milk_quantity_litres == Decimal("2.500")

    # TEST 6 & 7: Staff route sees updated regular quantity and uses REGULAR automatically
    staff_headers, _ = login_and_get_headers(client, "bulk_tester", staff_pw)
    client.post("/api/v1/staff-portal/route/items", headers=staff_headers, json={"customer_id": str(c4.id)})
    del_resp = client.post(
        "/api/v1/staff-portal/route/deliveries",
        headers=staff_headers,
        json={"customer_id": str(c4.id), "delivery_date": "2026-03-11", "session": "morning", "entry_type": "REGULAR"},
    )
    assert del_resp.status_code == 201
    assert del_resp.get_json()["data"]["delivery"]["quantity_ml"] == 1250

    # TEST 9: Invalid customer IDs (business code CUST-0001, user_id instead of customer_id, random UUID, inactive customer)
    # Must atomically roll back c1 update if batch has one invalid item!
    for bad_id in ["CUST-0001", "not-a-uuid", str(c1.user_id), "00000000-0000-0000-0000-000000000000"]:
        bad_resp = client.patch(
            "/api/v1/customers/bulk-regular-quantity",
            headers=admin_headers,
            json={
                "updates": [
                    {"customer_id": str(c1.id), "regular_milk_quantity_litres": "9.0"},
                    {"customer_id": bad_id, "regular_milk_quantity_litres": "1.5"},
                ]
            },
        )
        assert bad_resp.status_code == 422, (bad_id, bad_resp.get_json())
    with app.app_context():
        # Verify c1 stayed 2.000 (atomic rollback prevented partial update!)
        assert db.session.get(Customer, c1.id).regular_milk_quantity_litres == Decimal("2.000")

    # Inactive customer rejected atomically too
    client.post(f"/api/v1/customers/{c2.id}/deactivate", headers=admin_headers)
    inact_resp = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={
            "updates": [
                {"customer_id": str(c1.id), "regular_milk_quantity_litres": "8.0"},
                {"customer_id": str(c2.id), "regular_milk_quantity_litres": "1.0"},
            ]
        },
    )
    assert inact_resp.status_code == 422
    with app.app_context():
        assert db.session.get(Customer, c1.id).regular_milk_quantity_litres == Decimal("2.000")

    # TEST 10: Duplicate customer_id in same batch rejected
    dup_resp = client.patch(
        "/api/v1/customers/bulk-regular-quantity",
        headers=admin_headers,
        json={
            "updates": [
                {"customer_id": str(c1.id), "regular_milk_quantity_litres": "3.0"},
                {"customer_id": str(c1.id), "regular_milk_quantity_litres": "4.0"},
            ]
        },
    )
    assert dup_resp.status_code == 422
    with app.app_context():
        assert db.session.get(Customer, c1.id).regular_milk_quantity_litres == Decimal("2.000")
