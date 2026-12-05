"""API keys of the services: one file in the studio's data folder that only this computer's user may read
(`service-keys.json`, mode 600), on every system. Not the Keychain (user, 5 December 2026: «не юзай зв'язку ключів
мак, бо бояться люди довіряти»): a program that asks for the Keychain scares clients off. A key a Mac kept in the
Keychain before is moved into the file on its first read, only when macOS gives it without a window; the old item is
left where it was. The page shows a key masked and copies it only on an explicit action."""

import ctypes
import getpass
import hashlib
import json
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
_WRITE_LOCK = threading.Lock()


class MacKeychain:
    """The store of older versions on a Mac, now only read from (KeyFile._from_keychain)."""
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


class MissingKey(RuntimeError):
    """No key saved for the service: «save it first», unlike a store that could not be read."""


class KeyFile:
    """configured / read / save, as the stores before it, on `service-keys.json` in the data folder."""

    NAME = "service-keys.json"

    def path(self):
        return store.DATA_ROOT / self.NAME

    def _load(self):
        try:
            data = json.loads(self.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data):
        """Written beside, readable by this user only from its first byte, then moved in at once."""
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".new")
        try:
            temporary.unlink()
        except FileNotFoundError:
            pass
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=1)
        os.replace(temporary, path)

    def _from_keychain(self, service):
        """A key a Mac kept in the Keychain before this store: read without a window or not at all, then kept here."""
        # tests never reach the author's real Keychain (backend/tests/__init__.py sets this)
        if sys.platform != "darwin" or os.environ.get("VIDEOKEY_NO_KEYCHAIN"):
            return None
        try:
            status, secret = MacKeychain()._read_quietly(service)
        except Exception:
            return None
        if status or not secret:
            return None
        with _WRITE_LOCK:
            data = self._load()
            if not data.get(service):
                data[service] = secret
                self._write(data)
        return secret

    def configured(self, service):
        return bool(self._load().get(service) or self._from_keychain(service))

    def read(self, service):
        with _READ_LOCK:
            if service in _CACHE:
                return _CACHE[service]
        secret = self._load().get(service) or self._from_keychain(service)
        if not secret:
            raise MissingKey("Ключ сервісу не збережено. Додайте його в налаштуваннях студії.")
        with _READ_LOCK:
            _CACHE[service] = secret
        return secret

    def save(self, service, secret):
        with _READ_LOCK:
            _CACHE.pop(service, None)
        with _WRITE_LOCK:
            data = self._load()
            if secret:
                data[service] = secret
            else:
                data.pop(service, None)
            self._write(data)


def vault():
    global _keychain
    if _keychain is None:
        _keychain = KeyFile()
    return _keychain


def service_name(provider_id):
    return "multibot-video-studio-" + provider_id


def metadata_path():
    return store.DATA_ROOT / "service-providers.json"


def mask(key):
    return key[:4] + "••••••••" + key[-4:] if len(key) >= 8 else "••••••••"


def masked_provider_key(provider_id):
    try:
        return mask(vault().read(service_name(provider_id)))
    except RuntimeError:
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
    except MissingKey:
        raise store.StudioError("Спочатку збережіть ключ сервісу", 404) from None
    except RuntimeError:
        raise store.StudioError("Не вдалося прочитати ключ сервісу.", 503) from None
    if not isinstance(key, str) or not key.strip():
        raise store.StudioError("Спочатку збережіть ключ сервісу", 404)
    return key
