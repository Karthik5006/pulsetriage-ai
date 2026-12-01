"""Deterministic PII & secret redaction before any outbound LLM call."""
from __future__ import annotations

from dataclasses import dataclass
import re

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("API_KEY", re.compile(r"\b(?:sk|pk|rk|ghp|xoxb)_[A-Za-z0-9_\-]{12,}\b")),
    ("CREDIT_CARD", re.compile(r"\b(?:\d[ -]*?){13,16}\b")),
    ("SSN", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(\d{3}\)|\d{3})[\s.-]?\d{3}[\s.-]?\d{4}(?!\w)")),
    ("IPV4", re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")),
)


@dataclass(frozen=True)
class RedactionResult:
    masked_text: str
    counts: dict[str, int]
    total_redactions: int


def redact_pii(text: str) -> RedactionResult:
    """Mask common PII and credentials with typed placeholders."""
    masked = text
    counts: dict[str, int] = {}
    for label, pattern in _PATTERNS:
        counter = 0

        def _replace(match: re.Match[str], _label: str = label) -> str:
            nonlocal counter
            # Avoid false positives on order/invoice numbers for credit-card regex.
            if _label == "CREDIT_CARD":
                digits = re.sub(r"\D", "", match.group(0))
                if not (13 <= len(digits) <= 16 and _luhn_valid(digits)):
                    return match.group(0)
            counter += 1
            return f"[{_label}_{counter}]"

        masked = pattern.sub(_replace, masked)
        if counter:
            counts[label] = counter
    return RedactionResult(
        masked_text=masked,
        counts=counts,
        total_redactions=sum(counts.values()),
    )


def _luhn_valid(digits: str) -> bool:
    total = 0
    reverse = digits[::-1]
    for idx, ch in enumerate(reverse):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0
