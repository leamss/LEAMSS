"""Refunds Router"""
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional
import re
from core.database import db, refunds_col, sales_col, users_col, audit_logs_col
from core.auth import get_current_user
import uuid
from datetime import datetime, timezone

router = APIRouter(prefix="/refunds", tags=["Refunds"])


async def _sync_refund_clawback_to_sales_incentives(refund_doc: dict, current_user: dict):
    """Automatically synchronizes a processed refund to Sales Commission and Incentive Portal."""
    try:
        client_name = refund_doc.get("client_name")
        sale_id = refund_doc.get("sale_id")
        refund_amount = float(refund_doc.get("amount") or 0.0)
        reason = refund_doc.get("reason") or "Client Refund (180-day clawback)"
        admin_name = current_user.get("name") or current_user.get("email") or "Admin User"
        now_dt = datetime.now(timezone.utc)

        q = []
        if sale_id:
            q.append({"source_id": sale_id})
        if client_name:
            q.append({"client_name": {"$regex": f"^{re.escape(client_name)}$", "$options": "i"}})

        if q:
            ces = await db["sales_commission_entries"].find({"$or": q}).to_list(50)
            for ce in ces:
                claw_amt = float(ce.get("commission_amount") or 0.0)
                await db["sales_commission_entries"].update_one(
                    {"id": ce["id"]},
                    {"$set": {
                        "status": "clawback_applied",
                        "clawback": {
                            "is_clawback": True,
                            "clawback_amount": claw_amt,
                            "refund_amount": refund_amount,
                            "refund_id": refund_doc.get("id"),
                            "refund_date": now_dt,
                            "reason": reason,
                            "applied_by": admin_name,
                        },
                        "updated_at": now_dt,
                    }}
                )

            deals = await db["sales_incentive_deals"].find({"$or": q}).to_list(50)
            for d in deals:
                claw_amt = float(d.get("base_incentive") or d.get("staging", {}).get("stage_1_amount") or 0.0)
                await db["sales_incentive_deals"].update_one(
                    {"id": d["id"]},
                    {"$set": {
                        "workflow_status": "clawback_applied",
                        "clawback": {
                            "is_clawback": True,
                            "clawback_amount": claw_amt,
                            "refund_amount": refund_amount,
                            "refund_id": refund_doc.get("id"),
                            "refund_date": now_dt,
                            "reason": reason,
                            "applied_by": admin_name,
                        },
                        "staging.stage_1_status": "clawback_deducted",
                    }}
                )

            if not ces and not deals and client_name:
                sale = await sales_col.find_one({"id": sale_id}) if sale_id else None
                if not sale and client_name:
                    sale = await sales_col.find_one({"client_name": {"$regex": f"^{re.escape(client_name)}$", "$options": "i"}})
                p_id = refund_doc.get("partner_id") or (sale.get("partner_id") if sale else None) or "unassigned"
                p_name = refund_doc.get("partner_name") or (sale.get("partner_name") if sale else None) or "Partner User"
                rate = float((sale.get("commission_rate") if sale else None) or 10.0)
                claw_amt = round(refund_amount * (rate / 100.0), 2) if rate else round(refund_amount * 0.05, 2)
                country = (sale.get("country") if sale else None) or "Australia"
                svc = (sale.get("service_type") if sale else None) or "PR"
                await db["sales_commission_entries"].update_one(
                    {"client_name": client_name},
                    {"$set": {
                        "id": f"refund-{refund_doc.get('id')}",
                        "user_id": p_id,
                        "user_name": p_name,
                        "source_type": "sale_refund",
                        "source_id": sale_id or refund_doc.get("id"),
                        "client_name": client_name,
                        "country": country,
                        "service_type": svc,
                        "period": now_dt.strftime("%Y-%m"),
                        "revenue": refund_amount,
                        "commission_amount": claw_amt,
                        "status": "clawback_applied",
                        "clawback": {
                            "is_clawback": True,
                            "clawback_amount": claw_amt,
                            "refund_amount": refund_amount,
                            "refund_id": refund_doc.get("id"),
                            "refund_date": now_dt,
                            "reason": reason,
                            "applied_by": admin_name,
                        },
                        "created_at": now_dt,
                        "updated_at": now_dt,
                    }},
                    upsert=True
                )
    except Exception as e:
        print(f"Error syncing refund clawback to incentives: {e}")


