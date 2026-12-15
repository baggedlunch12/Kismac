# Kismac

A Mac launcher for [Kismet](https://www.kismetwireless.net/). Open it like any other
app and it starts Kismet, chooses a supported USB Wi-Fi adapter or internal Wi-Fi, and
opens a dashboard in your browser. Quit it and it stops Kismet and turns Wi-Fi back on.

Kismet does the capturing and has its own web UI, which works without Kismac. Kismac's
dashboards, one in the browser and one in the terminal, are simpler and read-only.

Kismac needs Kismet and Python 3.9 or newer. It uses no third-party Python packages.

This is an independent project, not affiliated with Kismet or the older KisMAC app.

## Install

Install Kismet first, then let it capture with internal Wi-Fi. The second command asks
for your Mac password; type `y` to confirm. Run it again after every Kismet upgrade.

```sh
brew install kismetwireless/kismet/kismet
sudo "$(brew --prefix)/bin/kismet_macos_configure_suid"
git clone https://github.com/baggedlunch12/Kismac.git
```

Then double-click **Install Kismac.command** in the Kismac folder. It builds Kismac.app
in Applications and adds the `kismac` command. Run it again after updating.

## Start

Open **Kismac** from Applications, Spotlight, or the Dock. The dashboard opens in your
browser with no Terminal window. Click the Dock icon to reopen a closed tab, and quit
Kismac to stop capturing.

Or use Terminal:

| Command | What it does |
| --- | --- |
| `kismac` | Open the web dashboard |
| `kismac terminal` | Open the terminal dashboard |
| `kismac capture` | Open the dashboard and save captures to disk |
| `kismac crack` | Crack a captured handshake (see below) |
| `kismac demo` | Try the web dashboard with simulated devices |
| `kismac demo terminal` | Try the terminal dashboard with simulated devices |
| `kismac password` | Save your Kismet password in Keychain |
| `kismac help` | Show every command and option |

**Starting Kismac without a supported USB adapter disconnects this Mac from Wi-Fi**
until you quit, because internal Wi-Fi is used for capture. The app asks first; the
`kismac` command prints a notice and continues.

## Web dashboard

Its look follows the web UI that Kismet introduced after 2026-10-R1, but it also
works with releases that lack it (tested with 2025-09-R1 and 2026-10-R1):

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

It does not have Kismet's Map, Insights, Ethernet, or device-rule screens. The
[new UI itself](https://www.kismetwireless.net/docs/readme/webui/webui_intro/) does more. As of
December 2026 it is in Kismet's development version (`kismet-git` in Homebrew), not yet in
a numbered release, and opens at http://localhost:2501 while Kismet is running.

**Closing the browser tab does not stop capture.** Use **Stop dashboard** in the
menu or quit Kismac from the Dock. If you started it in Terminal, Ctrl-C or closing
the window works too.

The page is served only to this Mac, on port 2502 or another free port (choose one
with `--port`). The link holds a private key that changes every launch. If an old tab
says its link expired, click Kismac in the Dock or use the newest link printed in
Terminal. Your Kismet password or token never reaches the browser.

## How starting and stopping works

The launcher reuses an existing local Kismet server. Otherwise it picks a Wi-Fi
interface: a USB adapter if Kismet can capture with it, or internal Wi-Fi if not.
It prints which one it chose. Capturing on internal Wi-Fi disconnects this Mac
from its network until you quit.

USB capture needs Kismet 2026-10-R1 or newer, which includes its own drivers for
many MediaTek and Realtek adapters, such as the Alfa AWUS036ACM and AWUS1900. It
works without root access, and internal Wi-Fi stays connected. See Kismet's
[supported adapters](https://www.kismetwireless.net/docs/readme/datasources/wifi-usb-userspace/);
it notes that most Realtek models are untested on macOS. Kismac itself has been tested
with internal Wi-Fi, but not yet with a real USB adapter. To see what your Kismet
can use, run `kismet_cap_usbwifi --list`.

If an adapter is plugged in but unusable, the launcher says why and uses internal
Wi-Fi. Another option is to plug it into a Linux machine running Kismet and
connect with `--server`.

With a source selected, it starts Kismet in the background, waits for the server,
logs in with your saved Keychain password (default username `kismet`), and opens the
dashboard. If no password is saved or Keychain access is unavailable, it asks for one.
If your account has not been set up, it asks you to visit the local Kismet web
page first. Quitting stops both the dashboard and its background server.
After a managed internal capture ends, however you quit, the launcher stops Kismet, cycles Wi-Fi power, and attempts to rejoin the network
used before capture. It uses macOS's saved credentials without reading or saving
your Wi-Fi password. If macOS hides the network name, it relies on auto-join.
It reports when reconnection cannot be confirmed. Wi-Fi that was originally off
is left off. Existing/remote servers do not trigger Wi-Fi restoration. Force-quitting
the app is cleaned up too; killing its `launch.py` process is not.

Kismet must already be installed and its macOS capture helper permissions set.
If Kismet is already running on port 2501, the launcher uses that server and
leaves it running when you quit; it does not change that server's capture sources.
Server readiness does not guarantee the radio is capturing successfully.

Server output is saved to `~/Library/Application Support/Kismet Terminal/server.log`
and replaced on each managed launch. Packet/database recording is disabled for
launcher-managed sessions. Your Kismet configuration and account remain managed
by Kismet. Your Kismet password is saved only if you choose **Save and Connect** in
the app or run `kismac password`.

`--source en0:name=Internal` overrides the automatic choice of adapter. The source must
be one your Kismet installation supports.

## Passwords and other servers

```sh
kismac password                              # save or update your password in Keychain
kismac password forget                       # remove it
kismac --server https://your-server:2501     # use Kismet on another machine
kismac terminal --user your-username
```

Passwords are never saved in files or on the command line. Localhost and 127.0.0.1
share one saved login; other servers are stored separately (add `--server` to the
password commands). macOS may ask permission to use the Keychain item.

To use an API token instead, set `KISMET_API_KEY`; the `readonly` role is enough, and
it takes precedence over a password. For remote connections, use HTTPS or an SSH
tunnel: plain HTTP does not encrypt credentials or device information.

## Terminal dashboard

Use a terminal at least 90 columns wide and 24 rows tall for the full table. Columns
adapt to the window: band appears at 102 columns and manufacturer at 126. Band shows
the frequency Kismet observed, not every band a device supports. Press Enter to see a
selected device's details.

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

## Capturing and cracking handshakes

**Only do this for networks you own or are explicitly authorized to test.** Capturing
other people's handshakes to recover their passwords is illegal in most places.

By default Kismac saves nothing to disk. To keep captures, including WPA handshakes:

```sh
kismac capture            # web dashboard, saving captures to disk
```

Captures are written to `~/Library/Application Support/Kismet Terminal/captures`, as a
kismetdb and a pcapng per run. Kismet records a handshake when it sees a device join a
network; leaving a capture running near the target, or waiting for a device to
reconnect, is what collects one.

Then, with capture still running:

```sh
kismac crack
```

It lists the networks a handshake or PMKID has been captured for, exports the one you
pick, and converts it for [hashcat](https://hashcat.net/) with `hcxpcapngtool`. It opens
Terminal showing the ready-to-run command; **it does not crack anything for you** — you
supply a wordlist and run the command yourself. Install the tools with:

```sh
brew install hashcat hcxtools
```

**You also need a wordlist.** Neither Kismac nor hashcat ships one — point the `hashcat`
command at your own password list (e.g. `rockyou.txt`, or one you've built) in place of
`wordlist.txt`.

Cracking succeeds only against a complete, clean handshake and a wordlist that contains
the password; a weak or partial capture, or no wordlist, yields no result. This recovers
a pre-shared key you are authorized to test, nothing more.

### In Kismet's own web UI (Linux too)

The steps above use Kismac's dashboard, which is handy on macOS. On Linux — or any time
you use Kismet's own web UI — there's a companion plugin,
[**Catnip**](https://github.com/baggedlunch12/Catnip), that adds the same idea directly
to Kismet's device details: on any network with a handshake or PMKID, a **Crack** panel
shows the ready-to-run `hcxpcapngtool` and `hashcat` commands next to Kismet's existing
pcap download. It is pure JavaScript and works wherever Kismet's web UI runs.

```sh
mkdir -p ~/.kismet/plugins
git clone https://github.com/baggedlunch12/Catnip.git ~/.kismet/plugins/catnip   # then restart Kismet
```

Like the command above, it does not crack anything for you; it stages the commands and
you run hashcat with your own wordlist.

## FAQ

**Is this related to the old KisMAC / KisMAC2?**
No. Those are standalone wireless tools with their own capture engine, built for
old Mac OS X and now archived and abandoned. Kismac does not sniff anything itself;
it launches Kismet and shows what Kismet reports.

**Why not just use KisMAC / KisMAC2?**
They are dead — archived projects that targeted old Mac OS X, so they are not a real
option on a current Mac. Kismet is actively maintained and ships userspace USB Wi-Fi
drivers (2026-10-R1 and later), so Kismac builds on Kismet instead.

**Why not just run kismet-git for the new web UI?**
You can, and then you have the real thing. Kismac is for staying on the stable
Homebrew release while still getting a clean dashboard. It is read-only and simpler
than Kismet's own UI.

**Does the Crack button crack the password for me?**
No. It exports the handshake pcap and opens Terminal with the `hashcat` command
staged against a wordlist you supply. You run it. Only crack networks you own or
are authorized to test.

**Does it need root?**
Only internal Wi-Fi does, through Kismet's suid-root capture helper (standard Kismet
setup — see [Install](#install)). Supported USB adapters capture without root.

**Does any of my data leave the machine?**
No. Both dashboards bind to `127.0.0.1`, are read-only, and make no outbound
requests. See [Passwords and other servers](#passwords-and-other-servers).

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

## License

[MIT](LICENSE). Kismet is a separate program under its own license (GPL-2).
