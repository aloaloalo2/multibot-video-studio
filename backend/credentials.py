"""API key storage: macOS Keychain on a Mac, Windows Credential Manager on Windows; reads need an explicit copy action."""

import ctypes
import getpass
import hashlib
import os
import platform
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
import store


DEFAULTS = [{"id": "openrouter", "name": "OpenRouter"}, {"id": "elevenlabs", "name": "ElevenLabs"}, {"id": "fishaudio", "name": "Fish Audio"}, {"id": "heygen", "name": "HeyGen"}, {"id": "youtube", "name": "YouTube Data API"}, {"id": "stream-studio", "name": "Stream Studio"}]
_keychain = None
SECURITY_TOOL = "/usr/bin/security"
_CACHE = {}
_READ_LOCK = threading.Lock()
_UI_LOCK = threading.Lock()
_ASK_LOCK = threading.Lock()


class MacKeychain:
    def __init__(self):
        if platform.system() != "Darwin":
            raise RuntimeError("Зв’язка ключів macOS недоступна")
        self.security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        self.foundation = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.security.SecKeychainFindGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
        self.security.SecKeychainFindGenericPassword.restype = ctypes.c_int32
        self.security.SecKeychainAddGenericPassword.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.c_void_p]
        self.security.SecKeychainAddGenericPassword.restype = ctypes.c_int32
        self.security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.security.SecKeychainItemFreeContent.restype = ctypes.c_int32
        self.security.SecKeychainItemModifyAttributesAndData.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p]
        self.security.SecKeychainItemModifyAttributesAndData.restype = ctypes.c_int32
        self.security.SecKeychainSetUserInteractionAllowed.argtypes = [ctypes.c_ubyte]
        self.security.SecKeychainSetUserInteractionAllowed.restype = ctypes.c_int32
        self.foundation.CFRelease.argtypes = [ctypes.c_void_p]
        self.foundation.CFRelease.restype = None

    def find(self, service):
        service = service.encode("utf-8")
        account = getpass.getuser().encode("utf-8")
        item = ctypes.c_void_p()
        status = self.security.SecKeychainFindGenericPassword(None, len(service), service, len(account), account, None, None, ctypes.byref(item))
        return status, item

    def configured(self, service):
        status, item = self.find(service)
        if item:
            self.foundation.CFRelease(item)
        return True if status == 0 else False if status == -25300 else None

    def read(self, service, interactive=True):
        # The user, 4 December 2026: forty Keychain prompts in a day. macOS trusts an item for the exact Python build
        # that asked, and Homebrew's Python changes its path with every upgrade, while agents run other copies of
        # Python. So the item is read silently first (no window if this Python is already trusted), and otherwise
        # through Apple's own /usr/bin/security: its «Always Allow» is given once per key and never asked again.
        with _READ_LOCK:
            if service in _CACHE:
                return _CACHE[service]
        status, secret = self._read_quietly(service)
        if status == -25300:
            raise RuntimeError("Ключ сервісу не збережено у зв’язці ключів macOS.")
        if status and interactive:
            # one window at a time: threads asking for the same key wait for the first answer
            with _ASK_LOCK:
                with _READ_LOCK:
                    if service in _CACHE:
                        return _CACHE[service]
                secret = self._read_with_security_tool(service)
        elif status:
            raise RuntimeError("Ключ сервісу недоступний без дозволу macOS.")
        with _READ_LOCK:
            _CACHE[service] = secret
        return secret

    def _read_quietly(self, service):
        service_bytes = service.encode("utf-8")
        account = getpass.getuser().encode("utf-8")
        length, data = ctypes.c_uint32(), ctypes.c_void_p()
        with _UI_LOCK:
            self.security.SecKeychainSetUserInteractionAllowed(False)
            try:
                status = self.security.SecKeychainFindGenericPassword(None, len(service_bytes), service_bytes, len(account), account, ctypes.byref(length), ctypes.byref(data), None)
            finally:
                self.security.SecKeychainSetUserInteractionAllowed(True)
        if status:
            return status, None
        try:
            return 0, ctypes.string_at(data, length.value).decode("utf-8")
        finally:
            if data:
                self.security.SecKeychainItemFreeContent(None, data)

    def _read_with_security_tool(self, service):
        try:
            result = subprocess.run([SECURITY_TOOL, "find-generic-password", "-s", service, "-a", getpass.getuser(), "-w"],
                                    capture_output=True, text=True, timeout=600, check=False)
        except (OSError, subprocess.TimeoutExpired):
            raise RuntimeError("Не вдалося отримати ключ сервісу зі зв’язки ключів macOS.") from None
        secret = result.stdout.rstrip("\n")
        if result.returncode or not secret:
            raise RuntimeError("Не вдалося отримати ключ сервісу зі зв’язки ключів macOS.")
        return secret

    def save(self, service, secret):
        with _READ_LOCK:
            _CACHE.pop(service, None)
        with _UI_LOCK:
            self._save(service, secret)

    def _save(self, service, secret):
        status, item = self.find(service)
        raw = secret.encode("utf-8")
        buffer = ctypes.create_string_buffer(raw)
        try:
            if status == 0:
                result = self.security.SecKeychainItemModifyAttributesAndData(item, None, len(raw), buffer)
            elif status == -25300:
                service_bytes = service.encode("utf-8")
                account = getpass.getuser().encode("utf-8")
                result = self.security.SecKeychainAddGenericPassword(None, len(service_bytes), service_bytes, len(account), account, len(raw), buffer, None)
            else:
                result = status
            if result:
                raise RuntimeError("Не вдалося зберегти ключ. Перевірте доступ до зв’язки ключів macOS.")
        finally:
            ctypes.memset(buffer, 0, len(buffer))
            if item:
                self.foundation.CFRelease(item)


