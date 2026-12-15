#!/usr/bin/env python3
"""A dependency-free, read-only Kismet terminal client for macOS."""
import argparse
import base64
import curses
import getpass
import json
import math
import os
import queue
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import keychain

BASE = 'kismet.device.base.'
FIELDS = [BASE + x for x in ('key', 'commonname', 'macaddr', 'phyname',
          'channel', 'frequency', 'manuf', 'type', 'last_time', 'packets.total')]
FIELDS += [BASE + 'signal/kismet.common.signal.last_signal']
SORTS = [('Recent', BASE + 'last_time'),
         ('Signal', BASE + 'signal/kismet.common.signal.last_signal'),
         ('Packets', BASE + 'packets.total'), ('Name', BASE + 'commonname')]
PAGE_SIZE = 50


def clean(value):
    return ''.join(c if c.isprintable() else ' ' for c in str(value))


def cell(value, width, right=False):
    """Clip and pad by terminal cells, including wide and combining characters."""
    text = clean(value)
    def size(char):
        return 0 if unicodedata.combining(char) else (2 if unicodedata.east_asian_width(char) in ('W', 'F') else 1)
    truncated = sum(size(char) for char in text) > width
    budget = width - 1 if truncated else width
    out, used = '', 0
    for char in text:
        count = size(char)
        if used + count > budget:
            break
        out += char
        used += count
    if truncated:
        out += '…'
        used += 1
    padding = ' ' * (width - used)
    return padding + out if right else out + padding


def table_columns(width):
    columns = [('NAME / SSID', 8, False), ('MAC', 17, False),
               ('dBm', 6, True), ('CH', 3, True),
               ('PACKETS', 7, True), ('SEEN', 4, True)]
    if width >= 100:
        columns.append(('BAND', 9, False))
    if width >= 124:
        columns.append(('MANUFACTURER', 18, False))
    spare = width - (sum(c[1] for c in columns) + 3 * len(columns) + 1)
    columns[0] = (columns[0][0], columns[0][1] + spare, False)
    return columns


def table_line(values, columns):
    return '│' + '│'.join(' ' + cell(value, width, right) + ' '
                          for value, (_, width, right) in zip(values, columns)) + '│'


def table_border(columns, left, joint, right):
    return left + joint.join('─' * (width + 2) for _, width, _ in columns) + right


def field(row, name, default='—'):
    value = row.get(BASE + name, default)
    return default if value is None or value == '' else value


def signal(row):
    value = row.get('kismet.common.signal.last_signal')
    if value is None:
        value = row.get(BASE + 'signal', {}).get('kismet.common.signal.last_signal')
    return value if isinstance(value, (float, int)) and value < 0 else None


def band(row):
    """Use observed frequency in kHz; channel numbers overlap across bands."""
    try:
        mhz = float(field(row, 'frequency', 0)) / 1000
    except (TypeError, ValueError):
        return 'Unknown'
    if not math.isfinite(mhz) or mhz <= 0:
        return 'Unknown'
    if 2400 <= mhz <= 2500:
        return '2.4 GHz'
    if 4900 <= mhz < 5925:
        return '5 GHz'
    if 5925 <= mhz <= 7125:
        return '6 GHz'
    return 'Other'


def age(row):
    try:
        seconds = max(0, int(time.time() - float(field(row, 'last_time', 0))))
        return str(seconds) + 's' if seconds < 60 else str(seconds // 60) + 'm'
    except (TypeError, ValueError):
        return '—'


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, url, token='', user='', password=''):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValueError('Server must be an http:// or https:// URL.')
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError('Use a server URL without credentials, query, or fragment.')
        self.url = url.rstrip('/')
        self.headers = {'Content-Type': 'application/x-www-form-urlencoded'}
        if token:
            if any(c in token for c in '\r\n;'):
                raise ValueError('Invalid API token.')
            self.headers['Cookie'] = 'KISMET=' + token
        elif user:
            auth = base64.b64encode((user + ':' + password).encode()).decode()
            self.headers['Authorization'] = 'Basic ' + auth
        self.opener = urllib.request.build_opener(NoRedirect)

    def fetch(self, page, query, sort):
        payload = {'fields': FIELDS, 'colmap': {'0': [SORTS[sort][1]]}, 'datatable': True}
        # Kismet's 'asc' puts the largest first, so everything but Name asks for 'asc'.
        form = {'json': json.dumps(payload), 'start': page * PAGE_SIZE,
                'length': PAGE_SIZE, 'draw': 1, 'search[value]': query,
                'order[0][column]': 0, 'order[0][dir]': 'desc' if sort == 3 else 'asc'}
        request = urllib.request.Request(self.url + '/devices/views/all/devices.json',
                                         urllib.parse.urlencode(form).encode(), self.headers)
        try:
            with self.opener.open(request, timeout=6) as response:
                raw = response.read(4_000_001)
            if len(raw) > 4_000_000:
                raise ValueError('Server response too large.')
            result = json.loads(raw)
            if not isinstance(result, dict) or not isinstance(result.get('data'), list):
                raise ValueError('Unexpected device response; check Kismet version and URL.')
            rows = result['data']
            if len(rows) > PAGE_SIZE or not all(isinstance(row, dict) for row in rows):
                raise ValueError('Server returned an invalid device page.')
            return rows, max(0, int(result['recordsFiltered']))
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code in (401, 403):
                raise ValueError('Authentication failed. Check your API token or login.') from None
            raise ValueError('Kismet returned HTTP %d. Check server URL and setup.' % exc.code) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ValueError('Cannot reach Kismet. Retrying; check server and connection.') from None


