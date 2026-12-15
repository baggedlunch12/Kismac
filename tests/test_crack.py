import contextlib
import io
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

import launch


def ap(key, bssid, name, handshakes=None, pmkid=False):
    row = {'kismet.device.base.type': 'Wi-Fi AP', 'kismet.device.base.key': key,
           'kismet.device.base.macaddr': bssid, 'kismet.device.base.commonname': name}
    if handshakes is not None:
        row['dot11.device.wpa_handshake_list'] = {
            mac: [{'dot11.eapol.message_num': m} for m in msgs] for mac, msgs in handshakes.items()}
    if pmkid:
        row['dot11.device.pmkid_packet'] = {'kismet.packet.ts_sec': 1}
    return row


class CommandTests(unittest.TestCase):
    def test_logging_off_by_default(self):
        with tempfile.TemporaryDirectory() as d:
            command = launch.kismet_command('kismet', 'en0:name=Internal', Path(d), False)
            self.assertIn('--no-logging', command)
            self.assertNotIn('-p', command)
            self.assertFalse((Path(d) / 'captures').exists())

    def test_save_captures_logs_pcapng_to_a_captures_dir(self):
        with tempfile.TemporaryDirectory() as d:
            command = launch.kismet_command('kismet', 'en0:name=Internal', Path(d), True)
            self.assertNotIn('--no-logging', command)
            self.assertIn('pcapng', command[command.index('-T') + 1])
            self.assertEqual(command[command.index('-p') + 1], str(Path(d) / 'captures'))
            self.assertTrue((Path(d) / 'captures').is_dir())


class TargetTests(unittest.TestCase):
    def test_only_aps_with_a_usable_handshake_or_pmkid(self):
        rows = [
            ap('K1', 'AA:BB:CC:DD:EE:01', 'Full', {'11:22:33:44:55:66': [1, 2, 3, 4]}),
            ap('K2', 'AA:BB:CC:DD:EE:02', 'Pair', {'11:22:33:44:55:77': [2, 3]}),
            ap('K3', 'AA:BB:CC:DD:EE:03', 'OnlyM1', {'11:22:33:44:55:88': [1]}),
            ap('K4', 'AA:BB:CC:DD:EE:04', 'Pmkid', pmkid=True),
            ap('K5', 'AA:BB:CC:DD:EE:05', 'Nothing'),
            {'kismet.device.base.type': 'Wi-Fi Client', 'kismet.device.base.key': 'K6',
             'dot11.device.wpa_handshake_list': {'x': [{'dot11.eapol.message_num': 1}]}},
        ]
        targets = launch.handshake_targets(rows)
        self.assertEqual([t['ssid'] for t in targets], ['Full', 'Pair', 'Pmkid'])
        self.assertEqual(targets[0]['clients'], {'11:22:33:44:55:66': [1, 2, 3, 4]})
        self.assertFalse(targets[1]['pmkid'])
        self.assertEqual(targets[2]['clients'], {})
        self.assertTrue(targets[2]['pmkid'])

    def test_duplicate_eapol_messages_are_not_a_pair(self):
        targets = launch.handshake_targets([ap('K', 'AA:BB:CC:DD:EE:01', 'Dup', {'c': [2, 2, 2]})])
        self.assertEqual(targets, [])

    def test_ssid_falls_back_to_bssid(self):
        row = ap('K', 'AA:BB:CC:DD:EE:0F', '', {'c': [1, 2]})
        self.assertEqual(launch.handshake_targets([row])[0]['ssid'], 'AA:BB:CC:DD:EE:0F')


class NameTests(unittest.TestCase):
    def test_safe_name(self):
        self.assertEqual(launch.safe_name('My Net/work: 5G'), 'My_Net_work__5G')
        self.assertEqual(launch.safe_name('..//..'), 'network')
        self.assertEqual(launch.safe_name('ok-name_1.2'), 'ok-name_1.2')


class FakeResponse:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return self.data[:n]


def fake_client(opener_open):
    client = Mock(url='http://127.0.0.1:2501', headers={})
    client.opener.open = opener_open
    return client


