#!/usr/bin/env python3
"""Start local Kismet and its terminal or web dashboard together."""
import argparse
import contextlib
import getpass
import os
import plistlib
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

import kismet_tui
import kismet_web
import keychain

SERVER = 'http://127.0.0.1:2501'
USB_HELPER, MAC_HELPER = 'kismet_cap_usbwifi', 'kismet_cap_osx_corewlan_wifi'


def network_command(*args):
    result = subprocess.run(['/usr/sbin/networksetup', *args], capture_output=True,
                            text=True, check=True, timeout=15)
    text = result.stdout.strip()
    if result.stderr.strip() or 'Error:' in text or 'Failed to' in text:
        raise ValueError('macOS could not complete the Wi-Fi operation.')
    return text


def current_network(interface):
    text = network_command('-getairportnetwork', interface)
    prefix = 'Current Wi-Fi Network: '
    if text.startswith(prefix):
        name = text[len(prefix):]
        if name and name.lower() not in ('<redacted>', '<hidden>', 'redacted'):
            return name
    return None


def has_address(interface):
    """Whether the network gave this interface an address (macOS may hide the network's name)."""
    result = subprocess.run(['/usr/sbin/ipconfig', 'getifaddr', interface], capture_output=True,
                            text=True, timeout=15)
    address = result.stdout.strip()
    # macOS assigns itself a 169.254 address when no network answers.
    return bool(address) and not address.startswith('169.254.')


def remember_wifi(source):
    interface = source.split(':', 1)[0]
    try:
        ports = network_command('-listallhardwareports')
        internal = any(('Hardware Port: Wi-Fi' in block or 'Hardware Port: AirPort' in block)
                       and ('Device: ' + interface) in block.splitlines()
                       for block in ports.split('\n\n'))
        if not internal:
            return None
        power = network_command('-getairportpower', interface)
        if not power.endswith(('On', 'Off')):
            raise ValueError('Unknown Wi-Fi power state')
        try:
            ssid = current_network(interface)
        except (OSError, ValueError, subprocess.SubprocessError):
            ssid = None
        return (interface, power.endswith('On'), ssid)
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Could not save Wi-Fi state; automatic reconnection may be unavailable.', flush=True)
        return None


def restore_wifi(state):
    if state is None:
        return
    interface, was_on, ssid = state
    print('Restoring Wi-Fi…', flush=True)
    try:
        if not was_on:
            network_command('-setairportpower', interface, 'off')
            print('Wi-Fi returned to its original powered-off state.')
            return
        # Reset the interface after monitor mode, then let macOS use saved credentials.
        try:
            network_command('-setairportpower', interface, 'off')
            time.sleep(1)
        finally:
            network_command('-setairportpower', interface, 'on')
        for _ in range(6 if ssid else 20):
            time.sleep(1)
            if ssid and current_network(interface) == ssid:
                print('Wi-Fi reconnected to the previous network.')
                return
            if not ssid and has_address(interface):
                print('Wi-Fi reconnected.')
                return
        if ssid:
            # No password is read or stored by this app; macOS uses its saved network.
            network_command('-setairportnetwork', interface, ssid)
            for _ in range(6):
                time.sleep(1)
                if current_network(interface) == ssid:
                    print('Wi-Fi reconnected to the previous network.')
                    return
        print('Wi-Fi is on, but reconnection could not be confirmed. Select your network in the Wi-Fi menu.')
    except (OSError, ValueError, subprocess.SubprocessError):
        print('Automatic Wi-Fi restoration failed. Turn Wi-Fi on and select your network in the Wi-Fi menu.')


def usb_wifi_candidates(nodes):
    found = []
    for node in nodes:
        name = str(node.get('USB Product Name', node.get('IORegistryEntryName', '')))
        vendor = str(node.get('USB Vendor Name', ''))
        description = (name + ' ' + vendor).lower()
        # USB adapters may expose their chipset name instead of the Alfa brand.
        if any(word in description for word in ('alfa', 'awus', '802.11', 'wireless', 'wlan', 'wi-fi')):
            found.append(name or vendor)
        found.extend(usb_wifi_candidates(node.get('IORegistryEntryChildren', [])))
    return list(dict.fromkeys(found))


