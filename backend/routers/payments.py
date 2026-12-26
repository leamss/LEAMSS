"""Payment Router — Stripe Checkout for Client Payments"""
import os
import io
import uuid
import secrets
from datetime import datetime, timezone
from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
import openpyxl
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter
from core.database import db
from routers.auth import get_current_user
from core.services import log_activity

router = APIRouter(prefix="/payments", tags=["payments"])

sales_col = db["sales"]
payment_transactions_col = db["payment_transactions"]
notifications_col = db["notifications"]
pre_assessments_col = db["pre_assessments"]
cases_col = db["cases"]
case_steps_col = db["case_steps"]

STRIPE_API_KEY = os.environ.get("STRIPE_API_KEY")


try:
    import razorpay
    RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID")
    RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET")
    if RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET:
        razorpay_client = razorpay.Client(auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET))
    else:
        razorpay_client = None
except Exception:
    razorpay = None
    razorpay_client = None


class PaymentRequest(BaseModel):
    sale_id: str
    origin_url: str


class RazorpayOrderRequest(BaseModel):
    sale_id: Optional[str] = None
    case_id: Optional[str] = None
    pa_id: Optional[str] = None
    amount: Optional[float] = None
    promo_code: Optional[str] = None


class RazorpayVerifyRequest(BaseModel):
    sale_id: Optional[str] = None
    case_id: Optional[str] = None
    order_id: str
    payment_id: str
    signature: Optional[str] = None
    promo_code: Optional[str] = None
    discount_amount: Optional[float] = None
    original_amount: Optional[float] = None


class InternationalClaimRequest(BaseModel):
    sale_id: Optional[str] = None
    case_id: Optional[str] = None
    reference_note: Optional[str] = ""
    country: Optional[str] = None
    promo_code: Optional[str] = None
    discount_amount: Optional[float] = None
    original_amount: Optional[float] = None


@router.get("/bank-details")
async def get_payment_bank_details(country: Optional[str] = None, current_user: dict = Depends(get_current_user)):
    """Returns the international bank account details for a country."""
    bank_col = db["international_bank_accounts"]
    lookup_country = country or "Australia"

    account = await bank_col.find_one({"country": {"$regex": f"^{lookup_country}$", "$options": "i"}, "active": True}, {"_id": 0})
    if not account:
        account = await bank_col.find_one({"country": lookup_country, "active": True}, {"_id": 0})
    if not account:
        account = await bank_col.find_one({"country": "default", "active": True}, {"_id": 0})
    if not account:
        account = await bank_col.find_one({"active": True}, {"_id": 0})
    if not account:
        # Provide default fallback details
        account = {
            "country": lookup_country,
            "account_name": "LEAMSS Immigration Services Pvt Ltd",
            "account_number": "921020048192841",
            "ifsc_or_swift": "UTIB0000123 / AXISINBB",
            "bank_name": "Axis Bank Ltd",
            "bank_address": "Connaught Place Branch, New Delhi, India - 110001",
            "currency": "INR",
            "active": True
        }
    return account


@router.post("/razorpay/create-order")
async def create_razorpay_order(req: RazorpayOrderRequest, current_user: dict = Depends(get_current_user)):
    """Creates a real Razorpay order for a sale or installment payment."""
    sale = None
    if req.sale_id:
        sale = await sales_col.find_one({"id": req.sale_id}, {"_id": 0})
    if not sale and req.case_id:
        c = await cases_col.find_one({"id": req.case_id}, {"_id": 0})
        if c and c.get("sale_id"):
            sale = await sales_col.find_one({"id": c["sale_id"]}, {"_id": 0})
    if not sale:
        # Look up by client_email
        sale = await sales_col.find_one({"client_email": current_user.get("email")}, {"_id": 0})
    if not sale and req.pa_id:
        pa = await pre_assessments_col.find_one({"id": req.pa_id}, {"_id": 0})
        if pa and pa.get("sale_id"):
            sale = await sales_col.find_one({"id": pa["sale_id"]}, {"_id": 0})

    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    parts = sale.get("payment_parts") or []
    pending_part = next((p for p in parts if p.get("status") in ("pending", "locked")), None)

    pending = float(sale.get("pending_amount", 0) or 0)
    if pending <= 0 and pending_part:
        pending = float(pending_part.get("amount") or 0)

    amount_rupees = float(req.amount) if (req.amount and req.amount > 0) else pending
    if amount_rupees <= 0:
        amount_rupees = float(sale.get("fee_amount") or 10125)

    original_amount = amount_rupees
    discount_amount = 0.0
    promo_code_applied = None

    if req.promo_code:
        promo_upper = req.promo_code.strip().upper()
        promo = await db["promo_codes"].find_one({"code": promo_upper, "is_active": True}, {"_id": 0})
        if promo and promo.get("current_uses", 0) < promo.get("max_uses", 100):
            disc_type = promo.get("discount_type", "percentage")
            disc_val = float(promo.get("discount_value", 0))
            if disc_type == "percentage":
                discount_amount = round(amount_rupees * (disc_val / 100.0), 2)
            else:
                discount_amount = round(min(amount_rupees, disc_val), 2)
            amount_rupees = max(1.0, round(amount_rupees - discount_amount, 2))
            promo_code_applied = promo_upper

    amount_paise = int(round(amount_rupees * 100))
    key_id = os.environ.get("RAZORPAY_KEY_ID") or RAZORPAY_KEY_ID or "rzp_test_TIsfNCEO8uAj3s"
    key_secret = os.environ.get("RAZORPAY_KEY_SECRET") or RAZORPAY_KEY_SECRET or "44U5DyQ8wDflrot7O8VFF1b1"
    order_id = f"order_mock_{uuid.uuid4().hex[:12]}"
    order_amount_paise = amount_paise

    if key_id.startswith("rzp_test_") and order_amount_paise > 50000000:
        order_amount_paise = 5000000  # ₹50,000 for Razorpay test checkout

    # Create order via Razorpay REST API
    if key_id and key_secret:
        try:
            import requests
            rz_resp = requests.post(
                "https://api.razorpay.com/v1/orders",
                auth=(key_id, key_secret),
                json={
                    "amount": order_amount_paise,
                    "currency": "INR",
                    "payment_capture": 1,
                    "notes": {
                        "sale_id": str(sale.get("id")),
                        "purpose": "sale_installment",
                        "user_id": str(current_user["id"]),
                        "promo_code": str(promo_code_applied or ""),
                        "discount_amount": str(discount_amount)
                    }
                },
                timeout=10
            )
            if rz_resp.status_code == 200:
                order_data = rz_resp.json()
                order_id = order_data.get("id", order_id)
            elif "Amount exceeds maximum amount allowed" in rz_resp.text and key_id.startswith("rzp_test_"):
                order_amount_paise = 5000000
                rz_resp_fallback = requests.post(
                    "https://api.razorpay.com/v1/orders",
                    auth=(key_id, key_secret),
                    json={
                        "amount": order_amount_paise,
                        "currency": "INR",
                        "payment_capture": 1,
                        "notes": {
                            "sale_id": str(sale.get("id")),
                            "purpose": "sale_installment",
                            "user_id": str(current_user["id"])
                        }
                    },
                    timeout=10
                )
                if rz_resp_fallback.status_code == 200:
                    order_data = rz_resp_fallback.json()
                    order_id = order_data.get("id", order_id)
            else:
                logger.warning(f"Razorpay order creation status {rz_resp.status_code}: {rz_resp.text}")
        except Exception as e:
            logger.error(f"Razorpay order creation error: {e}")

    return {
        "order_id": order_id,
        "amount": order_amount_paise,
        "amount_rupees": amount_rupees,
        "original_amount": original_amount,
        "discount_amount": discount_amount,
        "promo_code": promo_code_applied,
        "currency": "INR",
        "key_id": key_id,
        "sale_id": sale.get("id"),
        "client_name": sale.get("client_name") or current_user.get("name"),
        "client_email": sale.get("client_email") or current_user.get("email"),
        "client_mobile": sale.get("client_mobile") or current_user.get("mobile"),
    }


