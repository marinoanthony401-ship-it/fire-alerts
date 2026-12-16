"""HFD Fire Dispatch Listener.

Hears Houston Fire Department dispatch audio, transcribes it on this computer,
and pushes a phone alert (ntfy app) the moment a fire call goes out.

Sources (list them in "sources" in config.json; they run together):
  "page"  - Houston's public Active Incidents page. No hardware. Alerts when a fire is
            confirmed (working-fire alarm level, arson/safety units, or extra units added).
            The page refreshes about every 5 minutes.
  "sdr"   - per-call recordings of the HFD dispatch talkgroup written by SDRTrunk
            (RTL-SDR V4 receiver). Seconds after the radio call.
  "input" - live audio from a sound card input (e.g. a scanner's headphone jack -> line-in).
"""
import datetime as dt
import json
import logging
import os
import queue
import sys
import threading
import time
from pathlib import Path

import requests

from city_page import CityPageWatcher
from push import WebPusher, add_subscription, poll_registrations
from detect import build_alert, confirmation_phrase, is_fire_dispatch, normalize

HERE = Path(__file__).resolve().parent
log = logging.getLogger("hfd")

VOCAB = (
    "Houston Fire dispatch. Engine 23, Ladder 23, Tower 46, Squad 42, Medic 23, Ambulance 46, "
    "Battalion 4, District Chief, Booster, Rescue. Residential structure fire, commercial fire, "
    "apartment fire, house fire, car fire, trash fire, grass fire, smoke investigation, "
    "automatic alarm, EMS event. Cross street. Key Map 493Q."
)


def load_config():
    path = HERE / "config.json"
    if not path.exists():
        sys.exit("config.json not found. Copy config.example.json to config.json and edit it.")
    cfg = json.loads(path.read_text(encoding="utf-8"))
    cfg.setdefault("ntfy_server", "https://ntfy.sh")
    cfg.setdefault("stations", [])
    cfg.setdefault("only_my_stations", False)
    cfg.setdefault("whisper_model", "small.en")
    cfg.setdefault("sources", ["page"])
    cfg.setdefault("page_check_seconds", 60)
    cfg.setdefault("small_fires_too", False)
    cfg.setdefault("radio_heads_up", False)
    cfg.setdefault("recordings_folder", str(Path.home() / "SDRTrunk" / "recordings"))
    cfg.setdefault("talkgroup_filter", "40002")
    cfg.setdefault("input_device", None)
    cfg.setdefault("input_threshold", 0.02)
    cfg.setdefault("dedupe_seconds", 180)
    return cfg


class Transcriber:
    def __init__(self, model_name):
        from faster_whisper import WhisperModel  # installed only when a radio source is used
        log.info("Loading speech model %s (first run downloads it, ~250 MB)...", model_name)
        self.model = WhisperModel(model_name, device="auto", compute_type="int8")
        log.info("Speech model ready.")

    def __call__(self, audio):
        """audio: file path or float32 numpy array at 16 kHz."""
        segments, _ = self.model.transcribe(
            audio, language="en", beam_size=5, vad_filter=True,
            initial_prompt=VOCAB, condition_on_previous_text=False,
        )
        return " ".join(s.text.strip() for s in segments).strip()


