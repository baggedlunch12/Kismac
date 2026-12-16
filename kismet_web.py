#!/usr/bin/env python3
"""A dependency-free, read-only Kismet web dashboard, styled after Kismet's new web UI.

The browser talks only to this process on 127.0.0.1. Kismet credentials stay here
and are never sent to the page.
"""
import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import re
import secrets
import socketserver
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser

import kismet_tui
from kismet_tui import BASE, band, clean

WEB = Path(__file__).resolve().parent / 'web'
ASSETS = {'/': ('index.html', 'text/html'), '/app.css': ('app.css', 'text/css'),
          '/app.js': ('app.js', 'text/javascript'), '/icon.svg': ('icon.svg', 'image/svg+xml')}
DEFAULT_PORT = 2502
MAX_ROWS = 200
MAX_RESPONSE = 32_000_000
SIGNAL = BASE + 'signal/kismet.common.signal.last_signal'
RRD = 'kismet.common.rrd.'
SORT_FIELDS = {'name': 'commonname', 'type': 'type', 'crypt': 'crypt', 'channel': 'channel',
               'packets': 'packets.total', 'last': 'last_time', 'mac': 'macaddr',
               'manuf': 'manuf', 'band': 'frequency'}
VIEW_ID = re.compile(r'[\w.\-]{1,120}\Z')
DEVICE_KEY = re.compile(r'[0-9A-Fa-f]+_[0-9A-Fa-f]+\Z')
SEVERITIES = {0: 'Info', 5: 'Low', 10: 'Medium', 15: 'High', 20: 'Critical'}


class NotFound(ValueError):
    pass


class LoginError(ValueError):
    pass


def number(value):
    """A finite number, or None. Kismet sends 0 or '' for fields it lacks."""
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) \
        and math.isfinite(value) else None


def text(value):
    return clean(value).strip() if isinstance(value, str) else ''


def values(container):
    """Kismet serializes some maps as lists, and empty ones as either."""
    if isinstance(container, dict):
        return list(container.values())
    return container if isinstance(container, list) else []


def series(rrd):
    """Turn Kismet's ring buffers into oldest-to-newest lists."""
    if not isinstance(rrd, dict):
        return {}
    last = int(number(rrd.get(RRD + 'last_time')) or 0)
    result = {}
    for name, step, size in (('minute', 1, 60), ('hour', 60, 60), ('day', 3600, 24)):
        ring = rrd.get(RRD + name + '_vec')
        if isinstance(ring, list) and len(ring) == size:
            split = last // step % size + 1
            result[name] = [number(v) or 0 for v in ring[split:] + ring[:split]]
    return result


def level(history):
    """A running count is never 0 once started; Kismet leaves 0 where it took no sample."""
    result = {}
    for name, points in history.items():
        filled, last = [], 0
        for point in points:
            last = point or last
            filled.append(last)
        result[name] = filled
    return result


def window(rows, query, sort, descending, start, length, searched):
    """Filter, sort and slice the short lists (SSIDs, alerts) that Kismet won't."""
    if query:
        needle = query.casefold()
        rows = [r for r in rows if needle in ' '.join(str(r[k]) for k in searched).casefold()]
    if rows and sort in rows[0]:
        def key(row):
            value = row[sort]
            return value.casefold() if isinstance(value, str) else value
        rows = sorted(rows, key=key, reverse=descending)
    return {'rows': rows[start:start + length], 'total': len(rows), 'start': start}


def compact_targets(targets):
    """The handshake list the page needs: keyed by device, without the raw EAPOL packets."""
    return {t['key']: {'ssid': t['ssid'], 'kind': 'pmkid' if not t['clients'] else 'handshake',
                       'clients': len(t['clients'])} for t in targets}