class DownloadTests(unittest.TestCase):
    def test_download_returns_bytes(self):
        client = fake_client(Mock(return_value=FakeResponse(b'PCAPDATA')))
        self.assertEqual(launch.download(client, '/x'), b'PCAPDATA')

    def test_login_failure_is_explained(self):
        client = fake_client(Mock(side_effect=urllib.error.HTTPError('', 403, '', {}, io.BytesIO())))
        with self.assertRaisesRegex(ValueError, 'refused this login'):
            launch.download(client, '/x')

    def test_missing_handshake_is_explained(self):
        client = fake_client(Mock(side_effect=urllib.error.HTTPError('', 404, '', {}, io.BytesIO())))
        with self.assertRaisesRegex(ValueError, 'capture it again'):
            launch.download(client, '/x')

    def test_oversize_response_rejected(self):
        client = fake_client(Mock(return_value=FakeResponse(b'x' * 11)))
        with self.assertRaises(ValueError):
            launch.download(client, '/x', limit=10)


class ExportTests(unittest.TestCase):
    def test_handshake_path_uses_the_first_client(self):
        client = fake_client(Mock(return_value=FakeResponse(b'HS')))
        with tempfile.TemporaryDirectory() as d:
            target = {'key': 'K1', 'bssid': '00:0B:86:C2:A4:85', 'ssid': 'home net',
                      'clients': {'00:13:CE:55:98:EF': [1, 2]}, 'pmkid': False}
            out = launch.export_handshake(client, target, Path(d))
            path = client.opener.open.call_args.args[0].full_url
            self.assertEqual(path, 'http://127.0.0.1:2501/phy/phy80211/by-key/K1/'
                                   'device/00:13:CE:55:98:EF/pcap/handshake.pcap')
            self.assertEqual(out.name, 'home_net-000B86C2A485.pcap')
            self.assertEqual(out.read_bytes(), b'HS')

    def test_pmkid_path_when_no_client_handshake(self):
        client = fake_client(Mock(return_value=FakeResponse(b'PMK')))
        with tempfile.TemporaryDirectory() as d:
            target = {'key': 'K9', 'bssid': 'AA:BB:CC:DD:EE:FF', 'ssid': 'x', 'clients': {}, 'pmkid': True}
            launch.export_handshake(client, target, Path(d))
            self.assertTrue(client.opener.open.call_args.args[0].full_url.endswith(
                '/phy/phy80211/by-key/K9/pcap/handshake-pmkid.pcap'))


class StageTests(unittest.TestCase):
    def stage(self, pcap, converter, hashcat, writes_hash):
        def run(cmd, **kw):
            if writes_hash and '-o' in cmd:
                Path(cmd[cmd.index('-o') + 1]).write_text('WPA*02*hash')
            return Mock(returncode=0)
        seen = {}
        with patch.object(launch, 'find_program', side_effect=lambda n: {
                'hcxpcapngtool': converter, 'hashcat': hashcat}.get(n)), \
             patch.object(launch.subprocess, 'run', side_effect=run), \
             patch.object(launch, 'open_terminal', side_effect=lambda *a: seen.update(zip(
                 ('folder', 'ssid', 'filename', 'command', 'hint'), a))):
            launch.stage_crack(pcap, 'TestNet')
        return seen

    def test_good_capture_points_hashcat_at_the_hash_file(self):
        with tempfile.TemporaryDirectory() as d:
            pcap = Path(d) / 'n.pcap'
            pcap.write_bytes(b'x')
            seen = self.stage(pcap, '/bin/hcxpcapngtool', '/bin/hashcat', writes_hash=True)
            self.assertEqual(seen['filename'], 'n.hc22000')
            self.assertTrue(seen['command'].startswith('hashcat -m 22000 n.hc22000'))
            self.assertEqual(seen['hint'], '')

    def test_unusable_capture_keeps_pcap_and_warns(self):
        with tempfile.TemporaryDirectory() as d:
            pcap = Path(d) / 'n.pcap'
            pcap.write_bytes(b'x')
            seen = self.stage(pcap, '/bin/hcxpcapngtool', '/bin/hashcat', writes_hash=False)
            self.assertEqual(seen['filename'], 'n.pcap')
            self.assertIn('no crackable hash', seen['hint'])

    def test_missing_tools_tell_the_user_to_install(self):
        with tempfile.TemporaryDirectory() as d:
            pcap = Path(d) / 'n.pcap'
            pcap.write_bytes(b'x')
            seen = self.stage(pcap, None, None, writes_hash=False)
            self.assertIn('brew install hcxtools hashcat', seen['hint'])
            self.assertIn('brew install hashcat', seen['command'])