class RefundCreate(BaseModel):
    sale_id: str
    amount: float
    reason: str
    refund_method: str = "original_payment"
    notes: str = ""
    category: str = ""  # service_issue, client_request, overcharge, other


@router.get("")
async def get_refunds(current_user: dict = Depends(get_current_user)):
    """Get all refunds"""
    if current_user["role"] not in ["admin", "case_manager"]:
        raise HTTPException(status_code=403, detail="Admin or Case Manager only")
    
    refunds = await refunds_col.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    for r in refunds:
        sale = await sales_col.find_one({"id": r.get("sale_id")}, {"_id": 0})
        if sale:
            r["client_name"] = sale.get("client_name", r.get("client_name", "N/A"))
            r["client_email"] = sale.get("client_email", r.get("client_email", "N/A"))
            r["original_fee"] = sale.get("fee_amount", r.get("original_fee", 0))
        else:
            r["client_name"] = r.get("client_name", "N/A")
            r["client_email"] = r.get("client_email", "N/A")
            r["original_fee"] = r.get("original_fee", 0)
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        if isinstance(r.get("processed_at"), datetime):
            r["processed_at"] = r["processed_at"].isoformat()
    return refunds


@router.post("")
async def create_refund(data: RefundCreate, current_user: dict = Depends(get_current_user)):
    """Initiate a refund — goes to 'pending_review' status first"""
    if current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin only")

    if not data.reason or len(data.reason.strip()) < 5:
        raise HTTPException(status_code=400, detail="Refund reason is required (minimum 5 characters)")

    sale = await sales_col.find_one({"id": data.sale_id}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    if sale.get("status") not in ["approved", "pending"]:
        raise HTTPException(status_code=400, detail="Can only refund approved or pending sales")

    if data.amount <= 0:
        raise HTTPException(status_code=400, detail="Refund amount must be positive")

    existing_refunds = await refunds_col.find({"sale_id": data.sale_id, "status": {"$nin": ["cancelled", "rejected"]}}, {"_id": 0}).to_list(100)
    total_refunded = sum(r.get("amount", 0) for r in existing_refunds)

    received = sale.get("amount_received", 0) or 0
    if total_refunded + data.amount > received:
        raise HTTPException(status_code=400, detail=f"Refund exceeds received. Received: ₹{received}, Already refunded: ₹{total_refunded}")

    partner = await users_col.find_one({"id": sale.get("partner_id")}, {"_id": 0, "name": 1})

    refund = {
        "id": str(uuid.uuid4()),
        "sale_id": data.sale_id,
        "amount": data.amount,
        "reason": data.reason.strip(),
        "category": data.category or "other",
        "refund_method": data.refund_method,
        "notes": data.notes,
        "status": "pending_review",
        "client_name": sale.get("client_name", ""),
        "client_email": sale.get("client_email", ""),
        "partner_name": partner["name"] if partner else sale.get("partner_name", ""),
        "partner_id": sale.get("partner_id", ""),
        "product_name": sale.get("product_name", ""),
        "original_fee": sale.get("fee_amount", 0),
        "amount_received": received,
        "initiated_by": current_user["id"],
        "initiated_by_name": current_user.get("name", ""),
        "created_at": datetime.now(timezone.utc),
    }
    await refunds_col.insert_one(refund)
    refund.pop("_id", None)

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "refund_initiated", "entity_type": "refund",
        "entity_id": refund["id"], "new_value": {
            "amount": data.amount, "reason": data.reason,
            "client_name": sale.get("client_name")
        }, "created_at": datetime.now(timezone.utc)
    })

    return {
        "message": "Refund initiated — pending review",
        "refund_id": refund["id"],
        "status": "pending_review",
    }


class RefundReview(BaseModel):
    refund_id: str
    action: str  # "approve", "reject"
    review_notes: str = ""


