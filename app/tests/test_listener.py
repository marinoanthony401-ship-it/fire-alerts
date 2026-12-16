import os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
try:
    import requests  # noqa: F401
except ImportError:
    sys.modules["requests"] = types.ModuleType("requests")
import listener

class FakeWatcher:
    def __init__(self, batches): self.batches = list(batches)
    def process(self, incidents, now=None): return self.batches.pop(0) if self.batches else []

class FlakyAlerter:
    def __init__(self, fail_times): self.fail_times, self.sent = fail_times, []
    def send(self, alert):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise RuntimeError("no phones signed up yet")
        self.sent.append(alert["title"])

CFG = {"only_my_stations": False}

def test_failed_alert_is_retried_next_cycle():
    w = FakeWatcher([[{"title": "🔥 CONFIRMED HOUSE ON FIRE"}], []])
    a = FlakyAlerter(fail_times=1)
    pending = listener.page_cycle(w, a, CFG, [], [], now=1000)
    assert len(pending) == 1 and a.sent == []
    pending = listener.page_cycle(w, a, CFG, pending, [], now=1060)
    assert pending == [] and a.sent == ["🔥 CONFIRMED HOUSE ON FIRE"]

def test_one_failure_does_not_block_others():
    w = FakeWatcher([[{"title": "A"}, {"title": "B"}]])
    a = FlakyAlerter(fail_times=1)
    pending = listener.page_cycle(w, a, CFG, [], [], now=0)
    assert a.sent == ["B"] and [x[1]["title"] for x in pending] == ["A"]

def test_gives_up_after_30_minutes():
    w = FakeWatcher([[{"title": "OLD"}]])
    a = FlakyAlerter(fail_times=99)
    pending = listener.page_cycle(w, a, CFG, [], [], now=0)
    pending = listener.page_cycle(w, a, CFG, pending, [], now=31 * 60)
    assert pending == []

def test_only_my_stations_filter():
    w = FakeWatcher([[{"title": "🔥 CONFIRMED CAR FIRE"}, {"title": "🔥 CONFIRMED HOUSE FIRE · Station 19"}]])
    a = FlakyAlerter(fail_times=0)
    listener.page_cycle(w, a, {"only_my_stations": True}, [], [], now=0)
    assert a.sent == ["🔥 CONFIRMED HOUSE FIRE · Station 19"]