class WindowsCredentials:
    """The same three calls as MacKeychain (configured, read, save) on Windows Credential Manager, through advapi32's
    CredRead/CredWrite: a generic credential per service, kept for this Windows user on this computer. Windows asks
    no permission per program, so there is no quiet or interactive reading to tell apart (5 December 2026)."""

    NOT_FOUND = 1168  # ERROR_NOT_FOUND

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("Диспетчер облікових даних Windows недоступний")
        from ctypes import wintypes

        class Credential(ctypes.Structure):
            _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD), ("TargetName", wintypes.LPWSTR),
                        ("Comment", wintypes.LPWSTR), ("LastWritten", wintypes.FILETIME),
                        ("CredentialBlobSize", wintypes.DWORD), ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
                        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
                        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
                        ("UserName", wintypes.LPWSTR)]

        self.Credential = Credential
        self.api = ctypes.WinDLL("advapi32", use_last_error=True)
        self.api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       ctypes.POINTER(ctypes.POINTER(Credential))]
        self.api.CredReadW.restype = wintypes.BOOL
        self.api.CredWriteW.argtypes = [ctypes.POINTER(Credential), wintypes.DWORD]
        self.api.CredWriteW.restype = wintypes.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    def _read(self, service):
        found = ctypes.POINTER(self.Credential)()
        if not self.api.CredReadW(service, 1, 0, ctypes.byref(found)):  # CRED_TYPE_GENERIC
            return ctypes.get_last_error(), None
        try:
            item = found.contents
            return 0, ctypes.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-8")
        finally:
            self.api.CredFree(found)

    def configured(self, service):
        status, _ = self._read(service)
        return True if status == 0 else False if status == self.NOT_FOUND else None

    def read(self, service, interactive=True):
        with _READ_LOCK:
            if service in _CACHE:
                return _CACHE[service]
        status, secret = self._read(service)
        if status == self.NOT_FOUND:
            raise RuntimeError("Ключ сервісу не збережено в Диспетчері облікових даних Windows.")
        if status or not secret:
            raise RuntimeError("Не вдалося отримати ключ сервісу з Диспетчера облікових даних Windows.")
        with _READ_LOCK:
            _CACHE[service] = secret
        return secret

    def save(self, service, secret):
        with _READ_LOCK:
            _CACHE.pop(service, None)
        raw = secret.encode("utf-8")
        buffer = ctypes.create_string_buffer(raw, len(raw))
        try:
            item = self.Credential()
            item.Type = 1  # CRED_TYPE_GENERIC
            item.TargetName = service
            item.CredentialBlobSize = len(raw)
            item.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
            item.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE: this user, this computer, kept across sign-ins
            item.UserName = getpass.getuser()
            with _UI_LOCK:
                if not self.api.CredWriteW(ctypes.byref(item), 0):
                    raise RuntimeError("Не вдалося зберегти ключ у Диспетчері облікових даних Windows.")
        finally:
            ctypes.memset(buffer, 0, len(raw))