@router.get("/finance-report")
async def get_refund_finance_report(current_user: dict = Depends(get_current_user)):
    """Provide Finance with refund liability and monthly refund-loss reports"""
    if current_user["role"] not in ["admin", "finance", "superadmin"]:
        raise HTTPException(status_code=403, detail="Admin or Finance only")

    sales = await sales_col.find(
        {"status": "approved", "payment_status": {"$in": ["paid", "partial"]}},
        {"_id": 0, "id": 1, "fee_amount": 1, "amount_received": 1, "locked_refund_policy": 1, "client_name": 1, "created_at": 1}
    ).to_list(1000)

    total_active_sales_value = sum(s.get("amount_received", 0) for s in sales)
    total_refund_liability = 0.0
    protection_coverage_count = 0

    for s in sales:
        pol = s.get("locked_refund_policy") or {}
        if pol.get("enabled", True) and pol.get("policy_type") in ["protection", "standard"]:
            pct = pol.get("refundable_service_fee_pct", 100)
            rec = s.get("amount_received", 0)
            total_refund_liability += round(rec * (pct / 100.0), 2)
            if pol.get("policy_type") == "protection":
                protection_coverage_count += 1

    processed_refunds = await refunds_col.find(
        {"status": "processed"},
        {"_id": 0}
    ).to_list(2000)

    total_loss_to_date = sum(r.get("amount", 0) for r in processed_refunds)

    monthly_map = {}
    for r in processed_refunds:
        p_at = r.get("processed_at") or r.get("created_at")
        month_key = "Unknown"
        if isinstance(p_at, datetime):
            month_key = p_at.strftime("%Y-%m")
        elif isinstance(p_at, str) and len(p_at) >= 7:
            month_key = p_at[:7]

        if month_key not in monthly_map:
            monthly_map[month_key] = {"month": month_key, "total_refund_loss": 0.0, "count": 0}
        monthly_map[month_key]["total_refund_loss"] = round(monthly_map[month_key]["total_refund_loss"] + r.get("amount", 0), 2)
        monthly_map[month_key]["count"] += 1

    monthly_losses = sorted(monthly_map.values(), key=lambda x: x["month"], reverse=True)

    return {
        "summary": {
            "total_active_sales_value": round(total_active_sales_value, 2),
            "total_refund_contingent_liability": round(total_refund_liability, 2),
            "protection_coverage_count": protection_coverage_count,
            "total_actual_loss_to_date": round(total_loss_to_date, 2),
            "processed_refunds_count": len(processed_refunds),
        },
        "monthly_losses": monthly_losses
    }


