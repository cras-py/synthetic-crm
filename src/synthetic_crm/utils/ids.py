"""Deterministic 18-character Salesforce ID generator with valid case-insensitive checksum."""

from __future__ import annotations

BASE62 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
CHECKSUM_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"

PREFIXES: dict[str, str] = {
    "user": "005",
    "product": "01t",
    "account": "001",
    "contact": "003",
    "lead": "00Q",
    "opportunity": "006",
    "opportunity_line_item": "00k",
    "opportunity_line_item_history": "a0H",
    "quote": "a0Q",
    "quote_line": "a0L",
    "contract": "800",
    "subscription": "a0S",
}


def _sf_checksum(id15: str) -> str:
    """Compute the standard 3-character Salesforce 18-char ID suffix."""
    suffix_chars: list[str] = []
    for chunk_idx in range(3):
        flags = 0
        chunk = id15[chunk_idx * 5 : (chunk_idx + 1) * 5]
        for bit_idx, ch in enumerate(chunk):
            if "A" <= ch <= "Z":
                flags |= 1 << bit_idx
        suffix_chars.append(CHECKSUM_ALPHABET[flags])
    return "".join(suffix_chars)


def _to_base62(num: int, width: int = 9) -> str:
    chars = ["0"] * width
    n = num
    for i in range(width - 1, -1, -1):
        chars[i] = BASE62[n % 62]
        n //= 62
    return "".join(chars)


class SalesforceIdGenerator:
    """Generates deterministic, unique 18-character Salesforce IDs per object prefix."""

    def __init__(self, pod_code: str = "8Z0") -> None:
        self._pod_code = pod_code
        self._counters: dict[str, int] = {}

    def next_id(self, object_type: str) -> str:
        prefix = PREFIXES[object_type]
        count = self._counters.get(object_type, 0) + 1
        self._counters[object_type] = count
        # Mix counter lightly via deterministic permutation so IDs look realistic
        mixed = (count * 104729 + 17) % (62**6)
        body = _to_base62(count, 3) + _to_base62(mixed, 6)
        id15 = f"{prefix}{self._pod_code}{body}"
        return id15 + _sf_checksum(id15)

    def next_batch(self, object_type: str, n: int) -> list[str]:
        return [self.next_id(object_type) for _ in range(n)]
