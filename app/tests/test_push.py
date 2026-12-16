import json, os, sys, types
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import push

GOOD = {"endpoint": "https://fcm.googleapis.com/fcm/send/abc", "keys": {"p256dh": "k", "auth": "a"}}

def setup(tmp_path, monkeypatch):
    monkeypatch.setattr(push, "PHONES", tmp_path / "phones.json")
    monkeypatch.setattr(push, "REG_STATE", tmp_path / "reg.json")

def test_valid_subscription():
    assert push.valid_subscription(GOOD)
    assert push.valid_subscription({**GOOD, "endpoint": "https://web.push.apple.com/x"})
    assert not push.valid_subscription({**GOOD, "endpoint": "http://fcm.googleapis.com/x"})
    assert not push.valid_subscription({**GOOD, "endpoint": "https://evil.example.com/x"})
    assert not push.valid_subscription({**GOOD, "endpoint": "https://fcm.googleapis.com.evil.com/x"})
    assert not push.valid_subscription({"endpoint": GOOD["endpoint"]})
    assert not push.valid_subscription("nonsense")

def test_add_dedupes_and_caps(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    assert push.add_subscription(GOOD) is True
    assert push.add_subscription(GOOD) is False
    for i in range(20):
        push.add_subscription({**GOOD, "endpoint": f"https://fcm.googleapis.com/fcm/send/{i}"})
    assert len(push.load_phones()) == push.MAX_PHONES

def test_poll_registrations(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    calls = []
    lines = "\n".join([
        json.dumps({"id": "a1", "event": "open"}),
        json.dumps({"id": "a2", "event": "message", "message": json.dumps(GOOD)}),
        json.dumps({"id": "a3", "event": "message", "message": "not json"}),
        "",
    ])
    class Resp:
        text = lines
        def raise_for_status(self): pass
    fake = types.ModuleType("requests")
    fake.get = lambda url, params, timeout: calls.append((url, dict(params))) or Resp()
    monkeypatch.setitem(sys.modules, "requests", fake)
    subs = push.poll_registrations()
    assert subs == [GOOD]
    assert calls[0][1]["since"] == "all" and push.REG_TOPIC in calls[0][0]
    push.poll_registrations()
    assert calls[1][1]["since"] == "a3"   # resumes after the last message seen