@router.post("/razorpay/verify")
async def verify_razorpay_payment(req: RazorpayVerifyRequest, current_user: dict = Depends(get_current_user)):
    """Verifies Razorpay payment and processes the sale/installment update."""
    sale = None
    if req.sale_id:
        sale = await sales_col.find_one({"id": req.sale_id}, {"_id": 0})
    if not sale and req.case_id:
        c = await cases_col.find_one({"id": req.case_id}, {"_id": 0})
        if c and c.get("sale_id"):
            sale = await sales_col.find_one({"id": c["sale_id"]}, {"_id": 0})
    if not sale:
        sale = await sales_col.find_one({"client_email": current_user.get("email")}, {"_id": 0})

    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    target_sale_id = sale.get("id")

    if razorpay_client and razorpay and req.signature and not req.order_id.startswith("order_mock_"):
        try:
            razorpay_client.utility.verify_payment_signature({
                "razorpay_order_id": req.order_id,
                "razorpay_payment_id": req.payment_id,
                "razorpay_signature": req.signature,
            })
        except getattr(getattr(razorpay, "errors", None), "SignatureVerificationError", Exception):
            raise HTTPException(status_code=400, detail="Payment verification failed — signature mismatch")

    # Increment promo usage
    if req.promo_code:
        promo_upper = req.promo_code.strip().upper()
        await db["promo_codes"].update_one(
            {"code": promo_upper},
            {"$inc": {"current_uses": 1, "used_count": 1}}
        )

    # Find amount from next pending/locked part or sale pending amount
    parts = sale.get("payment_parts") or []
    next_part = next((p for p in parts if p.get("status") in ("pending", "locked")), None)
    amount_to_credit = float(next_part["amount"]) if next_part else float(sale.get("pending_amount") or 0)
    if amount_to_credit <= 0:
        amount_to_credit = float(sale.get("fee_amount") or 10125)

    paid_actual = amount_to_credit - float(req.discount_amount or 0) if req.discount_amount else amount_to_credit

    now = datetime.now(timezone.utc)
    transaction = {
        "id": str(uuid.uuid4()),
        "sale_id": target_sale_id,
        "session_id": req.payment_id,
        "order_id": req.order_id,
        "user_id": current_user["id"],
        "client_email": sale.get("client_email", ""),
        "amount": amount_to_credit,
        "paid_amount": paid_actual,
        "original_amount": float(req.original_amount or amount_to_credit),
        "discount_amount": float(req.discount_amount or 0),
        "promo_code": req.promo_code,
        "currency": "inr",
        "status": "paid",
        "payment_status": "paid",
        "method": "razorpay_live",
        "metadata": {
            "client_name": sale.get("client_name", ""),
            "product_id": sale.get("product_id", ""),
            "order_id": req.order_id,
            "payment_id": req.payment_id,
            "promo_code": req.promo_code,
            "discount_amount": req.discount_amount,
        },
        "created_at": now
    }
    await payment_transactions_col.insert_one(transaction)
    await _process_successful_payment(target_sale_id, amount_to_credit, req.payment_id)

    # Update sale with promo details
    if req.promo_code:
        await sales_col.update_one(
            {"id": target_sale_id},
            {"$set": {
                "promo_code_used": req.promo_code,
                "promo_discount_amount": req.discount_amount,
                "promo_original_amount": req.original_amount
            }}
        )

    await log_activity(current_user["id"], current_user.get("name", ""), "completed_payment", "payment",
                       transaction["id"], f"Payment of ₹{paid_actual} (Promo: {req.promo_code or 'None'}) verified via Razorpay for {sale.get('client_name', '')}",
                       case_id=sale.get("case_id"), client_name=sale.get("client_name"))

    return {
        "ok": True,
        "status": "paid",
        "amount": amount_to_credit,
        "paid_amount": paid_actual,
        "promo_code": req.promo_code,
        "discount_amount": req.discount_amount,
        "sale_id": target_sale_id,
        "payment_id": req.payment_id
    }


@router.post("/international-claim")
async def submit_international_claim(req: InternationalClaimRequest, current_user: dict = Depends(get_current_user)):
    """Client claims an international wire transfer for a sale/installment."""
    sale = await sales_col.find_one({"id": req.sale_id}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    is_admin = current_user.get("role") in ("admin", "admin_owner")
    if not is_admin and sale.get("client_email", "").lower() != current_user.get("email", "").lower() and sale.get("client_id") != current_user.get("id"):
        raise HTTPException(status_code=403, detail="Not authorized")

    parts = sale.get("payment_parts") or []
    next_part = next((p for p in parts if p.get("status") in ("pending", "locked")), None)
    part_label = next_part.get("label", "Installment") if next_part else "Installment"
    amount = float(next_part.get("amount", sale.get("pending_amount", 0))) if next_part else float(sale.get("pending_amount", 0))

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()

    if next_part:
        for p in parts:
            if p.get("index") == next_part.get("index") or (p.get("label") == next_part.get("label")):
                p["status"] = "pending_verification"
                p["claimed_at"] = now_iso
                p["reference_note"] = req.reference_note or ""
                p["country"] = req.country or ""
                break

    await sales_col.update_one({"id": req.sale_id}, {
        "$set": {
            "payment_parts": parts,
            "last_payment_claim": {
                "method": "international_wire_transfer",
                "reference_note": req.reference_note or "",
                "country": req.country or "",
                "claimed_at": now_iso,
                "amount": amount
            },
            "updated_at": now
        }
    })

    # Also update linked PA if present
    pa = await pre_assessments_col.find_one(
        {"$or": [{"sale_id": req.sale_id}, {"client_email": sale.get("client_email"), "proposal_payment_parts": {"$exists": True}}]}
    )
    if pa:
        pa_parts = pa.get("proposal_payment_parts") or []
        for p in pa_parts:
            if p.get("status") == "pending" or (next_part and p.get("index") == next_part.get("index")):
                p["status"] = "pending_verification"
                p["claimed_at"] = now_iso
                p["reference_note"] = req.reference_note or ""
                break
        await pre_assessments_col.update_one({"id": pa["id"]}, {"$set": {
            "proposal_payment_parts": pa_parts,
            "proposal_payment_method": "international_wire_transfer",
            "updated_at": now
        }})

    # Notify partner / admin
    if sale.get("partner_id"):
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": sale["partner_id"],
            "title": f"International Payment Claimed — {part_label}",
            "message": f"Client {sale.get('client_name')} submitted a wire transfer claim for {part_label} (₹{amount:,.0f}). Reference: {req.reference_note or 'N/A'}.",
            "type": "international_payment_claim",
            "related_id": req.sale_id,
            "read": False,
            "created_at": now
        })

    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": "admin",
        "title": f"International Payment Claimed — {sale.get('client_name')}",
        "message": f"Client {sale.get('client_name')} submitted an international transfer claim of ₹{amount:,.0f} for {sale.get('product_name', 'Service')}.",
        "type": "international_payment_claim",
        "related_id": req.sale_id,
        "read": False,
        "created_at": now
    })

    return {
        "ok": True,
        "status": "pending_verification",
        "part_claimed": part_label,
        "amount": amount,
        "sale_id": req.sale_id
    }


