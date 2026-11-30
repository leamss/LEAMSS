"""Automated Test Suite for Product-wise Commission Configuration.

Verifies:
1. Admin configuration: Admin can configure separate commission amounts or percentages
   for Salesperson, Case Manager, Internal Partner, and External Partner for each product.
2. Differential rates for Internal vs External Partners.
3. Role-based commission visibility:
   - Admin sees all commission rates
   - Internal Partner sees only partner_internal
   - External Partner sees only partner_external
   - Salesperson sees only sales_user
4. Automatic calculation when product is sold:
   - Sale by Internal Partner uses Internal Partner product commission
   - Sale by External Partner uses External Partner product commission
   - Sale by Salesperson uses Salesperson product commission
5. Verified payment calculation & duplicate prevention:
   - Commissions calculated only from verified payments / eligible amounts
   - Duplicate sales commission generation calls are idempotent (no duplicate ledger entries)
6. Admin-only edit permissions: Non-admin users cannot edit product commission settings (403 Forbidden).
"""
import uuid
from decimal import Decimal
import pytest
from httpx import ASGITransport, AsyncClient

from server import app
from core.database import db, users_col, products_col, sales_col
from core.auth import create_access_token, get_password_hash
from core.commission_logic import entries_col


@pytest.fixture(autouse=True)
async def cleanup_test_data():
    """Cleanup test entities after run."""
    yield
    await products_col.delete_many({"id": {"$regex": "^test_pwc_prod_"}})
    await users_col.delete_many({"id": {"$regex": "^test_pwc_user_"}})
    await sales_col.delete_many({"id": {"$regex": "^test_pwc_sale_"}})
    await entries_col.delete_many({"user_id": {"$regex": "^test_pwc_user_"}})
    await db["vendor_categories"].delete_many({"key": {"$in": ["test_cat_temp"]}})


def _token_for(user: dict) -> str:
    return create_access_token(data={
        "sub": user["id"],
        "id": user["id"],
        "email": user["email"],
        "role": user.get("role", "sales_executive"),
        "rbac_role": user.get("rbac_role", "sales_executive"),
        "permissions": user.get("permissions", []),
        "user_type": user.get("user_type"),
        "partner_type": user.get("partner_type"),
        "is_internal": user.get("is_internal", False),
    })


