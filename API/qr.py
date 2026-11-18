"""QR payment codes: our own signed text format (see Wallet/docs/qr-format.md).

    FNQR|1|QR-7F3A9C21|WAL-DEMO0002|12.50|EUR|1792405860|9c1e5f0a7b2d48e6a3c0f9b1d2e4a6c8

    1 service tag   2 version   3 QR request ID   4 receiver wallet
    5 amount        6 currency  7 expires at (unix time)
    8 signature: HMAC-SHA256 of fields 1 to 7 joined with "|", first 16 bytes as hex

Only the server knows the secret, so only the server can make or check a code.
If someone changes the amount (or anything else) in the code, the signature
does not match any more and the payment is refused.
"""

import base64
import hashlib
import hmac
import io
import os
import time

import qrcode
import qrcode.constants

TAG = "FNQR"
VERSION = "1"
VALID_SECONDS = 10 * 60          # a QR code is valid for 10 minutes
QR_SECRET = os.environ.get("FINNOVA_QR_SECRET", "finnova-qr-demo-secret")


class InvalidQR(Exception):
    """The text is not one of our QR codes, or the signature is wrong."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def unix_now():
    # one place for the clock, so the tests can move it forward
    return int(time.time())


def _signature(fields):
    message = "|".join(fields).encode()
    return hmac.new(QR_SECRET.encode(), message, hashlib.sha256).digest()[:16].hex()


def build(qr_id, wallet_id, amount, currency, expires_unix):
    """Return the signed QR text. amount is the Money string, for example "12.50"."""
    fields = [TAG, VERSION, qr_id, wallet_id, amount, currency, str(expires_unix)]
    return "|".join(fields + [_signature(fields)])


def parse(text):
    """Check the format and the signature. Return the fields as a dict.
    The caller still has to compare them with the database row."""
    if not isinstance(text, str):
        raise InvalidQR("INVALID_QR", "qrContent: is required")
    parts = text.strip().split("|")
    if len(parts) != 8 or parts[0] != TAG:
        raise InvalidQR("INVALID_QR", "This is not a FinNova QR payment code")
    if parts[1] != VERSION:
        raise InvalidQR("INVALID_QR", f"QR code version {parts[1]} is not supported")
    # compare_digest takes the same time for every input, so the signature
    # cannot be guessed one character at a time
    if not hmac.compare_digest(_signature(parts[:7]), parts[7].lower()):
        raise InvalidQR("INVALID_QR_SIGNATURE", "The QR code was changed or not made by FinNova, it cannot be paid")
    try:
        expires = int(parts[6])
    except ValueError:
        raise InvalidQR("INVALID_QR", "The QR code has a wrong expiry time")
    return {"qrId": parts[2], "walletId": parts[3], "amount": parts[4], "currency": parts[5],
            "expiresUnix": expires}


def png(text):
    """The QR code as PNG bytes. Error correction M, the same as the EPC QR code."""
    code = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, box_size=8, border=4)
    code.add_data(text)
    code.make(fit=True)
    buffer = io.BytesIO()
    code.make_image(fill_color="black", back_color="white").save(buffer, format="PNG")
    return buffer.getvalue()


def png_data_url(text):
    # the React page can show this directly in an <img src="...">
    return "data:image/png;base64," + base64.b64encode(png(text)).decode()
