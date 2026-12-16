import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from detect import is_fire_dispatch, stations_involved, find_address, build_alert

def test_fire_calls():
    assert is_fire_dispatch("Engine 23, Ladder 23, Battalion 4, residential structure fire, 1234 Main Street")
    assert is_fire_dispatch("Engine 46 car fire 900 Westheimer Road")
    assert is_fire_dispatch("Engine 8, smoke investigation, 400 Louisiana Street")

def test_not_fire():
    assert not is_fire_dispatch("Medic 23, EMS event, 1234 Main Street")
    assert not is_fire_dispatch("Engine 71, automatic alarm, 5500 Blossom Bay Court")
    assert not is_fire_dispatch("Engine 19, fire alarm, commercial building")
    assert not is_fire_dispatch("")

def test_alarm_plus_real_fire():
    assert is_fire_dispatch("Engine 19 fire alarm, caller reports smoke showing")

def test_stations():
    t = "Engine 23, Ladder 23, Battalion 46, Engine 46, apartment fire"
    assert stations_involved(t, [23, 46]) == [23, 46]
    assert stations_involved("Battalion 46, house fire", [46]) == []

def test_address_and_alert():
    t = "Engine 23 house fire 1234 Main Street cross street Elgin, key map 493Q"
    assert find_address(t) == "1234 Main Street"
    a = build_alert(t, "topic", [23], "2:52 PM")
    assert a["priority"] == 3 and "Station 23" in a["title"]
    assert "Key Map 493Q" in a["message"] and "google.com/maps" in a["click"]

from detect import confirmation_phrase

def test_confirmation_phrases():
    assert confirmation_phrase("Safety 30, Arson, respond to working fire, 1200 Fulton Street")
    assert confirmation_phrase("Engine 17 second alarm assignment 1200 Fulton Street")
    assert confirmation_phrase("2-alarm fire")
    assert not confirmation_phrase("Engine 1, check for fire, 400 Main Street")

def test_radio_alert_has_dispatch_time():
    a = build_alert("Engine 23 working fire 1234 Main Street", "t", [23], "7:12:05 PM", confirmed="working fire")
    assert a["dispatched"] == "7:12:05 PM" and "Dispatched 7:12:05 PM (heard on radio)" in a["message"]
