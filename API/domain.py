"""Domain rules and value objects.

The names here come from our DDD domain model (Money, IBAN, RiskCheckResult,
CustomerStatus, PaymentStatus ...). The Flask routes in app.py only call these
functions, so the business rules are in one place.
"""

import random
import re
from datetime import date
from decimal import Decimal, InvalidOperation

CURRENCIES = ("EUR", "HUF")
ACCOUNT_TYPES = ("CURRENT", "SAVINGS")
DOCUMENT_TYPES = ("PASSPORT", "ID_CARD")

# Default daily limit for a new account (BPMN: "generate the IBAN and limits")
DAILY_LIMITS = {"EUR": Decimal("2000.00"), "HUF": Decimal("800000.00")}

# Simple fraud rule (velocity): too many payments in a short time
FRAUD_MAX_PAYMENTS = 5
FRAUD_WINDOW_MINUTES = 10
FRAUD_THRESHOLD = 70

FINNOVA_BANK_CODE = "99900010"   # fictional bank code inside our IBANs

# Wallet context: default daily limit of a new wallet (lower than an account)
# and the most one card top-up can be
WALLET_DAILY_LIMITS = {"EUR": Decimal("1000.00"), "HUF": Decimal("400000.00")}
MAX_TOPUP = {"EUR": Decimal("1000.00"), "HUF": Decimal("400000.00")}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-zA-Z]{2,}$")
PHONE_RE = re.compile(r"^\+[0-9]{8,15}$")
COUNTRY_RE = re.compile(r"^[A-Z]{2}$")
AMOUNT_RE = re.compile(r"^[0-9]{1,12}\.[0-9]{2}$")


class ValidationError(Exception):
    """Raised when a field in the request is missing or wrong (HTTP 400)."""


class BusinessRuleError(Exception):
    """Raised when a domain rule is broken. Carries the HTTP status and code."""

    def __init__(self, status, code, message):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


# ---------------------------------------------------------------------------
# Money value object
# ---------------------------------------------------------------------------
# In the database we store money as whole cents (integers), so there is never
# a rounding problem. In the API it is {"amount": "25.00", "currency": "EUR"}.

def money_to_json(cents, currency):
    return {"amount": f"{Decimal(cents) / 100:.2f}", "currency": currency}


def parse_money(value, field):
    """Check a Money object from the request and return (cents, currency)."""
    if not isinstance(value, dict):
        raise ValidationError(f"{field}: must be an object with amount and currency")
    amount = value.get("amount")
    currency = value.get("currency")
    if not isinstance(amount, str) or not AMOUNT_RE.match(amount):
        raise ValidationError(f"{field}.amount: must be a string with 2 decimals, for example \"25.00\"")
    if currency not in CURRENCIES:
        raise ValidationError(f"{field}.currency: must be EUR or HUF")
    try:
        cents = int(Decimal(amount) * 100)
    except InvalidOperation:
        raise ValidationError(f"{field}.amount: not a number")
    if cents <= 0:
        raise ValidationError(f"{field}.amount: must be greater than 0")
    return cents, currency


# ---------------------------------------------------------------------------
# IBAN value object
# ---------------------------------------------------------------------------

def normalise_iban(iban):
    return iban.replace(" ", "").upper()


def _iban_mod97(text):
    # move the first 4 characters to the end and turn letters into numbers (A=10 ... Z=35)
    rearranged = text[4:] + text[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97


def is_valid_iban(iban):
    iban = normalise_iban(iban)
    if not re.match(r"^[A-Z]{2}[0-9]{2}[A-Z0-9]{11,30}$", iban):
        return False
    return _iban_mod97(iban) == 1


def make_iban(account_number):
    """Build a Hungarian IBAN (28 characters) with correct check digits."""
    bban = FINNOVA_BANK_CODE + account_number.zfill(16)
    check = 98 - _iban_mod97("HU00" + bban)
    return f"HU{check:02d}{bban}"


def new_account_number():
    return "".join(random.choice("0123456789") for _ in range(16))


# ---------------------------------------------------------------------------
# Customer Onboarding rules
# ---------------------------------------------------------------------------

def _text(obj, key, field, max_len=100):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"{field}.{key}: is required")
    if len(value) > max_len:
        raise ValidationError(f"{field}.{key}: must be at most {max_len} characters")
    return value.strip()


def _date(obj, key, field):
    value = obj.get(key)
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValidationError(f"{field}.{key}: must be a date like 2000-01-31")


def _section(data, name):
    section = data.get(name)
    if not isinstance(section, dict):
        raise ValidationError(f"{name}: is required")
    return section