@router.post("/review")
async def review_refund(data: RefundReview, current_user: dict = Depends(get_current_user)):
    """Review and approve/reject a pending refund"""
    if current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Admin only")

    refund = await refunds_col.find_one({"id": data.refund_id}, {"_id": 0})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund not found")

    if refund.get("status") != "pending_review":
        raise HTTPException(status_code=400, detail="Refund is not in pending review state")

    user_role = str(current_user.get("role") or "").lower()
    user_rbac_role = str(current_user.get("rbac_role") or "").lower()
    user_email = str(current_user.get("email") or "").lower()
    is_super_or_owner = (
        user_role in ["superadmin", "super_admin", "admin_owner"]
        or user_rbac_role in ["superadmin", "super_admin", "admin_owner"]
        or user_email in ["admin@leamss.com", "admin@test.leamss", "rohit@leamss.com"]
        or "*" in (current_user.get("permissions") or [])
    )

    if data.action == "approve" and refund.get("initiated_by") == current_user["id"] and not is_super_or_owner:
        raise HTTPException(
            status_code=403,
            detail="Maker-checker violation: Initiator cannot approve refund. Another admin must review."
        )

    if data.action == "reject":
        if not data.review_notes or len(data.review_notes.strip()) < 5:
            raise HTTPException(status_code=400, detail="Rejection reason required (min 5 chars)")
        await refunds_col.update_one({"id": data.refund_id}, {"$set": {
            "status": "rejected",
            "review_notes": data.review_notes.strip(),
            "reviewed_by": current_user["id"],
            "reviewed_by_name": current_user.get("name", ""),
            "reviewed_at": datetime.now(timezone.utc),
        }})
        return {"message": "Refund rejected"}

    if data.action in ["approve_to_finance", "admin_approve"]:
        now_dt = datetime.now(timezone.utc)
        await refunds_col.update_one({"id": data.refund_id}, {"$set": {
            "status": "pending_finance",
            "admin_approved_by": current_user["id"],
            "admin_approved_by_name": current_user.get("name", ""),
            "admin_approved_at": now_dt,
            "admin_approval_notes": data.review_notes.strip() if data.review_notes else "",
            "review_notes": data.review_notes.strip() if data.review_notes else "",
            "reviewed_by": current_user["id"],
            "reviewed_by_name": current_user.get("name", ""),
            "reviewed_at": now_dt,
        }})

        await audit_logs_col.insert_one({
            "id": str(uuid.uuid4()), "user_id": current_user["id"],
            "action": "refund_admin_approved", "entity_type": "refund",
            "entity_id": refund["id"], "new_value": {
                "amount": refund["amount"], "reason": refund["reason"],
                "client_name": refund.get("client_name"),
                "admin_approved_by": current_user.get("name", ""),
                "notes": data.review_notes
            }, "created_at": now_dt
        })

        return {
            "message": "Refund approved by Admin — forwarded to Finance Team for payment",
            "refund_id": data.refund_id,
            "status": "pending_finance",
            "refund_amount": refund["amount"]
        }

    # Approve and process
    sale = await sales_col.find_one({"id": refund["sale_id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Sale not found")

    received = sale.get("amount_received", 0) or 0
    new_received = round(received - refund["amount"], 2)
    fee = sale.get("fee_amount", 0) or 0
    new_pending = round(fee - new_received, 2)
    rate = sale.get("commission_rate", 0) or 0
    new_commission = round(new_received * (rate / 100), 2) if rate else 0

    if new_received <= 0:
        pay_status = "refunded"
    elif new_received < fee:
        pay_status = "partial"
    else:
        pay_status = "paid"

    existing_refunds = await refunds_col.find({"sale_id": refund["sale_id"], "status": "processed"}, {"_id": 0}).to_list(100)
    new_total_refunded = sum(r.get("amount", 0) for r in existing_refunds) + refund["amount"]

    await sales_col.update_one({"id": refund["sale_id"]}, {"$set": {
        "amount_received": new_received,
        "pending_amount": new_pending,
        "commission_amount": new_commission,
        "payment_status": pay_status,
        "total_refunded": new_total_refunded
    }})

    now_dt = datetime.now(timezone.utc)
    await refunds_col.update_one({"id": data.refund_id}, {"$set": {
        "status": "processed",
        "review_notes": data.review_notes,
        "reviewed_by": current_user["id"],
        "reviewed_by_name": current_user.get("name", ""),
        "reviewed_at": now_dt,
        "admin_approved_by": current_user["id"],
        "admin_approved_by_name": current_user.get("name", ""),
        "admin_approved_at": now_dt,
        "processed_by": current_user["id"],
        "processed_by_name": current_user.get("name", ""),
        "processed_at": now_dt,
        "paid_by": current_user["id"],
        "paid_by_name": current_user.get("name", ""),
        "paid_at": now_dt,
    }})

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "refund_processed", "entity_type": "sale",
        "entity_id": refund["sale_id"], "new_value": {
            "refund_amount": refund["amount"], "reason": refund["reason"],
            "new_received": new_received, "new_commission": new_commission,
            "client_name": refund.get("client_name")
        }, "created_at": now_dt
    })

    # Automatically sync refund clawback with sales commission entries and incentive deals
    await _sync_refund_clawback_to_sales_incentives(refund, current_user)

    return {
        "message": "Refund approved and processed",
        "refund_id": data.refund_id,
        "refund_amount": refund["amount"],
        "new_payment_status": pay_status
    }


