import io
import json
import unittest
import urllib.error
import urllib.parse
from unittest.mock import Mock

from kismet_tui import BASE, Client, Demo, PAGE_SIZE, band, clean, signal


class ClientTests(unittest.TestCase):
    def test_band_uses_frequency_not_ambiguous_channel(self):
        for khz, expected in ((2412000, '2.4 GHz'), (2484000, '2.4 GHz'),
                              (5180000, '5 GHz'), (5765000, '5 GHz'),
                              (5935000, '6 GHz'), (5975000, '6 GHz'),
                              (7115000, '6 GHz'), (915000, 'Other'),
                              (0, 'Unknown'), (None, 'Unknown'),
                              ('bad', 'Unknown'), (float('nan'), 'Unknown')):
            with self.subTest(khz=khz):
                self.assertEqual(band({BASE + 'frequency': khz, BASE + 'channel': '1'}), expected)
        self.assertEqual(band({BASE + 'channel': '153'}), 'Unknown')

    def test_request_and_cookie(self):
        client = Client('http://localhost:2501', token='test-token')
        client.opener.open = Mock(return_value=io.BytesIO(json.dumps({
            'data': [{BASE + 'commonname': 'Studio'}], 'recordsFiltered': 81
        }).encode()))
        rows, total = client.fetch(1, 'Studio & guest', 1)
        request = client.opener.open.call_args.args[0]
        form = urllib.parse.parse_qs(request.data.decode())
        self.assertEqual(form['start'], ['50'])
        self.assertEqual(form['length'], ['50'])
        self.assertEqual(form['search[value]'], ['Studio & guest'])
        self.assertTrue(json.loads(form['json'][0])['datatable'])
        self.assertEqual(json.loads(form['json'][0])['colmap'], {
            '0': [BASE + 'signal/kismet.common.signal.last_signal']})
        self.assertEqual(request.get_header('Cookie'), 'KISMET=test-token')
        self.assertNotIn('test-token', request.full_url)
        self.assertEqual(total, 81)
        self.assertEqual(len(rows), 1)

    def test_sort_directions_match_kismet(self):
        # In Kismet 'asc' is largest first: newest, strongest and busiest on top, names A to Z.
        for sort, direction in enumerate(('asc', 'asc', 'asc', 'desc')):
            client = Client('http://localhost:2501')
            client.opener.open = Mock(return_value=io.BytesIO(b'{"data": [], "recordsFiltered": 0}'))
            client.fetch(0, '', sort)
            form = urllib.parse.parse_qs(client.opener.open.call_args.args[0].data.decode())
            self.assertEqual(form['order[0][dir]'], [direction])

    def test_bad_auth_has_useful_error(self):
        client = Client('http://localhost:2501')
        client.opener.open = Mock(side_effect=urllib.error.HTTPError('', 401, '', {}, io.BytesIO()))
        with self.assertRaisesRegex(ValueError, 'Authentication failed'):
            client.fetch(0, '', 0)

    def test_bad_response_rejected(self):
        for response in ([], {'data': 'bad'}, {'data': [1], 'recordsFiltered': 1}):
            client = Client('http://localhost:2501')
            client.opener.open = Mock(return_value=io.BytesIO(json.dumps(response).encode()))
            with self.assertRaises(ValueError):
                client.fetch(0, '', 0)

    def test_url_credentials_rejected(self):
        with self.assertRaises(ValueError):
            Client('http://user:password@localhost:2501')

    def test_demo_pagination_and_filter(self):
        demo = Demo()
        first, total = demo.fetch(0, '', 3)
        second, _ = demo.fetch(1, '', 3)
        self.assertEqual(total, 126)
        self.assertEqual(len(first), PAGE_SIZE)
        self.assertFalse({row[BASE + 'key'] for row in first} &
                         {row[BASE + 'key'] for row in second})
        filtered, count = demo.fetch(0, 'studio', 0)
        self.assertEqual(count, 21)
        self.assertTrue(all('Studio' in row[BASE + 'commonname'] for row in filtered))
        self.assertEqual(demo.fetch(0, 'no-such-device', 0), ([], 0))

    def test_signal_and_terminal_text(self):
        self.assertEqual(signal({'kismet.common.signal.last_signal': -47}), -47)
        self.assertEqual(signal({BASE + 'signal': {'kismet.common.signal.last_signal': -61}}), -61)
        self.assertIsNone(signal({'kismet.common.signal.last_signal': 0}))
        self.assertIsNone(signal({}))
        self.assertNotIn('\x1b', clean('evil\x1b[2J'))


if __name__ == '__main__':
    unittest.main()