class Alerter:
    """Sends alerts. Anything that can't be delivered is saved to pending_alerts.json and
    retried every 30 seconds until it goes through, even across restarts."""

    def __init__(self, cfg, pending_path=None):
        self.cfg = cfg
        self.recent = {}  # normalized text -> time sent
        self.web = WebPusher()
        self.lock = threading.Lock()
        self.pending_path = Path(pending_path or HERE / "pending_alerts.json")
        try:
            self.pending = json.loads(self.pending_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.pending = []

    def _save_pending(self):
        self.pending_path.write_text(json.dumps(self.pending), encoding="utf-8")

    def deliver(self, alert, now=None):
        """Send now; if that fails, queue it to retry until it is delivered."""
        now = time.time() if now is None else now
        try:
            self.send(alert)
            log.warning("ALERT SENT: %s", alert["title"])
        except Exception as e:
            log.error("Alert not sent yet, will keep retrying: %s (%s)", alert["title"], e)
            with self.lock:
                self.pending.append({"made": now, "alert": alert})
                self._save_pending()

    def retry_pending(self, now=None):
        now = time.time() if now is None else now
        with self.lock:
            queue, self.pending = self.pending, []
        still = []
        for item in queue:
            alert = dict(item["alert"])
            late_min = int((now - item["made"]) // 60)
            if late_min >= 5:
                alert["message"] = f"(Delayed {late_min} min by a connection problem)\n" + alert.get("message", "")
                alert["delayed"] = late_min
            try:
                self.send(alert)
                log.warning("ALERT SENT after retry: %s", alert["title"])
            except Exception:
                still.append(item)
        with self.lock:
            self.pending = still + self.pending  # keep order; include anything queued meanwhile
            self._save_pending()
        return len(self.pending)

    def send(self, payload):
        """Send to the home-screen app (web push) and/or ntfy, whichever is set up."""
        sent = False
        if self.web.enabled():
            sent = self.web.send(payload) > 0
        if self.cfg.get("ntfy_topic"):
            r = requests.post(self.cfg["ntfy_server"], json=payload, timeout=10)
            r.raise_for_status()
            sent = True
        if not sent:
            raise RuntimeError("no phones signed up yet")

    def handle(self, text):
        if not text:
            return
        log.info("Heard: %s", text)
        if not is_fire_dispatch(text):
            return
        confirmed = confirmation_phrase(text)
        if not confirmed and not self.cfg["radio_heads_up"]:
            log.info("Fire dispatch heard but not confirmed yet; waiting for confirmation.")
            return
        now = time.time()
        key = normalize(text)[:120]
        # The robot dispatcher usually repeats each call; only alert once.
        self.recent = {k: t for k, t in self.recent.items() if now - t < self.cfg["dedupe_seconds"]}
        if any(k == key or (len(key) > 30 and (k.startswith(key[:40]) or key.startswith(k[:40]))) for k in self.recent):
            log.info("Duplicate of a recent dispatch, skipped.")
            return
        heard = dt.datetime.now().strftime("%I:%M:%S %p").lstrip("0")
        alert = build_alert(text, self.cfg["ntfy_topic"], self.cfg["stations"], heard, confirmed)
        if self.cfg["only_my_stations"] and "Station" not in alert["title"]:
            log.info("Fire call, but not his stations. Skipped (only_my_stations is on).")
            return
        self.recent[key] = now
        self.deliver(alert)


def page_cycle(watcher, alerter, cfg, incidents, now=None):
    """One check of the city page: alert on newly confirmed fires."""
    for alert in watcher.process(incidents, now):
        if cfg["only_my_stations"] and "Station" not in alert["title"]:
            continue
        alerter.deliver(alert, now)


def run_page(cfg, alerter):
    w = CityPageWatcher(HERE / "city_page_state.json", cfg["ntfy_topic"], cfg["stations"],
                        cfg["small_fires_too"])
    log.info("Checking Houston's Active Incidents page every %ss.", cfg["page_check_seconds"])
    while True:
        try:
            page_cycle(w, alerter, cfg, w.fetch())
        except Exception as e:
            log.error("City page check failed: %s", e)
        time.sleep(cfg["page_check_seconds"])


def run_retries(alerter):
    if alerter.pending:
        log.info("%d unsent alert(s) from before; retrying.", len(alerter.pending))
    while True:
        time.sleep(30)
        try:
            if alerter.pending:
                alerter.retry_pending()
        except Exception as e:
            log.error("Retry failed: %s", e)


def run_registrations(cfg, alerter):
    """Pick up phones that tapped "Turn on fire alerts" and confirm each one."""
    while True:
        try:
            for sub in poll_registrations():
                if not add_subscription(sub):
                    continue
                try:
                    alerter.web.send_one(sub, {
                        "title": "✅ Fire alerts are set up",
                        "message": "This phone will get an alert when a Houston fire is confirmed.",
                        "priority": 4,
                    })
                    log.warning("New phone added and confirmed.")
                except Exception as e:
                    log.error("New phone added, but the confirmation alert failed: %s", e)
        except Exception as e:
            log.error("Phone sign-up check failed: %s", e)
        time.sleep(20)


def run_folder(cfg, transcribe, alerter):
    folder = Path(cfg["recordings_folder"])
    folder.mkdir(parents=True, exist_ok=True)
    tg = str(cfg.get("talkgroup_filter") or "")
    exts = {".wav", ".mp3", ".m4a", ".flac", ".ogg"}
    log.info("Watching %s for new dispatch recordings%s.", folder, f" (talkgroup {tg})" if tg else "")
    seen = {p for p in folder.rglob("*") if p.suffix.lower() in exts}
    sizes = {}
    while True:
        for p in folder.rglob("*"):
            if p in seen or p.suffix.lower() not in exts:
                continue
            if tg and tg not in p.name:
                seen.add(p)
                continue
            try:
                size = p.stat().st_size
            except OSError:
                continue
            # Wait until the recorder has finished writing the file.
            if sizes.get(p) != size or size == 0:
                sizes[p] = size
                continue
            seen.add(p)
            sizes.pop(p, None)
            try:
                alerter.handle(transcribe(str(p)))
            except Exception as e:
                log.error("Could not transcribe %s: %s", p.name, e)
        time.sleep(0.4)


def run_input(cfg, transcribe, alerter):
    import numpy as np
    import sounddevice as sd

    rate = 16000
    block = int(rate * 0.1)
    q = queue.Queue()
    log.info("Listening on input device: %s", cfg["input_device"] or "default")

    def cb(indata, frames, t, status):
        q.put(indata[:, 0].copy())

    def worker(jobs):
        while True:
            audio = jobs.get()
            try:
                alerter.handle(transcribe(audio))
            except Exception as e:
                log.error("Transcription failed: %s", e)

    jobs = queue.Queue()
    threading.Thread(target=worker, args=(jobs,), daemon=True).start()
    buf, silent, talking = [], 0, False
    with sd.InputStream(samplerate=rate, channels=1, dtype="float32", blocksize=block,
                        device=cfg["input_device"], callback=cb):
        while True:
            chunk = q.get()
            loud = float(np.sqrt(np.mean(chunk ** 2))) > cfg["input_threshold"]
            if loud:
                talking, silent = True, 0
            if talking:
                buf.append(chunk)
                silent = 0 if loud else silent + 1
                # A transmission ends after ~1.2 s of quiet, or cap at 45 s.
                if silent >= 12 or len(buf) >= 450:
                    jobs.put(np.concatenate(buf))
                    buf, silent, talking = [], 0, False


def main():
    from logging.handlers import RotatingFileHandler
    handlers = [RotatingFileHandler(HERE / "listener.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")]
    if sys.stderr is not None:  # no console when run hidden with pythonw
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s",
                        datefmt="%m/%d %I:%M:%S %p", handlers=handlers)
    cfg = load_config()
    alerter = Alerter(cfg)
    if "--test-alert" in sys.argv:
        alerter.send({"topic": cfg["ntfy_topic"], "title": "✅ Test alert",
                      "message": "HFD fire alerts are set up on this phone.", "priority": 4,
                      "tags": ["fire_engine"]})
        print("Test alert sent.")
        return
    radio = [s for s in cfg["sources"] if s in ("sdr", "input")]
    file_mode = len(sys.argv) > 2 and sys.argv[1] == "--file"
    transcribe = Transcriber(cfg["whisper_model"]) if (radio or file_mode) else None
    if file_mode:
        alerter.handle(transcribe(sys.argv[2]))
        return
    log.info("HFD Fire Alerts running (%s).", ", ".join(cfg["sources"]))
    threads = [threading.Thread(target=run_registrations, args=(cfg, alerter), daemon=True),
               threading.Thread(target=run_retries, args=(alerter,), daemon=True)]
    if "page" in cfg["sources"]:
        threads.append(threading.Thread(target=run_page, args=(cfg, alerter), daemon=True))
    if "sdr" in radio:
        threads.append(threading.Thread(target=run_folder, args=(cfg, transcribe, alerter), daemon=True))
    if "input" in radio:
        threads.append(threading.Thread(target=run_input, args=(cfg, transcribe, alerter), daemon=True))
    if len(threads) == 2:
        sys.exit('No sources set. Put "page", "sdr" and/or "input" in "sources" in config.json.')
    for t in threads:
        t.start()
    while any(t.is_alive() for t in threads):
        time.sleep(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