class Live(kismet_tui.Client):
    def call(self, path, form=None):
        body = urllib.parse.urlencode(form).encode() if form is not None else None
        request = urllib.request.Request(self.url + path, body, self.headers)
        try:
            with self.opener.open(request, timeout=8) as response:
                raw = response.read(MAX_RESPONSE + 1)
            if len(raw) > MAX_RESPONSE:
                raise ValueError('Kismet sent more data than this dashboard accepts.')
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in (401, 403):
                raise LoginError('Kismet refused this login. Check your password or API token.') from None
            if exc.code == 404:
                raise NotFound('Kismet no longer has that item.') from None
            raise ValueError('Kismet returned HTTP %d.' % exc.code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ValueError('Cannot reach Kismet. Retrying…') from None
        except json.JSONDecodeError:
            raise ValueError('Kismet sent a response this dashboard cannot read.') from None

    def optional(self, path, default, form=None):
        """Older servers lack some endpoints; their panels just stay empty."""
        try:
            result = self.call(path, form)
            return result if isinstance(result, type(default)) else default
        except NotFound:
            return default

    def state(self):
        status = self.call('/system/status.json')
        if not isinstance(status, dict):
            raise ValueError('Unexpected response; check the server URL.')
        packets = self.optional('/packetchain/packet_stats.json', {})
        sources = self.sources()
        names = {s['uuid']: s['name'] for s in sources}
        views = []
        for view in self.optional('/devices/views/all_views.json', []):
            ident = text(view.get('kismet.devices.view.id'))
            label = text(view.get('kismet.devices.view.description')) or ident
            if ident.startswith('seenby-'):
                label = 'Seen by ' + names.get(ident[7:], ident[7:])
            if VIEW_ID.match(ident):
                views.append({'id': ident, 'name': label,
                              'count': number(view.get('kismet.devices.view.size')) or 0})
        active = self.optional('/devices/last-time/-60/devices.json', [],
                               {'json': json.dumps({'fields': [BASE + 'key']})})
        count = number(status.get('kismet.system.devices.count')) or 0
        memory = number(status.get('kismet.system.memory.rss')) or 0
        return {
            'name': text(status.get('kismet.system.server_name')),
            'version': text(status.get('kismet.system.version')),
            'time': number(status.get('kismet.system.timestamp.sec')) or time.time(),
            'started': number(status.get('kismet.system.timestamp.start_sec')),
            'devices': count, 'active': len(active),
            'device_history': level(series(status.get('kismet.system.devices.rrd'))),
            # kB, read on Linux only; 0 elsewhere
            'memory': memory * 1024 if memory > 0 else None,
            'packet_history': {name: series(packets.get('kismet.packetchain.%s_rrd' % field))
                               for name, field in (('all', 'packets'), ('dupe', 'dupe_packets'),
                                                   ('error', 'error_packets'), ('dropped', 'dropped_packets'))},
            'sources': sources, 'views': views,
            'alerts': len(self.optional('/alerts/all_alerts.json', []))}

    def sources(self):
        prefix = 'kismet.datasource.'
        result = []
        for s in self.optional('/datasource/all_sources.json', []):
            def get(name):
                return s.get(prefix + name)
            hop = values(get('hop_channels'))
            result.append({
                'uuid': text(get('uuid')), 'name': text(get('name')) or 'Unnamed source',
                'interface': text(get('capture_interface')) or text(get('interface')),
                'driver': text((get('type_driver') or {}).get(prefix + 'driver.type')),
                'hardware': text(get('hardware')), 'running': bool(get('running')),
                'paused': bool(get('paused')),
                'error': text(get('error_reason')) if get('error') else '',
                'warning': text(get('warning')),
                'hopping': bool(get('hopping')), 'channel': text(get('channel')),
                'hop_channels': [text(c) for c in hop], 'hop_rate': number(get('hop_rate')) or 0,
                'packets': number(get('num_packets')) or 0,
                'history': series(get('packets_rrd'))})
        return result

    def devices(self, view, query, sort, descending, start, length):
        if not VIEW_ID.match(view):
            raise NotFound('No such view.')
        rrd = BASE + 'packets.rrd/' + RRD
        fields = [[BASE + name, short] for name, short in (
            ('key', 'key'), ('commonname', 'name'), ('macaddr', 'mac'), ('phyname', 'phy'),
            ('type', 'type'), ('crypt', 'crypt'), ('channel', 'channel'), ('manuf', 'manuf'),
            ('last_time', 'last'), ('packets.total', 'packets'))]
        fields += [BASE + 'frequency', [SIGNAL, 'signal'],
                   [rrd + 'minute_vec', 'vec'], [rrd + 'last_time', 'vec_time']]
        # In this API style Kismet's "asc" puts the largest value first.
        form = {'json': json.dumps({'fields': fields}), 'search': query,
                'sort': SIGNAL if sort == 'signal' else BASE + SORT_FIELDS.get(sort, 'last_time'),
                'sort_dir': 'asc' if descending else 'desc'}
        # Kismet serves whole pages, so cover the window with the pages it spans.
        rows, total, first = [], 0, start // MAX_ROWS
        for page in range(first, (start + length - 1) // MAX_ROWS + 1):
            if page > first and page * MAX_ROWS >= total:
                break
            result = self.call('/devices/views/%s/devices.json' % urllib.parse.quote(view),
                               {**form, 'page': page, 'length': MAX_ROWS})
            if not isinstance(result, dict) or not isinstance(result.get('data'), list):
                raise ValueError('Unexpected device response; check the Kismet version.')
            total = int(number(result.get('last_row')) or 0)
            if page * MAX_ROWS >= total:
                break  # past the end, where Kismet would wrap to the first page
            rows += result['data']
        offset = start - first * MAX_ROWS
        return {'rows': [self.device_row(r) for r in rows[offset:offset + length]],
                'total': total, 'start': start}

    @staticmethod
    def device_row(row):
        signal = number(row.get('signal'))
        return {**{k: text(row.get(k)) for k in ('key', 'name', 'mac', 'phy', 'type', 'crypt', 'channel', 'manuf')},
                'signal': signal if signal and signal < 0 else None,
                'frequency': number(row.get(BASE + 'frequency')) or 0, 'band': band(row),
                'last': number(row.get('last')) or 0, 'packets': number(row.get('packets')) or 0,
                'activity': series({RRD + 'minute_vec': row.get('vec'),
                                    RRD + 'last_time': row.get('vec_time')}).get('minute', [])}

    def ssids(self, query, sort, descending, start, length):
        prefix = 'dot11.ssidgroup.'
        result = self.optional('/phy/phy80211/ssids/views/ssids.json', {},
                               {'json': '{}', 'page': 0, 'length': 20000})
        rows = [{'id': str(s.get(prefix + 'hash')), 'ssid': text(s.get(prefix + 'ssid')),
                 'crypt': text(s.get(prefix + 'crypt_string')),
                 'aps': number(s.get(prefix + 'advertising_devices_len')) or 0,
                 'responding': number(s.get(prefix + 'responding_devices_len')) or 0,
                 'probing': number(s.get(prefix + 'probing_devices_len')) or 0,
                 'first': number(s.get(prefix + 'first_time')) or 0,
                 'last': number(s.get(prefix + 'last_time')) or 0}
                for s in values(result.get('data')) if isinstance(s, dict)]
        return window(rows, query, sort, descending, start, length, ('ssid', 'crypt'))

    def alerts(self, query, sort, descending, start, length):
        rows = []
        for a in self.optional('/alerts/all_alerts.json', []):
            def get(name):
                return a.get('kismet.alert.' + name)
            severity = number(get('severity')) or 0
            mac, key = text(get('source_mac')), text(get('device_key'))
            rows.append({'id': str(get('hash')), 'time': number(get('timestamp')) or 0,
                         'alert': text(get('header')), 'severity': severity,
                         'severity_name': SEVERITIES.get(severity, str(severity)),
                         'class': text(get('class')), 'text': text(get('text')),
                         'mac': '' if mac == '00:00:00:00:00:00' else mac,
                         'key': key if DEVICE_KEY.match(key) and key.strip('0_') else ''})
        return window(rows, query, sort, descending, start, length, ('alert', 'class', 'text', 'mac'))

    def messages(self):
        result = self.optional('/messagebus/last-time/0/messages.json', {})
        prefix = 'kismet.messagebus.'
        rows = []
        for m in values(result.get(prefix + 'list')):
            flags = int(number(m.get(prefix + 'message_flags')) or 0)
            rows.append({'time': number(m.get(prefix + 'message_time')) or 0,
                         'text': text(m.get(prefix + 'message_string')),
                         'level': 'error' if flags & 12 else 'alert' if flags & 16 else 'info'})
        return {'rows': sorted(rows, key=lambda m: m['time'])}

    def channels(self):
        result = self.optional('/channels/channels.json', {})
        rows = []
        for c in values(result.get('kismet.channeltracker.frequency_map')):
            frequency = number(c.get('kismet.channelrec.frequency')) or 0
            packets = series(c.get('kismet.channelrec.packets_rrd')).get('minute', [])
            devices = series(c.get('kismet.channelrec.device_rrd')).get('minute', [])
            if frequency > 0:
                rows.append({'frequency': frequency, 'band': band({BASE + 'frequency': frequency}),
                             'packets': sum(packets), 'devices': max(devices, default=0)})
        return {'rows': sorted(rows, key=lambda c: c['frequency'])}

    def device(self, key):
        if not DEVICE_KEY.match(key):
            raise NotFound('No such device.')
        d = self.call('/devices/by-key/%s/device.json' % key)
        if not isinstance(d, dict):
            raise ValueError('Unexpected device response; check the Kismet version.')

        def get(name):
            return d.get(BASE + name)
        sig = get('signal') if isinstance(get('signal'), dict) else {}

        def dbm(name):
            value = number(sig.get('kismet.common.signal.' + name))
            return value if value and value < 0 else None
        dot11 = d.get('dot11.device') if isinstance(d.get('dot11.device'), dict) else {}
        networks = []
        for kind, field, prefix in (('Advertised', 'advertised_ssid_map', 'dot11.advertisedssid.'),
                                    ('Answered', 'responded_ssid_map', 'dot11.advertisedssid.'),
                                    ('Probed for', 'probed_ssid_map', 'dot11.probedssid.')):
            for s in values(dot11.get('dot11.device.' + field)):
                if isinstance(s, dict):
                    networks.append({'kind': kind, 'ssid': text(s.get(prefix + 'ssid')),
                                     'crypt': text(s.get(prefix + 'crypt_string')),
                                     'channel': text(s.get(prefix + 'channel')),
                                     'country': text(s.get(prefix + 'dot11d_country'))})
        clients = dot11.get('dot11.device.associated_client_map')
        seenby = []
        for s in values(get('seenby')):
            source = s.get('kismet.common.seenby.source') or {}
            seenby.append({'name': text(source.get('kismet.datasource.name')) or 'Unknown source',
                           'packets': number(s.get('kismet.common.seenby.num_packets')) or 0})
        bssid = text(dot11.get('dot11.device.last_bssid'))
        return {
            'key': key, 'name': text(get('commonname')), 'mac': text(get('macaddr')),
            'manuf': text(get('manuf')), 'type': text(get('type')), 'phy': text(get('phyname')),
            'crypt': text(get('crypt')), 'channel': text(get('channel')),
            'frequency': number(get('frequency')) or 0, 'band': band(d),
            'first': number(get('first_time')), 'last': number(get('last_time')),
            'signal': {'last': dbm('last_signal'), 'max': dbm('max_signal'), 'min': dbm('min_signal'),
                       'minute': [v if v < 0 else None for v in
                                  series(sig.get('kismet.common.signal.signal_rrd')).get('minute', [])]},
            'packets': {name: number(get('packets.' + field)) or 0 for name, field in (
                ('total', 'total'), ('management', 'llc'), ('data', 'data'),
                ('encrypted', 'crypt'), ('error', 'error'))},
            'datasize': number(get('datasize')) or 0, 'packet_history': series(get('packets.rrd')),
            'alerts': number(get('num_alerts')) or 0,
            'bssid': '' if bssid == '00:00:00:00:00:00' else bssid,
            'networks': networks, 'seenby': seenby,
            'clients': [{'mac': text(mac), 'key': text(ident)} for mac, ident in clients.items()]
            if isinstance(clients, dict) else []}

    def handshake_list(self):
        """Access points Kismet has a WPA handshake or a PMKID for. launch owns the parsing."""
        import launch  # Imported here so the dashboard can also run without the launcher.
        rows = self.call('/devices/views/all/devices.json', {'json': json.dumps({'fields': launch.HANDSHAKE_FIELDS})})
        if isinstance(rows, dict):
            rows = rows.get('data', [])
        return launch.handshake_targets(rows if isinstance(rows, list) else [])

    def handshakes(self):
        return {'targets': compact_targets(self.handshake_list())}


class Demo:
    """Fictional data in the same shapes as Live, so the UI needs no server."""
    KINDS = [('Wi-Fi AP', 'IEEE802.11'), ('Wi-Fi Client', 'IEEE802.11'), ('Wi-Fi Client', 'IEEE802.11'),
             ('BTLE', 'BTLE'), ('Wi-Fi AP', 'IEEE802.11'), ('BR/EDR', 'Bluetooth')]
    NAMES = ['Studio Wi-Fi', 'Workshop', 'Guest Network', 'Living Room', 'Cafe Example', 'Front Desk', '']
    CRYPT = ['WPA2 WPA2-PSK AES-CCMP', 'WPA3 WPA3-SAE AES-CCMP', 'Open']
    CHANNELS = [('1', 2412000), ('6', 2437000), ('11', 2462000), ('36', 5180000), ('149', 5745000), ('5', 5975000)]

    def __init__(self):
        self.started = time.time() - 7 * 3600
        self.source = {'uuid': 'demo', 'name': 'Demo radio', 'interface': 'demo0', 'driver': 'simulated',
                       'hardware': '', 'running': True, 'paused': False, 'error': '', 'warning': '',
                       'hopping': True, 'channel': '', 'hop_channels': [c for c, _ in self.CHANNELS], 'hop_rate': 5}

    def lock(self, channel):
        """Pretend to lock (or unlock) the demo radio, so the Sources panel works without Kismet."""
        self.source.update(hopping=not channel, channel=channel or '')

    @staticmethod
    def noise(*seed):
        """Repeatable 0..1, so a past second keeps its value between polls."""
        value = 2166136261
        for part in seed:
            value = (value ^ int(part)) * 16777619 & 0xffffffff
        value ^= value >> 15
        return (value * 2246822519 & 0xffffffff) / 0xffffffff

    def history(self, seed, level, now):
        now = int(now)
        return {name: [round(level * step * (.4 + 1.2 * self.noise(seed, step, now // step - i)))
                       if now - i * step > self.started else 0 for i in reversed(range(size))]
                for name, step, size in (('minute', 1, 60), ('hour', 60, 60), ('day', 3600, 24))}

    def all_devices(self):
        now, rows = time.time(), []
        for i in range(228):
            kind, phy = self.KINDS[i % 6]
            wifi, ap = phy == 'IEEE802.11', kind == 'Wi-Fi AP'
            mac = '02:00:5E:%02X:%02X:%02X' % (i * 7 % 256, i * 31 % 256, i)
            channel, frequency = self.CHANNELS[i % 5 if i % 4 else 5] if wifi else ('', 2402000)
            name = self.NAMES[i // 2 % 7] if ap else 'Demo tag %02d' % i if phy == 'BTLE' else ''
            busy = 1 + i % 9
            activity = [1 + int(self.noise(i, int(now) - s, 1) * 4)
                        if self.noise(i, int(now) - s) < busy / 14 else 0 for s in reversed(range(60))]
            quiet = next((s for s, v in enumerate(reversed(activity)) if v), 60) if i % 11 else 400 + i
            rows.append({'key': 'DE_%X' % (i + 1), 'name': name or mac, 'mac': mac, 'phy': phy, 'type': kind,
                         'crypt': self.CRYPT[i % 3] if ap else '', 'channel': channel,
                         'manuf': ['Example Devices', 'Sample Networks', 'Unknown'][i % 3],
                         'signal': -38 - i * 13 % 50 + int(self.noise(i, int(now) // 2) * 5),
                         'frequency': frequency, 'band': band({BASE + 'frequency': frequency}),
                         'last': int(now) - quiet, 'packets': int((now - self.started) * busy / 40),
                         'activity': activity if i % 11 else [0] * 60})
        return rows

    def state(self):
        now, rows = time.time(), self.all_devices()
        views = [('all', 'All devices', lambda r: True),
                 ('phydot11_accesspoints', 'IEEE802.11 Access Points', lambda r: r['type'] == 'Wi-Fi AP')]
        views += [('phy-' + p, p + ' devices', lambda r, p=p: r['phy'] == p) for p in ('IEEE802.11', 'BTLE', 'Bluetooth')]
        self.filters = {ident: keep for ident, _, keep in views}
        packets = self.history(99, 40, now)
        grown = {name: [min(228, 150 + (i + 1) * 78 // size) if v else 0 for i, v in enumerate(packets[name])]
                 if name == 'day' else [228] * size for name, size in (('minute', 60), ('hour', 60), ('day', 24))}
        return {'name': 'Demo', 'version': 'simulated', 'time': now, 'started': self.started,
                'devices': len(rows), 'active': sum(r['last'] > now - 60 for r in rows),
                'device_history': grown, 'memory': 67_400_000,
                'packet_history': {'all': packets, 'dupe': self.history(98, 6, now),
                                   'error': self.history(97, .3, now), 'dropped': self.history(96, 0, now)},
                'sources': [{**self.source, 'packets': int((now - self.started) * 40), 'history': packets}],
                'views': [{'id': i, 'name': n, 'count': sum(map(keep, rows))} for i, n, keep in views],
                'alerts': 6}

    def devices(self, view, query, sort, descending, start, length):
        rows = self.all_devices()
        if view != 'all':
            kept = {'phydot11_accesspoints': lambda r: r['type'] == 'Wi-Fi AP'}
            rows = list(filter(kept.get(view, lambda r: view == 'phy-' + r['phy']), rows))
        sort = {'band': 'frequency'}.get(sort, sort)
        return window(rows, query, sort, descending, start, length, ('name', 'mac', 'type', 'crypt', 'manuf'))

    def ssids(self, query, sort, descending, start, length):
        now = int(time.time())
        rows = [{'id': str(i), 'ssid': name, 'crypt': self.CRYPT[i % 3], 'aps': 3 + i * 5 % 9,
                 'responding': i % 3, 'probing': i * 3 % 5, 'first': int(self.started) + i * 60, 'last': now - i * 4}
                for i, name in enumerate(self.NAMES)]
        return window(rows, query, sort, descending, start, length, ('ssid', 'crypt'))

    def alerts(self, query, sort, descending, start, length):
        kinds = [('DEAUTHFLOOD', 10, 'DENIAL', 'Deauthenticate/disassociate flood (simulated)'),
                 ('CRYPTODROP', 15, 'SPOOF', 'Network stopped advertising encryption (simulated)'),
                 ('PROBENOJOIN', 5, 'PROBE', 'Client is probing but never joins (simulated)')]
        rows = [{'id': str(i), 'time': self.started + 4000 * i, 'alert': k[0], 'severity': k[1],
                 'severity_name': SEVERITIES[k[1]], 'class': k[2], 'text': k[3],
                 'mac': '02:00:5E:%02X:%02X:%02X' % (i * 7, i * 31, i), 'key': 'DE_%X' % (i + 1)}
                for i, k in enumerate(kinds * 2)]
        return window(rows, query, sort, descending, start, length, ('alert', 'class', 'text', 'mac'))

    def messages(self):
        now = int(time.time()) // 6 * 6
        return {'rows': [{'time': now - i * 6, 'level': 'alert' if (now // 6 - i) % 9 == 0 else 'info',
                          'text': 'Simulated message: device 02:00:5E:00:00:%02X was seen' % ((now // 6 - i) % 228)}
                         for i in reversed(range(40))]}

    def channels(self):
        rows = {}
        for r in self.all_devices():
            c = rows.setdefault(r['frequency'], {'frequency': r['frequency'], 'band': r['band'], 'packets': 0, 'devices': 0})
            c['packets'] += sum(r['activity'])
            c['devices'] += any(r['activity'])
        return {'rows': [rows[f] for f in sorted(rows)]}

    def device(self, key):
        rows = self.all_devices()
        index = next((i for i, r in enumerate(rows) if r['key'] == key), None)
        if index is None:
            raise NotFound('No such device.')
        r, now = rows[index], time.time()
        ap = r['type'] == 'Wi-Fi AP'
        history = {**self.history(index, .3, now), 'minute': r['activity']}
        signal = [r['signal'] + int(self.noise(index, s) * 6) - 3 if v else None for s, v in enumerate(r['activity'])]
        return {**{k: r[k] for k in ('key', 'name', 'mac', 'manuf', 'type', 'phy', 'crypt', 'channel', 'frequency', 'band', 'last')},
                'first': self.started, 'alerts': int(index < 6), 'datasize': r['packets'] * 180,
                'signal': {'last': r['signal'], 'max': r['signal'] + 9, 'min': r['signal'] - 11, 'minute': signal},
                'packets': {'total': r['packets'], 'management': r['packets'] * 2 // 3,
                            'data': r['packets'] - r['packets'] * 2 // 3, 'encrypted': r['packets'] // 4, 'error': 0},
                'packet_history': history, 'bssid': r['mac'] if ap else '',
                'networks': [{'kind': 'Advertised', 'ssid': r['name'], 'crypt': r['crypt'], 'channel': r['channel'], 'country': 'US'}] if ap else [],
                'clients': [{'mac': c['mac'], 'key': c['key']} for c in rows[index + 1:index + 3]] if ap else [],
                'seenby': [{'name': 'Demo radio', 'packets': r['packets']}]}

    def handshake_list(self):
        targets = []
        for index, r in enumerate([d for d in self.all_devices() if d['type'] == 'Wi-Fi AP'][:2]):
            targets.append({'key': r['key'], 'bssid': r['mac'], 'ssid': r['name'],
                            'clients': {} if index else {'02:00:00:00:00:99': [1, 2, 3, 4]},
                            'pmkid': bool(index)})
        return targets

    def handshakes(self):
        return {'targets': compact_targets(self.handshake_list())}


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port, client, label):
        super().__init__(('127.0.0.1', port), Handler)
        self.client, self.label = client, label
        self.key = secrets.token_urlsafe(24)
        self.port = self.server_address[1]
        self.cookie = 'kismet_gui_%d' % self.port
        self.url = 'http://127.0.0.1:%d/?k=%s' % (self.port, self.key)

    def server_bind(self):
        # HTTPServer also looks up the host's DNS name, which stalls while Wi-Fi is capturing.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version = 'KismetGUI', ''
    timeout = 30

    def log_message(self, *args):
        pass

    def reply(self, status, body, kind='application/json', headers=()):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', kind + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        # Names and SSIDs come from strangers' radios: nothing inline may ever run.
        self.send_header('Content-Security-Policy', "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "img-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(body)

    def allowed(self):
        """Refuse other sites (DNS rebinding) and other users on this Mac."""
        port = self.server.port
        if self.headers.get('Host') not in ('127.0.0.1:%d' % port, 'localhost:%d' % port):
            return False
        for part in self.headers.get('Cookie', '').split(';'):
            name, _, value = part.strip().partition('=')
            if name == self.server.cookie:
                return hmac.compare_digest(value.encode(), self.server.key.encode())
        return False

    def do_GET(self):
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        if url.path == '/' and 'k' in query and hmac.compare_digest(query['k'].encode(), self.server.key.encode()):
            # Swap the key for a cookie so it does not linger in the address bar.
            self.reply(303, b'', headers=(('Location', '/'), (
                'Set-Cookie', '%s=%s; HttpOnly; SameSite=Strict; Path=/' % (self.server.cookie, self.server.key))))
        elif not self.allowed():
            self.reply(403, b'Open the dashboard with the full link printed in Terminal.', 'text/plain')
        elif url.path in ASSETS:
            name, kind = ASSETS[url.path]
            self.reply(200, (WEB / name).read_bytes(), kind)
        elif url.path.startswith('/api/'):
            self.api(url.path[5:], query)
        else:
            self.reply(404, {'error': 'Not found.'})

    def api(self, name, query):
        client = self.server.client
        try:
            if name == 'state':
                result = {**client.state(), 'label': self.server.label}
            elif name in ('messages', 'channels', 'handshakes'):
                result = getattr(client, name)()
            elif name == 'device':
                result = client.device(query.get('key', ''))
            elif name in ('devices', 'ssids', 'alerts'):
                try:
                    start = max(0, int(query.get('start', 0)))
                    length = min(MAX_ROWS, max(1, int(query.get('length', 50))))
                except ValueError:
                    return self.reply(400, {'error': 'Invalid range.'})
                args = (query.get('q', '')[:120], query.get('sort', 'last'), query.get('dir') != 'asc', start, length)
                result = client.devices(query.get('view', 'all'), *args) if name == 'devices' \
                    else getattr(client, name)(*args)
            else:
                return self.reply(404, {'error': 'Not found.'})
        except NotFound as exc:
            return self.reply(404, {'error': str(exc)})
        except ValueError as exc:
            return self.reply(502, {'error': str(exc)})
        except (AttributeError, TypeError, KeyError):
            return self.reply(502, {'error': 'Kismet sent data this dashboard does not understand.'})
        self.reply(200, result)

    def do_POST(self):
        # The custom header cannot be sent cross-origin without permission we never give.
        if not self.allowed() or self.headers.get('X-Kismet-GUI') != '1':
            self.reply(403, {'error': 'Not allowed.'})
        elif self.path == '/api/stop':
            self.reply(200, {'stopped': True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        elif self.path == '/api/crack':
            self.crack()
        elif self.path == '/api/lock':
            self.lock()
        else:
            self.reply(404, {'error': 'Not found.'})

    def crack(self):
        """Export the chosen network's handshake and open Terminal with the crack command staged."""
        try:
            length = min(4096, int(self.headers.get('Content-Length') or 0))
            key = json.loads(self.rfile.read(length) or b'{}').get('key', '')
        except (ValueError, TypeError):
            return self.reply(400, {'error': 'Bad request.'})
        client = self.server.client
        if not isinstance(client, Live):
            return self.reply(200, {'error': 'Cracking is not available in demo mode.'})
        import launch  # Local actions (write a file, open Terminal) live in the launcher.
        try:
            target = next((t for t in client.handshake_list() if t['key'] == key), None)
            if target is None:
                return self.reply(404, {'error': 'That handshake is no longer available.'})
            captures = Path.home() / 'Library' / 'Application Support' / 'Kismet Terminal' / 'captures'
            captures.mkdir(parents=True, exist_ok=True, mode=0o700)
            pcap = launch.export_handshake(client, target, captures)
            launch.stage_crack(pcap, target['ssid'])
        except (ValueError, OSError) as exc:
            return self.reply(502, {'error': str(exc)})
        self.reply(200, {'opened': True, 'ssid': target['ssid'], 'file': pcap.name})

    def lock(self):
        """Lock a data source to one channel, or resume hopping when the channel is blank."""
        try:
            length = min(4096, int(self.headers.get('Content-Length') or 0))
            data = json.loads(self.rfile.read(length) or b'{}')
        except (ValueError, TypeError):
            return self.reply(400, {'error': 'Bad request.'})
        uuid = str(data.get('uuid', ''))
        channel = str(data.get('channel', '') or '').strip()
        if channel and not re.fullmatch(r'[0-9A-Za-z+\-]{1,16}', channel):
            return self.reply(400, {'error': 'That does not look like a channel.'})
        client = self.server.client
        if isinstance(client, Demo):
            client.lock(channel)
            return self.reply(200, {'locked': bool(channel), 'channel': channel})
        if not re.fullmatch(r'[0-9A-Fa-f\-]{1,64}', uuid):
            return self.reply(400, {'error': 'Unknown data source.'})
        try:
            if uuid not in {s['uuid'] for s in client.sources()}:
                return self.reply(404, {'error': 'That data source is no longer open.'})
            # A single channel locks and stops hopping; hop=true resumes the source's own hop list.
            command = {'channel': channel} if channel else {'hop': True}
            client.call('/datasource/by-uuid/%s/set_channel.cmd' % uuid, {'json': json.dumps(command)})
        except (ValueError, OSError) as exc:
            return self.reply(502, {'error': str(exc)})
        self.reply(200, {'locked': bool(channel), 'channel': channel})


def start_server(port, client, label):
    try:
        return Server(DEFAULT_PORT if port is None else port, client, label)
    except OSError:
        if port is not None:
            raise ValueError('Port %d is already in use. Choose another with --port.' % port) from None
        return Server(0, client, label)


def serve(client, label, port=None, browser=True, hint=''):
    """Run the dashboard until it is stopped from the page or interrupted."""
    with start_server(port, client, label) as server:
        print('Kismet dashboard: ' + server.url)
        print(hint, flush=True)
        if browser:
            webbrowser.open(server.url)
        server.serve_forever()
    print('Dashboard stopped.')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Use simulated devices; no server needed')
    parser.add_argument('--server', default=os.environ.get('KISMET_URL', 'http://localhost:2501'))
    parser.add_argument('--user', default='', help='Kismet username; securely prompts for password')
    parser.add_argument('--port', type=int, help='Local dashboard port (default: %d, or any free port)' % DEFAULT_PORT)
    parser.add_argument('--no-browser', action='store_true', help='Print the link without opening it')
    args = parser.parse_args(argv)
    if args.port is not None and not 0 <= args.port <= 65535:
        parser.error('--port must be between 0 and 65535')
    try:
        if args.demo:
            client, label = Demo(), 'Demo · simulated devices'
        else:
            client, label = kismet_tui.login(args.server, args.user, Live), args.server
        serve(client, label, args.port, not args.no_browser,
              'Keep this window open. Press Ctrl-C here, or use Stop in the dashboard menu, to quit.')
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, EOFError) as exc:
        print('Kismet dashboard: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
