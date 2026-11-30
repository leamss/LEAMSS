import pytest
import requests
import io
from datetime import datetime, timezone, timedelta

BASE_URL = "http://localhost:8001"

@pytest.fixture
def admin_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "admin@leamss.com",
        "password": "Admin@123"
    })
    assert res.status_code == 200, f"Admin login failed: {res.text}"
    return res.json().get("token")

def test_document_upload_records_realtime_datetime(admin_token):
    # 1. Fetch a case
    cases_res = requests.get(f"{BASE_URL}/api/cases", headers={"Authorization": f"Bearer {admin_token}"})
    assert cases_res.status_code == 200
    cases = cases_res.json()
    assert len(cases) > 0, "No cases found for testing"
    case_id = cases[0]["id"]

    # 2. Record time before upload
    before_upload = datetime.now(timezone.utc) - timedelta(seconds=5)

    # 3. Upload a test document
    file_bytes = b"Sample content to test real-time upload datetime recording"
    files = {
        "file": ("datetime_test_doc.png", io.BytesIO(file_bytes), "image/png")
    }
    data = {
        "case_id": case_id,
        "step_name": "Step 1: Document Collection",
        "document_type": "identity_proof"
    }

    upload_res = requests.post(
        f"{BASE_URL}/api/documents/upload",
        headers={"Authorization": f"Bearer {admin_token}"},
        files=files,
        data=data
    )
    assert upload_res.status_code == 200, f"Upload failed: {upload_res.text}"
    upload_data = upload_res.json()

    # Verify upload response contains uploaded_at
    docs = upload_data.get("documents") or ([upload_data.get("document")] if upload_data.get("document") else [upload_data])
    target_uploaded = docs[0]
    uploaded_at_str = target_uploaded.get("uploaded_at")
    assert uploaded_at_str, f"uploaded_at missing in upload response: {upload_data}"

    # Parse ISO 8601 datetime
    parsed_dt = datetime.fromisoformat(uploaded_at_str.replace("Z", "+00:00"))
    assert parsed_dt >= before_upload, f"uploaded_at {parsed_dt} is older than before_upload {before_upload}"
    assert parsed_dt <= datetime.now(timezone.utc) + timedelta(seconds=5)

    # 4. Check GET /api/documents/case/{case_id}
    list_res = requests.get(f"{BASE_URL}/api/documents/case/{case_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert list_res.status_code == 200
    all_docs = list_res.json()
    matching = next((d for d in all_docs if d.get("id") == target_uploaded.get("id")), None)
    matching_uploaded_at = matching.get("uploaded_at")
    assert matching_uploaded_at is not None
    parsed_matching_dt = datetime.fromisoformat(str(matching_uploaded_at).replace("Z", "+00:00"))
    assert abs((parsed_matching_dt - parsed_dt).total_seconds()) < 1

    # 5. Check GET /api/step-documents/case/{case_id}
    step_res = requests.get(f"{BASE_URL}/api/step-documents/case/{case_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert step_res.status_code == 200
    step_data = step_res.json()
    found_in_steps = False
    for step in step_data.get("steps", []):
        for doc in step.get("documents", []):
            if doc.get("id") == target_uploaded.get("id"):
                found_in_steps = True
                assert doc.get("uploaded_at") is not None
                # Check it is valid ISO string
                parsed_step_dt = datetime.fromisoformat(str(doc.get("uploaded_at")).replace("Z", "+00:00"))
                assert parsed_step_dt.year >= 2026
    # Note: if the step matches, it was found and validated
