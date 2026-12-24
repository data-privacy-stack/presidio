"""Shared payment card number checks.

Used by ``CreditCardRecognizer`` to validate card numbers and by
recognizers whose patterns also match bare digit strings (US bank
account and driver license numbers) to avoid reporting a payment card
number under their own entity type as well. Keeping the issuer table
and the checksum in one place keeps the three recognizers in sync:
every issuer prefix and length combination invalidated elsewhere must
be one ``CreditCardRecognizer`` matches, so no span ends up with no
entity at all.
"""


def luhn_checksum(digits: str) -> bool:
    """Return True if ``digits`` passes the Luhn checksum (ISO/IEC 7812)."""
    total = 0
    for index, char in enumerate(reversed(digits)):
        digit = int(char)
        if index % 2 == 1:
            digit *= 2
            if digit > 9:
                digit -= 9
        total += digit
    return total % 10 == 0


def is_payment_card_number(digits: str) -> bool:
    """
    Return True if ``digits`` is a payment card number.

    The issuer prefix and length must match a payment card scheme
    (Visa, Mastercard, Amex, Discover, Diners Club, JCB, UnionPay or
    UATP) and the number must pass the Luhn checksum. ``digits`` must
    contain digits only; callers strip separators first if needed.
    """
    if not digits.isdigit():
        return False
    length = len(digits)
    prefix2 = int(digits[:2]) if length >= 2 else -1
    prefix3 = int(digits[:3]) if length >= 3 else -1
    prefix4 = int(digits[:4]) if length >= 4 else -1
    issuer_match = (
        # Visa
        (digits.startswith("4") and length in (13, 16, 19))
        # Mastercard, including the 2-series range 2221-2720
        or (51 <= prefix2 <= 55 and length == 16)
        or (2221 <= prefix4 <= 2720 and length == 16)
        # Amex
        or (prefix2 in (34, 37) and length == 15)
        # Discover
        or (
            (prefix4 == 6011 or prefix2 == 65 or 644 <= prefix3 <= 649)
            and length in (16, 19)
        )
        # Diners Club
        or ((300 <= prefix3 <= 305 or prefix2 in (36, 38)) and length == 14)
        # JCB
        or (prefix2 == 35 and 16 <= length <= 19)
        # UnionPay
        or (prefix2 == 62 and 16 <= length <= 19)
        # UATP
        or (digits.startswith("1") and length == 15)
    )
    return issuer_match and luhn_checksum(digits)