class Demo:
    def fetch(self, page, query, sort):
        rows = []
        names = ['Studio Wi-Fi', 'Workshop', 'Guest Network', 'Living Room', 'Sensor', 'Tablet']
        for i in range(126):
            row = {BASE + 'key': str(i), BASE + 'commonname': names[i % 6] + ' %02d' % i,
                   BASE + 'macaddr': '02:00:00:00:%02X:%02X' % (i // 256, i % 256),
                   BASE + 'phyname': 'IEEE802.11' if i % 5 else 'Bluetooth',
                   BASE + 'channel': str([1, 6, 11, 36, 44, 5][i % 6]) if i % 5 else '—',
                   BASE + 'frequency': [2412000, 2437000, 2462000, 5180000, 5220000, 5975000][i % 6] if i % 5 else 2402000,
                   BASE + 'manuf': 'Example devices', BASE + 'type': 'AP' if i % 3 else 'Client',
                   BASE + 'last_time': time.time() - i * 2,
                   BASE + 'packets.total': 300 + i * 81 + int(time.monotonic()) % 100,
                   'kismet.common.signal.last_signal': -35 - i % 49 + int(3 * math.sin(time.monotonic() + i))}
            if query.casefold() in ' '.join(map(str, row.values())).casefold():
                rows.append(row)
        key = SORTS[sort][1].split('/')[-1]
        rows.sort(key=lambda row: row.get(key, 0), reverse=sort != 3)
        return rows[page * PAGE_SIZE:(page + 1) * PAGE_SIZE], len(rows)


class Worker:
    """Only the worker touches the network; results carry their request identity."""
    def __init__(self, client):
        self.client = client
        self.requests = queue.Queue(maxsize=1)
        self.results = queue.Queue()
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            request = self.requests.get()
            try:
                result = self.client.fetch(*request)
                self.results.put((request, result, None))
            except Exception as exc:
                message = str(exc) if isinstance(exc, ValueError) else 'Unable to read device data; retrying.'
                self.results.put((request, None, message))


def run(screen, client, label, interval):
    try:
        curses.curs_set(0)
    except curses.error:
        pass
    screen.timeout(100)
    accent = curses.A_BOLD
    if curses.has_colors():
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        accent |= curses.color_pair(1)
    worker = Worker(client)
    rows, total = [], 0
    page = sort = selected = offset = 0
    query = draft = ''
    searching = details = paused = busy = False
    status, last_good = 'Connecting…', 0
    next_fetch = 0.0
    loaded_request = None
    while True:
        request = (page, query, sort)
        try:
            identity, result, error = worker.results.get_nowait()
            busy = False
            if identity == request:
                if error:
                    status = error
                else:
                    old_key = field(rows[selected], 'key') if rows and selected < len(rows) else None
                    rows, total = result
                    loaded_request = identity
                    selected = next((i for i, row in enumerate(rows) if field(row, 'key') == old_key), 0)
                    last_good = time.time()
                    status = 'Demo data' if isinstance(client, Demo) else 'Connected'
                    if page and page * PAGE_SIZE >= total:
                        page = max(0, (total - 1) // PAGE_SIZE)
                        next_fetch = 0
                if next_fetch != 0:
                    next_fetch = time.monotonic() + interval
        except queue.Empty:
            pass
        request = (page, query, sort)
        if not paused and not busy and time.monotonic() >= next_fetch:
            worker.requests.put_nowait(request)
            busy = True
            next_fetch = time.monotonic() + interval
        screen.erase()
        height, width = screen.getmaxyx()

        def put(y, text, attr=0):
            if 0 <= y < height:
                try:
                    screen.addnstr(y, 1, clean(text), max(0, width - 2), attr)
                except curses.error:
                    pass

        put(0, 'KISMET / TERMINAL     ' + label, accent)
        updated = ' | updated %ds ago' % (time.time() - last_good) if last_good else ''
        put(1, ('PAUSED | ' if paused else '') + status + updated)
        put(3, '%d matching devices   Page %d/%d   Sort: %s   Filter: %s' %
            (total, page + 1, max(1, math.ceil(total / PAGE_SIZE)), SORTS[sort][0], query or 'all'), accent)
        if height < 16 or width < 65:
            put(5, 'Enlarge terminal to at least 65 columns × 16 rows.')
        elif details and rows:
            row = rows[min(selected, len(rows) - 1)]
            put(5, clean(field(row, 'commonname')), accent)
            items = [('MAC', field(row, 'macaddr')), ('Band', band(row)), ('Protocol', field(row, 'phyname')),
                     ('Type', field(row, 'type')), ('Manufacturer', field(row, 'manuf')),
                     ('Channel', field(row, 'channel')), ('Signal', str(signal(row)) + ' dBm' if signal(row) else 'Unknown'),
                     ('Packets', field(row, 'packets.total')), ('Last seen', age(row)), ('Device key', field(row, 'key'))]
            for y, (name, value) in enumerate(items, 7):
                if y < height - 3:
                    put(y, '%-15s %s' % (name, value))
        else:
            columns = table_columns(width - 2)
            put(5, table_border(columns, '┌', '┬', '┐'), accent)
            put(6, table_line([c[0] for c in columns], columns), accent)
            put(7, table_border(columns, '├', '┼', '┤'), accent)
            capacity = max(1, height - 13)
            offset = max(0, min(offset, selected))
            if selected >= offset + capacity:
                offset = selected - capacity + 1
            visible = rows[offset:offset + capacity]
            for index in range(capacity):
                values = [''] * len(columns)
                if index < len(visible):
                    row = visible[index]
                    sig = signal(row)
                    values = [field(row, 'commonname'), field(row, 'macaddr'),
                              sig if sig is not None else '—', field(row, 'channel'),
                              field(row, 'packets.total', 0), age(row),
                              band(row), field(row, 'manuf')]
                attr = curses.A_REVERSE if index < len(visible) and index + offset == selected else 0
                put(index + 8, table_line(values, columns), attr)
            put(8 + capacity, table_border(columns, '└', '┴', '┘'), accent)
            if not rows:
                put(height - 4, 'Loading…' if busy else 'No devices match. Press / to change the filter.')
        if loaded_request != request and rows:
            put(height - 4, 'Loading requested view; displaying previous results.', curses.A_DIM)
        put(height - 3, 'Search: ' + draft + '▏' if searching else '↑↓ / j k select   Enter details   / search   s sort   [ ] page')
        put(height - 2, 'Enter apply · Esc cancel' if searching else 'Space pause   r refresh   Esc back / clear filter   q quit', accent)
        screen.refresh()
        try:
            key = screen.get_wch()
        except curses.error:
            continue
        if searching:
            if key in ('\n', '\r', curses.KEY_ENTER):
                query, searching, page, next_fetch = draft, False, 0, 0
            elif key == '\x1b':
                searching = False
            elif key in (curses.KEY_BACKSPACE, '\x7f', '\b'):
                draft = draft[:-1]
            elif isinstance(key, str) and key.isprintable() and len(draft) < 120:
                draft += key
            continue
        if key in ('q', 'Q'):
            return
        if key in (curses.KEY_DOWN, 'j'):
            selected = min(max(0, len(rows) - 1), selected + 1)
        elif key in (curses.KEY_UP, 'k'):
            selected = max(0, selected - 1)
        elif key in ('\n', '\r', curses.KEY_ENTER):
            details = not details
        elif key == '/':
            searching, draft = True, query
        elif key == 's':
            sort, page, next_fetch = (sort + 1) % len(SORTS), 0, 0
        elif key == ']' and (page + 1) * PAGE_SIZE < total:
            page, selected, offset, next_fetch = page + 1, 0, 0, 0
        elif key == '[' and page:
            page, selected, offset, next_fetch = page - 1, 0, 0, 0
        elif key == ' ':
            paused = not paused
            next_fetch = 0
        elif key == 'r':
            paused, next_fetch = False, 0
        elif key == '\x1b':
            if details:
                details = False
            else:
                query, page, next_fetch = '', 0, 0


def login(server, user, factory=None):
    """Build a client from the environment, Keychain, or a hidden prompt."""
    token = os.environ.get('KISMET_API_KEY', '')
    password = ''
    if user and not token:
        try:
            password = keychain.credential(server, user)
        except (OSError, ValueError):
            print('Saved password unavailable; enter your Kismet password.')
            password = None
        if password is None:
            password = getpass.getpass('Kismet password: ')
    if not token and not user:
        token = getpass.getpass('Kismet API token: ')
    return (factory or Client)(server, token, user, password)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--demo', action='store_true', help='Use simulated devices; no server needed')
    parser.add_argument('--server', default=os.environ.get('KISMET_URL', 'http://localhost:2501'))
    parser.add_argument('--user', default='', help='Kismet username; securely prompts for password')
    parser.add_argument('--interval', type=float, default=2, help='Refresh interval in seconds (minimum 1)')
    args = parser.parse_args(argv)
    if not math.isfinite(args.interval) or args.interval < 1:
        parser.error('--interval must be a finite number of at least 1 second')
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        parser.error('Run this app in an interactive terminal, such as Terminal or iTerm2.')
    try:
        if args.demo:
            client, label = Demo(), 'DEMO · simulated devices'
        else:
            client = login(args.server, args.user)
            label = args.server
        curses.wrapper(run, client, label, args.interval)
    except KeyboardInterrupt:
        pass
    except (ValueError, curses.error) as exc:
        print('Kismet TUI: ' + str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
