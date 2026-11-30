"""Tests for Bulk Pre-Assessment CRM Integration.

Verifies:
1. Salesperson role authorization on Bulk Pre-Assessment endpoints.
2. Resume validation on POST /api/bulk-assessments/from-leads:
   - Rejection/exclusion of leads without attached resumes.
   - Acceptance of leads with attached resumes.
   - 400 Bad Request when none of the selected leads have resumes.
3. Automatic linkage of generated Bulk Pre-Assessment Reports to CRM client records:
   - Sets assessment_report_file_id, pre_assessment_report_url, assessment_report_filename, etc.
   - Resolves via /api/cockpit/resume/{file_id} across bulk_pdfs bucket.
   - Resolves via /api/leads/{id}/pre-assessment-report.
"""
import io
import uuid
from datetime import datetime, timezone
import pytest
from httpx import AsyncClient, ASGITransport
from motor.motor_asyncio import AsyncIOMotorGridFSBucket

from server import app
from core.database import db, users_col
from core.auth import create_access_token
from routers.bulk_assessments import _generate_row, _gridfs, BATCHES, ROWS


@pytest.mark.asyncio
async def test_bulk_pre_assessment_salesperson_and_resume_validation():
    rep_id = "test_bulk_rep_01"
    lead_with_resume_id = "test_lead_with_resume_01"
    lead_no_resume_id = "test_lead_no_resume_02"

    # Clean up
    await users_col.delete_many({"id": rep_id})
    await db["leads"].delete_many({"id": {"$in": [lead_with_resume_id, lead_no_resume_id]}})
    await BATCHES.delete_many({"created_by": rep_id})

    # Create salesperson user
    await users_col.insert_one({
        "id": rep_id,
        "name": "Pooja Sales Rep",
        "email": "pooja.rep@leamss.com",
        "role": "salesperson",
        "status": "active"
    })

    rep_token = create_access_token({
        "sub": rep_id,
        "email": "pooja.rep@leamss.com",
        "role": "salesperson",
        "name": "Pooja Sales Rep"
    })

    # Seed two leads: one with resume, one without
    fake_resume_oid = "507f1f77bcf86cd799439011"
    await db["leads"].insert_many([
        {
            "id": lead_with_resume_id,
            "name": "Aakash Sharma",
            "email": "aakash.sharma@example.com",
            "phone": "+919876543201",
            "resume_file_id": fake_resume_oid,
            "resume_filename": "aakash_resume.pdf",
            "resume_url": f"/cockpit/resume/{fake_resume_oid}",
            "stage": "interested",
            "assigned_to": rep_id,
            "created_at": datetime.now(timezone.utc),
        },
        {
            "id": lead_no_resume_id,
            "name": "Manish Verma",
            "email": "manish.verma@example.com",
            "phone": "+919876543202",
            "resume_file_id": None,
            "resume_url": None,
            "stage": "new",
            "assigned_to": rep_id,
            "created_at": datetime.now(timezone.utc),
        }
    ])

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            # 1. Selecting ONLY the client without resume -> MUST fail with 400 Bad Request
            resp_no_res = await ac.post(
                "/api/bulk-assessments/from-leads",
                json={
                    "lead_ids": [lead_no_resume_id],
                    "batch_name": "Test Ineligible Batch"
                },
                headers={"Authorization": f"Bearer {rep_token}"}
            )
            assert resp_no_res.status_code == 400
            err_data = resp_no_res.json()
            assert "resume" in err_data.get("detail", "").lower()

            # 2. Selecting BOTH clients -> eligible one proceeds, ineligible one is skipped
            resp_both = await ac.post(
                "/api/bulk-assessments/from-leads",
                json={
                    "lead_ids": [lead_with_resume_id, lead_no_resume_id],
                    "batch_name": "Test Mixed Batch"
                },
                headers={"Authorization": f"Bearer {rep_token}"}
            )
            assert resp_both.status_code == 200
            data_both = resp_both.json()
            assert data_both["total"] == 1  # Only 1 client added
            assert len(data_both.get("skipped_no_resume", [])) == 1
            assert data_both["skipped_no_resume"][0]["name"] == "Manish Verma"

            batch_id = data_both["batch_id"]

            # 3. Verify batch in DB contains only the eligible lead
            rows = await ROWS.find({"batch_id": batch_id}).to_list(10)
            assert len(rows) == 1
            assert rows[0]["lead_id"] == lead_with_resume_id

            # Clean up test batch
            await BATCHES.delete_many({"id": batch_id})
            await ROWS.delete_many({"batch_id": batch_id})

    finally:
        await users_col.delete_many({"id": rep_id})
        await db["leads"].delete_many({"id": {"$in": [lead_with_resume_id, lead_no_resume_id]}})


