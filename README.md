# Kismac

Read-only [Kismet](https://www.kismetwireless.net/) dashboards for macOS: one in
the terminal, one in your browser. Both use the same launcher, login, and Wi-Fi
handling. Python 3.9+ is required; there are no third-party packages to install.

This is an independent project, not affiliated with Kismet or the older KisMAC app.

## Web dashboard

Double-click **Start Kismet Web.command** in Finder, or run:

```sh
./'Start Kismet Web.command'          # start or join Kismet, then open the browser
./'Start Kismet Web.command' --demo   # simulated devices; no Kismet needed
```

Its look follows the web UI that Kismet introduced after 2026-10-R1, but it also
works with older servers (tested with 2025-09-R1):

- **Overview**: devices by hour, device and packet history, strongest devices,
  busiest channels, and data sources.
- **Devices**: every device, with views, search, sorting, and live activity.
  Click one for its signal, packets, networks, and clients.
- **SSIDs** and **Alerts**: searchable, sortable lists.
- **Messages** along the bottom, and stats along the top. Click a stat to open it.
- The menu has data sources, channel coverage, packet rates, and settings for
  light or dark theme and color.

Keys: `/` searches, Up/Down or `j`/`k` select a row, Enter opens it, Space pauses
the list, and Escape closes the front window.

It does not have Kismet's Map, Insights, Ethernet, or device-rule screens. If your
Kismet already includes the [new web UI](https://www.kismetwireless.net/docs/readme/webui/webui_intro/)
(at http://localhost:2501), that one does more; this dashboard is mainly useful with
older versions.

**Closing the browser tab does not stop capture.** Use **Stop dashboard** in the
menu, press Ctrl-C in Terminal, or close the Terminal window.

The page is served only to this Mac, on port 2502 or another free port (choose one
with `--port`). The link holds a private key that changes every launch, so open the
newest link printed in Terminal. Your Kismet password or token never reaches the
browser. Other options, such as `--server` and `--user`, work as described below.

## Terminal dashboard

Double-click **Start Kismet.command** in Finder, or run it from Terminal:

```sh
./'Start Kismet.command'
```

The launcher reuses an existing local Kismet server. Otherwise it picks a Wi-Fi
interface: a USB adapter if Kismet can capture with it, or internal Wi-Fi if not.
It prints which one it chose. Capturing on internal Wi-Fi disconnects this Mac
from its network until you quit.

USB capture needs Kismet 2026-10-R1 or newer, which includes its own drivers for
many MediaTek and Realtek adapters, such as the Alfa AWUS036ACM and AWUS1900. It
works without root access, and internal Wi-Fi stays connected. See Kismet's
[supported adapters](https://www.kismetwireless.net/docs/readme/datasources/wifi-usb-userspace/);
it notes that most Realtek models are untested on macOS. To see what your Kismet
can use, run `kismet_cap_usbwifi --list`.

If an adapter is plugged in but unusable, the launcher says why and uses internal
Wi-Fi. Another option is to plug it into a Linux machine running Kismet and
connect with `--server`.

With a source selected, it starts Kismet in the background, waits for the server,
uses your saved Keychain password (default username `kismet`), and opens the dashboard.
If no password is saved or Keychain access is unavailable, it prompts instead.
If your account has not been set up, it asks you to visit the local Kismet web
page first. Quit with `q` to stop both the dashboard and its background server.
After a managed internal capture ends (including Ctrl-C, startup errors, and closing
the Terminal window), the
launcher stops Kismet, cycles Wi-Fi power, and attempts to rejoin the network
used before capture. It uses macOS's saved credentials without reading or saving
your Wi-Fi password. If macOS hides the network name, it relies on auto-join.
It reports when reconnection cannot be confirmed. Wi-Fi that was originally off
is left off. Existing/remote servers do not trigger Wi-Fi restoration. Force-killing
the launcher prevents this cleanup; use `q` or Ctrl-C for a normal exit.

Kismet must already be installed and its macOS capture helper permissions set.
If Kismet is already running on port 2501, the launcher uses that server and
leaves it running when you quit; it does not change that server's capture sources.
Server readiness does not guarantee the radio is capturing successfully.

Server output is saved to `~/Library/Application Support/Kismet Terminal/server.log`
and replaced on each managed launch. Packet/database recording is disabled for
launcher-managed sessions. Your Kismet configuration and account remain managed
by Kismet. Ordinary login prompts do not save credentials; use the commands below
to explicitly save or remove your Kismet password.

Optional arguments:

```sh
./'Start Kismet.command' --user your-username
./'Start Kismet.command' --source 'en0:name=Internal'
./'Start Kismet.command' --demo
```

The `start kismet` shell shortcut supports the same options. Add
`source /path/to/Kismac/start-kismet.zsh` to `~/.zshrc`, then:

```sh
start kismet --demo
start kismet --server http://your-linux-host:2501
```

`start kismet` alone connects to a running local server or starts one with the
automatically selected adapter. Add `--web` for the web dashboard.
`start kismet --source en0:name=Internal` overrides detection. The shortcut stores
no password. Open a new Terminal or run `source ~/.zshrc` to load the shortcut.

An alternate source must be supported by the local Kismet installation.

## Try the demo

Open Terminal, change into this folder, and run:

```sh
python3 kismet_tui.py --demo
```

The demo contains 126 fictional devices with changing signal and packet values.
Use a terminal at least 90 columns wide and 24 rows tall for the full table.
The device table has borders, separate columns, and right-aligned numbers.
Column widths adapt when you resize the terminal; band appears at 102 columns
and manufacturer at 126. Long values are shortened with an ellipsis; press Enter
to inspect a selected device's details.
Band shows 2.4 GHz, 5 GHz, or 6 GHz based on Kismet's observed frequency in kHz.
Missing frequencies show Unknown, and frequencies outside those ranges show Other.
The protocol remains available in device details. Band describes the observed
frequency, not every band or 802.11 amendment a device supports.

## Connect to Kismet

```sh
python3 kismet_tui.py --server http://localhost:2501
```

The app prompts for an API token with input hidden. A token with the `readonly`
role is sufficient. Alternatively, use your Kismet login:

```sh
python3 kismet_tui.py --server http://localhost:2501 --user your-username
```

The app checks macOS Keychain for the matching server and username, then prompts
securely if needed. Passwords are never saved in source files or shell shortcuts.
macOS may request permission to access the Keychain item.

Save/update or remove a password without starting capture:

```sh
start kismet --save-password
start kismet --forget-password
```

Localhost and 127.0.0.1 share the saved local login; other servers are stored separately.
For an existing environment configuration, `KISMET_URL` and `KISMET_API_KEY` are
also supported. A supplied API key takes precedence over `--user`.
For remote connections, use your server's HTTPS URL or an SSH tunnel; HTTP
does not encrypt credentials or device information. TLS verification stays enabled.

## Controls

| Key | Action |
| --- | --- |
| Up / Down or j / k | Select device |
| Enter | Toggle device details |
| / | Edit search; Enter applies, Escape cancels |
| s | Cycle recent, signal, packets, and name sorting |
| [ / ] | Previous / next page |
| Space | Pause / resume periodic requests |
| r | Resume and refresh |
| Escape | Close details, or clear the filter |
| q or Ctrl-C | Quit |

Requests run in the background every two seconds (adjust with `--interval`).
Each page contains at most 50 devices. Search and sorting run on the server.
Failures retain the last successful results with an error and their age; the app
retries automatically. Pausing stops new requests; an in-flight request may finish.

## Scope

This is a client, not a Kismet installer or radio capture engine. Live use requires
a configured Kismet server and working capture sources. It can run on the same
Mac or another machine. Local radio capabilities depend on Kismet and hardware;
see the [macOS capture documentation](https://www.kismetwireless.net/docs/readme/datasources/wifi-macos/).

Both dashboards use periodic HTTP requests, not WebSocket streaming, and provide no
capture controls or GPS. Alerts and history are in the web dashboard only.

API references: [device views](https://www.kismetwireless.net/docs/api/device_views/)
and [authentication](https://www.kismetwireless.net/docs/api/login/).

## Verification

```sh
python3 -m unittest discover -s tests -v
```

Tests cover request format, pagination, authentication, malformed responses,
demo filtering, signal extraction, adapter selection, and web access control.

Known issue: Kismet reverses the sort direction in the request style the terminal
dashboard uses, so its lists are sorted backwards on a live server. The web
dashboard is not affected.
