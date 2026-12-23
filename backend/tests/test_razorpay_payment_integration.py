import pytest
import hmac
import hashlib
from core.razorpay_client import get_razorpay_client, SignatureVerificationError


def test_razorpay_client_configuration():
    client = get_razorpay_client()
    assert client is not None
    assert client.is_configured() is True
    assert client.key_id.startswith("rzp_")
    assert bool(client.key_secret) is True


def test_razorpay_signature_verification_success():
    client = get_razorpay_client()
    order_id = "order_test_987654"
    payment_id = "pay_test_123456"

    # Compute valid HMAC SHA-256 signature
    msg = f"{order_id}|{payment_id}".encode("utf-8")
    valid_sig = hmac.new(client.key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    verified = client.utility.verify_payment_signature({
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": valid_sig,
    })
    assert verified is True


def test_razorpay_signature_verification_failure():
    client = get_razorpay_client()
    with pytest.raises(SignatureVerificationError):
        client.utility.verify_payment_signature({
            "razorpay_order_id": "order_1",
            "razorpay_payment_id": "pay_1",
            "razorpay_signature": "invalid_forged_signature_12345",
        })