class TerminalTests(unittest.TestCase):
    def test_script_shows_command_without_running_it(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(launch.subprocess, 'run') as run:
                launch.open_terminal(Path(d), 'Net', 'n.hc22000', 'hashcat -m 22000 n.hc22000 words', '')
            script = Path(d) / 'crack.command'
            body = script.read_text()
            # The command appears only inside an echo, so opening the window does not crack anything.
            self.assertIn("echo 'Only crack networks you own", body)
            self.assertNotIn('\nhashcat ', body)
            self.assertIn('hashcat -m 22000 n.hc22000 words', body)
            self.assertEqual(oct(script.stat().st_mode)[-3:], '700')
            self.assertEqual(run.call_args.args[0], ['/usr/bin/open', str(script)])

    def test_authorization_reminder_is_always_present(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.object(launch.subprocess, 'run'):
                launch.open_terminal(Path(d), 'N', 'f', 'cmd', 'a hint')
            self.assertIn('authorized to test', (Path(d) / 'crack.command').read_text())


class CrackFlowTests(unittest.TestCase):
    def test_no_running_server_tells_user_to_capture(self):
        with patch.object(launch, 'port_in_use', return_value=False):
            with self.assertRaisesRegex(ValueError, 'Start a capture first'):
                launch.crack(launch.SERVER, 'kismet')

    def test_no_handshakes_yet(self):
        client = Mock()
        client.call.return_value = []
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch.kismet_tui, 'login', return_value=client):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(launch.crack(launch.SERVER, 'kismet'), 0)
            self.assertIn('No handshakes captured yet', out.getvalue())

    def test_pick_exports_and_stages(self):
        client = Mock()
        client.call.return_value = [ap('K1', '00:0B:86:C2:A4:85', 'linksys', {'00:13:CE:55:98:EF': [1, 2]})]
        staged = {}
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch.kismet_tui, 'login', return_value=client), \
             patch.object(launch, 'export_handshake', return_value=Path('/tmp/linksys.pcap')) as export, \
             patch.object(launch, 'stage_crack', side_effect=lambda p, s: staged.update(pcap=p, ssid=s)), \
             patch('builtins.input', return_value='1'), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launch.crack(launch.SERVER, 'kismet'), 0)
        self.assertEqual(export.call_args.args[1]['ssid'], 'linksys')
        self.assertEqual(staged['ssid'], 'linksys')

    def test_blank_choice_cancels(self):
        client = Mock()
        client.call.return_value = [ap('K1', '00:0B:86:C2:A4:85', 'linksys', {'c': [1, 2]})]
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch.kismet_tui, 'login', return_value=client), \
             patch.object(launch, 'export_handshake') as export, \
             patch('builtins.input', return_value=''), \
             contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(launch.crack(launch.SERVER, 'kismet'), 0)
        export.assert_not_called()

    def test_bad_choice_is_rejected(self):
        client = Mock()
        client.call.return_value = [ap('K1', '00:0B:86:C2:A4:85', 'linksys', {'c': [1, 2]})]
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch.kismet_tui, 'login', return_value=client), \
             patch('builtins.input', return_value='5'), \
             contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, 'one of the numbers'):
                launch.crack(launch.SERVER, 'kismet')


if __name__ == '__main__':
    unittest.main()