def internal_wifi():
    """The built-in Wi-Fi device, such as en0; macOS lists it before any other."""
    try:
        ports = network_command('-listallhardwareports')
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    for block in ports.split('\n\n'):
        if 'Hardware Port: Wi-Fi' in block or 'Hardware Port: AirPort' in block:
            for line in block.splitlines():
                if line.startswith('Device: '):
                    return line.partition(': ')[2].strip()
    return None


def find_program(name):
    found = shutil.which(name)
    for folder in ('/opt/homebrew/bin', '/usr/local/bin'):
        candidate = os.path.join(folder, name)
        if not found and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            found = candidate
    return found


def capture_interfaces(program):
    """Interfaces one of Kismet's capture helpers can open, or None if it cannot say."""
    helper = find_program(program)
    if not helper:
        return None
    try:
        result = subprocess.run([helper, '--list'], capture_output=True, text=True, timeout=15,
                                stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    # Each line is "    interface:flags (hardware) [id]"; all but the interface are optional.
    found, heading, listing = (result.stdout + result.stderr).partition('supported data sources:\n')
    if not heading:
        return [] if 'No supported data sources' in found else None
    return re.findall(r'^ {4}([\w.\-]+)', listing, re.MULTILINE)


def plugged_in_adapters():
    """Names of USB Wi-Fi adapters, used only to explain why one was skipped."""
    try:
        result = subprocess.run(['/usr/sbin/ioreg', '-a', '-r', '-c', 'IOUSBHostDevice'],
                                capture_output=True, check=True, timeout=10)
        # ioreg emits no bytes (not even a plist) when the class has no matches.
        nodes = plistlib.loads(result.stdout) if result.stdout.strip() else []
        return usb_wifi_candidates(nodes) if isinstance(nodes, list) else []
    except (OSError, subprocess.SubprocessError, ValueError, plistlib.InvalidFileException):
        return []


def auto_source():
    """Prefer a USB Wi-Fi adapter Kismet can capture with; otherwise use internal Wi-Fi."""
    internal = internal_wifi()
    # Kismet 2026-10-R1 and newer bring their own USB drivers; older ones rely on macOS.
    bundled = capture_interfaces(USB_HELPER)
    if bundled:
        choice, source = bundled[0], bundled[0] + ':type=usbwifi,name=USB'
    else:
        external = [name for name in capture_interfaces(MAC_HELPER) or [] if internal and name != internal]
        choice = external[0] if external else None
        source = external[0] + ':name=USB' if external else None
    if source:
        print('Using USB Wi-Fi adapter (%s). Internal Wi-Fi stays connected.' % choice, flush=True)
        return source
    if not internal:
        raise ValueError('Could not identify internal Wi-Fi. Specify --source explicitly.')
    plugged = ', '.join(plugged_in_adapters())
    if plugged and find_program(USB_HELPER):
        print('USB adapter found (%s), but Kismet cannot capture with it.' % plugged)
    elif plugged:
        print('USB adapter found (%s), but this Kismet has no USB Wi-Fi drivers. '
              'Version 2026-10-R1 or newer may support it.' % plugged)
    else:
        print('No USB Wi-Fi adapter found.')
    print('Using internal Wi-Fi (%s).' % internal, flush=True)
    return internal + ':name=Internal'


def setup_status():
    # Ignore proxy settings for the local service and never follow redirects.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), kismet_tui.NoRedirect)
    try:
        with opener.open(SERVER + '/session/check_setup_ok', timeout=1) as response:
            return response.status
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code
    except (OSError, urllib.error.URLError):
        return None


def port_in_use():
    try:
        with socket.create_connection(('127.0.0.1', 2501), timeout=1):
            return True
    except OSError:
        return False


def stop_owned(process):
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=8)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=3)


