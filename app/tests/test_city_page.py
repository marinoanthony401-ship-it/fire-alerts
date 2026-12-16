import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from city_page import parse_incidents, CityPageWatcher, is_fire, stations_involved

def row(a, c, k, t, ty, al, u):
    return (f'<tr style="background-color:#A1DCF2;"><td style="width:150px;">{a}</td><td>{c}</td><td>{k}</td>'
            f'<td>{t}</td><td>{ty}</td><td>{al}</td><td>{u}</td></tr>')

def page(*rows):
    return '<table id="GridView2"><tr><th>Address</th></tr>' + "".join(rows) + "</table>"

HOUSE0 = row("FULTON ST", "BLK HENRY ST", "493D", "12/15/2026 17:12", "HOUSE ON FIRE", 0, "E012,L019,M027")
HOUSE1 = row("FULTON ST", "BLK HENRY ST", "493D", "12/15/2026 17:12", "HOUSE ON FIRE", 1,
             "E012,L019,M027,E030,A019,SF030,L008,E017,D008,E019")
CAR = row("MYKAWA RD", "BLK SOUTHMONT ST", "534P", "12/15/2026 17:20", "CAR FIRE", 0, "E035")
EMS = row("BELLAIRE BLVD", "BLK ROGERDALE RD", "529H", "12/15/2026 17:21", "EMS EVENT", 0, "E010")
ALARM = row("A ST", "BLK B ST", "1A", "12/15/2026 17:22", "AUTOMATIC ALARM", 0, "E071")
ARSON = row("ELM ST", "BLK OAK ST", "2B", "12/15/2026 17:25", "FIRE EVENT", 0, "E001,ARS745")

def test_parse_comma_units():
    inc = parse_incidents(page(HOUSE1))[0]
    assert inc["alarm"] == 1 and len(inc["units"]) == 10 and inc["units"][5] == "SF030"

def test_fire_filter():
    types = [i["type"] for i in parse_incidents(page(HOUSE0, CAR, EMS, ALARM)) if is_fire(i)]
    assert types == ["HOUSE ON FIRE", "CAR FIRE"]

def test_stations_skip_chiefs_and_arson():
    inc = parse_incidents(page(HOUSE1))[0]
    assert stations_involved(inc, [19, 8, 30]) == [8, 19, 30]  # D008 skipped, L008 counts

def test_confirmation_flow(tmp_path):
    w = CityPageWatcher(tmp_path / "s.json", "t", [19])
    assert w.process(parse_incidents(page(EMS))) == []            # first run seeds
    assert w.process(parse_incidents(page(HOUSE0, CAR))) == []    # dispatched, not confirmed
    alerts = w.process(parse_incidents(page(HOUSE1, CAR)))         # upgraded to 1-alarm
    assert len(alerts) == 1 and "CONFIRMED HOUSE ON FIRE" in alerts[0]["title"]
    assert "Station 19" in alerts[0]["title"]
    assert w.process(parse_incidents(page(HOUSE1, CAR))) == []    # no repeat
    w2 = CityPageWatcher(tmp_path / "s.json", "t", [19])          # survives restart
    a = w2.process(parse_incidents(page(HOUSE1, ARSON)))
    assert len(a) == 1 and "arson" in a[0]["message"]

def test_small_fires_setting(tmp_path):
    w = CityPageWatcher(tmp_path / "s.json", "t", [], small_fires_too=True)
    w.process([])
    assert len(w.process(parse_incidents(page(CAR)))) == 1