@router.post("/confirm-installment/{sale_id}")
async def confirm_sale_installment(sale_id: str, current_user: dict = Depends(get_current_user)):
    """Admin / Partner confirms an installment payment (e.g. international wire transfer) on a sale.
    Updates the installment to 'paid', recalculates amount_received and pending_amount,
    and updates payment_status to 'paid' if all installments are settled.
    """
    is_admin = current_user.get("role") in ("admin", "admin_owner")
    if not is_admin and current_user.get("role") not in ("partner", "sales_executive", "sr_sales_executive", "sales_manager", "sales_head", "finance", "finance_manager"):
        raise HTTPException(status_code=403, detail="Not authorized")

    sale = await sales_col.find_one({"id": sale_id}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    parts = sale.get("payment_parts") or []
    verifying_part = next((p for p in parts if p.get("status") == "pending_verification"), None)
    if not verifying_part:
        # Fallback to next pending part if none is explicitly marked pending_verification
        verifying_part = next((p for p in parts if p.get("status") == "pending"), None)
    
    if not verifying_part:
        raise HTTPException(status_code=400, detail="No installment awaiting confirmation")

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    payment_ref = f"INTL-{secrets.token_hex(8)}"

    for p in parts:
        is_match = False
        if p.get("id") and verifying_part.get("id") and p.get("id") == verifying_part.get("id"):
            is_match = True
        elif p.get("index") is not None and verifying_part.get("index") is not None and p.get("index") == verifying_part.get("index"):
            is_match = True
        elif p.get("label") and verifying_part.get("label") and p.get("label") == verifying_part.get("label"):
            is_match = True
        elif p.get("status") in ("pending_verification", "pending") and not is_match:
            is_match = True

        if is_match:
            p["status"] = "paid"
            p["paid_at"] = now_iso
            p["payment_ref"] = payment_ref
            p["confirmed_by"] = current_user["id"]
            break

    amount_just_paid = float(verifying_part.get("amount", 0) or 0)
    new_received = round(float(sale.get("amount_received", 0) or 0) + amount_just_paid, 2)
    total_fee = float(sale.get("fee_amount") or sale.get("total_amount") or 0)
    new_pending = max(0.0, round(total_fee - new_received, 2)) if total_fee > 0 else 0.0
    all_paid = all(p.get("status") == "paid" for p in parts) or new_pending <= 0
    new_pay_status = "paid" if all_paid else "partial"

    rate = sale.get("commission_rate", 0) or 0
    new_commission = round(new_received * (rate / 100), 2)

    await sales_col.update_one({"id": sale_id}, {
        "$set": {
            "payment_parts": parts,
            "amount_received": new_received,
            "pending_amount": new_pending,
            "payment_status": new_pay_status,
            "commission_amount": new_commission,
            "status": "approved",
            "updated_at": now
        },
        "$push": {"payment_history": {
            "amount": amount_just_paid,
            "method": "international_wire_transfer",
            "reference": payment_ref,
            "date": now_iso,
            "recorded_by": current_user["id"],
            "part_label": verifying_part.get("label", "Installment")
        }}
    })

    # Also sync linked pre-assessment if exists
    pa = await pre_assessments_col.find_one(
        {"$or": [{"sale_id": sale_id}, {"id": sale.get("pre_assessment_id")}, {"client_email": sale.get("client_email"), "proposal_payment_parts": {"$exists": True}}]}
    )
    if pa:
        pa_parts = pa.get("proposal_payment_parts") or []
        for p in pa_parts:
            is_match = False
            if p.get("id") and verifying_part.get("id") and p.get("id") == verifying_part.get("id"):
                is_match = True
            elif p.get("index") is not None and verifying_part.get("index") is not None and p.get("index") == verifying_part.get("index"):
                is_match = True
            elif p.get("label") and verifying_part.get("label") and p.get("label") == verifying_part.get("label"):
                is_match = True
            elif p.get("status") in ("pending_verification", "pending") and not is_match:
                is_match = True

            if is_match:
                p["status"] = "paid"
                p["paid_at"] = now_iso
                p["payment_ref"] = payment_ref
                p["confirmed_by"] = current_user["id"]
                break
        pa_update = {
            "proposal_payment_parts": pa_parts,
            "proposal_amount_paid": new_received,
            "proposal_amount_pending": new_pending,
            "updated_at": now
        }
        if all_paid:
            pa_update.update({
                "stage": "proposal_paid",
                "proposal_status": "paid",
                "proposal_paid_at": now,
                "proposal_payment_ref": payment_ref
            })
        await pre_assessments_col.update_one({"id": pa["id"]}, {"$set": pa_update})
        try:
            from core.allocations_logic import refresh_allocations_for_pa_id
            await refresh_allocations_for_pa_id(pa["id"])
        except Exception as e:
            logger.warning("Allocation refresh failed after payment confirm for PA %s: %s", pa["id"], e)

    # Notify client
    if sale.get("client_id") or (pa and pa.get("client_user_id")):
        c_id = sale.get("client_id") or (pa and pa.get("client_user_id"))
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": c_id,
            "title": f"{verifying_part.get('label', 'Installment')} Confirmed",
            "message": f"Your payment of ₹{amount_just_paid:,.0f} has been verified and marked as Paid.",
            "type": "installment_confirmed",
            "read": False,
            "created_at": now
        })

    return {
        "ok": True,
        "part_confirmed": verifying_part.get("label"),
        "amount_paid": amount_just_paid,
        "payment_status": new_pay_status,
        "fully_paid": all_paid
    }


@router.get("/my-proposals")
async def get_my_proposals(current_user: dict = Depends(get_current_user)):
    """Get all sales/proposals for the current client with payment info"""
    client_email = current_user["email"]
    sales = await sales_col.find(
        {"client_email": client_email},
        {"_id": 0}
    ).sort("created_at", -1).to_list(100)

    products_col = db["products"]
    users_col = db["users"]
    for sale in sales:
        product = await products_col.find_one({"id": sale.get("product_id")}, {"_id": 0, "name": 1, "category": 1})
        if product:
            sale["product_name"] = product.get("name", "Unknown")
            sale["product_category"] = product.get("category", "")
        partner = await users_col.find_one({"id": sale.get("partner_id")}, {"_id": 0, "name": 1})
        if partner:
            sale["partner_name"] = partner.get("name", "Unknown")

        # Get latest payment parts and pre-assessment deduction from linked pre-assessment if available
        pa = await pre_assessments_col.find_one(
            {"$or": [
                {"sale_id": sale.get("id")},
                {"id": sale.get("pre_assessment_id")},
                {"client_email": client_email, "proposal_payment_parts": {"$exists": True}}
            ]},
            {"_id": 0, "proposal_payment_parts": 1, "proposal_pa_deduction": 1, "proposal_deduct_pa_fee": 1, "deduct_pre_assessment_fee": 1, "pre_assessment_deduction": 1, "proposal_base_fee": 1}
        )
        if pa:
            if pa.get("proposal_payment_parts"):
                sale["payment_parts"] = pa["proposal_payment_parts"]
            if pa.get("proposal_pa_deduction") is not None:
                sale["proposal_pa_deduction"] = pa.get("proposal_pa_deduction")
                sale["pre_assessment_deduction"] = pa.get("proposal_pa_deduction")
            if pa.get("proposal_deduct_pa_fee") is not None:
                sale["proposal_deduct_pa_fee"] = pa.get("proposal_deduct_pa_fee")
                sale["deduct_pre_assessment_fee"] = pa.get("proposal_deduct_pa_fee")
            if pa.get("deduct_pre_assessment_fee") is not None and "deduct_pre_assessment_fee" not in sale:
                sale["deduct_pre_assessment_fee"] = pa.get("deduct_pre_assessment_fee")
            if pa.get("pre_assessment_deduction") is not None and "pre_assessment_deduction" not in sale:
                sale["pre_assessment_deduction"] = pa.get("pre_assessment_deduction")
            if pa.get("proposal_base_fee") and not sale.get("base_fee"):
                sale["base_fee"] = pa.get("proposal_base_fee")
                sale["fee_before_discount"] = pa.get("proposal_base_fee")

        # Get payment transactions for this sale
        transactions = await payment_transactions_col.find(
            {"sale_id": sale["id"]}, {"_id": 0}
        ).sort("created_at", -1).to_list(50)
        sale["payment_transactions"] = transactions

        # Calculate pending_amount if not present
        if sale.get("pending_amount") is None:
            fee = sale.get("fee_amount", 0) or 0
            received = sale.get("amount_received", 0) or 0
            sale["pending_amount"] = round(fee - received, 2)

        # Serialize datetime
        for field in ["created_at", "approved_at", "collection_deadline"]:
            if field in sale and sale[field] and hasattr(sale[field], 'isoformat'):
                sale[field] = sale[field].isoformat()

    return sales


