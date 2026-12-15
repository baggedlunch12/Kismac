from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

import launch
import kismet_web

loader = SourceFileLoader('kismac', str(Path(launch.__file__).with_name('kismac')))
kismac = module_from_spec(spec_from_loader('kismac', loader))
loader.exec_module(kismac)


class CommandTests(unittest.TestCase):
    def test_words_become_launcher_options(self):
        for words, options in (('', ['--web']), ('web', ['--web']), ('terminal', []),
                               ('demo', ['--web', '--demo']), ('demo terminal', ['--demo']),
                               ('password', ['--save-password']), ('password forget', ['--forget-password']),
                               ('--server http://pi:2501', ['--web', '--server', 'http://pi:2501']),
                               ('terminal --user me', ['--user', 'me']),
                               ('capture', ['--web', '--save-captures']),
                               ('capture terminal', ['--save-captures']),
                               ('crack', ['--crack']),
                               ('crack --server http://pi:2501', ['--crack', '--server', 'http://pi:2501'])):
            self.assertEqual(kismac.translate(words.split()), options, words)

    def test_help_and_mistakes(self):
        for words in ('help', '--help', 'demo -h'):
            self.assertIsNone(kismac.translate(words.split()))
        with self.assertRaisesRegex(ValueError, 'Unknown command: wbe'):
            kismac.translate(['wbe'])


class AppSourceTests(unittest.TestCase):
    def choose(self, source, answer):
        with patch.object(launch, 'auto_source', return_value=source), \
             patch.object(launch, 'plugged_in_adapters', return_value=[]), \
             patch.object(launch, 'dialog', return_value=answer) as dialog:
            return launch.app_source(), dialog

    def test_usb_starts_without_asking(self):
        source, dialog = self.choose('mt76x2-0:type=usbwifi,name=USB', None)
        self.assertEqual(source, 'mt76x2-0:type=usbwifi,name=USB')
        dialog.assert_not_called()

    def test_losing_wifi_needs_a_yes(self):
        self.assertEqual(self.choose('en0:name=Internal', ('Start', ''))[0], 'en0:name=Internal')
        with self.assertRaises(KeyboardInterrupt):
            self.choose('en0:name=Internal', None)


class AppLoginTests(unittest.TestCase):
    def login(self, saved, answers, accepted):
        """Log in to a Kismet that accepts one password; returns (client, dialog, keychain)."""
        def check(client, path):
            if client.password != accepted:
                raise kismet_web.LoginError('refused')

        def build(server, token, user, password):
            client = Mock(password=password)
            client.call.side_effect = lambda path: check(client, path)
            return client
        with patch.dict(launch.os.environ, {'KISMET_API_KEY': ''}), \
             patch.object(launch.keychain, 'credential', return_value=saved) as keychain, \
             patch.object(launch, 'dialog', side_effect=answers) as dialog, \
             patch.object(launch.kismet_web, 'Live', side_effect=build):
            return launch.app_login('kismet'), dialog, keychain

    def test_saved_password_needs_no_dialog(self):
        _, dialog, _ = self.login('right', [], 'right')
        dialog.assert_not_called()

    def test_wrong_password_is_asked_again_and_only_the_right_one_saved(self):
        client, dialog, keychain = self.login(
            None, [('Save and Connect', 'wrong'), ('Save and Connect', 'right')], 'right')
        self.assertEqual((client.password, dialog.call_count), ('right', 2))
        saves = [call.args[2:] for call in keychain.call_args_list if len(call.args) > 2]
        self.assertEqual(saves, [('save', 'right')])

    def test_connect_once_saves_nothing(self):
        _, _, keychain = self.login(None, [('Connect Once', 'right')], 'right')
        self.assertEqual(keychain.call_count, 1)

    def test_cancel_stops(self):
        with self.assertRaises(KeyboardInterrupt):
            self.login(None, [None], 'right')

    def test_dialog_text_is_never_run_as_script(self):
        with patch.object(launch.subprocess, 'run', return_value=Mock(returncode=0, stdout='OK\n')) as run:
            self.assertEqual(launch.dialog('" & (do shell script "x") & "'), ('OK', ''))
        command = run.call_args.args[0]
        self.assertEqual(command[-2:], ['" & (do shell script "x") & "', 'OK'])
        self.assertNotIn('shell', ' '.join(command[:-2]))


if __name__ == '__main__':
    unittest.main()
