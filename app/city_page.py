"""Houston's public Active Incidents page: parse it and spot fires once they're confirmed.

The page refreshes about every 5 minutes. A fire counts as confirmed when HFD:
  - raises the alarm level to 1 or more (working fire), or
  - sends arson investigators (ARS units) or a safety officer (SF units), or
  - keeps adding units after the first dispatch (3+ extra units).
"""
import datetime as dt
import html as htmllib
import json
import logging
import re
import time
import urllib.parse
from pathlib import Path

import requests

SOURCE_URL = "https://cohweb.houstontx.gov/ActiveIncidents/Combined.aspx?agency=F"
log = logging.getLogger("hfd")

FIRE_TYPE = re.compile(r"FIRE|SMOKE", re.I)
NOT_FIRE_TYPE = re.compile(r"ALARM", re.I)
CONFIRM_UNIT = re.compile(r"^(ARS|SF)\d+", re.I)
CHIEF_PREFIXES = {"BC", "D", "DC", "SC", "ARS", "SF"}


def _clean(s):
    s = re.sub(r"<[^>]*>", "", s)
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


def parse_incidents(page_html):
    start = page_html.find('id="GridView2"')
    if start < 0:
        raise ValueError("Incident table not found (page layout changed?)")
    end = page_html.find("</table>", start)
    table = page_html[start:end if end > 0 else None]
    out = []
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", table, re.S | re.I):
        cells = [_clean(c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S | re.I)]
        if len(cells) < 7:
            continue
        address, cross, keymap, called, itype, alarm, units = cells[:7]
        out.append({
            "address": address, "cross": cross, "keymap": keymap, "called": called,
            "type": itype, "alarm": int(alarm) if alarm.isdigit() else 0,
            "units": [u for u in re.split(r"[\s,]+", units) if u],
        })
    return out


def is_fire(inc):
    return bool(FIRE_TYPE.search(inc["type"])) and not NOT_FIRE_TYPE.search(inc["type"])


def incident_key(inc):
    return "|".join([inc["called"], inc["address"], inc["cross"]])


def unit_station(unit):
    m = re.match(r"^([A-Z]+)0*(\d+)$", unit.upper())
    if not m or m.group(1) in CHIEF_PREFIXES:
        return None
    return int(m.group(2))


def stations_involved(inc, stations):
    wanted = set(stations)
    return sorted({s for s in map(unit_station, inc["units"]) if s is not None and s in wanted})


def confirmation_reason(inc, first_unit_count):
    if inc["alarm"] >= 1:
        return f"{inc['alarm']}-alarm working fire"
    if any(CONFIRM_UNIT.match(u) for u in inc["units"]):
        return "arson/safety units sent"
    if len(inc["units"]) - first_unit_count >= 3:
        return "extra units added"
    return None


def maps_link(inc):
    cross = re.sub(r"^BLK\s+", "", inc["cross"], flags=re.I)
    return "https://www.google.com/maps/search/?api=1&query=" + urllib.parse.quote(
        f"{inc['address']} & {cross}, Houston, TX")


def clock(t: dt.datetime, today: dt.date = None) -> str:
    """7:12 PM, or Dec 14 7:12 PM if it isn't today (works on Windows, no %-I)."""
    today = today or dt.date.today()
    s = t.strftime("%I:%M %p").lstrip("0")
    return s if t.date() == today else t.strftime("%b ") + str(t.day) + " " + s


def dispatch_time(inc):
    """The city page's call time (when units were dispatched), e.g. '12/15/2026 17:12'."""
    try:
        return dt.datetime.strptime(inc["called"], "%m/%d/%Y %H:%M")
    except (ValueError, KeyError):
        return None


