import contextlib
from pathlib import Path
import io
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import launch
import urllib.error


class LauncherTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(launch, 'remember_wifi', return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    PORTS = 'Hardware Port: Ethernet\nDevice: en4\n\nHardware Port: Wi-Fi\nDevice: en0\n\n'

    def choose(self, bundled=None, usable=('en0',), plugged=(), ports=PORTS):
        """bundled: what Kismet's own USB drivers list, or None when it has none."""
        listings = {launch.USB_HELPER: bundled, launch.MAC_HELPER: usable}
        output = io.StringIO()
        with patch.object(launch, 'network_command', return_value=ports), \
             patch.object(launch, 'capture_interfaces', side_effect=listings.get), \
             patch.object(launch, 'find_program', return_value=None if bundled is None else '/test/helper'), \
             patch.object(launch, 'plugged_in_adapters', return_value=list(plugged)), \
             contextlib.redirect_stdout(output):
            return launch.auto_source(), output.getvalue()

    def test_kismet_usb_driver_is_preferred(self):
        source, message = self.choose(['mt76x2-0'], ['en0', 'en7'])
        self.assertEqual(source, 'mt76x2-0:type=usbwifi,name=USB')
        self.assertIn('stays connected', message)

    def test_kismet_usb_driver_works_without_internal_wifi(self):
        source, _ = self.choose(['mt7921-0'], [], ports='Hardware Port: Ethernet\nDevice: en4\n')
        self.assertEqual(source, 'mt7921-0:type=usbwifi,name=USB')

    def test_adapter_with_macos_driver_is_used_next(self):
        for bundled in (None, []):
            self.assertEqual(self.choose(bundled, ['en0', 'en7'])[0], 'en7:name=USB')

    def test_internal_is_used_without_usb_adapter(self):
        for bundled, usable in ((None, ['en0']), ([], ['en0']), (None, None)):
            source, message = self.choose(bundled, usable)
            self.assertEqual(source, 'en0:name=Internal')
            self.assertIn('No USB Wi-Fi adapter', message)

    def test_skipped_adapter_is_explained(self):
        source, message = self.choose(None, plugged=['AWUS036ACM'])
        self.assertEqual(source, 'en0:name=Internal')
        self.assertRegex(message, 'AWUS036ACM.*2026-10-R1')
        source, message = self.choose([], plugged=['AWUS036ACM'])
        self.assertEqual(source, 'en0:name=Internal')
        self.assertRegex(message, 'AWUS036ACM.*cannot capture')

    def test_unknown_internal_wifi_is_an_error(self):
        with self.assertRaisesRegex(ValueError, 'Specify --source'):
            self.choose(ports='Hardware Port: Ethernet\nDevice: en4\n')

    def test_capture_helper_listing_is_parsed(self):
        for output, expected in (
                ('osxcorewlanwifi supported data sources:\n    en0 (osxcorewlan)\n    en7 (osxcorewlan)\n', ['en0', 'en7']),
                ('usbwifi supported data sources:\n    mt76x2-0 (MediaTek MT7612U)\n', ['mt76x2-0']),
                ('usbwifi supported data sources:\n    mt7921-0:flag=1 (MT7921AU) [usb:1]\n    rtw8814a-0\n', ['mt7921-0', 'rtw8814a-0']),
                ('usbwifi - No supported data sources found...\n', []),
                ('unknown option', None)):
            with self.subTest(output=output), \
                 patch.object(launch, 'find_program', return_value='/test/helper'), \
                 patch.object(launch.subprocess, 'run', return_value=Mock(stdout='', stderr=output)):
                self.assertEqual(launch.capture_interfaces('helper'), expected)

    def test_missing_capture_helper(self):
        with patch.object(launch, 'find_program', return_value=None):
            self.assertIsNone(launch.capture_interfaces('helper'))

    def test_usb_inventory_problems_never_stop_the_launch(self):
        for output in (b'', b'not a plist', launch.plistlib.dumps({'unexpected': 'format'})):
            with self.subTest(output=output), \
                 patch.object(launch.subprocess, 'run', return_value=Mock(stdout=output)):
                self.assertEqual(launch.plugged_in_adapters(), [])

    def test_usb_adapter_detection_includes_nested_chipset_names(self):
        tree = [{'IORegistryEntryChildren': [{'USB Product Name': 'AWUS036ACM'},
                {'USB Product Name': '802.11ac WLAN Adapter'}, {'USB Product Name': 'Keyboard'}]}]
        self.assertEqual(launch.usb_wifi_candidates(tree), ['AWUS036ACM', '802.11ac WLAN Adapter'])

    def test_readiness_uses_installed_kismet_endpoint(self):
        response = io.BytesIO(b'Login configured in user config\n')
        response.status = 200
        opener = Mock()
        opener.open.return_value = response
        with patch.object(launch.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(launch.setup_status(), 200)
        self.assertEqual(opener.open.call_args.args[0],
                         'http://127.0.0.1:2501/session/check_setup_ok')

    def test_unconfigured_login_counts_as_ready(self):
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch, 'setup_status', return_value=500), \
             patch.object(launch.subprocess, 'Popen') as spawn:
            with launch.local_server('en0:name=Internal', Path('/unused')):
                pass
            spawn.assert_not_called()

    def test_existing_server_is_not_started_or_stopped(self):
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch, 'setup_status', return_value=200), \
             patch.object(launch.subprocess, 'Popen') as spawn:
            with launch.local_server('en0', Path('/unused')):
                pass
            spawn.assert_not_called()

    def test_owned_server_stops_even_when_ui_fails(self):
        process = Mock()
        process.poll.return_value = None
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(launch, 'port_in_use', return_value=False), \
             patch.object(launch, 'setup_status', return_value=200), \
             patch.object(launch.shutil, 'which', return_value='/test/kismet'), \
             patch.object(launch.subprocess, 'Popen', return_value=process) as spawn, \
             patch.object(launch, 'stop_owned') as stop:
            with self.assertRaisesRegex(RuntimeError, 'UI failed'):
                with launch.local_server('en0', Path(folder)):
                    raise RuntimeError('UI failed')
            stop.assert_called_once_with(process)
            self.assertTrue(spawn.call_args.kwargs['start_new_session'])
            self.assertIn('--no-logging', spawn.call_args.args[0])

    def test_shutdown_restores_wifi_after_server_stops(self):
        process = Mock()
        process.poll.return_value = None
        events = []
        state = ('en0', True, 'Example network')
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(launch, 'port_in_use', return_value=False), \
             patch.object(launch, 'setup_status', return_value=200), \
             patch.object(launch.shutil, 'which', return_value='/test/kismet'), \
             patch.object(launch.subprocess, 'Popen', return_value=process), \
             patch.object(launch, 'remember_wifi', return_value=state), \
             patch.object(launch, 'stop_owned', side_effect=lambda p: events.append('stop')), \
             patch.object(launch, 'restore_wifi', side_effect=lambda s: events.append(s)):
            with launch.local_server('en0', Path(folder)):
                pass
        self.assertEqual(events, ['stop', state])

    def test_failed_startup_is_reported(self):
        process = Mock()
        process.poll.return_value = 1
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(launch, 'port_in_use', return_value=False), \
             patch.object(launch.shutil, 'which', return_value='/test/kismet'), \
             patch.object(launch.subprocess, 'Popen', return_value=process), \
             patch.object(launch, 'stop_owned'):
            with self.assertRaisesRegex(ValueError, 'exited during startup'):
                with launch.local_server('en0', Path(folder)):
                    self.fail('Should not open the UI')

    def test_occupied_unready_port_is_not_replaced(self):
        with patch.object(launch, 'port_in_use', return_value=True), \
             patch.object(launch, 'setup_status', return_value=404), \
             patch.object(launch.subprocess, 'Popen') as spawn:
            with self.assertRaisesRegex(ValueError, 'occupied'):
                with launch.local_server('en0', Path('/unused')):
                    pass
            spawn.assert_not_called()

    def test_shutdown_uses_only_owned_process_group(self):
        process = Mock(pid=12345)
        process.poll.return_value = None
        process.wait.side_effect = [subprocess.TimeoutExpired('kismet', 8), 0]
        with patch.object(launch.os, 'killpg') as kill:
            launch.stop_owned(process)
        self.assertEqual(kill.call_args_list[0].args, (12345, launch.signal.SIGTERM))
        self.assertEqual(kill.call_args_list[1].args, (12345, launch.signal.SIGKILL))


