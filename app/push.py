"""Web push to the home-screen app (no third-party alert app needed).

Phones sign themselves up: when someone taps "Turn on fire alerts" in the app, the app posts
its push address to a private ntfy.sh channel (REG_TOPIC), and the listener on this PC picks it
up within a minute and sends that phone a confirmation alert. Only this PC holds the private
key, so nobody else can send alerts to the phones.

  python push.py keys        create keys.json (do once; put the public key in web/config.js)
  python push.py add CODE    add a phone by hand using the code the web app shows
  python push.py test        send a test alert to every added phone
"""
import base64
import json
import sys
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
KEYS = HERE / "keys.json"
PHONES = HERE / "phones.json"
REG_STATE = HERE / "registration_state.json"
REG_TOPIC = "hfd-fa-reg-c90f59e8b0b91036"  # must match web/config.js
MAX_PHONES = 10
# Real browser push services only (Chrome/Android, Firefox, Safari, Edge).
PUSH_HOSTS = ("fcm.googleapis.com", "android.googleapis.com", "updates.push.services.mozilla.com",
              "push.apple.com", "notify.windows.com")


def b64url(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def make_keys():
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    if KEYS.exists():
        sys.exit("keys.json already exists; delete it first if you really want new keys (phones must re-add).")
    key = ec.generate_private_key(ec.SECP256R1())
    priv = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption()).decode()
    pub = b64url(key.public_key().public_bytes(serialization.Encoding.X962,
                                               serialization.PublicFormat.UncompressedPoint))
    KEYS.write_text(json.dumps({"private_pem": priv, "public_key": pub}, indent=2), encoding="utf-8")
    print("Public key (paste into web/config.js):\n" + pub)


def load_phones():
    try:
        return json.loads(PHONES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def valid_subscription(sub):
    try:
        url = urllib.parse.urlparse(sub["endpoint"])
        keys = sub["keys"]
        ok_host = any(url.hostname == h or url.hostname.endswith("." + h) for h in PUSH_HOSTS)
        return url.scheme == "https" and ok_host and bool(keys.get("p256dh")) and bool(keys.get("auth"))
    except (KeyError, TypeError, AttributeError, ValueError):
        return False


def add_subscription(sub):
    """Save a phone. Returns True if it is new, False if already known or invalid."""
    if not valid_subscription(sub):
        return False
    phones = load_phones()
    if any(p["endpoint"] == sub["endpoint"] for p in phones):
        return False
    if len(phones) >= MAX_PHONES:
        return False
    clean = {"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}}
    PHONES.write_text(json.dumps(phones + [clean], indent=2), encoding="utf-8")
    return True


def poll_registrations(server="https://ntfy.sh", timeout=20):
    """New phone sign-ups posted by the web app since the last check."""
    import requests
    try:
        state = json.loads(REG_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    since = state.get("last_id", "all")
    r = requests.get(f"{server}/{REG_TOPIC}/json", params={"poll": "1", "since": since}, timeout=timeout)
    r.raise_for_status()
    subs, last = [], None
    for line in r.text.splitlines():
        if not line.strip():
            continue
        msg = json.loads(line)
        if msg.get("event") != "message":
            continue
        last = msg["id"]
        try:
            subs.append(json.loads(msg.get("message", "")))
        except ValueError:
            continue
    if last:
        REG_STATE.write_text(json.dumps({"last_id": last}), encoding="utf-8")
    return subs


def add_phone(code):
    try:
        sub = json.loads(base64.b64decode(code.strip() + "==").decode())
    except Exception:
        sub = json.loads(code)
    if not valid_subscription(sub):
        sys.exit("That code doesn't look right. Copy it again from the app.")
    add_subscription(sub)
    print(f"Phone added. {len(load_phones())} phone(s) will get alerts.")


class WebPusher:
    # Apple rejects placeholder addresses here, so identify the sender by the app's own web address.
    def __init__(self, contact="https://marinoanthony401-ship-it.github.io"):
        self.keys = json.loads(KEYS.read_text(encoding="utf-8")) if KEYS.exists() else None
        self.contact = contact

    def enabled(self):
        return bool(self.keys and load_phones())

    def _push(self, sub, alert):
        from pywebpush import webpush
        from py_vapid import Vapid
        vapid = Vapid.from_pem(self.keys["private_pem"].encode())
        payload = json.dumps({
            "title": alert.get("title", "HFD alert"),
            "body": alert.get("message", ""),
            "url": alert.get("click"),
            "urgent": alert.get("priority", 3) >= 5,
            "dispatched": alert.get("dispatched"),
            "confirmed": alert.get("confirmed"),
            "delayed": alert.get("delayed"),
        })
        webpush(sub, payload, vapid_private_key=vapid, ttl=3600,
                vapid_claims={"sub": self.contact}, headers={"Urgency": "high"})

    def send_one(self, sub, alert):
        self._push(sub, alert)

    def send(self, alert):
        """alert: dict with title, message, priority, click (same shape the app builds)."""
        from pywebpush import WebPushException
        phones, keep, sent, errors = load_phones(), [], 0, []
        for sub in phones:
            try:
                self._push(sub, alert)
                keep.append(sub)
                sent += 1
            except WebPushException as e:
                code = getattr(e.response, "status_code", None)
                if code in (404, 410):
                    continue  # phone removed the app; forget it
                keep.append(sub)
                errors.append(str(e))
        if len(keep) != len(phones):
            PHONES.write_text(json.dumps(keep, indent=2), encoding="utf-8")
        if errors and not sent:
            raise RuntimeError("; ".join(errors))
        return sent


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "keys":
        make_keys()
    elif cmd == "add" and len(sys.argv) > 2:
        add_phone(" ".join(sys.argv[2:]))
    elif cmd == "test":
        n = WebPusher().send({"title": "✅ Test alert", "message": "HFD fire alerts work on this phone.",
                              "priority": 5})
        print(f"Sent to {n} phone(s).")
    else:
        print(__doc__)
