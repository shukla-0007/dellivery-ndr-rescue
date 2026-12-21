"""Which region a pincode belongs to, from its first two digits (India Post's postal circles).

The TMS pincode endpoint only says valid/serviceable, so a Mumbai pincode would be accepted for a
Hyderabad address. We compare the region of the new pincode with the region of the shipment's
original pincode and ask the customer to check when they differ."""
from __future__ import annotations

_RANGES = [
    (11, 11, "Delhi"), (12, 13, "Haryana"), (14, 16, "Punjab"), (17, 17, "Himachal Pradesh"),
    (18, 19, "Jammu & Kashmir"), (20, 28, "Uttar Pradesh / Uttarakhand"), (30, 34, "Rajasthan"),
    (36, 39, "Gujarat"), (40, 44, "Maharashtra"), (45, 48, "Madhya Pradesh"), (49, 49, "Chhattisgarh"),
    (50, 50, "Telangana"), (51, 53, "Andhra Pradesh"), (56, 59, "Karnataka"), (60, 64, "Tamil Nadu"),
    (67, 69, "Kerala"), (70, 74, "West Bengal"), (75, 77, "Odisha"), (78, 78, "Assam"),
    (79, 79, "North East"), (80, 85, "Bihar / Jharkhand"),
]


def region(pincode: str | None) -> str | None:
    if not pincode or len(pincode) != 6 or not pincode.isdigit():
        return None
    p = int(pincode[:2])
    for lo, hi, name in _RANGES:
        if lo <= p <= hi:
            return name
    return None


def same_region(a: str | None, b: str | None) -> bool:
    ra, rb = region(a), region(b)
    return ra is None or rb is None or ra == rb
