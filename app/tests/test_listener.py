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

def make_alerter(tmp_path, fail_times):
    a = listener.Alerter({"only_my_stations": False}, pending_path=tmp_path / "pending.json")
    a.sent, a.fail_times = [], fail_times
    def send(alert):
        if a.fail_times > 0:
            a.fail_times -= 1
            raise RuntimeError("no internet")
        a.sent.append(alert)
    a.send = send
    return a

def test_failed_alert_retries_until_delivered(tmp_path):
    a = make_alerter(tmp_path, fail_times=5)
    listener.page_cycle(FakeWatcher([[{"title": "🔥 CONFIRMED HOUSE ON FIRE", "message": "FULTON ST"}]]),
                        a, {"only_my_stations": False}, [], now=0)
    for i in range(4):                      # still failing: stays queued, never dropped
        assert a.retry_pending(now=30 * (i + 1)) == 1
    assert a.retry_pending(now=3 * 3600) == 0  # works 3 hours later: delivered
    assert a.sent[0]["title"] == "🔥 CONFIRMED HOUSE ON FIRE"
    assert a.sent[0]["message"].startswith("(Delayed 180 min")

def test_queue_survives_restart(tmp_path):
    a = make_alerter(tmp_path, fail_times=99)
    a.deliver({"title": "A", "message": "x"}, now=0)
    b = make_alerter(tmp_path, fail_times=0)   # "PC restarted"
    assert len(b.pending) == 1
    assert b.retry_pending(now=60) == 0 and b.sent[0]["title"] == "A"
    assert make_alerter(tmp_path, 0).pending == []

def test_one_failure_does_not_block_others(tmp_path):
    a = make_alerter(tmp_path, fail_times=1)
    listener.page_cycle(FakeWatcher([[{"title": "A", "message": ""}, {"title": "B", "message": ""}]]),
                        a, {"only_my_stations": False}, [], now=0)
    assert [x["title"] for x in a.sent] == ["B"] and len(a.pending) == 1

def test_only_my_stations_filter(tmp_path):
    a = make_alerter(tmp_path, fail_times=0)
    listener.page_cycle(FakeWatcher([[{"title": "🔥 CONFIRMED CAR FIRE", "message": ""},
                                      {"title": "🔥 CONFIRMED HOUSE FIRE · Station 19", "message": ""}]]),
                        a, {"only_my_stations": True}, [], now=0)
    assert [x["title"] for x in a.sent] == ["🔥 CONFIRMED HOUSE FIRE · Station 19"]
