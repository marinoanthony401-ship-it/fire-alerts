"""Decide whether a transcribed dispatch is a fire call, and build the alert."""
import re
import urllib.parse

FIRE_WORDS = re.compile(r"\b(fire|fires|smoke|smoking|burning|flames?|explosion)\b", re.I)
# Alarm-system calls and non-fire calls we never want.
EXCLUDE = re.compile(
    r"\b(fire alarm|automatic alarm|alarm system|smoke detector|smoke alarm|co alarm|carbon monoxide)\b",
    re.I,
)
UNIT_TYPES = r"(engine|ladder|tower|truck|squad|rescue|medic|ambulance|battalion|booster|tanker|hazmat|district chief|ems)"
UNIT_RE = re.compile(UNIT_TYPES + r"\s*(\d{1,3})", re.I)
CHIEF_TYPES = {"battalion", "district chief"}
STREET_SUFFIX = (
    r"(street|st|road|rd|drive|dr|avenue|ave|boulevard|blvd|lane|ln|court|ct|way|parkway|pkwy|"
    r"freeway|fwy|highway|hwy|circle|cir|place|pl|trail|trl|loop|plaza|terrace|bend|crossing)"
)
ADDRESS_RE = re.compile(r"\b(\d{1,6}\s+(?:[NSEW]\.?\s+|north |south |east |west )?[A-Za-z' ][A-Za-z0-9' ]{1,40}?\s+" + STREET_SUFFIX + r")\b", re.I)
KEYMAP_RE = re.compile(r"key\s*map\s*([0-9]{3,4}\s*[A-Z])\b", re.I)


def is_fire_dispatch(text: str) -> bool:
    if not text or not FIRE_WORDS.search(text):
        return False
    # Strip excluded phrases, then see if a fire word is still there
    # (e.g. "fire alarm" alone is out, "fire alarm, smoke showing" stays in).
    stripped = EXCLUDE.sub(" ", text)
    return bool(FIRE_WORDS.search(stripped))


# Phrases that mean the fire is real, not just a reported one.
CONFIRM_RE = re.compile(
    r"\b(working fire|fire (?:is )?confirmed|confirmed fire|(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|"
    r"one|two|three|four|five|[1-5])[- ]alarm|upgrad\w*|greater alarm|arson|safety (?:officer )?\d+|rapid intervention|rit\b)",
    re.I,
)


def confirmation_phrase(text: str):
    m = CONFIRM_RE.search(text or "")
    return m.group(0) if m else None


def units_in(text: str):
    return [(t.lower(), int(n)) for t, n in UNIT_RE.findall(text or "")]


def stations_involved(text: str, stations):
    wanted = set(stations)
    hits = {n for t, n in units_in(text) if t not in CHIEF_TYPES and n in wanted}
    return sorted(hits)


def find_address(text: str):
    # Drop unit callouts like "Engine 23" so their numbers aren't read as house numbers.
    cleaned = UNIT_RE.sub(",", text or "")
    m = ADDRESS_RE.search(cleaned)
    return m.group(1).strip() if m else None


def maps_link(address: str):
    q = f"{address}, Houston, TX"
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(q)


def normalize(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", (text or "").lower()).strip()


def build_alert(text: str, topic: str, stations, heard_at: str, confirmed=None):
    mine = stations_involved(text, stations)
    address = find_address(text)
    km = KEYMAP_RE.search(text)
    title = f"🔥 CONFIRMED fire ({confirmed})" if confirmed else "📟 Fire dispatched (not confirmed yet)"
    if mine:
        title += f" · Station {' & '.join(map(str, mine))}"
    lines = [text.strip()]
    if km:
        lines.append(f"Key Map {km.group(1).upper().replace(' ', '')}")
    lines.insert(1, f"Dispatched {heard_at} (heard on radio)")
    alert = {
        "topic": topic,
        "title": title,
        "message": "\n".join(lines),
        "dispatched": heard_at,
        "confirmed": heard_at if confirmed else None,
        "priority": (5 if confirmed else 3),
        "tags": ["fire_engine"],
    }
    if address:
        link = maps_link(address)
        alert["click"] = link
        alert["actions"] = [{"action": "view", "label": "Open map", "url": link}]
    return alert