class FinancePayout(BaseModel):
    refund_id: str
    payout_method: str = "bank_transfer"  # bank_transfer, original_payment, upi, cheque
    payment_reference: str  # Mandatory Bank UTR / Reference
    bank_name: Optional[str] = ""
    payout_date: Optional[str] = None
    finance_notes: Optional[str] = ""


@router.post("/finance-payout")
async def finance_payout_refund(data: FinancePayout, current_user: dict = Depends(get_current_user)):
    """Finance team verifies payment check and marks refund as paid / disbursed"""
    user_role = str(current_user.get("role") or "").lower()
    user_rbac_role = str(current_user.get("rbac_role") or "").lower()
    perms = current_user.get("permissions") or []

    finance_roles = [
        "admin", "superadmin", "super_admin", "admin_owner",
        "finance", "accounts", "accounts_head", "accounts_executive",
        "accountant", "finance_head", "finance_manager", "finance_executive"
    ]
    if user_role not in finance_roles and user_rbac_role not in finance_roles and "*" not in perms and "system.update.any" not in perms:
        raise HTTPException(status_code=403, detail="Finance or Admin only")

    if not data.payment_reference or len(data.payment_reference.strip()) < 2:
        raise HTTPException(status_code=400, detail="Bank reference / UTR number is required for payout verification")

    refund = await refunds_col.find_one({"id": data.refund_id}, {"_id": 0})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund not found")

    if refund.get("status") not in ["pending_finance", "pending_review"]:
        raise HTTPException(status_code=400, detail=f"Refund is not awaiting finance payout (current status: {refund.get('status')})")

    sale = await sales_col.find_one({"id": refund["sale_id"]}, {"_id": 0})
    if not sale:
        raise HTTPException(status_code=404, detail="Associated sale not found")

    # Apply accounting deduction to sale
    received = sale.get("amount_received", 0) or 0
    new_received = round(received - refund["amount"], 2)
    fee = sale.get("fee_amount", 0) or 0
    new_pending = round(fee - new_received, 2)
    rate = sale.get("commission_rate", 0) or 0
    new_commission = round(new_received * (rate / 100), 2) if rate else 0

    if new_received <= 0:
        pay_status = "refunded"
    elif new_received < fee:
        pay_status = "partial"
    else:
        pay_status = "paid"

    existing_refunds = await refunds_col.find({"sale_id": refund["sale_id"], "status": "processed"}, {"_id": 0}).to_list(100)
    new_total_refunded = sum(r.get("amount", 0) for r in existing_refunds) + refund["amount"]

    await sales_col.update_one({"id": refund["sale_id"]}, {"$set": {
        "amount_received": new_received,
        "pending_amount": new_pending,
        "commission_amount": new_commission,
        "payment_status": pay_status,
        "total_refunded": new_total_refunded
    }})

    now_dt = datetime.now(timezone.utc)
    payout_dt_str = data.payout_date or now_dt.strftime("%Y-%m-%d")

    await refunds_col.update_one({"id": data.refund_id}, {"$set": {
        "status": "processed",
        "processed_by": current_user["id"],
        "processed_by_name": current_user.get("name", ""),
        "processed_at": now_dt,
        "paid_by": current_user["id"],
        "paid_by_name": current_user.get("name", ""),
        "paid_at": now_dt,
        "payout_date": payout_dt_str,
        "payment_reference": data.payment_reference.strip(),
        "payout_method": data.payout_method,
        "bank_name": data.bank_name.strip() if data.bank_name else "",
        "finance_notes": data.finance_notes.strip() if data.finance_notes else "",
    }})

    await audit_logs_col.insert_one({
        "id": str(uuid.uuid4()), "user_id": current_user["id"],
        "action": "refund_paid_by_finance", "entity_type": "refund",
        "entity_id": refund["id"], "new_value": {
            "amount": refund["amount"],
            "payout_method": data.payout_method,
            "payment_reference": data.payment_reference.strip(),
            "payout_date": payout_dt_str,
            "client_name": refund.get("client_name"),
            "paid_by": current_user.get("name", "")
        }, "created_at": now_dt
    })

    # Automatically sync refund clawback with sales commission entries and incentive deals
    await _sync_refund_clawback_to_sales_incentives(refund, current_user)

    return {
        "message": "Refund payment verified and marked as Paid by Finance",
        "refund_id": data.refund_id,
        "refund_amount": refund["amount"],
        "payment_reference": data.payment_reference.strip(),
        "new_payment_status": pay_status,
        "status": "processed"
    }


