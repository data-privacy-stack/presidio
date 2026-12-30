"""Shift dates while preserving intervals between full dates."""

import hmac
import re
from datetime import date, datetime, timedelta

from presidio_anonymizer.entities import InvalidParamError
from presidio_anonymizer.operators import Operator, OperatorType


def _offset(params: dict) -> int:
    if "shift_days" in params:
        return params["shift_days"]
    limit = params.get("max_days", 365)
    digest = hmac.digest(
        params["key"].encode(), params["subject_id"].encode(), "sha256"
    )
    index = int.from_bytes(digest, "big") % (2 * limit)
    return index - limit if index < limit else index - limit + 1


def _shift(text: str, delta: timedelta, day_first: bool) -> str:
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}", text):
        return (date.fromisoformat(text + "-01") + delta).isoformat()[:7]

    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[Tt ].+)?", text):
        datetime.fromisoformat(text)
        return (date.fromisoformat(text[:10]) + delta).isoformat() + text[10:]

    if "/" in text:
        pattern = "%d/%m/%Y" if day_first else "%m/%d/%Y"
        shifted = datetime.strptime(text, pattern) + delta
        first, second = (
            (shifted.day, shifted.month) if day_first else (shifted.month, shifted.day)
        )
        left, right, _ = text.split("/")
        return f"{first:0{len(left)}d}/{second:0{len(right)}d}/{shifted.year:04d}"

    if "," in text:
        shifted = datetime.strptime(text, "%b %d, %Y") + delta
        width = 2 if text.split()[1].startswith("0") else 1
        return f"{shifted:%b} {shifted.day:0{width}d}, {shifted.year:04d}"

    shifted = datetime.strptime(text, "%d %B %Y") + delta
    width = 2 if text.startswith("0") else 1
    return f"{shifted.day:0{width}d} {shifted:%B} {shifted.year:04d}"


class DateShift(Operator):
    """Shift dates by a fixed or subject-specific number of days."""

    def validate(self, params: dict = None) -> None:
        """Check offset and parsing options.

        :param params: Date shift configuration.
        """
        params = params or {}
        if "shift_days" in params:
            if "key" in params or "subject_id" in params:
                raise InvalidParamError("Choose shift_days or key and subject_id")
            if type(params["shift_days"]) is not int or not params["shift_days"]:
                raise InvalidParamError("shift_days must be a nonzero integer")
        else:
            for field in ("key", "subject_id"):
                if not isinstance(params.get(field), str) or not params[field]:
                    raise InvalidParamError(f"{field} must be a nonempty string")
        limit = params.get("max_days", 365)
        if type(limit) is not int or limit < 1:
            raise InvalidParamError("max_days must be a positive integer")
        if not isinstance(params.get("day_first", False), bool):
            raise InvalidParamError("day_first must be a boolean")
        if params.get("on_unparsed", "replace") not in ("replace", "redact", "keep"):
            raise InvalidParamError("on_unparsed must be replace, redact or keep")

    def operate(self, text: str, params: dict = None) -> str:
        """Shift one date, preserving any ISO time and zone suffix.

        :param text: Original date.
        :param params: Validated date shift options.
        """
        try:
            return _shift(
                text, timedelta(days=_offset(params)), params.get("day_first", False)
            )
        except (ValueError, OverflowError):
            mode = params.get("on_unparsed", "replace")
            if mode == "keep":
                return text
            return "" if mode == "redact" else "<DATE_TIME>"

    def operator_name(self) -> str:
        """Return the configuration name."""
        return "date_shift"

    def operator_type(self) -> OperatorType:
        """Return the operator category."""
        return OperatorType.Anonymize
