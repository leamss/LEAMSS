import os
import fitz
import pytest
from routers.agreement_templates import (
    _find_agreement_logo_path,
    _render_agreement_pdf,
)

def test_find_agreement_logo_path():
    logo_path = _find_agreement_logo_path()
    assert logo_path is not None, "Logo path should be resolved"
    assert os.path.exists(logo_path), f"Logo path must exist on disk: {logo_path}"
    assert logo_path.endswith(".png")


def test_multi_page_pdf_has_logo_and_pagination_on_every_page(tmp_path):
    out_pdf = str(tmp_path / "test_multipage_agreement.pdf")
    
    # Build HTML that spans multiple pages
    paragraphs = []
    paragraphs.append("<h2>CLIENT DETAILS</h2>")
    paragraphs.append("<p><strong>Name</strong>: Test Client</p>")
    paragraphs.append("<p><u><strong>Residential Address:</strong></u> 123 Melbourne St</p>")
    paragraphs.append("<p><u><strong>Email:</strong></u> test@example.com</p>")
    paragraphs.append("<p><mark><strong>Annexure I: Application Procedure</strong></mark></p>")
    paragraphs.append("<ol><li>First obligation</li><li>Second obligation with <a href='https://example.com'>portal link</a></li></ol>")
    
    # Add repeated clauses to ensure multi-page document
    for i in range(1, 25):
        paragraphs.append(f"<h3>Clause {i}: Operational Guideline and Conditions</h3>")
        paragraphs.append(
            f"<p>This clause {i} defines mandatory conditions, obligations, and terms for service engagement. "
            "The client acknowledges and agrees to provide necessary documentation in a timely manner. "
            "All fee structures and payments are governed by the schedule annexed hereto.</p>"
        )

    agreement_doc = {
        "id": "agr_test_multi_123",
        "reference_id": "AGR-TEST-MULTI-9999",
        "country": "Australia",
        "visa_category": "GSM PR Subclass 189",
        "policy_variant": "Standard Full Service",
        "rendered_html": "\n".join(paragraphs),
        "status": "signed",
        "signed_by_typed_name": "Test Client",
        "signed_at": "2026-10-20 12:00:00",
        "signed_ip": "192.168.1.1",
        "installment_schedule": [
            {
                "step_order": 1,
                "name": "Initial Retainer",
                "milestone_name": "Initial Retainer",
                "percentage": 50,
                "amount": 50000,
                "due_date": "2026-11-01",
                "condition": "Upon Signing Agreement"
            },
            {
                "step_order": 2,
                "name": "Second Installment",
                "milestone_name": "Second Installment",
                "percentage": 50,
                "amount": 50000,
                "due_date": "2026-12-01",
                "condition": "Upon Positive Skill Assessment"
            }
        ],
        "variables_used": {
            "proposal_final_amount": 100000
        }
    }

    _render_agreement_pdf(agreement_doc, out_pdf)
    assert os.path.exists(out_pdf)

    # Open with fitz / PyMuPDF to inspect pages and embedded images
    doc = fitz.open(out_pdf)
    total_pages = len(doc)
    assert total_pages >= 2, f"Document should have at least 2 pages, got {total_pages}"

    for page_idx in range(total_pages):
        page = doc[page_idx]
        text = page.get_text()

        # Check running header on EVERY page
        assert "LADHANI EDUCATION & MIGRATION SERVICES PVT LTD" in text, f"Company name missing on page {page_idx+1}"
        assert "AGR-TEST-MULTI-9999" in text, f"Reference ID missing on page {page_idx+1}"

        # Check running footer pagination on EVERY page
        expected_page_str = f"Page {page_idx+1} of {total_pages}"
        assert expected_page_str in text, f"Pagination '{expected_page_str}' missing on page {page_idx+1}"
        assert "CONFIDENTIAL & BINDING" in text, f"Confidential notice missing on page {page_idx+1}"

        # Check that company logo image is present on EVERY page
        img_list = page.get_images(full=True)
        assert len(img_list) >= 1, f"Page {page_idx+1} must contain the logo image"

    doc.close()


def test_html_table_and_formatting_preservation(tmp_path):
    out_pdf = str(tmp_path / "test_table_agreement.pdf")
    html_content = """
    <h2>FEE SUMMARY &amp; PARTICULARS</h2>
    <table border="1">
      <tr><th>Fee Item</th><th>Amount</th><th>Status</th></tr>
      <tr><td>Assessment Fee</td><td>Rs. 25,000</td><td>Paid</td></tr>
      <tr><td>State Nomination</td><td>Rs. 15,000</td><td>Pending</td></tr>
    </table>
    <p><u>Special Note:</u> Review all items before signing.</p>
    """

    agreement_doc = {
        "id": "agr_test_table_456",
        "reference_id": "AGR-TEST-TABLE-1111",
        "country": "Canada",
        "visa_category": "Express Entry",
        "policy_variant": "Executive",
        "rendered_html": html_content,
        "status": "pending_signature",
        "client_name": "Jane Doe",
    }

    _render_agreement_pdf(agreement_doc, out_pdf)
    assert os.path.exists(out_pdf)

    doc = fitz.open(out_pdf)
    assert len(doc) >= 1
    page1_text = doc[0].get_text()
    assert "FEE SUMMARY & PARTICULARS" in page1_text
    assert "Assessment Fee" in page1_text
    assert "State Nomination" in page1_text
    assert "Special Note:" in page1_text
    doc.close()