@router.get("/detail/{refund_id}")
async def get_refund_detail(refund_id: str, current_user: dict = Depends(get_current_user)):
    """Get full detail of a single refund"""
    user_role = str(current_user.get("role") or "").lower()
    user_rbac_role = str(current_user.get("rbac_role") or "").lower()
    allowed = ["admin", "superadmin", "super_admin", "admin_owner", "case_manager", "finance", "accounts", "accounts_head", "accountant"]
    if user_role not in allowed and user_rbac_role not in allowed:
        raise HTTPException(status_code=403, detail="Unauthorized")

    refund = await refunds_col.find_one({"id": refund_id}, {"_id": 0})
    if not refund:
        raise HTTPException(status_code=404, detail="Refund not found")

    sale = await sales_col.find_one({"id": refund.get("sale_id")}, {"_id": 0})
    initiator = await users_col.find_one({"id": refund.get("initiated_by")}, {"_id": 0, "name": 1, "email": 1})
    reviewer = await users_col.find_one({"id": refund.get("reviewed_by") or refund.get("admin_approved_by")}, {"_id": 0, "name": 1, "email": 1})
    partner = await users_col.find_one({"id": refund.get("partner_id") or (sale.get("partner_id") if sale else "")}, {"_id": 0, "name": 1, "email": 1})
    admin_approver = await users_col.find_one({"id": refund.get("admin_approved_by")}, {"_id": 0, "name": 1, "email": 1}) if refund.get("admin_approved_by") else None
    payer = await users_col.find_one({"id": refund.get("paid_by") or refund.get("processed_by")}, {"_id": 0, "name": 1, "email": 1}) if (refund.get("paid_by") or refund.get("processed_by")) else None

    for field in ["created_at", "reviewed_at", "processed_at", "admin_approved_at", "paid_at"]:
        if isinstance(refund.get(field), datetime):
            refund[field] = refund[field].isoformat()

    return {
        **refund,
        "sale": {
            "id": sale["id"] if sale else "",
            "client_name": sale.get("client_name", "") if sale else "",
            "client_email": sale.get("client_email", "") if sale else "",
            "product_name": sale.get("product_name", "") if sale else "",
            "fee_amount": sale.get("fee_amount", 0) if sale else 0,
            "amount_received": sale.get("amount_received", 0) if sale else 0,
            "payment_method": sale.get("payment_method", "") if sale else "",
            "payment_status": sale.get("payment_status", "") if sale else "",
        } if sale else None,
        "initiator": {"name": initiator["name"], "email": initiator["email"]} if initiator else None,
        "reviewer": {"name": reviewer["name"], "email": reviewer["email"]} if reviewer else None,
        "partner": {"name": partner["name"], "email": partner["email"]} if partner else None,
        "admin_approver": {"name": admin_approver["name"], "email": admin_approver["email"]} if admin_approver else None,
        "payer": {"name": payer["name"], "email": payer["email"]} if payer else None,
    }


@router.get("/by-sale/{sale_id}")
async def get_sale_refunds(sale_id: str, current_user: dict = Depends(get_current_user)):
    """Get refund history for a sale"""
    refunds = await refunds_col.find({"sale_id": sale_id}, {"_id": 0}).sort("created_at", -1).to_list(100)
    for r in refunds:
        processor = await users_col.find_one({"id": r.get("processed_by")}, {"_id": 0, "password": 0})
        r["processed_by_name"] = processor["name"] if processor else "System"
        if isinstance(r.get("created_at"), datetime):
            r["created_at"] = r["created_at"].isoformat()
        if isinstance(r.get("processed_at"), datetime):
            r["processed_at"] = r["processed_at"].isoformat()
    return refunds