def validate_new_customer(data, today=None):
    """Check the create customer request and return a flat dict for the database."""
    today = today or date.today()

    personal = _section(data, "personalDetails")
    contact = _section(data, "contactInfo")
    address = _section(data, "address")
    document = _section(data, "identityDocument")

    first_name = _text(personal, "firstName", "personalDetails", 50)
    last_name = _text(personal, "lastName", "personalDetails", 50)
    birth = _date(personal, "dateOfBirth", "personalDetails")
    nationality = _text(personal, "nationality", "personalDetails", 2)
    if not COUNTRY_RE.match(nationality):
        raise ValidationError("personalDetails.nationality: must be a 2 letter country code like HU")

    # rule: the customer must be an adult
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    if age < 18:
        raise ValidationError("personalDetails.dateOfBirth: the customer must be at least 18 years old")

    email = _text(contact, "email", "contactInfo", 254).lower()
    if not EMAIL_RE.match(email):
        raise ValidationError("contactInfo.email: not a valid e-mail address")
    phone = _text(contact, "phoneNumber", "contactInfo", 16)
    if not PHONE_RE.match(phone):
        raise ValidationError("contactInfo.phoneNumber: must look like +36301234567")

    street = _text(address, "street", "address")
    city = _text(address, "city", "address", 50)
    postal_code = _text(address, "postalCode", "address", 10)
    country = _text(address, "country", "address", 2)
    if not COUNTRY_RE.match(country):
        raise ValidationError("address.country: must be a 2 letter country code like HU")

    doc_type = document.get("documentType")
    if doc_type not in DOCUMENT_TYPES:
        raise ValidationError("identityDocument.documentType: must be PASSPORT or ID_CARD")
    doc_number = _text(document, "documentNumber", "identityDocument", 20)
    if len(doc_number) < 5:
        raise ValidationError("identityDocument.documentNumber: must be at least 5 characters")
    expiry = _date(document, "expiryDate", "identityDocument")
    # rule: an expired document cannot be used for KYC
    if expiry <= today:
        raise ValidationError("identityDocument.expiryDate: the document is expired")

    return {
        "first_name": first_name, "last_name": last_name,
        "date_of_birth": birth.isoformat(), "nationality": nationality,
        "email": email, "phone_number": phone,
        "street": street, "city": city, "postal_code": postal_code, "country": country,
        "document_type": doc_type, "document_number": doc_number,
        "document_expiry": expiry.isoformat(),
    }


def can_open_account(customer_status):
    # rule from the Customer aggregate: only verified customers get an account
    return customer_status in ("VERIFIED", "ACTIVE")


def mask(value):
    return "*" * max(len(value) - 4, 0) + value[-4:]


# ---------------------------------------------------------------------------
# Payments: risk check (RiskCheckResult value object)
# ---------------------------------------------------------------------------

def risk_check(amount_cents, balance_cents, spent_today_cents, daily_limit_cents, recent_payments):
    """Return the RiskCheckResult as a dict and the rejection reason (or None)."""
    enough_balance = balance_cents >= amount_cents
    within_limit = spent_today_cents + amount_cents <= daily_limit_cents

    fraud_score = 10
    if recent_payments >= FRAUD_MAX_PAYMENTS:
        fraud_score += 70

    approved = enough_balance and within_limit and fraud_score < FRAUD_THRESHOLD

    reason = None
    if not enough_balance:
        reason = "INSUFFICIENT_FUNDS"
    elif not within_limit:
        reason = "DAILY_LIMIT_EXCEEDED"
    elif fraud_score >= FRAUD_THRESHOLD:
        reason = "FRAUD_SUSPECTED"

    result = {
        "enoughBalance": enough_balance,
        "withinLimit": within_limit,
        "fraudScore": fraud_score,
        "approved": approved,
    }
    return result, reason


# ---------------------------------------------------------------------------
# Wallet context
# ---------------------------------------------------------------------------

def to_cents(amount):
    return int(amount * 100)


def can_open_wallet(customer_status):
    # same rule as for bank accounts: only verified customers
    return can_open_account(customer_status)


def check_topup(amount_cents, currency, wallet):
    """Rules for starting a top-up. Raises BusinessRuleError if one is broken."""
    if wallet["status"] != "ACTIVE":
        raise BusinessRuleError(409, "WALLET_FROZEN", "This wallet is frozen and cannot be topped up")
    if currency != wallet["currency"]:
        raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                f"The top-up currency must be the wallet currency ({wallet['currency']})")
    if amount_cents > to_cents(MAX_TOPUP[currency]):
        raise BusinessRuleError(422, "TOPUP_TOO_LARGE",
                                f"One top-up can be at most {MAX_TOPUP[currency]} {currency}")


# ---------------------------------------------------------------------------
# Wallet context: P2P transfers
# ---------------------------------------------------------------------------

WALLET_ID_RE = re.compile(r"^WAL-[A-Z0-9]{4,}$")
DEFAULT_TRANSFER_NOTE = "P2P transfer"


