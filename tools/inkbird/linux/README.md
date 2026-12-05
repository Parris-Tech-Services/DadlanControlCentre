# Linux overlap trial (task 49)

A third collector evaluation, not a competing public feed or automatic failover.
Use an existing Linux host with Bluetooth/BlueZ, Python 3.12+ and a user systemd manager.
No new hardware purchase, root service, login changes or public publishing.
The wrapper deliberately rejects any configuration except a sensor_id and calls only the local collector database path.

## Setup on an existing owner-approved Linux host

Choose a reviewed immutable commit containing this directory, set COMMIT to that SHA,
then run the following as the normal user. Do not use the existing Mac or Windows data directory.

```sh
umask 077
ROOT="$HOME/.local/share/dadlan-inkbird-trial"
mkdir -p "$ROOT"
git clone https://github.com/Parris-Tech-Services/DadlanControlCentre.git "$ROOT/code"
git -C "$ROOT/code" checkout --detach "$COMMIT"
python3 -m venv "$ROOT/venv"
"$ROOT/venv/bin/pip" install -r "$ROOT/code/tools/inkbird/requirements.txt"
"$ROOT/venv/bin/python" "$ROOT/code/tools/inkbird/collector.py" discover --root "$ROOT"
```

Use the actual Linux-discovered sensor identifier (not the Mac UUID); create a mode-600
config.json in ROOT containing only {"sensor_id":"YOUR_DISCOVERED_ID"}. Then run:
```sh
"$ROOT/venv/bin/python" "$ROOT/code/tools/inkbird/linux/trial.py" --root "$ROOT"
"$ROOT/venv/bin/python" "$ROOT/code/tools/inkbird/collector.py" status --root "$ROOT"
```
Only after a genuine sample, install the user timer:
```sh
mkdir -p "$HOME/.config/systemd/user"
cp "$ROOT/code/tools/inkbird/linux/"dadlan-inkbird-trial.{service,timer} "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now dadlan-inkbird-trial.timer
systemctl --user list-timers dadlan-inkbird-trial.timer
```

Stop with `systemctl --user disable --now dadlan-inkbird-trial.timer`.
User-manager persistence before login is not assumed; do not enable lingering automatically.
No outbound publication is performed by trial.py. Check genuine paired readings over 48 hours,
battery, RSSI/decoder identity using discovery, coverage, Bluetooth reconnect and local backup.
Export privately using collector.py export; compare with the primary archive, never overwrite it.
ESPHome BLE proxy remains an alternative requiring an existing Home Assistant receiver; it is not a standalone archive publisher.
See https://esphome.io/components/bluetooth_proxy/ and https://www.home-assistant.io/integrations/inkbird/.
Physical acceptance remains open.