@contextlib.contextmanager
def local_server(source, state_dir):
    if port_in_use():
        if setup_status() not in (200, 406, 500):
            raise ValueError('Port 2501 is occupied but Kismet is not ready. Check the existing server.')
        print('Using the server already on port 2501; its capture sources are unchanged.')
        yield
        return
    executable = find_program('kismet')
    if not executable:
        raise ValueError('Kismet is not installed. Install it before using this launcher.')
    if not source:
        source = auto_source()
    state_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    log_path = state_dir / 'server.log'
    print('Starting Kismet with %s.' % source)
    print('Server output: ' + str(log_path))
    wifi_state = remember_wifi(source)
    if wifi_state:
        print('Capturing on %s disconnects it from your Wi-Fi network until you quit.' % wifi_state[0])
    with open(log_path, 'w', opener=lambda path, flags: os.open(path, flags, 0o600)) as log:
        process = subprocess.Popen([executable, '--no-console-wrapper', '--no-logging', '-c', source],
                                   stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                                   cwd=state_dir, start_new_session=True)
        try:
            deadline = time.monotonic() + 45
            next_notice = time.monotonic() + 5
            while True:
                if process.poll() is not None:
                    raise ValueError('Kismet exited during startup. See ' + str(log_path))
                if setup_status() in (200, 406, 500):
                    break
                if time.monotonic() >= deadline:
                    raise ValueError('Kismet did not become ready within 45 seconds. See ' + str(log_path))
                if time.monotonic() >= next_notice:
                    print('Waiting for Kismet to start…', flush=True)
                    next_notice = time.monotonic() + 5
                time.sleep(0.3)
            yield
        finally:
            print('\nStopping the Kismet server started by this launcher…')
            stop_owned(process)
            restore_wifi(wifi_state)


