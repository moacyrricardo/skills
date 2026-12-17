# Finding the device

Placeholders: `<device>` is the device's name as Cast reports it, `<ip>` is its address.

Start with `castctl.py devices`. Use the others to confirm, or when it finds nothing.

```bash
python3 scripts/castctl.py devices          # catt scan: "<ip> <name> <model> screen|audio only"
avahi-browse -rt _googlecast._tcp           # mDNS; the fn= TXT record is the friendly name (needs avahi-utils)
curl -s "http://<ip>:8008/setup/eureka_info?params=name,device_info"   # ask one device for its name and model
```

Notes:

- **A name the user remembers may differ from the name Cast reports** ("Living room TV" vs
  "Living Room TV"). Trust the scan, and pass the exact name or the IP to `-d`.
- **Local DNS names** (e.g. `*.home.lan`) often don't resolve for devices. Use the IP or the
  exact Cast name.
- **Only screens can show a page:** Chromecast (with Google TV), Google TV Streamer, Android TV
  with Cast built in, and Nest Hub. The scan also lists audio-only devices: Nest Mini, Nest
  Audio, Google Home (Mini, Max), Chromecast Audio, and speaker groups. `devices` marks these
  `audio only`. A speaker group can share an IP with one of its speakers.
- **An Amazon Echo isn't a Cast device**, and it won't appear. That includes an Echo running
  Home Assistant.
- **Same subnet.** The device and this machine must be on the same network. Guest Wi-Fi and
  client isolation stop discovery. `castctl.py lan-ip --for <ip>` shows which local address
  routes to the device. If there's a wired interface, prefer it.
- **Check what the device is doing before you cast**, because casting **replaces** the current
  session: `castctl.py info -d "<device>"`.

## Other device types (nothing built for them)

If the scan finds nothing, a port probe tells you what kind of device it is:

| Port open on the device | Likely type | How to show a page |
| :-- | :-- | :-- |
| 8008 / 8009 | Google Cast | these skills |
| 5555 | Android TV / Fire TV with network debugging on | `adb connect <ip>`, then open a browser. The TV shows an approval prompt. |
| 8060 | Roku | No general web-page casting. |
| 7000 | AirPlay | Needs an AirPlay sender. Not covered. |