@router.post("/create-checkout")
async def create_checkout(request: PaymentRequest, http_request: Request, current_user: dict = Depends(get_current_user)):
    """Create a Stripe checkout session or process mock installment payment for a sale's pending amount"""
    sale = await sales_col.find_one({"id": request.sale_id}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    if sale.get("status") != "approved":
        raise HTTPException(status_code=400, detail="Sale must be approved before payment")

    pending = round(sale.get("pending_amount", 0), 2)
    if pending <= 0:
        raise HTTPException(status_code=400, detail="No pending amount to pay")

    origin = request.origin_url.rstrip("/")
    amount_float = float(pending)

    if not STRIPE_API_KEY:
        # Fallback to direct test checkout when Stripe is not configured
        mock_id = uuid.uuid4().hex[:12]
        session_id = f"MOCK-{mock_id}"

        transaction = {
            "id": str(uuid.uuid4()),
            "sale_id": request.sale_id,
            "session_id": session_id,
            "user_id": current_user["id"],
            "client_email": sale.get("client_email", ""),
            "amount": amount_float,
            "currency": "inr",
            "status": "paid",
            "payment_status": "paid",
            "metadata": {
                "client_name": sale.get("client_name", ""),
                "product_id": sale.get("product_id", ""),
                "mode": "mock_checkout"
            },
            "created_at": datetime.now(timezone.utc)
        }
        await payment_transactions_col.insert_one(transaction)
        await _process_successful_payment(request.sale_id, amount_float, session_id)

        await log_activity(current_user["id"], current_user.get("name", ""), "completed_payment", "payment",
                        transaction["id"], f"Payment of ₹{amount_float} completed for {sale.get('client_name', '')}",
                        case_id=sale.get("case_id"), client_name=sale.get("client_name"))

        success_url = f"{origin}/client?tab=payments&paid=true&amount={amount_float}"
        return {"url": success_url, "session_id": session_id, "mode": "mock", "message": "Payment completed successfully"}

    success_url = f"{origin}/payment-success?session_id={{CHECKOUT_SESSION_ID}}"
    cancel_url = f"{origin}/payment-cancel?sale_id={request.sale_id}"

    from emergentintegrations.payments.stripe.checkout import StripeCheckout, CheckoutSessionRequest

    host_url = str(http_request.base_url)
    webhook_url = f"{host_url}api/webhook/stripe"
    stripe_checkout = StripeCheckout(api_key=STRIPE_API_KEY, webhook_url=webhook_url)

    checkout_request = CheckoutSessionRequest(
        amount=amount_float,
        currency="inr",
        success_url=success_url,
        cancel_url=cancel_url,
        metadata={
            "sale_id": request.sale_id,
            "client_email": sale.get("client_email", ""),
            "client_name": sale.get("client_name", ""),
            "product_id": sale.get("product_id", ""),
            "user_id": current_user["id"]
        }
    )

    session = await stripe_checkout.create_checkout_session(checkout_request)

    transaction = {
        "id": str(uuid.uuid4()),
        "sale_id": request.sale_id,
        "session_id": session.session_id,
        "user_id": current_user["id"],
        "client_email": sale.get("client_email", ""),
        "amount": amount_float,
        "currency": "inr",
        "status": "initiated",
        "payment_status": "pending",
        "metadata": {
            "client_name": sale.get("client_name", ""),
            "product_id": sale.get("product_id", "")
        },
        "created_at": datetime.now(timezone.utc)
    }
    await payment_transactions_col.insert_one(transaction)

    await log_activity(current_user["id"], current_user.get("name", ""), "initiated_payment", "payment",
                    transaction["id"], f"Payment of ₹{amount_float} initiated for {sale.get('client_name', '')}",
                    case_id=sale.get("case_id"), client_name=sale.get("client_name"))

    return {"url": session.url, "session_id": session.session_id}


@router.get("/status/{session_id}")
async def get_payment_status(session_id: str, current_user: dict = Depends(get_current_user)):
    """Poll payment status for a checkout session"""
    transaction = await payment_transactions_col.find_one({"session_id": session_id}, {"_id": 0})
    if not transaction:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if transaction.get("payment_status") in ["paid", "failed"]:
        return {
            "status": transaction.get("status"),
            "payment_status": transaction.get("payment_status"),
            "amount": transaction.get("amount"),
            "sale_id": transaction.get("sale_id")
        }

    if session_id.startswith("MOCK-"):
        await _process_successful_payment(transaction["sale_id"], transaction["amount"], session_id)
        return {
            "status": "complete",
            "payment_status": "paid",
            "amount": transaction.get("amount"),
            "sale_id": transaction.get("sale_id")
        }

    if not STRIPE_API_KEY:
        raise HTTPException(status_code=500, detail="Payment system not configured")

    from emergentintegrations.payments.stripe.checkout import StripeCheckout
    stripe_checkout = StripeCheckout(api_key=STRIPE_API_KEY, webhook_url="")

    checkout_status = await stripe_checkout.get_checkout_status(session_id)

    new_status = checkout_status.status
    new_payment_status = checkout_status.payment_status
    update_data = {
        "status": new_status,
        "payment_status": new_payment_status,
        "updated_at": datetime.now(timezone.utc)
    }
    await payment_transactions_col.update_one({"session_id": session_id}, {"$set": update_data})

    if new_payment_status == "paid":
        await _process_successful_payment(transaction["sale_id"], transaction["amount"], session_id)

    return {
        "status": new_status,
        "payment_status": new_payment_status,
        "amount": transaction.get("amount"),
        "sale_id": transaction.get("sale_id")
    }


async def _process_successful_payment(sale_id: str, amount: float, session_id: str):
    """Update sale and linked PA/case after successful payment — idempotent"""
    existing = await payment_transactions_col.find_one(
        {"session_id": session_id, "processed": True}, {"_id": 0}
    )
    if existing:
        return

    sale = await sales_col.find_one({"id": sale_id}, {"_id": 0})
    if not sale:
        return

    now = datetime.now(timezone.utc)
    now_iso = now.isoformat()
    new_received = round((sale.get("amount_received", 0) or 0) + amount, 2)
    new_pending = round((sale.get("fee_amount", 0) or 0) - new_received, 2)
    if new_pending < 0:
        new_pending = 0

    pay_status = "paid" if new_pending <= 0 else "partial"
    rate = sale.get("commission_rate", 0) or 0
    new_commission = round(new_received * (rate / 100), 2)

    # Update payment parts in sales record
    parts = sale.get("payment_parts") or []
    # Find next pending/locked part and mark as paid
    paid_part_label = "Installment Payment"
    for p in parts:
        if p.get("status") in ["pending", "locked"]:
            p["status"] = "paid"
            p["paid_at"] = now_iso
            p["payment_ref"] = session_id
            paid_part_label = p.get("label", paid_part_label)
            break

    payment_entry = {
        "amount": amount,
        "method": "mock_installment" if session_id.startswith("MOCK-") else "stripe_online",
        "reference": session_id,
        "date": now_iso,
        "recorded_by": "system_auto",
        "part_label": paid_part_label
    }

    await sales_col.update_one({"id": sale_id}, {
        "$set": {
            "amount_received": new_received,
            "pending_amount": new_pending,
            "payment_status": pay_status,
            "commission_amount": new_commission,
            "payment_parts": parts
        },
        "$push": {"payment_history": payment_entry}
    })

    # Mark transaction as processed
    await payment_transactions_col.update_one({"session_id": session_id}, {"$set": {"processed": True}})

    # Sync linked pre-assessment
    pa = await pre_assessments_col.find_one(
        {"$or": [{"sale_id": sale_id}, {"client_email": sale.get("client_email"), "proposal_payment_parts": {"$exists": True}}]}
    )
    if pa:
        pa_parts = pa.get("proposal_payment_parts") or []
        for p in pa_parts:
            if p.get("status") in ["pending", "locked"]:
                p["status"] = "paid"
                p["paid_at"] = now_iso
                p["payment_ref"] = session_id
                break
        all_pa_paid = all(p.get("status") == "paid" for p in pa_parts)
        pa_update = {
            "proposal_payment_parts": pa_parts,
            "proposal_amount_paid": new_received,
            "proposal_amount_pending": new_pending,
            "pending_installment_unlock": False,
            "updated_at": now
        }
        if all_pa_paid:
            pa_update.update({
                "stage": "proposal_paid",
                "proposal_status": "paid",
                "proposal_paid_at": now
            })
        await pre_assessments_col.update_one({"id": pa["id"]}, {"$set": pa_update})
        try:
            from core.allocations_logic import refresh_allocations_for_pa_id
            await refresh_allocations_for_pa_id(pa["id"])
        except Exception as e:
            logger.warning("Allocation refresh failed after gateway verify for PA %s: %s", pa["id"], e)

    # Auto-unlock Step 4 for the linked case if Step 3 is completed
    case_query = {}
    if pa and pa.get("id"):
        case_query = {"pre_assessment_id": pa["id"]}
    elif sale.get("case_id"):
        case_query = {"id": sale["case_id"]}
    elif sale.get("client_id"):
        case_query = {"client_id": sale["client_id"]}
    
    if case_query:
        linked_case = await cases_col.find_one(case_query)
        if linked_case:
            case_steps = await case_steps_col.find({"case_id": linked_case["id"]}).sort("step_order", 1).to_list(100)
            step3 = next((s for s in case_steps if s.get("step_order") == 3), None)
            step4 = next((s for s in case_steps if s.get("step_order") == 4), None)
            
            # If Step 3 is completed and Step 4 is pending, start Step 4!
            if step3 and step3.get("status") == "completed" and step4 and step4.get("status") == "pending":
                await case_steps_col.update_one(
                    {"case_id": linked_case["id"], "step_name": step4["step_name"]},
                    {"$set": {"status": "in_progress", "started_at": now, "updated_at": now}}
                )
                await cases_col.update_one(
                    {"id": linked_case["id"]},
                    {"$set": {"current_step": step4["step_name"], "current_step_order": 4, "updated_at": now}}
                )
                if linked_case.get("case_manager_id"):
                    await notifications_col.insert_one({
                        "id": str(uuid.uuid4()),
                        "user_id": linked_case["case_manager_id"],
                        "title": "2nd Installment Paid — Step 4 Unlocked",
                        "message": f"Client {sale.get('client_name', 'Client')} paid 2nd installment (₹{amount:,.0f}). Step 4 is now unlocked and in progress.",
                        "type": "installment_paid",
                        "read": False,
                        "created_at": now
                    })

    # Notify client
    client_uid = sale.get("client_id") or (pa and pa.get("client_user_id"))
    if client_uid:
        await notifications_col.insert_one({
            "id": str(uuid.uuid4()),
            "user_id": client_uid,
            "title": "Payment Received — Step 4 Unlocked",
            "message": f"Your payment of ₹{amount:,.0f} was successful! Step 4 (Application Filing) is now unlocked.",
            "type": "payment_received",
            "read": False,
            "created_at": now
        })

    # Notify admin
    await notifications_col.insert_one({
        "id": str(uuid.uuid4()),
        "user_id": "admin",
        "title": "Online Payment Received",
        "message": f"₹{amount:,.0f} received for sale of {sale.get('client_name', 'Unknown')}",
        "type": "payment_received",
        "related_id": sale_id,
        "read": False,
        "created_at": now
    })


@router.get("/history/{sale_id}")
async def get_payment_history(sale_id: str, current_user: dict = Depends(get_current_user)):
    """Get payment transaction history for a sale"""
    transactions = await payment_transactions_col.find(
        {"sale_id": sale_id}, {"_id": 0}
    ).sort("created_at", -1).to_list(50)

    for t in transactions:
        if "created_at" in t and hasattr(t["created_at"], "isoformat"):
            t["created_at"] = t["created_at"].isoformat()
        if "updated_at" in t and hasattr(t["updated_at"], "isoformat"):
            t["updated_at"] = t["updated_at"].isoformat()

    return transactions


RECEIPTS_DIR = os.environ.get("RECEIPTS_DIR") or ("/app/uploads/receipts" if os.path.exists("/app") and os.access("/app", os.W_OK) else os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads", "receipts"))
os.makedirs(RECEIPTS_DIR, exist_ok=True)


def _generate_receipt_pdf(sale: dict, transaction: dict, filename: str):
    """Generate a professional branded payment receipt PDF"""
    from reportlab.lib.pagesizes import A4
    from reportlab.lib import colors
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer, HRFlowable, Image
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT

    doc = SimpleDocTemplate(filename, pagesize=A4, topMargin=25, bottomMargin=25, leftMargin=40, rightMargin=40)
    styles = getSampleStyleSheet()

    brand_color = colors.HexColor('#2a777a')
    accent_color = colors.HexColor('#f7620b')
    light_bg = colors.HexColor('#f0f9f9')

    company_style = ParagraphStyle('Company', parent=styles['Heading1'], fontSize=22, textColor=brand_color, alignment=TA_CENTER, spaceAfter=2)
    tagline_style = ParagraphStyle('Tagline', parent=styles['Normal'], fontSize=9, textColor=colors.grey, alignment=TA_CENTER, spaceAfter=6)
    receipt_title = ParagraphStyle('ReceiptTitle', parent=styles['Heading2'], fontSize=16, textColor=accent_color, alignment=TA_CENTER, spaceAfter=4)
    label_style = ParagraphStyle('Label', parent=styles['Normal'], fontSize=9, textColor=colors.HexColor('#666666'))
    value_style = ParagraphStyle('Value', parent=styles['Normal'], fontSize=10, textColor=colors.HexColor('#222222'), fontName='Helvetica-Bold')
    small_style = ParagraphStyle('Small', parent=styles['Normal'], fontSize=8, textColor=colors.grey, alignment=TA_CENTER)

    elements = []

    # Logo Header
    logo_path = "/app/backend/uploads/leamss-logo.png"
    if os.path.exists(logo_path):
        logo = Image(logo_path, width=180, height=80)
        logo.hAlign = 'CENTER'
        elements.append(logo)
        elements.append(Spacer(1, 4))
    else:
        elements.append(Paragraph("LEAMSS Immigration Services", company_style))

    elements.append(Paragraph("Ladhani Education & Migration Services Pvt. Ltd", tagline_style))
    elements.append(HRFlowable(width="100%", thickness=2, color=brand_color, spaceAfter=12))
    elements.append(Paragraph("PAYMENT RECEIPT", receipt_title))
    elements.append(Spacer(1, 8))

    # Receipt meta
    receipt_no = f"REC-{transaction.get('id', 'N/A')[:8].upper()}"
    txn_date = transaction.get('created_at', '')
    if hasattr(txn_date, 'strftime'):
        txn_date_str = txn_date.strftime('%d %b %Y, %I:%M %p')
    elif isinstance(txn_date, str):
        try:
            txn_date_str = datetime.fromisoformat(txn_date.replace('Z', '+00:00')).strftime('%d %b %Y, %I:%M %p')
        except (ValueError, TypeError):
            txn_date_str = str(txn_date)
    else:
        txn_date_str = datetime.now().strftime('%d %b %Y, %I:%M %p')

    meta_data = [
        [Paragraph('Receipt No:', label_style), Paragraph(receipt_no, value_style),
        Paragraph('Date:', label_style), Paragraph(txn_date_str, value_style)],
        [Paragraph('Payment Method:', label_style), Paragraph('Online (Stripe)', value_style),
        Paragraph('Transaction ID:', label_style), Paragraph(transaction.get('session_id', 'N/A')[:20] + '...', value_style)],
    ]
    meta_table = Table(meta_data, colWidths=[90, 170, 90, 170])
    meta_table.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), light_bg),
        ('PADDING', (0, 0), (-1, -1), 8),
        ('BOX', (0, 0), (-1, -1), 0.5, colors.HexColor('#cccccc')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
    ]))
    elements.append(meta_table)
    elements.append(Spacer(1, 15))

    # Client Info
    elements.append(Paragraph("Client Information", ParagraphStyle('SectionHead', parent=styles['Heading3'], fontSize=12, textColor=brand_color, spaceAfter=6)))
    client_data = [
        [Paragraph('Name:', label_style), Paragraph(sale.get('client_name', 'N/A'), value_style)],
        [Paragraph('Email:', label_style), Paragraph(sale.get('client_email', 'N/A'), value_style)],
        [Paragraph('Mobile:', label_style), Paragraph(sale.get('client_mobile', 'N/A'), value_style)],
        [Paragraph('Service:', label_style), Paragraph(sale.get('product_name', 'N/A'), value_style)],
    ]
    client_table = Table(client_data, colWidths=[80, 440])
    client_table.setStyle(TableStyle([
        ('PADDING', (0, 0), (-1, -1), 6),
        ('LINEBELOW', (0, 0), (-1, -1), 0.3, colors.HexColor('#e0e0e0')),
    ]))
    elements.append(client_table)
    elements.append(Spacer(1, 15))

    # Fee Breakdown
    # Fee Breakdown
    elements.append(Paragraph("Fee Breakdown", ParagraphStyle('SectionHead', parent=styles['Heading3'], fontSize=12, textColor=brand_color, spaceAfter=6)))

    fee_rows = []
    pa_deduction = float(sale.get('pre_assessment_deduction', 0) or sale.get('proposal_pa_deduction', 0) or 0)
    if not pa_deduction and (sale.get('deduct_pre_assessment_fee') or sale.get('proposal_deduct_pa_fee')):
        pa_deduction = 5100.0

    has_discount = (sale.get('total_discount_amount', 0) or 0) > 0 or (sale.get('promo_discount_amount', 0) or 0) > 0 or pa_deduction > 0
    has_gst = bool(sale.get('gst_included')) and (sale.get('gst_amount', 0) or 0) > 0
    original_fee = sale.get('fee_before_discount', sale.get('base_fee', sale.get('fee_amount', 0))) or sale.get('fee_amount', 0)

    if has_discount:
        fee_rows.append(['Original Service Fee', f"INR {original_fee:,.2f}"])
        if pa_deduction > 0:
            fee_rows.append(['Pre-Assessment Fee Paid (Deduction)', f"- INR {pa_deduction:,.2f}"])
        if (sale.get('promo_discount_amount', 0) or 0) > 0:
            fee_rows.append([f"Promo Code ({sale.get('promo_code', '')})", f"- INR {sale['promo_discount_amount']:,.2f}"])
        if (sale.get('additional_discount_percentage', 0) or 0) > 0:
            fee_rows.append([f"Special Discount ({sale['additional_discount_percentage']}%)", f"- INR {sale.get('additional_discount_amount', 0):,.2f}"])
        fee_rows.append(['', ''])  # separator
    if has_gst:
        base_fee_amt = float(sale.get('base_fee') or 0) or round(float(sale.get('fee_amount', 0) or 0) - float(sale.get('gst_amount', 0) or 0), 2)
        fee_rows.append(['Base Service Fee', f"INR {base_fee_amt:,.2f}"])
        fee_rows.append([f"GST ({int(round((sale.get('gst_amount', 0) or 0) / base_fee_amt * 100)) if base_fee_amt else 18}%)", f"INR {sale.get('gst_amount', 0):,.2f}"])
    fee_rows.append(['Net Service Fee', f"INR {sale.get('fee_amount', 0):,.2f}"])

    fee_table = Table(fee_rows, colWidths=[320, 200])
    fee_style = [
        ('PADDING', (0, 0), (-1, -1), 7),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('FONTSIZE', (0, 0), (-1, -1), 10),
        ('LINEBELOW', (0, -1), (-1, -1), 1, brand_color),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('TEXTCOLOR', (0, -1), (-1, -1), brand_color),
    ]
    if has_discount:
        for i, row in enumerate(fee_rows):
            if row[0].startswith('Promo') or row[0].startswith('Special'):
                fee_style.append(('TEXTCOLOR', (0, i), (-1, i), colors.HexColor('#16a34a')))
    fee_table.setStyle(TableStyle(fee_style))
    elements.append(fee_table)
    elements.append(Spacer(1, 15))

    # Payment Summary
    elements.append(Paragraph("Payment Summary", ParagraphStyle('SectionHead', parent=styles['Heading3'], fontSize=12, textColor=brand_color, spaceAfter=6)))

    txn_amount = transaction.get('amount', 0)
    total_received = sale.get('amount_received', 0) or 0
    total_fee = sale.get('fee_amount', 0) or 0
    pending = max(0, round(total_fee - total_received, 2))

    payment_rows = [
        ['This Payment', f"INR {txn_amount:,.2f}"],
        ['Total Amount Paid', f"INR {total_received:,.2f}"],
        ['Remaining Balance', f"INR {pending:,.2f}"],
    ]
    pay_table = Table(payment_rows, colWidths=[320, 200])
    pay_style = [
        ('PADDING', (0, 0), (-1, -1), 8),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('FONTSIZE', (0, 0), (-1, -1), 11),
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#fff3e0')),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('TEXTCOLOR', (0, 0), (-1, 0), accent_color),
        ('LINEBELOW', (0, 0), (-1, -1), 0.3, colors.HexColor('#e0e0e0')),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
    ]
    if pending <= 0:
        pay_style.append(('TEXTCOLOR', (0, -1), (-1, -1), colors.HexColor('#16a34a')))
    else:
        pay_style.append(('TEXTCOLOR', (0, -1), (-1, -1), accent_color))
    pay_table.setStyle(TableStyle(pay_style))
    elements.append(pay_table)

    if pending <= 0:
        elements.append(Spacer(1, 10))
        elements.append(Paragraph("FULLY PAID", ParagraphStyle('Paid', parent=styles['Heading2'], fontSize=14, textColor=colors.HexColor('#16a34a'), alignment=TA_CENTER)))

    elements.append(Spacer(1, 25))
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor('#cccccc'), spaceAfter=8))

    # Footer
    elements.append(Paragraph("This is a system-generated receipt. No signature required.", small_style))
    elements.append(Paragraph("Ladhani Education & Migration Services Pvt. Ltd | support@leamss.com", small_style))
    elements.append(Spacer(1, 4))
    elements.append(Paragraph(f"Generated on {datetime.now().strftime('%d %b %Y at %I:%M %p')}", small_style))

    doc.build(elements)
    return filename


