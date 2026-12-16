# HFD Fire Alerts (Python, Windows)

Sends a loud alert to our own **Fire Alerts** home-screen app (or the ntfy app) whenever a Houston Fire Department fire is
**confirmed**, not just dispatched. Medical calls and automatic alarms are ignored.

## Sources (set `"sources"` in config.json)
| Source | Needs | Speed | Confirmed when |
|---|---|---|---|
| `page` (on now) | nothing | ~1–6 min (city page refreshes every 5 min) | alarm level goes to 1+, arson (ARS) or safety (SF) units sent, or 3+ extra units added |
| `sdr` (later) | RTL-SDR V4 + SDRTrunk recording talkgroup 40002 "HFD Disp MA" | seconds | dispatch audio says "working fire", "2nd alarm", arson, safety officer, etc. |
| `input` | a P25 scanner into line-in | seconds | same as `sdr` |

Use `["page", "sdr"]` once the receiver is set up: radio gives the fast alert, the page backs it up.
Squawster and Broadcastify can't be wired in: their terms ban automated access and transcription.
Squawster's own app can still be used on the phone by hand.

## Install
1. Install Python 3.11+ from python.org (tick "Add python.exe to PATH").
2. Double-click `setup.bat`.
3. Edit `config.json`: put his stations in `"stations"`, e.g. `[23, 46]`.
4. One time: `.venv\Scripts\python push.py keys`, paste the public key into `web/config.js`,
   and publish the `web` folder (GitHub Pages). (Already done: https://marinoanthony401-ship-it.github.io/fire-alerts/)
5. Run `install-autostart.ps1` (right-click > Run with PowerShell). The service then runs hidden at every
   login, restarts itself if it crashes, and the PC won't sleep while plugged in. `stop-autostart.bat` undoes it.
6. On his Android phone, open the app link in Chrome, tap **Install app**, open it, tap
   **Turn on fire alerts** and allow notifications. The phone signs itself up; a
   "Fire alerts are set up" notification arrives within a minute. No codes to copy.
   If it never arrives, close and reopen the app: it signs the phone up again every time it opens.

Activity is logged to `listener.log`.

On Android, make sure Chrome/Fire Alerts notifications are allowed and battery optimization
is off for Chrome, so alerts arrive instantly while the phone sleeps.

## When the RTL-SDR V4 arrives
1. Install the RTL-SDR driver with Zadig and SDRTrunk (free).
2. In SDRTrunk, add the Houston TxWARN P25 site (RadioReference: Texas Wide Area Radio Network,
   Houston simulcast site), and set talkgroup 40002 to record.
3. Run `setup.bat radio` (installs the speech model), set `"sources": ["page", "sdr"]` and
   `"recordings_folder"` to SDRTrunk's recordings folder.

## Notifications it sends
- "✅ Fire alerts are set up": once, when a phone turns alerts on.
- "🔥 CONFIRMED <fire type>": a Houston fire is confirmed (see table above). Address, cross street,
  why it's confirmed, units, Key Map page; tap to open Google Maps.
- "⬆️ Now 2-alarm: <fire type>": a confirmed fire goes to 2nd alarm or higher.
- Alerts that can't be delivered (internet or push service problem) are saved and retried every
  30 seconds until they go through, even after a restart. Late ones say how late they are.

## Settings
- `only_my_stations`: only alert when his stations' units are on the call.
- `small_fires_too`: also alert on car/trash/grass fires as soon as they appear (these are rarely upgraded, so they'd otherwise be skipped).
- `radio_heads_up`: also send a quiet alert the moment a fire is dispatched on the radio.
- `whisper_model`: `small.en` (accurate) or `base.en` (faster on slow PCs).

## Tests
`python -m pytest tests`
