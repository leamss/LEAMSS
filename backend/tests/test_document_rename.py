import pytest
import requests
import io
import os

BASE_URL = "http://localhost:8001"

@pytest.fixture
def admin_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "admin@leamss.com",
        "password": "Admin@123"
    })
    assert res.status_code == 200, f"Admin login failed: {res.text}"
    return res.json().get("token")

@pytest.fixture
def client_token():
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "client@example.com",
        "password": "password"
    })
    if res.status_code == 200:
        return res.json().get("token")
    # Fallback to test client credentials if exist
    res = requests.post(f"{BASE_URL}/api/auth/login", json={
        "email": "client@test.com",
        "password": "Password123!"
    })
    if res.status_code == 200:
        return res.json().get("token")
    return None

def test_upload_and_rename_document_flow(admin_token):
    # 1. Find a case
    cases_res = requests.get(f"{BASE_URL}/api/cases", headers={"Authorization": f"Bearer {admin_token}"})
    assert cases_res.status_code == 200
    cases = cases_res.json()
    assert len(cases) > 0, "No cases found for testing"
    case_id = cases[0]["id"]

    # 2. Upload a test document with a custom filename
    file_bytes = b"Sample document content for rename test"
    files = {
        "file": ("raw_upload_snapshot_2026.png", io.BytesIO(file_bytes), "image/png")
    }
    data = {
        "case_id": case_id,
        "step_name": "Step 1: Document Collection",
        "document_type": "passport",
        "custom_filename": "Passport - Official Copy"
    }

    upload_res = requests.post(
        f"{BASE_URL}/api/documents/upload",
        headers={"Authorization": f"Bearer {admin_token}"},
        files=files,
        data=data
    )
    assert upload_res.status_code == 200, f"Upload failed: {upload_res.text}"
    upload_data = upload_res.json()
    doc_id = upload_data.get("id") or upload_data.get("document", {}).get("id") or (upload_data.get("documents", [{}])[0].get("id") if "documents" in upload_data else None)
    assert doc_id, f"Could not retrieve doc_id from {upload_data}"

    # 3. Check case documents list: should have extension preserved: 'Passport - Official Copy.png'
    doc_list_res = requests.get(f"{BASE_URL}/api/documents/case/{case_id}", headers={"Authorization": f"Bearer {admin_token}"})
    assert doc_list_res.status_code == 200
    all_docs = doc_list_res.json()
    target_doc = next((d for d in all_docs if d["id"] == doc_id), None)
    assert target_doc is not None, f"Document {doc_id} not found in case documents"
    assert target_doc["filename"] == "Passport - Official Copy.png"
    assert target_doc.get("original_filename") == "raw_upload_snapshot_2026.png"

    # 4. Rename the document using PATCH /api/documents/{doc_id}/rename without extension
    rename_res = requests.patch(
        f"{BASE_URL}/api/documents/{doc_id}/rename",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"new_name": "Applicant_Passport_Final"}
    )
    assert rename_res.status_code == 200, f"Rename failed: {rename_res.text}"
    rename_data = rename_res.json()
    assert rename_data["filename"] == "Applicant_Passport_Final.png"
    assert rename_data["custom_filename"] == "Applicant_Passport_Final.png"

    # 5. Check empty name validation (should fail with 400)
    invalid_rename = requests.patch(
        f"{BASE_URL}/api/documents/{doc_id}/rename",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"new_name": "   "}
    )
    assert invalid_rename.status_code == 400

    # 6. Verify download returns updated filename in Content-Disposition
    download_res = requests.get(
        f"{BASE_URL}/api/documents/download/{doc_id}",
        headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert download_res.status_code in [200, 402] # 402 if locked by payment in test environment
    if download_res.status_code == 200:
        content_disp = download_res.headers.get("content-disposition", "")
        assert "Applicant_Passport_Final.png" in content_disp

    # 7. Rename again with explicit extension
    rename_res2 = requests.patch(
        f"{BASE_URL}/api/documents/{doc_id}/rename",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"new_name": "Passport - Front and Back.png"}
    )
    assert rename_res2.status_code == 200
    assert rename_res2.json()["filename"] == "Passport - Front and Back.png"
