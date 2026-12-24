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


# District offices for the big cities, by the pincode's first three digits.
_CITY_BY_PREFIX = {
    "110": "Delhi", "400": "Mumbai", "401": "Mumbai", "411": "Pune", "412": "Pune", "560": "Bengaluru",
    "600": "Chennai", "500": "Hyderabad", "700": "Kolkata", "380": "Ahmedabad", "302": "Jaipur",
    "226": "Lucknow", "122": "Gurugram", "395": "Surat", "440": "Nagpur", "641": "Coimbatore",
    "452": "Indore", "462": "Bhopal", "160": "Chandigarh", "141": "Ludhiana", "682": "Kochi",
    "422": "Nashik", "421": "Thane", "403": "Goa", "800": "Patna", "751": "Bhubaneswar",
}
_CITY_WORDS = {
    "mumbai": "Mumbai", "bombay": "Mumbai", "pune": "Pune", "delhi": "Delhi", "new delhi": "New Delhi",
    "bangalore": "Bengaluru", "bengaluru": "Bengaluru", "chennai": "Chennai", "hyderabad": "Hyderabad",
    "kolkata": "Kolkata", "ahmedabad": "Ahmedabad", "jaipur": "Jaipur", "lucknow": "Lucknow",
    "gurgaon": "Gurugram", "gurugram": "Gurugram", "noida": "Noida", "ghaziabad": "Ghaziabad", "thane": "Thane",
    "navi mumbai": "Navi Mumbai", "surat": "Surat", "nagpur": "Nagpur", "coimbatore": "Coimbatore",
    "indore": "Indore", "bhopal": "Bhopal", "chandigarh": "Chandigarh", "kochi": "Kochi", "nashik": "Nashik",
    "पुणे": "Pune", "मुंबई": "Mumbai", "दिल्ली": "Delhi", "சென்னை": "Chennai", "பெங்களூர்": "Bengaluru",
}


def city_for(pincode: str | None, text: str, city_on_file: str) -> str:
    """The city to write with a new address: one the customer named, else the pincode's city when it is
    clearly another city than the one on file, else the city on file."""
    import re
    low = (text or "").lower()
    named = [c for w, c in _CITY_WORDS.items() if re.search(rf"(?<![a-z\u0900-\u097F\u0B80-\u0BFF]){re.escape(w)}(?![a-z])", low)]
    if named:
        return max(named, key=len)
    by_pin = _CITY_BY_PREFIX.get(str(pincode or "")[:3])
    if by_pin and city_on_file and by_pin.lower() != city_on_file.lower():
        return by_pin
    return city_on_file or by_pin or ""