def dialog(message, buttons=('OK',), password=False):
    """Show a macOS dialog for Kismac.app. Returns (button, text), or None if cancelled."""
    # The message travels as an argument, so nothing in it can run as AppleScript.
    script = ['on run argv', 'activate', 'set choices to items 2 thru -1 of argv',
              'set answer to display dialog (item 1 of argv) with title "Kismac" buttons choices '
              'default button (count of choices) with icon caution'
              + (' default answer "" with hidden answer' if password else ''),
              'return (button returned of answer)' + (' & linefeed & (text returned of answer)' if password else ''),
              'end run']
    command = ['/usr/bin/osascript'] + [part for line in script for part in ('-e', line)]
    result = subprocess.run(command + [message, *buttons], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if result.returncode:
        return None
    button, _, text = result.stdout.rstrip('\n').partition('\n')
    return None if button == 'Cancel' else (button, text)


def app_login(user):
    """Log in with the saved password, asking in a dialog until Kismet accepts one."""
    token = os.environ.get('KISMET_API_KEY', '')
    try:
        password = '' if token else keychain.credential(SERVER, user)
    except (OSError, ValueError):
        password = None
    message, save = 'Enter the Kismet password for “%s”.' % user, False
    while True:
        if password is None:
            answer = dialog(message, ('Cancel', 'Connect Once', 'Save and Connect'), password=True)
            if answer is None:
                raise KeyboardInterrupt
            password, save = answer[1], answer[0] == 'Save and Connect'
        client = kismet_web.Live(SERVER, token, user, password)
        try:
            client.call('/devices/views/all_views.json')
        except kismet_web.LoginError:
            if token:
                raise
            message, password = 'That password did not work. Enter the Kismet password for “%s”.' % user, None
            continue
        if save:
            try:
                keychain.credential(SERVER, user, 'save', password)
            except (OSError, ValueError) as exc:
                dialog('Connected, but the password could not be saved. ' + str(exc))
        return client


def app_source():
    """Choose the adapter for Kismac.app, asking before it takes this Mac off Wi-Fi."""
    source = auto_source()
    if source.endswith(':name=Internal'):
        reason = 'Kismet cannot use the USB adapter that is plugged in' if plugged_in_adapters() \
            else 'No USB Wi-Fi adapter was found'
        if dialog('%s, so Kismac will capture with internal Wi-Fi. This disconnects your Mac from '
                  'Wi-Fi until you quit Kismac.' % reason, ('Cancel', 'Start')) is None:
            raise KeyboardInterrupt
    return source


def run_app(user, port):
    """The body of Kismac.app: like the Terminal launcher, with dialogs for questions."""
    while setup_status() == 500:
        webbrowser.open(SERVER)
        if dialog('Create your Kismet login in the page that just opened, then click Continue.',
                  ('Cancel', 'Continue')) is None:
            return 0
    kismet_web.serve(app_login(user), SERVER, port)
    return 0


def follow(pid):
    """Stop, with the usual cleanup, if the app that started this process disappears."""
    def watch():
        while True:
            time.sleep(2)
            try:
                os.kill(pid, 0)
            except OSError:
                os.kill(os.getpid(), signal.SIGTERM)
                return
    threading.Thread(target=watch, daemon=True).start()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', default=None, help='Override automatic adapter selection')
    parser.add_argument('--server', help='Connect to an existing local or remote server without starting capture')
    parser.add_argument('--user', default='kismet', help='Kismet username (default: kismet)')
    parser.add_argument('--demo', action='store_true', help='Open demo without starting Kismet')
    parser.add_argument('--web', action='store_true', help='Open the dashboard in your browser instead of the terminal')
    parser.add_argument('--port', type=int, help='Local port for the web dashboard')
    parser.add_argument('--app', type=int, metavar='PID', help=argparse.SUPPRESS)  # used by Kismac.app
    credentials = parser.add_mutually_exclusive_group()
    credentials.add_argument('--save-password', action='store_true', help='Save or update the Kismet password in Keychain and exit')
    credentials.add_argument('--forget-password', action='store_true', help='Remove the saved Kismet password and exit')
    args = parser.parse_args(argv)
    if not args.app and not (sys.stdin.isatty() and sys.stdout.isatty()):
        parser.error('Launch in Terminal or iTerm2.')
    if args.save_password or args.forget_password:
        try:
            if args.save_password:
                keychain.credential(args.server or SERVER, args.user, 'save', getpass.getpass('Kismet password to save: '))
                print('Kismet password saved in macOS Keychain.')
            else:
                keychain.credential(args.server or SERVER, args.user, 'delete')
                print('Saved Kismet password removed.')
            return 0
        except (ValueError, OSError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if args.port is not None and not args.web:
        parser.error('--port only applies to --web')
    dashboard = kismet_web.main if args.web else kismet_tui.main
    extra = ['--port', str(args.port)] if args.port is not None else []
    if args.demo:
        return dashboard(['--demo'] + extra)
    if args.server:
        if args.source:
            parser.error('--server and --source cannot be combined')
        return dashboard(['--server', args.server, '--user', args.user] + extra)
    def interrupted(signum, frame):
        # A second signal must not cut short stopping Kismet and restoring Wi-Fi.
        for later in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(later, signal.SIG_IGN)
        raise KeyboardInterrupt
    def hangup(signum, frame):
        # The Terminal window is gone; printing to it would abort the cleanup below.
        null = os.open(os.devnull, os.O_RDWR)
        for stream in (0, 1, 2):
            os.dup2(null, stream)
        interrupted(signum, frame)
    previous = signal.signal(signal.SIGTERM, interrupted)
    previous_hangup = signal.signal(signal.SIGHUP, hangup)
    try:
        state_dir = Path.home() / 'Library' / 'Application Support' / 'Kismet Terminal'
        if args.app:
            follow(args.app)
            if not args.source and not port_in_use():
                args.source = app_source()
        with local_server(args.source, state_dir):
            if args.app:
                return run_app(args.user, args.port)
            if setup_status() == 500:
                print('First-time setup: open http://127.0.0.1:2501 and create your Kismet login.')
                input('Press Enter after setup is complete: ')
                if setup_status() not in (200, 406):
                    raise ValueError('Setup is not complete. Finish setup in the browser and launch again.')
            argv = ['--server', SERVER]
            if not os.environ.get('KISMET_API_KEY'):
                user = args.user or input('Kismet username: ').strip()
                if not user:
                    raise ValueError('A Kismet username is required.')
                argv += ['--user', user]
            return dashboard(argv + extra)
    except KeyboardInterrupt:
        return 0
    except (ValueError, OSError, EOFError) as exc:
        print('Kismet launcher: ' + str(exc), file=sys.stderr)
        if args.app:
            dialog(str(exc))
        return 1
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGHUP, previous_hangup)


if __name__ == '__main__':
    sys.exit(main())