def vault():
    global _keychain
    if _keychain is None:
        _keychain = WindowsCredentials() if os.name == "nt" else MacKeychain()
    return _keychain


def service_name(provider_id):
    return "multibot-video-studio-" + provider_id


def metadata_path():
    return store.DATA_ROOT / "service-providers.json"


def mask(key):
    return key[:4] + "••••••••" + key[-4:] if len(key) >= 8 else "••••••••"


def masked_provider_key(provider_id):
    with _READ_LOCK:
        known = _CACHE.get(service_name(provider_id))
    if known:
        return mask(known)
    # A separate process prevents Keychain prompts from blocking the settings page.
    code = '''import ctypes, sys
import credentials
if sys.platform == "darwin":
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    security.SecKeychainSetUserInteractionAllowed(False)
try:
    key = credentials.vault().read(credentials.service_name(sys.argv[1]), interactive=False)
    print(key[:4] + "••••••••" + key[-4:] if len(key) >= 8 else "••••••••")
except RuntimeError:
    pass
'''
    try:
        result = subprocess.run([sys.executable, '-c', code, provider_id], cwd=str(store.APP_ROOT / 'backend'),
                                capture_output=True, text=True, timeout=3, check=False)
        return result.stdout.strip() if result.returncode == 0 else ''
    except (OSError, subprocess.TimeoutExpired):
        return ''


def providers():
    custom = store.read_json(metadata_path(), [])
    result = []
    default_names={p['name'].casefold() for p in DEFAULTS}
    for provider in DEFAULTS + custom:
        if provider['id'].startswith('custom-') and provider['name'].casefold() in default_names:continue
        try:
            configured = vault().configured(service_name(provider["id"]))
        except RuntimeError:
            configured = None
        item = {"id": provider["id"], "name": provider["name"], "configured": configured}
        result.append(item)
    visible = [item for item in result if item['configured']]
    with ThreadPoolExecutor(max_workers=6) as executor:
        for item, masked in zip(visible, executor.map(masked_provider_key, (item['id'] for item in visible))):
            if masked:
                item['masked_key'] = masked
    return result


def save_provider(provider_id, name, key):
    if not isinstance(key, str) or not 1 <= len(key.strip().encode("utf-8")) <= 8192 or any(ord(char) < 32 for char in key):
        raise store.StudioError("Введіть API-ключ без переносів рядка")
    custom = store.read_json(metadata_path(), [])
    if provider_id == "custom":
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(char) < 32 for char in name):
            raise store.StudioError("Укажіть назву сервісу до 60 символів")
        name = name.strip()
        provider_id = "custom-" + hashlib.sha256(name.casefold().encode("utf-8")).hexdigest()[:16]
    elif provider_id not in {item["id"] for item in DEFAULTS + custom}:
        raise store.StudioError("Оберіть сервіс")
    try:
        vault().save(service_name(provider_id), key.strip())
    except RuntimeError as error:
        raise store.StudioError(str(error), 503) from None
    if provider_id.startswith("custom-"):
        with store.LOCK:
            custom = store.read_json(metadata_path(), [])
            if not any(item["id"] == provider_id for item in custom):
                custom.append({"id": provider_id, "name": name})
                store.atomic_json(metadata_path(), custom)
    return {"id": provider_id, "configured": True}


def copy_provider_key(provider_id):
    custom = store.read_json(metadata_path(), [])
    if not isinstance(provider_id, str) or provider_id not in {item["id"] for item in DEFAULTS + custom}:
        raise store.StudioError("Оберіть сервіс")
    try:
        key = vault().read(service_name(provider_id))
    except RuntimeError:
        raise store.StudioError("Не вдалося скопіювати ключ зі зв’язки ключів macOS.", 503) from None
    if not isinstance(key, str) or not key.strip():
        raise store.StudioError("Спочатку збережіть ключ сервісу", 404)
    return key