def parse_receiver(value):
    """The receiver of a transfer is one text field: a wallet ID, a phone number
    or an e-mail address. Return (kind, normalised value)."""
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("to: is required (a wallet ID, a phone number like +36301234567 or an e-mail)")
    text = value.strip()
    if WALLET_ID_RE.match(text.upper()):
        return "walletId", text.upper()
    if "@" in text:
        if not EMAIL_RE.match(text):
            raise ValidationError("to: not a valid e-mail address")
        return "email", text.lower()
    phone = re.sub(r"[\s\-()]", "", text)   # people type "+36 30 123 4567"
    if PHONE_RE.match(phone):
        return "phone", phone
    raise ValidationError("to: must be a wallet ID (WAL-...), a phone number like +36301234567 or an e-mail")


def parse_note(value, default=DEFAULT_TRANSFER_NOTE):
    if value is None or (isinstance(value, str) and not value.strip()):
        return default
    if not isinstance(value, str) or len(value.strip()) > 140:
        raise ValidationError("note: must be a text of at most 140 characters")
    return value.strip()


def check_wallet_payment(sender, receiver, currency):
    """Rules for moving money from one wallet to another (P2P and QR).
    Raises BusinessRuleError if one is broken. The risk check comes after this."""
    if sender["wallet_id"] == receiver["wallet_id"]:
        raise BusinessRuleError(422, "SAME_WALLET", "You cannot send money to your own wallet")
    if sender["status"] != "ACTIVE":
        raise BusinessRuleError(409, "WALLET_FROZEN", "Your wallet is frozen and cannot send money")
    if receiver["status"] != "ACTIVE":
        raise BusinessRuleError(409, "RECEIVER_WALLET_FROZEN", "The receiver's wallet is frozen")
    if currency != sender["currency"]:
        raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                f"The amount must be in the wallet currency ({sender['currency']})")
    if receiver["currency"] != sender["currency"]:
        raise BusinessRuleError(422, "CURRENCY_MISMATCH", "The receiver's wallet uses a different currency")


# ---------------------------------------------------------------------------
# Wallet context: QR payments
# ---------------------------------------------------------------------------

DEFAULT_QR_NOTE = "QR payment"


def check_qr_request(wallet, currency):
    """Rules for making a QR payment request (the receiver's side)."""
    if wallet["status"] != "ACTIVE":
        raise BusinessRuleError(409, "WALLET_FROZEN", "This wallet is frozen and cannot receive money")
    if currency != wallet["currency"]:
        raise BusinessRuleError(422, "CURRENCY_MISMATCH",
                                f"The amount must be in the wallet currency ({wallet['currency']})")


def qr_status(status, expires_unix, now_unix):
    """A PENDING code whose 10 minutes are over counts as EXPIRED, even if the
    database row was not updated yet."""
    if status == "PENDING" and now_unix >= expires_unix:
        return "EXPIRED"
    return status


def check_qr_payable(status):
    if status == "PAID":
        raise BusinessRuleError(409, "QR_ALREADY_PAID", "This QR code was already paid")
    if status == "EXPIRED":
        raise BusinessRuleError(409, "QR_EXPIRED", "This QR code has expired, ask the receiver for a new one")
    if status == "CANCELLED":
        raise BusinessRuleError(409, "QR_CANCELLED", "The receiver cancelled this QR code")


# ---------------------------------------------------------------------------
# Wallet context: payment history
# ---------------------------------------------------------------------------

TX_TYPES = ("TOPUP", "P2P_OUT", "P2P_IN", "QR_PAY", "QR_RECEIVE", "CHAIN_OUT", "CHAIN_IN")
TX_STATUSES = ("COMPLETED", "FAILED", "REJECTED")


def parse_history_filters(args):
    """Check the query parameters of the wallet history. Return a dict."""
    types = []
    for part in ",".join(args.getlist("type")).split(","):
        part = part.strip().upper()
        if not part:
            continue
        if part not in TX_TYPES:
            raise ValidationError(f"type: must be one or more of {', '.join(TX_TYPES)} (comma separated)")
        types.append(part)

    status = args.get("status")
    if status is not None:
        status = status.upper()
        if status not in TX_STATUSES:
            raise ValidationError(f"status: must be {', '.join(TX_STATUSES)}")

    dates = {}
    for key in ("from", "to"):
        value = args.get(key)
        if value:
            try:
                dates[key] = date.fromisoformat(value)
            except ValueError:
                raise ValidationError(f"{key}: must be a date like 2026-10-31")
    if "from" in dates and "to" in dates and dates["from"] > dates["to"]:
        raise ValidationError("from: must be before or the same as to")

    try:
        page = int(args.get("page", 1))
        size = int(args.get("size", 20))
    except ValueError:
        raise ValidationError("page and size: must be whole numbers")
    if page < 1 or not 1 <= size <= 100:
        raise ValidationError("page must be 1 or more, size must be between 1 and 100")

    return {"types": types, "status": status, "from": dates.get("from"), "to": dates.get("to"),
            "page": page, "size": size}