def build_alert(inc, topic, stations, reason, upgrade=False, now=None):
    mine = stations_involved(inc, stations)
    cross = re.sub(r"^BLK\s+", "", inc["cross"], flags=re.I)
    if upgrade:
        title = f"⬆️ Now {inc['alarm']}-alarm: {inc['type']}"
    else:
        title = f"🔥 CONFIRMED {inc['type']}"
    if mine:
        title += f" · Station {' & '.join(map(str, mine))}"
    link = maps_link(inc)
    confirmed_dt = dt.datetime.fromtimestamp(now) if now is not None else dt.datetime.now()
    sent_dt = dispatch_time(inc)
    dispatched = clock(sent_dt, confirmed_dt.date()) if sent_dt else inc["called"]
    confirmed = clock(confirmed_dt, confirmed_dt.date())
    label = "Upgraded" if upgrade else "Confirmed"
    return {
        "topic": topic,
        "title": title,
        "message": "\n".join([
            f"{inc['address']} at {cross}",
            f"Dispatched {dispatched} · {label} {confirmed}",
            f"Why: {reason}",
            f"Units: {' '.join(inc['units'])}",
            f"Key Map {inc['keymap']}",
        ]),
        "dispatched": dispatched,
        "confirmed": confirmed,
        "priority": 5,
        "tags": ["fire_engine"],
        "click": link,
        "actions": [{"action": "view", "label": "Open map", "url": link}],
    }


class CityPageWatcher:
    """Remembers fires across checks and returns alerts for newly confirmed ones."""

    def __init__(self, state_path, topic, stations, small_fires_too=False):
        self.state_path = Path(state_path)
        self.topic, self.stations, self.small_fires_too = topic, stations, small_fires_too
        try:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = None  # first run

    def save(self):
        self.state_path.write_text(json.dumps(self.state), encoding="utf-8")

    @staticmethod
    def _place(key):
        _, address, cross = key.split("|", 2)
        return address + "|" + cross

    def _same_fire(self, state, key, now):
        """An already-alerted fire at the same address in the last 3 hours (HFD sometimes
        opens a second incident for the same fire)."""
        place = self._place(key)
        for k2, r2 in state.items():
            if k2 != key and r2.get("alerted") and now - r2["t"] < 3 * 3600 and self._place(k2) == place:
                return r2
        return None

    def _alert_once(self, state, key, rec, inc, reason, now, alerts):
        rec["confirmed"] = True
        dup = self._same_fire(state, key, now)
        if dup is not None:  # same fire, second incident: no second alert
            rec["alerted"], rec["alarm"] = True, max(inc["alarm"], dup["alarm"])
            if inc["alarm"] > dup["alarm"] and inc["alarm"] >= 2:
                dup["alarm"] = inc["alarm"]
                alerts.append(build_alert(inc, self.topic, self.stations, "alarm level raised", upgrade=True, now=now))
            return
        rec["alerted"], rec["alarm"] = True, inc["alarm"]
        alerts.append(build_alert(inc, self.topic, self.stations, reason, now=now))

    def process(self, incidents, now=None):
        now = time.time() if now is None else now
        first_run = self.state is None
        state = self.state or {}
        alerts = []
        for inc in filter(is_fire, incidents):
            key = incident_key(inc)
            rec = state.get(key)
            if rec is None:
                rec = state[key] = {"t": now, "n": len(inc["units"]), "confirmed": False, "alarm": inc["alarm"]}
                if first_run:
                    rec["confirmed"] = True  # already on the page when we started: don't alert
                    continue
                if self.small_fires_too:
                    self._alert_once(state, key, rec, inc, "fire call (small fires setting on)", now, alerts)
                    continue
            if not rec["confirmed"]:
                reason = confirmation_reason(inc, rec["n"])
                if reason:
                    self._alert_once(state, key, rec, inc, reason, now, alerts)
            elif inc["alarm"] > rec["alarm"] and inc["alarm"] >= 2:
                # Raise every incident row for this fire so the upgrade is only sent once.
                place = self._place(key)
                for k2, r2 in state.items():
                    if self._place(k2) == place:
                        r2["alarm"] = max(r2["alarm"], inc["alarm"])
                alerts.append(build_alert(inc, self.topic, self.stations, "alarm level raised", upgrade=True, now=now))
        for k in [k for k, v in state.items() if now - v["t"] > 36 * 3600]:
            del state[k]
        self.state = state
        self.save()
        return alerts

    def fetch(self):
        r = requests.get(SOURCE_URL, timeout=20, headers={"User-Agent": "Mozilla/5.0 (personal fire alert app)"})
        r.raise_for_status()
        return parse_incidents(r.text)
