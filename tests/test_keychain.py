import unittest
from unittest.mock import patch
import keychain
import kismet_tui


class SavedLoginTests(unittest.TestCase):
    def test_local_aliases_share_credentials_but_remote_servers_do_not(self):
        self.assertEqual(keychain.service('http://localhost:2501/'),
                         keychain.service('http://127.0.0.1:2501'))
        self.assertNotEqual(keychain.service('http://localhost:2501'),
                            keychain.service('https://localhost:2501'))
        self.assertNotEqual(keychain.service('http://localhost:2501'),
                            keychain.service('http://other-host:2501'))

    def test_saved_password_skips_prompt(self):
        with patch.object(kismet_tui.sys.stdin, 'isatty', return_value=True), \
             patch.object(kismet_tui.sys.stdout, 'isatty', return_value=True), \
             patch.dict(kismet_tui.os.environ, {'KISMET_API_KEY': ''}), \
             patch.object(keychain, 'credential', return_value='test-secret'), \
             patch.object(kismet_tui.getpass, 'getpass') as prompt, \
             patch.object(kismet_tui, 'Client') as client, \
             patch.object(kismet_tui.curses, 'wrapper'):
            self.assertEqual(kismet_tui.main(['--server', 'http://127.0.0.1:2501', '--user', 'kismet']), 0)
            prompt.assert_not_called()
            self.assertEqual(client.call_args.args[-1], 'test-secret')

    def test_unavailable_keychain_falls_back_to_prompt(self):
        with patch.object(kismet_tui.sys.stdin, 'isatty', return_value=True), \
             patch.object(kismet_tui.sys.stdout, 'isatty', return_value=True), \
             patch.dict(kismet_tui.os.environ, {'KISMET_API_KEY': ''}), \
             patch.object(keychain, 'credential', side_effect=ValueError('locked')), \
             patch.object(kismet_tui.getpass, 'getpass', return_value='test-secret') as prompt, \
             patch.object(kismet_tui, 'Client'), \
             patch.object(kismet_tui.curses, 'wrapper'):
            self.assertEqual(kismet_tui.main(['--user', 'kismet']), 0)
            prompt.assert_called_once()