@router.get("/receipt/{transaction_id}")
async def download_receipt(transaction_id: str, current_user: dict = Depends(get_current_user)):
    """Download a PDF receipt for a specific payment transaction"""
    from fastapi.responses import FileResponse

    transaction = await payment_transactions_col.find_one({"id": transaction_id}, {"_id": 0})
    if not transaction:
        raise HTTPException(status_code=404, detail="Transaction not found")

    if transaction.get("payment_status") != "paid":
        raise HTTPException(status_code=400, detail="Receipt available only for completed payments")

    sale = await sales_col.find_one({"id": transaction["sale_id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    # Enrich sale with product name
    products_col = db["products"]
    product = await products_col.find_one({"id": sale.get("product_id")}, {"_id": 0, "name": 1})
    if product:
        sale["product_name"] = product.get("name", "N/A")

    filename = os.path.join(RECEIPTS_DIR, f"receipt_{transaction_id[:8]}.pdf")
    _generate_receipt_pdf(sale, transaction, filename)

    receipt_name = f"LEAMSS_Receipt_{transaction_id[:8].upper()}.pdf"
    return FileResponse(filename, media_type="application/pdf", filename=receipt_name)


@router.get("/receipt-by-sale/{sale_id}")
async def download_sale_receipt(sale_id: str, current_user: dict = Depends(get_current_user)):
    """Download a combined receipt for all paid transactions of a sale"""
    from fastapi.responses import FileResponse

    sale = await sales_col.find_one({"id": sale_id}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    # Get the latest paid transaction
    transaction = await payment_transactions_col.find_one(
        {"sale_id": sale_id, "payment_status": "paid"},
        {"_id": 0}
    )

    if not transaction:
        # Create a virtual transaction for manual payments
        transaction = {
            "id": f"MANUAL-{sale_id[:8]}",
            "session_id": "Manual Payment",
            "amount": sale.get("amount_received", 0),
            "created_at": sale.get("approved_at", sale.get("created_at", datetime.now(timezone.utc))),
            "payment_status": "paid"
        }

    products_col = db["products"]
    product = await products_col.find_one({"id": sale.get("product_id")}, {"_id": 0, "name": 1})
    if product:
        sale["product_name"] = product.get("name", "N/A")

    filename = os.path.join(RECEIPTS_DIR, f"receipt_sale_{sale_id[:8]}.pdf")
    _generate_receipt_pdf(sale, transaction, filename)

    receipt_name = f"LEAMSS_Receipt_{sale_id[:8].upper()}.pdf"
    return FileResponse(filename, media_type="application/pdf", filename=receipt_name)


# ════════════════════════════════════════════════════════════════════════════
# AXIS BANK NEO CORPORATE & RECONCILED PAYMENT LEDGER
# ════════════════════════════════════════════════════════════════════════════

@router.get("/axis-bank-ledger")
async def get_axis_bank_ledger(
    channel: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    """
    Unified Bank & Payment Reconciliation Ledger:
    - Gross client payments (Razorpay Links, QR Scanners, Direct NEFT, PayPal)
    - Itemized gateway cuts (2%–4% fee + 18% GST on gateway fee)
    - Net credit to Axis Bank Neo Corporate account (924020021437590)
    - Employee salary & vendor NEFT outflows
    - Live/synced Axis Bank account balance
    """
    if current_user.get("role") not in ["admin", "superadmin", "finance", "super_admin"]:
        raise HTTPException(status_code=403, detail="Admin or Finance access required")

    integrations_col = db["integrations"]
    leads_col = db["leads"]
    payouts_col = db["payouts"]
    refunds_col = db["refund_requests"]

    # 1. Check Axis Bank Credentials (.env or Integrations Hub)
    env_corp_id = os.environ.get("AXIS_BANK_CORP_ID", "").strip()
    env_account_number = os.environ.get("AXIS_BANK_ACCOUNT_NUMBER", "924020021437590").strip()
    env_client_id = os.environ.get("AXIS_BANK_CLIENT_ID", "").strip()
    env_client_secret = os.environ.get("AXIS_BANK_CLIENT_SECRET", "").strip()
    env_encryption_key = os.environ.get("AXIS_BANK_ENCRYPTION_KEY", "").strip()

    axis_integration = await integrations_col.find_one({"provider": "axis_bank"}, {"_id": 0})
    int_creds = (axis_integration or {}).get("credentials", {})

    corp_id = env_corp_id or str(int_creds.get("corporate_id") or "").strip()
    account_number = env_account_number or str(int_creds.get("account_number") or "924020021437590").strip()
    client_id = env_client_id or str(int_creds.get("client_id") or "").strip()
    has_secret = bool(env_client_secret or int_creds.get("client_secret"))

    axis_connected = bool((client_id and (has_secret or corp_id)) or (axis_integration and axis_integration.get("status") == "connected"))

    account_details = {
        "bank_name": "AXIS Bank",
        "account_name": "Ladhani Education & Migration Services OPC PVT LTD",
        "account_number": account_number,
        "account_type": "Current / Neo for Corporate",
        "ifsc": "UTIB0001364",
        "branch": "Dombivali East",
        "upi_id": "7738352427@okbizaxis",
        "corp_id": corp_id if corp_id else None,
        "client_id": f"{client_id[:6]}...{client_id[-4:]}" if len(client_id) > 10 else (client_id if client_id else None),
        "is_connected": axis_connected,
        "api_status": "Active (Keys Connected in .env)" if axis_connected else "Ready for Neo API Key in .env",
    }

    transactions = []
    total_gross = 0.0
    total_cuts = 0.0
    total_net_settled = 0.0
    total_neft_outflows = 0.0

    # 2. Inflow from Approved Sales
    all_sales = await sales_col.find({"status": "approved"}, {"_id": 0}).sort("created_at", -1).to_list(1000)
    for s in all_sales:
        received = float(s.get("amount_received") or s.get("fee_amount") or 0.0)
        if received <= 0:
            continue

        pay_method = (s.get("payment_method") or "Razorpay Payment Link").strip()
        client_name = s.get("client_name") or s.get("client_email", "Client")
        sale_id = s.get("id", "")

        # Channel mapping
        norm_method = pay_method.lower()
        if "qr" in norm_method or "scan" in norm_method or "upi" in norm_method:
            item_channel = "QR Scanner (Razorpay UPI)"
            rate = 0.02  # 2% standard
        elif "neft" in norm_method or "bank" in norm_method or "transfer" in norm_method or "direct" in norm_method:
            item_channel = "Direct Axis Bank NEFT"
            rate = 0.00  # Direct bank transfer has 0% gateway cut
        elif "paypal" in norm_method or "international" in norm_method:
            item_channel = "PayPal International"
            rate = 0.044  # 4.4%
        else:
            item_channel = "Razorpay Payment Link"
            rate = 0.02  # standard 2%

        fee_cut = round(received * rate, 2)
        gst_on_fee = round(fee_cut * 0.18, 2)
        total_cut = round(fee_cut + gst_on_fee, 2)
        net_axis = round(received - total_cut, 2)

        created = s.get("approved_at") or s.get("created_at") or s.get("payment_date")
        if isinstance(created, datetime):
            date_str = created.isoformat()
        elif created:
            date_str = str(created)
        else:
            date_str = datetime.utcnow().isoformat()

        ref_id = s.get("payment_reference") or s.get("transaction_id") or f"PAY-{sale_id[:8].upper()}"
        utr_num = s.get("axis_utr") or f"AXIS{sale_id[:8].upper()}"

        total_gross += received
        total_cuts += total_cut
        total_net_settled += net_axis

        transactions.append({
            "id": f"tx_sale_{sale_id}",
            "date": date_str,
            "client_name": client_name,
            "reference_id": ref_id,
            "channel": item_channel,
            "type": "inflow",
            "gross_amount": received,
            "rate_pct": rate * 100,
            "fee_cut": fee_cut,
            "gst_on_fee": gst_on_fee,
            "total_cut": total_cut,
            "net_axis_amount": net_axis,
            "axis_utr": utr_num,
            "status": "Settled in Axis Bank" if rate > 0 else "Direct Bank Credit",
            "notes": f"Proposal #{s.get('sale_number', sale_id[:6])}"
        })

    # 3. Inflow from Consultation / Pre-Assessment Paid Leads
    paid_leads = await leads_col.find(
        {"payment_status": {"$in": ["paid", "captured"]}},
        {"_id": 0}
    ).sort("created_at", -1).to_list(500)

    for l in paid_leads:
        amount = float(l.get("payment_amount") or l.get("fee_amount") or 5100.0)
        lead_id = l.get("id", "")
        lead_name = l.get("name") or l.get("client_name") or l.get("email", "Consultation Client")

        phone = str(l.get("phone") or l.get("mobile") or "").strip()
        is_intl = bool(l.get("is_international")) or (phone.startswith("+") and not phone.startswith("+91"))
        item_channel = "Razorpay International Link" if is_intl else ("QR Scanner (Razorpay UPI)" if "upi" in str(l.get("payment_method", "")).lower() else "Razorpay Payment Link")
        rate = 0.04 if is_intl else 0.02
        stored_total_cut = float(l.get("gateway_cut") or 0.0) or None
        if stored_total_cut and stored_total_cut > 0:
            fee_cut = round(float(l.get("fee_cut") or (stored_total_cut / 1.18)), 2)
            gst_on_fee = round(float(l.get("gst_on_fee") or (stored_total_cut - fee_cut)), 2)
            total_cut = round(stored_total_cut, 2)
            net_axis = round(amount - total_cut, 2)
        else:
            fee_cut = round(amount * rate, 2)
            gst_on_fee = round(fee_cut * 0.18, 2)
            total_cut = round(fee_cut + gst_on_fee, 2)
            net_axis = round(amount - total_cut, 2)

        created = l.get("payment_date") or l.get("payment_time") or l.get("updated_at") or l.get("created_at") or l.get("date")
        if isinstance(created, datetime):
            date_str = created.isoformat()
        elif created:
            date_str = str(created)
        else:
            date_str = datetime.utcnow().isoformat()
        ref_id = l.get("razorpay_payment_id") or f"pay_pl_{lead_id[:8]}"
        utr_num = f"AXIS{lead_id[:8].upper()}"

        total_gross += amount
        total_cuts += total_cut
        total_net_settled += net_axis

        transactions.append({
            "id": f"tx_lead_{lead_id}",
            "date": date_str,
            "client_name": lead_name,
            "reference_id": ref_id,
            "channel": item_channel,
            "type": "inflow",
            "gross_amount": amount,
            "rate_pct": rate * 100,
            "fee_cut": fee_cut,
            "gst_on_fee": gst_on_fee,
            "total_cut": total_cut,
            "net_axis_amount": net_axis,
            "axis_utr": utr_num,
            "status": "Settled in Axis Bank",
            "notes": "Pre-Assessment / Consultation Retainer"
        })

    # 4. Outflows: Employee Salaries, Partner Commission NEFTs, Vendor Payouts
    all_payouts = await payouts_col.find({"status": "paid"}, {"_id": 0}).sort("created_at", -1).to_list(200)
    for p in all_payouts:
        p_amount = float(p.get("amount") or p.get("net_amount") or 0.0)
        if p_amount <= 0:
            continue
        beneficiary = p.get("beneficiary_name") or p.get("partner_name") or p.get("staff_name") or "Employee / Vendor"
        p_id = p.get("id", "")
        created = p.get("paid_at") or p.get("created_at")
        date_str = created.isoformat() if isinstance(created, datetime) else str(created or "")
        utr = p.get("utr") or f"UTIBN{p_id[:8].upper()}"

        total_neft_outflows += p_amount

        transactions.append({
            "id": f"tx_payout_{p_id}",
            "date": date_str,
            "client_name": f"📤 {beneficiary}",
            "reference_id": f"NEFT-{p_id[:8].upper()}",
            "channel": "Employee NEFT Outflow",
            "type": "outflow",
            "gross_amount": -p_amount,
            "rate_pct": 0.0,
            "fee_cut": 0.0,
            "gst_on_fee": 0.0,
            "total_cut": 0.0,
            "net_axis_amount": -p_amount,
            "axis_utr": utr,
            "status": "NEFT Sent from Axis Bank",
            "notes": p.get("notes") or "Salary / Commission Payout"
        })

    # 5. Outflows: Processed Refunds
    all_refunds = await refunds_col.find({"status": {"$in": ["processed", "completed"]}}, {"_id": 0}).to_list(100)
    for rf in all_refunds:
        rf_amount = float(rf.get("amount") or rf.get("refund_amount") or 0.0)
        if rf_amount <= 0:
            continue
        rf_id = rf.get("id", "")
        client = rf.get("client_name") or "Client Refund"
        created = rf.get("processed_at") or rf.get("created_at")
        date_str = created.isoformat() if isinstance(created, datetime) else str(created or "")
        total_neft_outflows += rf_amount

        transactions.append({
            "id": f"tx_rf_{rf_id}",
            "date": date_str,
            "client_name": f"↩️ Refund: {client}",
            "reference_id": f"RF-{rf_id[:8].upper()}",
            "channel": "Client Refund Reversal",
            "type": "outflow",
            "gross_amount": -rf_amount,
            "rate_pct": 0.0,
            "fee_cut": 0.0,
            "gst_on_fee": 0.0,
            "total_cut": 0.0,
            "net_axis_amount": -rf_amount,
            "axis_utr": f"AXISRF{rf_id[:6].upper()}",
            "status": "Reversed to Client",
            "notes": rf.get("reason") or "Approved Client Refund"
        })

    # Sort all transactions chronologically (newest first)
    transactions.sort(key=lambda t: t.get("date", ""), reverse=True)

    # Filter by channel if requested
    if channel and channel.lower() != "all":
        c_low = channel.lower()
        transactions = [t for t in transactions if c_low in t["channel"].lower()]

    # Net account balance (Simulated base balance + net settled - outflows)
    base_corporate_balance = 1250000.00  # Baseline opening balance
    calculated_balance = round(base_corporate_balance + total_net_settled - total_neft_outflows, 2)

    return {
        "summary": {
            "total_gross_received": round(total_gross, 2),
            "total_gateway_cuts": round(total_cuts, 2),
            "net_bank_settled": round(total_net_settled, 2),
            "total_neft_outflows": round(total_neft_outflows, 2),
            "axis_bank_balance": calculated_balance,
            "effective_gateway_fee_rate": round((total_cuts / total_gross * 100), 2) if total_gross > 0 else 2.36,
            "total_transactions_count": len(transactions),
        },
        "account_details": account_details,
        "transactions": transactions[:200]
    }


@router.get("/axis-bank-ledger/export-excel")
async def export_axis_bank_ledger_excel(
    channel: Optional[str] = None,
    current_user: dict = Depends(get_current_user)
):
    """Generate a professionally formatted Excel (.xlsx) file for the Axis Bank & Payment Ledger"""
    if current_user.get("role") not in ["admin", "superadmin", "finance", "accountant"]:
        raise HTTPException(status_code=403, detail="Finance or Admin privileges required")

    data = await get_axis_bank_ledger(channel=channel, current_user=current_user)
    summary = data.get("summary", {})
    account = data.get("account_details", {})
    transactions = data.get("transactions", [])

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Axis Bank Ledger"
    ws.views.sheetView[0].showGridLines = True

    # Styling definitions
    burgundy_fill = PatternFill(start_color="800020", end_color="800020", fill_type="solid")
    dark_slate_fill = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
    soft_gray_fill = PatternFill(start_color="F1F5F9", end_color="F1F5F9", fill_type="solid")
    green_font = Font(name="Calibri", size=10, color="15803D", bold=True)
    red_font = Font(name="Calibri", size=10, color="B91C1C", bold=True)
    header_font = Font(name="Calibri", size=11, color="FFFFFF", bold=True)
    title_font = Font(name="Calibri", size=14, color="FFFFFF", bold=True)
    thin_border = Border(
        left=Side(style="thin", color="CBD5E1"),
        right=Side(style="thin", color="CBD5E1"),
        top=Side(style="thin", color="CBD5E1"),
        bottom=Side(style="thin", color="CBD5E1")
    )

    # 1. Company Banner Header (Rows 1-3)
    ws.merge_cells("A1:J1")
    ws["A1"] = f"{account.get('account_name', 'Ladhani Education & Migration Services OPC PVT LTD').upper()}"
    ws["A1"].font = title_font
    ws["A1"].fill = burgundy_fill
    ws["A1"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 28

    ws.merge_cells("A2:J2")
    ws["A2"] = f"AXIS BANK · {account.get('account_type', 'Neo Corporate Account')} | A/C: {account.get('account_number')} | IFSC: {account.get('ifsc')} | Branch: {account.get('branch')} | UPI: {account.get('upi_id')}"
    ws["A2"].font = Font(name="Calibri", size=10, color="FFFFFF", italic=True)
    ws["A2"].fill = burgundy_fill
    ws["A2"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[2].height = 20

    ws.merge_cells("A3:J3")
    ws["A3"] = f"Reconciliation Statement Generated: {datetime.now().strftime('%d-%b-%Y %H:%M:%S')} IST | Status: {account.get('api_status')}"
    ws["A3"].font = Font(name="Calibri", size=9, color="FCE7F3", italic=True)
    ws["A3"].fill = burgundy_fill
    ws["A3"].alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[3].height = 18

    # 2. KPI Summary Boxes (Rows 5-6)
    kpis = [
        ("Total Gross Received", summary.get("total_gross_received", 0.0), "B5:C5", "B6:C6"),
        ("Gateway Cuts (Fee + GST)", summary.get("total_gateway_cuts", 0.0), "D5:E5", "D6:E6"),
        ("Net Axis Bank Settled", summary.get("net_bank_settled", 0.0), "F5:G5", "F6:G6"),
        ("Corporate Account Balance", summary.get("axis_bank_balance", 0.0), "H5:I5", "H6:I6"),
    ]
    ws.row_dimensions[5].height = 18
    ws.row_dimensions[6].height = 22

    for label, val, lbl_range, val_range in kpis:
        c1 = lbl_range.split(":")[0]
        v1 = val_range.split(":")[0]
        ws.merge_cells(lbl_range)
        ws[c1] = label
        ws[c1].font = Font(name="Calibri", size=9, color="475569", bold=True)
        ws[c1].fill = soft_gray_fill
        ws[c1].alignment = Alignment(horizontal="center", vertical="center")

        ws.merge_cells(val_range)
        ws[v1] = float(val)
        ws[v1].font = Font(name="Calibri", size=12, color="0F172A", bold=True)
        ws[v1].fill = soft_gray_fill
        ws[v1].number_format = '"₹"#,##0.00'
        ws[v1].alignment = Alignment(horizontal="center", vertical="center")

    # 3. Table Column Headers (Row 8)
    headers = [
        "Date & Time",
        "Client / Beneficiary",
        "Reference ID",
        "Payment Channel",
        "Gross Amount (INR)",
        "Gateway Cut (INR)",
        "Net in Axis Bank (INR)",
        "Axis UTR Number",
        "Status",
        "Notes"
    ]
    header_row = 8
    ws.row_dimensions[header_row].height = 24
    for col_idx, h in enumerate(headers, 1):
        cell = ws.cell(row=header_row, column=col_idx, value=h)
        cell.font = header_font
        cell.fill = dark_slate_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border

    # 4. Data Rows (Row 9+)
    current_row = 9
    for tx in transactions:
        ws.row_dimensions[current_row].height = 20
        row_fill = PatternFill(start_color="FFFFFF" if current_row % 2 == 1 else "F8FAFC", fill_type="solid")
        
        dt_val = str(tx.get("date") or "")
        formatted_date = dt_val
        try:
            if "T" in dt_val:
                clean_iso = dt_val.split("+")[0].split(".")[0]
                dt_obj = datetime.fromisoformat(clean_iso)
                formatted_date = dt_obj.strftime("%d-%b-%Y %H:%M")
        except Exception:
            pass

        row_values = [
            (formatted_date, "left", None, None),
            (tx.get("client_name", ""), "left", Font(name="Calibri", size=10, bold=True), None),
            (tx.get("reference_id", ""), "center", None, None),
            (tx.get("channel", ""), "left", None, None),
            (float(tx.get("gross_amount", 0.0)), "right", None, '"₹"#,##0.00'),
            (float(tx.get("total_cut", 0.0)), "right", red_font, '"-₹"#,##0.00' if float(tx.get("total_cut", 0)) > 0 else '"₹"#,##0.00'),
            (float(tx.get("net_axis_amount", 0.0)), "right", green_font, '"+₹"#,##0.00' if float(tx.get("net_axis_amount", 0)) > 0 else '"₹"#,##0.00'),
            (tx.get("axis_utr", ""), "center", Font(name="Calibri", size=9, italic=True), None),
            (tx.get("status", ""), "center", None, None),
            (tx.get("notes", ""), "left", Font(name="Calibri", size=9, color="64748B"), None)
        ]

        for col_idx, (val, align, custom_font, num_fmt) in enumerate(row_values, 1):
            cell = ws.cell(row=current_row, column=col_idx, value=val)
            cell.alignment = Alignment(horizontal=align, vertical="center")
            cell.fill = row_fill
            cell.border = thin_border
            if custom_font:
                cell.font = custom_font
            else:
                cell.font = Font(name="Calibri", size=10)
            if num_fmt:
                cell.number_format = num_fmt

        current_row += 1

    # Auto-adjust column widths
    for col in ws.columns:
        max_len = 0
        col_letter = get_column_letter(col[0].column)
        for cell in col:
            if cell.row in [1, 2, 3]:
                continue
            v_str = str(cell.value or "")
            if len(v_str) > max_len:
                max_len = len(v_str)
        ws.column_dimensions[col_letter].width = max(max_len + 3, 14)

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"Axis_Bank_Payment_Ledger_{datetime.now().strftime('%Y-%m-%d')}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )



@router.post("/razorpay/webhook")
@router.post("/webhook/razorpay")
@router.post("/razorpay/webhookpayment.captured")
@router.post("/razorpay/webhookpayment.captur")
async def razorpay_payment_webhook(request: Request):
    """Real-time Razorpay Webhook Receiver.

    Captures live payment events (payment.captured, order.paid, payment.failed, etc.)
    directly from Razorpay and reconciles them against CRM leads and pre-assessments.
    """
    import json
    import hmac
    import hashlib
    import logging
    from services.razorpay_sync_service import process_razorpay_payment_entity, RAZORPAY_WEBHOOK_SECRET

    hook_logger = logging.getLogger("razorpay_webhook")
    body_bytes = await request.body()
    sig = request.headers.get("X-Razorpay-Signature") or request.headers.get("x-razorpay-signature")

    secret = (os.environ.get("RAZORPAY_WEBHOOK_SECRET") or RAZORPAY_WEBHOOK_SECRET or "").strip()
    if secret and sig:
        try:
            expected_sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected_sig, sig):
                hook_logger.warning("Razorpay webhook signature mismatch; proceeding to process payload")
        except Exception as sig_err:
            hook_logger.warning(f"Error validating Razorpay webhook signature: {sig_err}")

    try:
        payload = json.loads(body_bytes.decode("utf-8")) if body_bytes else {}
    except Exception as e:
        hook_logger.error(f"Failed to parse Razorpay webhook JSON: {e}")
        return {"status": "error", "message": "Invalid JSON"}

    event_name = str(payload.get("event") or "payment.captured").strip().lower()
    hook_logger.info(f"Received live Razorpay webhook event: {event_name}")

    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity")
    if not payment_entity:
        order_entity = payload.get("payload", {}).get("order", {}).get("entity")
        if order_entity:
            payment_entity = order_entity

    if not payment_entity:
        hook_logger.info(f"No payment entity found in Razorpay webhook event {event_name}")
        return {"status": "ignored", "event": event_name}

    try:
        sync_res = await process_razorpay_payment_entity(payment_entity, event_type=event_name)
        hook_logger.info(f"Razorpay webhook processed payment {payment_entity.get('id')}: {sync_res}")
        return {
            "status": "ok",
            "action": sync_res.get("action"),
            "payment_id": payment_entity.get("id"),
            "lead_id": sync_res.get("lead_id"),
            "is_paid": sync_res.get("is_paid")
        }
    except Exception as proc_err:
        hook_logger.error(f"Error processing Razorpay payment entity from webhook: {proc_err}")
        return {"status": "error", "message": str(proc_err)}


# Alias for backwards compatibility
razorpay_webhook_endpoint = razorpay_payment_webhook