class WifiRestoreTests(unittest.TestCase):
    def test_remembers_prior_network_and_power(self):
        with patch.object(launch, 'network_command', side_effect=[
                'Hardware Port: Wi-Fi\nDevice: en0\n', 'Wi-Fi Power (en0): On',
                'Current Wi-Fi Network: Example network']):
            self.assertEqual(launch.remember_wifi('en0:name=Internal'),
                             ('en0', True, 'Example network'))

    def test_non_wifi_source_is_not_restored(self):
        with patch.object(launch, 'network_command', return_value='Hardware Port: Wi-Fi\nDevice: en0\n'):
            self.assertIsNone(launch.remember_wifi('/tmp/example.pcap:type=pcapfile'))

    def test_auto_rejoin_after_power_cycle(self):
        with patch.object(launch, 'network_command') as command, \
             patch.object(launch, 'current_network', return_value='Example network'), \
             patch.object(launch.time, 'sleep'):
            launch.restore_wifi(('en0', True, 'Example network'))
        self.assertEqual([c.args for c in command.call_args_list],
                         [('-setairportpower', 'en0', 'off'), ('-setairportpower', 'en0', 'on')])

    def test_explicit_rejoin_uses_previous_ssid_without_password(self):
        with patch.object(launch, 'network_command') as command, \
             patch.object(launch, 'current_network', side_effect=[None] * 6 + ['Example network']), \
             patch.object(launch.time, 'sleep'):
            launch.restore_wifi(('en0', True, 'Example network'))
        self.assertEqual(command.call_args.args, ('-setairportnetwork', 'en0', 'Example network'))

    def restore_unnamed(self, answers):
        """Restore Wi-Fi when macOS hides network names; returns what was printed."""
        output = io.StringIO()
        with patch.object(launch, 'network_command') as command, \
             patch.object(launch, 'has_address', side_effect=answers), \
             patch.object(launch.time, 'sleep'), contextlib.redirect_stdout(output):
            launch.restore_wifi(('en0', True, None))
        self.assertEqual(command.call_count, 2)  # power off and on; no guessing at a network
        return output.getvalue()

    def test_hidden_network_name_is_confirmed_by_address(self):
        message = self.restore_unnamed([False] * 7 + [True])
        self.assertIn('Wi-Fi reconnected.', message)
        self.assertNotIn('could not be confirmed', message)

    def test_no_address_is_not_called_reconnected(self):
        message = self.restore_unnamed([False] * 20)
        self.assertIn('could not be confirmed', message)
        self.assertNotIn('Wi-Fi reconnected', message)

    def test_address_check(self):
        for output, expected in (('192.168.1.20\n', True), ('169.254.7.9\n', False), ('', False)):
            with patch.object(launch.subprocess, 'run', return_value=Mock(stdout=output)):
                self.assertEqual(launch.has_address('en0'), expected, output)

    def test_originally_off_stays_off(self):
        with patch.object(launch, 'network_command') as command:
            launch.restore_wifi(('en0', False, None))
        command.assert_called_once_with('-setairportpower', 'en0', 'off')

    def test_power_on_is_attempted_even_when_power_off_fails(self):
        with patch.object(launch, 'network_command', side_effect=[OSError('failed'), '']) as command:
            launch.restore_wifi(('en0', True, None))
        self.assertEqual(command.call_args.args, ('-setairportpower', 'en0', 'on'))