@pytest.mark.asyncio
async def test_admin_product_wise_commission_full_flow():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # ── 1. Create Test Users ──
        admin_id = f"test_pwc_user_admin_{uuid.uuid4().hex[:6]}"
        admin_user = {
            "id": admin_id,
            "email": f"{admin_id}@leamss.com",
            "name": "PWC Admin",
            "role": "admin",
            "rbac_role": "admin",
            "password": get_password_hash("Admin@123"),
            "status": "active",
        }
        await users_col.insert_one(admin_user)
        admin_token = _token_for(admin_user)

        # Salesperson
        sales_id = f"test_pwc_user_sales_{uuid.uuid4().hex[:6]}"
        sales_user = {
            "id": sales_id,
            "email": f"{sales_id}@leamss.com",
            "name": "PWC Sales Rep",
            "role": "sales_executive",
            "rbac_role": "sales_executive",
            "password": get_password_hash("Sales@123"),
            "status": "active",
        }
        await users_col.insert_one(sales_user)
        sales_token = _token_for(sales_user)

        # Internal Partner
        internal_partner_id = f"test_pwc_user_int_partner_{uuid.uuid4().hex[:6]}"
        internal_partner_user = {
            "id": internal_partner_id,
            "email": f"{internal_partner_id}@leamss.com",
            "name": "PWC Internal Partner",
            "role": "partner",
            "rbac_role": "partner",
            "user_type": "internal",
            "partner_type": "internal",
            "is_internal": True,
            "password": get_password_hash("Partner@123"),
            "status": "active",
        }
        await users_col.insert_one(internal_partner_user)
        internal_partner_token = _token_for(internal_partner_user)

        # External Partner
        external_partner_id = f"test_pwc_user_ext_partner_{uuid.uuid4().hex[:6]}"
        external_partner_user = {
            "id": external_partner_id,
            "email": f"{external_partner_id}@leamss.com",
            "name": "PWC External Partner",
            "role": "partner",
            "rbac_role": "partner",
            "user_type": "external",
            "partner_type": "external",
            "is_internal": False,
            "password": get_password_hash("Partner@123"),
            "status": "active",
        }
        await users_col.insert_one(external_partner_user)
        external_partner_token = _token_for(external_partner_user)

        # Case Manager
        cm_id = f"test_pwc_user_cm_{uuid.uuid4().hex[:6]}"
        cm_user = {
            "id": cm_id,
            "email": f"{cm_id}@leamss.com",
            "name": "PWC Case Manager",
            "role": "case_manager",
            "rbac_role": "case_manager",
            "password": get_password_hash("Manager@123"),
            "status": "active",
        }
        await users_col.insert_one(cm_user)
        cm_token = _token_for(cm_user)

        # ── 2. Admin creates a Product with Cost Allocations for all 4 roles ──
        prod_id = f"test_pwc_prod_{uuid.uuid4().hex[:6]}"
        prod_payload = {
            "id": prod_id,
            "name": "Australia Skilled Migration Visa 189",
            "code": f"AU-189-{uuid.uuid4().hex[:4]}",
            "category": "skilled",
            "country": "Australia",
            "cost_structure": {
                "base_fee": 100000,
                "consultancy_fee": 100000,
                "total_cost": 100000,
            },
            "cost_allocations": [
                {
                    "vendor_category": "sales_commission",
                    "label": "Salesperson Commission",
                    "payment_type": "percentage",
                    "rate": 10.0,
                    "amount": 0,
                    "is_optional": False,
                },
                {
                    "vendor_category": "case_manager",
                    "label": "Case Manager Commission",
                    "payment_type": "flat",
                    "rate": 0,
                    "amount": 5000,
                    "is_optional": False,
                },
                {
                    "vendor_category": "internal_partner",
                    "label": "Internal Partner Commission",
                    "payment_type": "percentage",
                    "rate": 15.0,
                    "amount": 0,
                    "is_optional": False,
                },
                {
                    "vendor_category": "external_partner",
                    "label": "External Partner Commission",
                    "payment_type": "percentage",
                    "rate": 8.0,
                    "amount": 0,
                    "is_optional": False,
                },
            ],
            "is_active": True,
        }

        # Create Product as Admin
        r_create = await client.post(
            "/api/products",
            json=prod_payload,
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_create.status_code in (200, 201), f"Create product failed: {r_create.text}"
        prod_data = r_create.json()
        prod_id = prod_data["id"]

        # Verify commissions_v2 automatically synced in product
        created_prod = await products_col.find_one({"id": prod_id})
        assert created_prod is not None
        v2 = created_prod.get("commissions_v2", {})
        assert v2["salesperson"]["rate"] == 10.0
        assert v2["case_manager"]["flat_amount"] == 5000.0
        assert v2["partner_internal"]["rate"] == 15.0
        assert v2["partner_external"]["rate"] == 8.0

        # ── 3. Test Security: Non-Admin CANNOT update product commissions ──
        r_update_sales = await client.put(
            f"/api/products/{prod_id}",
            json={"name": "Hacked Australia Visa"},
            headers={"Authorization": f"Bearer {sales_token}"},
        )
        assert r_update_sales.status_code == 403, "Salesperson should not be able to edit product!"

        r_update_partner = await client.put(
            f"/api/products/{prod_id}",
            json={"name": "Hacked Australia Visa"},
            headers={"Authorization": f"Bearer {external_partner_token}"},
        )
        assert r_update_partner.status_code == 403, "Partner should not be able to edit product!"

        # ── 4. Verify Role-based Commission Visibility (GET /api/products/{id}/commissions) ──
        # Admin sees all 4
        r_comm_admin = await client.get(
            f"/api/products/{prod_id}/commissions",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_comm_admin.status_code == 200
        admin_comm_data = r_comm_admin.json()
        assert "commissions" in admin_comm_data
        assert admin_comm_data["commissions"]["sales_user"]["rate"] == 10.0
        assert admin_comm_data["commissions"]["partner_internal"]["rate"] == 15.0
        assert admin_comm_data["commissions"]["partner_external"]["rate"] == 8.0
        assert admin_comm_data["commissions"]["case_manager"]["flat_amount"] == 5000.0

        # Internal Partner sees ONLY partner_internal
        r_comm_int = await client.get(
            f"/api/products/{prod_id}/commissions",
            headers={"Authorization": f"Bearer {internal_partner_token}"},
        )
        assert r_comm_int.status_code == 200
        int_comm_data = r_comm_int.json()["commissions"]
        assert "partner_internal" in int_comm_data
        assert int_comm_data["partner_internal"]["rate"] == 15.0
        assert "sales_user" not in int_comm_data
        assert "partner_external" not in int_comm_data

        # External Partner sees ONLY partner_external
        r_comm_ext = await client.get(
            f"/api/products/{prod_id}/commissions",
            headers={"Authorization": f"Bearer {external_partner_token}"},
        )
        assert r_comm_ext.status_code == 200
        ext_comm_data = r_comm_ext.json()["commissions"]
        assert "partner_external" in ext_comm_data
        assert ext_comm_data["partner_external"]["rate"] == 8.0
        assert "sales_user" not in ext_comm_data
        assert "partner_internal" not in ext_comm_data

        # Salesperson sees ONLY sales_user
        r_comm_sales = await client.get(
            f"/api/products/{prod_id}/commissions",
            headers={"Authorization": f"Bearer {sales_token}"},
        )
        assert r_comm_sales.status_code == 200
        sales_comm_data = r_comm_sales.json()["commissions"]
        assert "sales_user" in sales_comm_data
        assert sales_comm_data["sales_user"]["rate"] == 10.0
        assert "partner_internal" not in sales_comm_data
        assert "partner_external" not in sales_comm_data

        # ── 5. Sale Creation & Automatic Commission Calculation ──
        # Case A: Sale by Internal Partner (15% commission)
        r_sale_int = await client.post(
            "/api/sales",
            data={
                "product_id": prod_id,
                "client_name": "Test Client Int",
                "client_email": "client_int@test.com",
                "client_mobile": "9876543210",
                "fee_amount": "100000.0",
                "amount_received": "100000.0",
                "bypass_pre_assessment": "true",
                "bypass_reason": "Direct Partner Sale",
            },
            headers={"Authorization": f"Bearer {internal_partner_token}"},
        )
        assert r_sale_int.status_code in (200, 201), f"Sale creation failed: {r_sale_int.text}"
        sale_int_id = r_sale_int.json()["id"]
        sale_int_doc = await sales_col.find_one({"id": sale_int_id})
        # 15% of 100000 = 15000
        assert sale_int_doc["commission_rate"] == 15.0
        assert sale_int_doc["commission_amount"] == 15000.0
        assert sale_int_doc["commission_source"] == "product_allocation_internal_partner"

        # Case B: Sale by External Partner (8% commission)
        r_sale_ext = await client.post(
            "/api/sales",
            data={
                "product_id": prod_id,
                "client_name": "Test Client Ext",
                "client_email": "client_ext@test.com",
                "client_mobile": "9876543211",
                "fee_amount": "100000.0",
                "amount_received": "100000.0",
                "bypass_pre_assessment": "true",
                "bypass_reason": "Direct Partner Sale",
            },
            headers={"Authorization": f"Bearer {external_partner_token}"},
        )
        assert r_sale_ext.status_code in (200, 201), f"Sale creation failed: {r_sale_ext.text}"
        sale_ext_id = r_sale_ext.json()["id"]
        sale_ext_doc = await sales_col.find_one({"id": sale_ext_id})
        # 8% of 100000 = 8000
        assert sale_ext_doc["commission_rate"] == 8.0
        assert sale_ext_doc["commission_amount"] == 8000.0
        assert sale_ext_doc["commission_source"] == "product_allocation_external_partner"

        # Case C: Sale by Sales Executive (10% commission)
        r_sale_rep = await client.post(
            "/api/sales",
            data={
                "product_id": prod_id,
                "client_name": "Test Client Sales",
                "client_email": "client_sales@test.com",
                "client_mobile": "9876543212",
                "fee_amount": "100000.0",
                "amount_received": "100000.0",
            },
            headers={"Authorization": f"Bearer {sales_token}"},
        )
        assert r_sale_rep.status_code in (200, 201), f"Sale creation failed: {r_sale_rep.text}"
        sale_rep_id = r_sale_rep.json()["id"]
        sale_rep_doc = await sales_col.find_one({"id": sale_rep_id})
        # 10% of 100000 = 10000
        assert sale_rep_doc["commission_rate"] == 10.0
        assert sale_rep_doc["commission_amount"] == 10000.0
        assert sale_rep_doc["commission_source"] == "product_allocation_sales_commission"

        # ── 6. Eligibility on Verified Payment vs Unverified Payment ──
        # Partial / Zero payment: sale created with amount_received = 0
        r_sale_unv = await client.post(
            "/api/sales",
            data={
                "product_id": prod_id,
                "client_name": "Test Client Unverified",
                "client_email": "client_unv@test.com",
                "client_mobile": "9876543213",
                "fee_amount": "100000.0",
                "amount_received": "0.0",
            },
            headers={"Authorization": f"Bearer {sales_token}"},
        )
        assert r_sale_unv.status_code in (200, 201), f"Sale creation failed: {r_sale_unv.text}"
        sale_unverified_id = r_sale_unv.json()["id"]
        sale_unv_doc = await sales_col.find_one({"id": sale_unverified_id})
        # Unreceived payment yields 0 commission initially
        assert sale_unv_doc["commission_amount"] == 0.0

        # Now record verified payment of 50,000 on this sale
        r_payment = await client.post(
            "/api/sales/record-payment",
            json={
                "sale_id": sale_unverified_id,
                "amount": 50000.0,
                "payment_method": "bank_transfer",
                "notes": "Verified initial installment",
            },
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert r_payment.status_code == 200
        sale_after_pay = await sales_col.find_one({"id": sale_unverified_id})
        assert sale_after_pay["amount_received"] == 50000.0
        # 10% of 50000 verified payment = 5000.0
        assert sale_after_pay["commission_amount"] == 5000.0

        # ── 7. Duplicate Prevention & Idempotency ──
        from core.commission_logic import apply_commission_for_direct_sale
        # Calling apply_commission_for_direct_sale for sale_rep_id
        entry1 = await apply_commission_for_direct_sale(sale_rep_doc)
        assert entry1 is not None

        # Calling it a second time for same sale must return same existing entry without creating duplicate
        entry2 = await apply_commission_for_direct_sale(sale_rep_doc)
        assert entry2 is not None
        assert entry1["id"] == entry2["id"]

        count_entries = await entries_col.count_documents({
            "source_type": "direct_sale",
            "source_id": entry1["source_id"],
        })
        assert count_entries == 1, "Duplicate commission entry created!"
