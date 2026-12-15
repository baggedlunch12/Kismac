# kismac-crack

A JavaScript-only [Kismet](https://www.kismetwireless.net/) plugin that adds a
**Crack** panel to the Wi-Fi device details in Kismet's own web UI.

Kismet already captures WPA handshakes and PMKIDs and offers a pcap download. This
plugin adds the one missing step: on any network with a handshake or PMKID, it shows
the ready-to-run `hcxpcapngtool` and `hashcat` commands for that pcap, with copy
buttons. It does not crack anything itself — a browser can't — it hands you the file
and the commands; you supply the wordlist and run hashcat.

It is pure JavaScript (no compiled code) and works wherever Kismet's web UI runs —
Linux and macOS alike.

## Install

Copy this directory into Kismet's user plugin directory for the account that runs
Kismet, then restart Kismet (it only scans for plugins at startup):

```sh
mkdir -p ~/.kismet/plugins
cp -R kismac-crack ~/.kismet/plugins/kismac-crack
```

Restart Kismet, open the web UI, and open any Wi-Fi network that has a handshake or
PMKID (Kismet marks these). The details window gains a **Crack** panel.

To uninstall:

```sh
rm -rf ~/.kismet/plugins/kismac-crack
```

## Cracking

The staged commands need [`hcxtools`](https://github.com/ZerBea/hcxtools) and
[`hashcat`](https://hashcat.net/):

- Ubuntu/Debian: `sudo apt install hcxtools hashcat`
- macOS (Homebrew): `brew install hcxtools hashcat`

Only crack handshakes for networks you own or are authorized to test.

## How it loads

`manifest.conf` registers one web-UI module with a `js=` line, and Kismet serves
this directory under `/plugin/kismac-crack/`. The module calls
`kismet_ui.AddDeviceDetail(...)` to add the panel for `IEEE802.11` devices that have
a `dot11.device.wpa_handshake_list` or a `dot11.device.pmkid_packet`.
