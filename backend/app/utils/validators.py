import re

PHONE_RE = re.compile(r"^\+?[0-9]{10,15}$")
TEN_DIGIT_RE = re.compile(r"^[0-9]{10}$")
EMAIL_LOCAL_RE = re.compile(r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~.-]+$")
DOMAIN_LABEL_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$")
TLD_RE = re.compile(r"^[A-Za-z]{2,63}$")


def normalize_email(raw_email: str | None) -> str:
    return (raw_email or "").strip().lower()


def is_valid_email(raw_email: str | None) -> bool:
    cleaned = normalize_email(raw_email)
    if not cleaned or len(cleaned) > 160 or re.search(r"\s", cleaned):
        return False
    if cleaned.count("@") != 1:
        return False
    local, domain = cleaned.split("@", 1)
    if (
        not local
        or len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or not EMAIL_LOCAL_RE.match(local)
    ):
        return False
    if (
        not domain
        or len(domain) > 253
        or domain.startswith(".")
        or domain.endswith(".")
        or ".." in domain
    ):
        return False
    labels = domain.split(".")
    if len(labels) < 2:
        return False
    if any(not DOMAIN_LABEL_RE.match(label) for label in labels):
        return False
    return bool(TLD_RE.match(labels[-1]))


def validate_login_whatsapp_number(
    raw_phone: str | None,
) -> tuple[str | None, list[str], str | None]:
    """
    Validate exact 10-digit WhatsApp input at the login API boundary, then
    expand canonical (+91, 91, 10-digit) variants for matching existing DB rows.
    """
    val = (raw_phone or "").strip()
    if not val:
        return None, [], "Please enter your WhatsApp number."
    if not TEN_DIGIT_RE.match(val):
        return None, [], "WhatsApp number must contain exactly 10 digits."
    e164 = f"+91{val}"
    return e164, [e164, f"91{val}", val], None


def normalize_phone(raw_phone: str | None) -> str:
    """Normalize phone/WhatsApp number by stripping spaces, hyphens, and parentheses."""
    if not raw_phone:
        return ""
    cleaned = re.sub(r"[\s\-().]", "", raw_phone.strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    return cleaned


def is_valid_phone(raw_phone: str | None) -> bool:
    normalized = normalize_phone(raw_phone)
    return bool(PHONE_RE.match(normalized))


def is_strict_ten_digit_phone(raw_phone: str | None) -> bool:
    """Validate strictly 10 numeric digits (0-9 only, no country code, spaces, or symbols)."""
    if not isinstance(raw_phone, str):
        return False
    return bool(TEN_DIGIT_RE.match(raw_phone))


def normalize_indian_e164_phone(
    raw_phone: str | None,
) -> tuple[str | None, list[str], str | None]:
    """
    Validate and normalize a WhatsApp phone number to E.164 (+91XXXXXXXXXX), enforcing
    an exact 10-digit subscriber number (optional +91 / 91 Indian prefix).
    Returns (e164, lookup_variants, error_message).
    """
    cleaned = normalize_phone(raw_phone)
    if not cleaned:
        return None, [], "WhatsApp phone number is required."

    if cleaned.startswith("+"):
        digits = cleaned[1:]
        if not digits.isdigit():
            return (
                None,
                [],
                "WhatsApp phone number must contain only digits (optional +91 prefix).",
            )
        if not (digits.startswith("91") and len(digits) == 12):
            return (
                None,
                [],
                "WhatsApp phone number must be 10 digits (optional +91 prefix).",
            )
        local_10 = digits[2:]
    else:
        if not cleaned.isdigit():
            return (
                None,
                [],
                "WhatsApp phone number must contain only digits (optional +91 prefix).",
            )
        if len(cleaned) == 10:
            local_10 = cleaned
        elif len(cleaned) == 12 and cleaned.startswith("91"):
            local_10 = cleaned[2:]
        else:
            return (
                None,
                [],
                "WhatsApp phone number must be 10 digits (optional +91 prefix).",
            )

    if not TEN_DIGIT_RE.match(local_10):
        return (
            None,
            [],
            "WhatsApp phone number must be 10 digits (optional +91 prefix).",
        )

    e164 = f"+91{local_10}"
    variants = [e164, f"91{local_10}", local_10]
    return e164, variants, None


def phone_lookup_variants(raw_phone: str | None) -> list[str]:
    """Return canonical E.164 and legacy digit variants for duplicate/lookup matching."""
    e164, variants, _ = normalize_indian_e164_phone(raw_phone)
    if variants:
        return variants
    cleaned = normalize_phone(raw_phone)
    if not cleaned:
        return []
    digits = "".join(ch for ch in cleaned if ch.isdigit())
    out = [cleaned]
    if digits and digits != cleaned:
        out.append(digits)
    if digits and f"+{digits}" not in out:
        out.append(f"+{digits}")
    return out


def to_whatsapp_e164_digits(raw_phone: str | None, default_country_code: str = "91") -> str:
    """Convert phone number to Meta WhatsApp Cloud API digits-only international format."""
    normalized = normalize_phone(raw_phone)
    digits = "".join(ch for ch in normalized if ch.isdigit())
    if len(digits) == 10:
        return f"{default_country_code}{digits}"
    return digits
