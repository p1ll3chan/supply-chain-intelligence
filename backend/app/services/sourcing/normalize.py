"""Normalisation and validation for Indian business identifiers and names."""
import re
from typing import Optional

GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
UDYAM_RE = re.compile(r"^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$")

# Corporate suffixes ignored when comparing names
_SUFFIXES = re.compile(
    r"\b(private|pvt|limited|ltd|llp|inc|co|company|corporation|corp|industries|enterprises|"
    r"traders|trading|and|the|m/s|ms)\b"
)

# GST state codes -> state names (first two digits of a GSTIN)
GST_STATE_CODES = {
    "01": "Jammu and Kashmir", "02": "Himachal Pradesh", "03": "Punjab", "04": "Chandigarh",
    "05": "Uttarakhand", "06": "Haryana", "07": "Delhi", "08": "Rajasthan", "09": "Uttar Pradesh",
    "10": "Bihar", "18": "Assam", "19": "West Bengal", "20": "Jharkhand", "21": "Odisha",
    "22": "Chhattisgarh", "23": "Madhya Pradesh", "24": "Gujarat", "27": "Maharashtra",
    "29": "Karnataka", "30": "Goa", "32": "Kerala", "33": "Tamil Nadu", "36": "Telangana",
    "37": "Andhra Pradesh",
}


def normalize_name(name: str) -> str:
    """Lower-case, strip punctuation and corporate suffixes: 'Shree Ram Steels Pvt. Ltd.' -> 'shree ram steels'."""
    s = re.sub(r"[^a-z0-9/ ]", " ", (name or "").lower())
    s = _SUFFIXES.sub(" ", s)
    return re.sub(r"\s+", " ", s).strip()


def clean_gstin(value: Optional[str]) -> Optional[str]:
    """Return an upper-cased GSTIN if it is well-formed, else None."""
    if not value:
        return None
    v = re.sub(r"\s", "", str(value)).upper()
    return v if GSTIN_RE.match(v) else None


def clean_udyam(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    v = re.sub(r"\s", "", str(value)).upper()
    return v if UDYAM_RE.match(v) else None


def state_from_gstin(gstin: Optional[str]) -> Optional[str]:
    if not gstin:
        return None
    return GST_STATE_CODES.get(gstin[:2])


def tokens(text: str) -> set:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 2}