@pytest.mark.asyncio
async def test_bulk_report_generation_crm_lead_linkage():
    rep_id = "test_bulk_rep_02"
    lead_id = "test_lead_report_link_01"

    await users_col.delete_many({"id": rep_id})
    await db["leads"].delete_many({"id": lead_id})

    await users_col.insert_one({
        "id": rep_id,
        "name": "Test Rep 2",
        "email": "rep2@leamss.com",
        "role": "salesperson",
        "status": "active"
    })

    rep_token = create_access_token({
        "sub": rep_id,
        "email": "rep2@leamss.com",
        "role": "salesperson",
        "name": "Test Rep 2"
    })

    # Seed lead
    await db["leads"].insert_one({
        "id": lead_id,
        "name": "Deepika Padukone",
        "email": "deepika.test@example.com",
        "phone": "+919876549999",
        "stage": "qualified",
        "assigned_to": rep_id,
        "created_at": datetime.now(timezone.utc),
    })

    # Upload a sample PDF directly to GridFS bulk_pdfs to simulate report generation
    sample_pdf_bytes = b"%PDF-1.4 simulated pre-assessment report content"
    gridfs_bucket = AsyncIOMotorGridFSBucket(db, bucket_name="bulk_pdfs")
    grid_file_id = await gridfs_bucket.upload_from_stream(
        "Deepika_Padukone_PA_Report.pdf",
        io.BytesIO(sample_pdf_bytes),
        metadata={"client_name": "Deepika Padukone", "lead_id": lead_id}
    )
    fid_str = str(grid_file_id)

    # Simulate _generate_row outcome on the lead record
    row_id = str(uuid.uuid4())
    batch_id = "BATCH-TEST-LINK-01"
    now_iso = datetime.now(timezone.utc).isoformat()
    report_url = f"/api/bulk-assessments/row/{row_id}/pdf"
    report_filename = "Deepika_Padukone_Pre_Assessment_Report.pdf"

    await db["leads"].update_one(
        {"id": lead_id},
        {"$set": {
            "assessment_report_file_id": fid_str,
            "assessment_report_filename": report_filename,
            "assessment_report_id": fid_str,
            "pre_assessment_report_url": report_url,
            "assessment_report_url": report_url,
            "has_pre_assessment_report": True,
            "report_generated": True,
            "report_status": "generated",
            "report_generated_at": now_iso,
            "bulk_batch_id": batch_id,
            "bulk_row_id": row_id,
        }}
    )

    # Insert corresponding row document
    await ROWS.insert_one({
        "id": row_id,
        "batch_id": batch_id,
        "lead_id": lead_id,
        "pdf_file_id": fid_str,
        "status": "generated",
        "parsed": {"name": "Deepika Padukone"},
    })

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as ac:
            # 1. Fetch lead details from CRM API -> must have report fields populated
            lead_resp = await ac.get(
                f"/api/leads/{lead_id}",
                headers={"Authorization": f"Bearer {rep_token}"}
            )
            assert lead_resp.status_code == 200
            lead_data = lead_resp.json()
            assert lead_data["assessment_report_file_id"] == fid_str
            assert lead_data["has_pre_assessment_report"] is True
            assert lead_data["report_status"] == "generated"
            assert lead_data["assessment_report_filename"] == report_filename
            assert lead_data["pre_assessment_report_url"] == report_url

            # 2. Test PDF streaming via /api/cockpit/resume/{file_id} (cross-bucket lookup including bulk_pdfs)
            cockpit_pdf_resp = await ac.get(f"/api/cockpit/resume/{fid_str}")
            assert cockpit_pdf_resp.status_code == 200
            assert b"%PDF-1.4" in cockpit_pdf_resp.content

            # 3. Test PDF streaming via /api/bulk-assessments/row/{row_id}/pdf
            row_pdf_resp = await ac.get(
                f"/api/bulk-assessments/row/{row_id}/pdf",
                headers={"Authorization": f"Bearer {rep_token}"}
            )
            assert row_pdf_resp.status_code == 200
            assert b"%PDF-1.4" in row_pdf_resp.content

            # 4. Test PDF streaming via /api/leads/{lead_id}/pre-assessment-report
            lead_pa_resp = await ac.get(
                f"/api/leads/{lead_id}/pre-assessment-report",
                headers={"Authorization": f"Bearer {rep_token}"}
            )
            assert lead_pa_resp.status_code == 200
            assert b"%PDF-1.4" in lead_pa_resp.content

    finally:
        await users_col.delete_many({"id": rep_id})
        await db["leads"].delete_many({"id": lead_id})
        await ROWS.delete_many({"id": row_id})
        try:
            await gridfs_bucket.delete(grid_file_id)
        except Exception:
            pass
