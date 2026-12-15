"""Store only this app's server credentials in macOS Keychain, never in argv/files."""
import ctypes as c
import urllib.parse


def service(server):
    parsed = urllib.parse.urlsplit(server)
    host = parsed.hostname or ''
    if host in ('localhost', '127.0.0.1', '::1'):
        host = 'localhost'
    port = parsed.port or (443 if parsed.scheme == 'https' else 80)
    return 'Kismet Terminal | %s://%s:%s%s' % (parsed.scheme, host, port, parsed.path.rstrip('/'))


def api():
    security = c.CDLL('/System/Library/Frameworks/Security.framework/Security')
    security.SecKeychainFindGenericPassword.argtypes = [c.c_void_p, c.c_uint32, c.c_char_p,
        c.c_uint32, c.c_char_p, c.POINTER(c.c_uint32), c.POINTER(c.c_void_p), c.POINTER(c.c_void_p)]
    security.SecKeychainAddGenericPassword.argtypes = [c.c_void_p, c.c_uint32, c.c_char_p,
        c.c_uint32, c.c_char_p, c.c_uint32, c.c_void_p, c.POINTER(c.c_void_p)]
    security.SecKeychainItemModifyAttributesAndData.argtypes = [c.c_void_p, c.c_void_p, c.c_uint32, c.c_void_p]
    security.SecKeychainItemFreeContent.argtypes = [c.c_void_p, c.c_void_p]
    security.SecKeychainItemDelete.argtypes = [c.c_void_p]
    core = c.CDLL('/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation')
    core.CFRelease.argtypes = [c.c_void_p]
    return security, core


def credential(server, user, action='read', password=None):
    security, core = api()
    name, account = service(server).encode(), user.encode()
    length, data, item = c.c_uint32(), c.c_void_p(), c.c_void_p()
    status = security.SecKeychainFindGenericPassword(None, len(name), name, len(account), account,
                                                    c.byref(length), c.byref(data), c.byref(item))
    try:
        if status not in (0, -25300):
            raise ValueError('Keychain access failed (macOS status %d).' % status)
        if action == 'read':
            return c.string_at(data, length.value).decode() if status == 0 else None
        if action == 'delete':
            result = security.SecKeychainItemDelete(item) if status == 0 else 0
        elif action == 'save':
            raw = password.encode()
            if status == 0:
                result = security.SecKeychainItemModifyAttributesAndData(item, None, len(raw), raw)
            else:
                result = security.SecKeychainAddGenericPassword(None, len(name), name,
                        len(account), account, len(raw), raw, None)
        else:
            raise ValueError('Unknown Keychain action')
        if result:
            raise ValueError('Keychain update failed (macOS status %d).' % result)
    finally:
        if data.value:
            security.SecKeychainItemFreeContent(None, data)
        if item.value:
            core.CFRelease(item)
