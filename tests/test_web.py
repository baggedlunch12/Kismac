import json
from pathlib import Path
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

import kismet_web as web

B = web.BASE


class LiveTests(unittest.TestCase):
    def setUp(self):
        self.client = web.Live('http://localhost:2501', 'token')

    def test_history_is_rotated_to_oldest_first(self):
        history = web.series({web.RRD + 'last_time': 120 + 2, web.RRD + 'minute_vec': list(range(60))})
        self.assertEqual(history['minute'][-1], 2)
        self.assertEqual(history['minute'][0], 3)
        self.assertEqual(web.series(0), {})

    def test_running_count_has_no_false_drops(self):
        self.assertEqual(web.level({'minute': [0, 0, 5, 0, 7]}), {'minute': [0, 0, 5, 5, 7]})

    def test_largest_first_uses_kismets_inverted_direction(self):
        with patch.object(self.client, 'call', return_value={'data': [], 'last_row': 0}) as call:
            self.client.devices('all', 'cafe', 'signal', True, 0, 50)
        form = call.call_args.args[1]
        self.assertEqual((form['sort_dir'], form['sort'], form['search']), ('asc', web.SIGNAL, 'cafe'))

    def test_window_spanning_two_pages(self):
        def call(path, form):
            first = form['page'] * form['length']
            return {'data': [{'key': str(i)} for i in range(first, min(first + form['length'], 450))], 'last_row': 450}
        with patch.object(self.client, 'call', side_effect=call):
            page = self.client.devices('all', '', 'last', True, 190, 30)
            beyond = self.client.devices('all', '', 'last', True, 900, 30)
        self.assertEqual([r['key'] for r in page['rows']], [str(i) for i in range(190, 220)])
        self.assertEqual((page['total'], beyond['rows']), (450, []))

    def test_missing_values_are_not_shown_as_readings(self):
        row = web.Live.device_row({'key': 'A_1', 'signal': 0, 'crypt': 0, 'manuf': None})
        self.assertEqual((row['signal'], row['crypt'], row['manuf'], row['activity']), (None, '', '', []))

    def test_unsafe_names_are_refused(self):
        for attempt in (lambda: self.client.devices('../x', '', 'last', True, 0, 1), lambda: self.client.device('../x')):
            with patch.object(self.client, 'call') as call, self.assertRaises(web.NotFound):
                attempt()
            call.assert_not_called()

    def test_handshake_list_requests_the_right_fields_and_compacts(self):
        row = {'kismet.device.base.type': 'Wi-Fi AP', 'kismet.device.base.key': 'K1',
               'kismet.device.base.macaddr': '00:0B:86:C2:A4:85', 'kismet.device.base.commonname': 'linksys',
               'dot11.device.wpa_handshake_list': {'00:13:CE:55:98:EF': [
                   {'dot11.eapol.message_num': 1}, {'dot11.eapol.message_num': 2}]}}
        with patch.object(self.client, 'call', return_value=[row]) as call:
            self.assertEqual(self.client.handshakes(), {'targets': {
                'K1': {'ssid': 'linksys', 'kind': 'handshake', 'clients': 1}}})
        fields = json.loads(call.call_args.args[1]['json'])['fields']
        self.assertIn('dot11.device/dot11.device.wpa_handshake_list', fields)

    def test_compact_targets_marks_pmkid(self):
        targets = [{'key': 'K', 'ssid': 'n', 'clients': {}, 'pmkid': True}]
        self.assertEqual(web.compact_targets(targets), {'K': {'ssid': 'n', 'kind': 'pmkid', 'clients': 0}})


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.server = web.start_server(0, web.Demo(), 'Demo')
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.cookie = {'Cookie': '%s=%s' % (self.server.cookie, self.server.key)}

    def fetch(self, path, headers=None, method='GET', data=None):
        request = urllib.request.Request('http://127.0.0.1:%d%s' % (self.server.port, path),
                                         data=data, headers=headers or {}, method=method)
        try:
            with urllib.request.build_opener(web.kismet_tui.NoRedirect).open(request, timeout=5) as response:
                return response.status, response.read(), response.headers
        except urllib.error.HTTPError as exc:
            with exc:
                return exc.code, exc.read(), exc.headers

    def test_access_needs_the_private_link(self):
        self.assertEqual(self.fetch('/api/state')[0], 403)
        self.assertEqual(self.fetch('/?k=wrong')[0], 403)
        status, _, headers = self.fetch('/?k=' + self.server.key)
        self.assertEqual((status, headers['Location']), (303, '/'))
        self.assertIn('HttpOnly; SameSite=Strict', headers['Set-Cookie'])
        self.assertEqual(self.fetch('/api/state', self.cookie)[0], 200)

    def test_other_hostnames_are_refused(self):
        self.assertEqual(self.fetch('/api/state', {**self.cookie, 'Host': 'evil.example'})[0], 403)

    def test_only_dashboard_files_are_served(self):
        for path in web.ASSETS:
            self.assertEqual(self.fetch(path, self.cookie)[0], 200)
        self.assertIn("script-src 'self'", self.fetch('/', self.cookie)[2]['Content-Security-Policy'])
        self.assertEqual(self.fetch('/../keychain.py', self.cookie)[0], 404)

    def test_every_panel_has_data(self):
        for name in ('state', 'devices', 'ssids', 'alerts', 'messages', 'channels', 'device?key=DE_1'):
            status, body, _ = self.fetch('/api/' + name, self.cookie)
            self.assertEqual(status, 200, name)
            self.assertTrue(json.loads(body))
        self.assertEqual(self.fetch('/api/devices?start=x', self.cookie)[0], 400)
        self.assertEqual(self.fetch('/api/device?key=DE_FFFF', self.cookie)[0], 404)

    def test_kismet_outage_is_reported(self):
        with patch.object(self.server.client, 'state', side_effect=ValueError('Cannot reach Kismet.')):
            status, body, _ = self.fetch('/api/state', self.cookie)
        self.assertEqual((status, json.loads(body)['error']), (502, 'Cannot reach Kismet.'))

    def test_stop_needs_the_dashboard_header(self):
        self.assertEqual(self.fetch('/api/stop', self.cookie, 'POST')[0], 403)

    def test_handshakes_endpoint_lists_demo_targets(self):
        status, body, _ = self.fetch('/api/handshakes', self.cookie)
        targets = json.loads(body)['targets']
        self.assertEqual(status, 200)
        kinds = {t['kind'] for t in targets.values()}
        self.assertEqual(kinds, {'handshake', 'pmkid'})

    def test_crack_needs_the_dashboard_header(self):
        body = json.dumps({'key': 'DE_1'}).encode()
        self.assertEqual(self.fetch('/api/crack', self.cookie, 'POST', body)[0], 403)

    def test_crack_is_refused_in_demo_mode(self):
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        status, body, _ = self.fetch('/api/crack', headers, 'POST', json.dumps({'key': 'DE_1'}).encode())
        self.assertEqual((status, json.loads(body)['error']), (200, 'Cracking is not available in demo mode.'))

    def test_crack_exports_and_opens_terminal_for_a_live_server(self):
        import launch
        from pathlib import Path as P
        live = web.Live('http://localhost:2501', 'token')
        target = {'key': 'K1', 'bssid': '00:0B:86:C2:A4:85', 'ssid': 'linksys',
                  'clients': {'00:13:CE:55:98:EF': [1, 2]}, 'pmkid': False}
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        with patch.object(self.server, 'client', live), \
             patch.object(live, 'handshake_list', return_value=[target]), \
             patch.object(launch, 'export_handshake', return_value=P('/tmp/linksys-000B86C2A485.pcap')) as export, \
             patch.object(launch, 'stage_crack') as stage:
            status, body, _ = self.fetch('/api/crack', headers, 'POST', json.dumps({'key': 'K1'}).encode())
        self.assertEqual((status, json.loads(body)), (200, {'opened': True, 'ssid': 'linksys',
                                                            'file': 'linksys-000B86C2A485.pcap'}))
        self.assertEqual(export.call_args.args[1], target)
        stage.assert_called_once()

    def test_crack_reports_an_unknown_key(self):
        live = web.Live('http://localhost:2501', 'token')
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        with patch.object(self.server, 'client', live), \
             patch.object(live, 'handshake_list', return_value=[]):
            status, body, _ = self.fetch('/api/crack', headers, 'POST', json.dumps({'key': 'nope'}).encode())
        self.assertEqual(status, 404)
        self.assertIn('no longer available', json.loads(body)['error'])

    def test_lock_needs_the_dashboard_header(self):
        body = json.dumps({'uuid': 'demo', 'channel': '6'}).encode()
        self.assertEqual(self.fetch('/api/lock', self.cookie, 'POST', body)[0], 403)

    def test_lock_rejects_a_bad_channel(self):
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        status, _, _ = self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': 'demo', 'channel': 'no!'}).encode())
        self.assertEqual(status, 400)

    def test_lock_sets_and_clears_the_demo_channel(self):
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        status, body, _ = self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': 'demo', 'channel': '6'}).encode())
        self.assertEqual((status, json.loads(body)), (200, {'locked': True, 'channel': '6'}))
        self.assertEqual((self.server.client.source['hopping'], self.server.client.source['channel']), (False, '6'))
        self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': 'demo', 'channel': ''}).encode())
        self.assertTrue(self.server.client.source['hopping'])

    def test_lock_sends_set_channel_to_kismet(self):
        live = web.Live('http://localhost:2501', 'token')
        uuid = 'ABCDEF01-2345-6789-ABCD-EF0123456789'
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        with patch.object(self.server, 'client', live), \
             patch.object(live, 'sources', return_value=[{'uuid': uuid, 'name': 'wlan'}]), \
             patch.object(live, 'call', return_value={}) as call:
            status, body, _ = self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': uuid, 'channel': '36'}).encode())
        self.assertEqual((status, json.loads(body)), (200, {'locked': True, 'channel': '36'}))
        self.assertEqual(call.call_args.args[0], '/datasource/by-uuid/%s/set_channel.cmd' % uuid)
        self.assertEqual(json.loads(call.call_args.args[1]['json']), {'channel': '36'})

    def test_lock_resumes_hopping_with_no_channel(self):
        live = web.Live('http://localhost:2501', 'token')
        uuid = 'ABCDEF01-2345-6789-ABCD-EF0123456789'
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        with patch.object(self.server, 'client', live), \
             patch.object(live, 'sources', return_value=[{'uuid': uuid, 'name': 'wlan'}]), \
             patch.object(live, 'call', return_value={}) as call:
            self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': uuid, 'channel': ''}).encode())
        self.assertEqual(json.loads(call.call_args.args[1]['json']), {'hop': True})

    def test_lock_reports_an_unknown_source(self):
        live = web.Live('http://localhost:2501', 'token')
        headers = {**self.cookie, 'X-Kismet-GUI': '1', 'Content-Type': 'application/json'}
        uuid = 'ABCDEF01-2345-6789-ABCD-EF0123456789'
        with patch.object(self.server, 'client', live), \
             patch.object(live, 'sources', return_value=[]):
            status, body, _ = self.fetch('/api/lock', headers, 'POST', json.dumps({'uuid': uuid, 'channel': '6'}).encode())
        self.assertEqual(status, 404)

    def test_busy_port(self):
        with self.assertRaisesRegex(ValueError, 'already in use'):
            web.start_server(self.server.port, web.Demo(), 'Demo')

    def test_page_never_builds_html_from_text(self):
        script = (Path(web.WEB) / 'app.js').read_text().split('\n', 3)[3]
        for unsafe in ('innerHTML', 'insertAdjacentHTML', 'document.write'):
            self.assertNotIn(unsafe, script)


if __name__ == '__main__':
    unittest.main()
