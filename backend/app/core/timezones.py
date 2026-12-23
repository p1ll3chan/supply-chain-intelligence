"""
Time zone names.

Browsers report some zones under their old names (CLDR keeps them: Chrome says "Asia/Calcutta"),
while slim server images ship without tzdata's backward-compatibility links, so those names
don't exist there. Accept the old names and store the current ones.
"""
from zoneinfo import available_timezones

# Old name -> current name, for every old name a current browser can report (Intl.supportedValuesOf)
LEGACY = {
    "Africa/Asmera": "Africa/Asmara",
    "America/Buenos_Aires": "America/Argentina/Buenos_Aires",
    "America/Catamarca": "America/Argentina/Catamarca",
    "America/Cordoba": "America/Argentina/Cordoba",
    "America/Godthab": "America/Nuuk",
    "America/Indianapolis": "America/Indiana/Indianapolis",
    "America/Jujuy": "America/Argentina/Jujuy",
    "America/Louisville": "America/Kentucky/Louisville",
    "America/Mendoza": "America/Argentina/Mendoza",
    "Asia/Calcutta": "Asia/Kolkata",
    "Asia/Katmandu": "Asia/Kathmandu",
    "Asia/Rangoon": "Asia/Yangon",
    "Asia/Saigon": "Asia/Ho_Chi_Minh",
    "Atlantic/Faeroe": "Atlantic/Faroe",
    "Europe/Kiev": "Europe/Kyiv",
    "Pacific/Enderbury": "Pacific/Kanton",
    "Pacific/Ponape": "Pacific/Pohnpei",
    "Pacific/Truk": "Pacific/Chuuk",
}

AVAILABLE = available_timezones()


def canonical(name: str) -> str:
    """The current name for a zone; raises ValueError if it isn't one."""
    name = LEGACY.get(name.strip(), name.strip())
    if name not in AVAILABLE:
        raise ValueError("Use an IANA time zone, e.g. Asia/Kolkata or Europe/Berlin.")
    return name
