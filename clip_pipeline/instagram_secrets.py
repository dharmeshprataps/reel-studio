"""Keep Instagram credentials in macOS Keychain, never in the Reel catalogue.

The Security framework is called in process: credentials do not appear in
subprocess arguments, shell history, configuration JSON, or the admin API.
"""
from __future__ import annotations

import ctypes
import hashlib
import sys
import threading

from .library import LibraryError


class MacKeychain:
    def __init__(self, database_path):
        suffix = hashlib.sha256(str(database_path).encode()).hexdigest()[:20]
        self.service = "ReelStudio.Instagram." + suffix
        self._lock = threading.RLock()
        self._cache = {}
        self._loaded = False

    def _load(self):
        if self._loaded:
            return
        if sys.platform != "darwin":
            raise LibraryError("Persistent Instagram authorization requires macOS Keychain on this Mac")
        self.cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.sec = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
        pointer = ctypes.c_void_p
        self.cf.CFStringCreateWithCString.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint32]
        self.cf.CFStringCreateWithCString.restype = pointer
        self.cf.CFDataCreate.argtypes = [pointer, pointer, ctypes.c_long]
        self.cf.CFDataCreate.restype = pointer
        self.cf.CFDataGetLength.argtypes = [pointer]
        self.cf.CFDataGetLength.restype = ctypes.c_long
        self.cf.CFDataGetBytePtr.argtypes = [pointer]
        self.cf.CFDataGetBytePtr.restype = pointer
        self.cf.CFDictionaryCreateMutable.argtypes = [pointer, ctypes.c_long, pointer, pointer]
        self.cf.CFDictionaryCreateMutable.restype = pointer
        self.cf.CFDictionarySetValue.argtypes = [pointer, pointer, pointer]
        self.cf.CFRelease.argtypes = [pointer]
        self.sec.SecItemCopyMatching.argtypes = [pointer, ctypes.POINTER(pointer)]
        self.sec.SecItemCopyMatching.restype = ctypes.c_int32
        self.sec.SecItemAdd.argtypes = [pointer, ctypes.POINTER(pointer)]
        self.sec.SecItemAdd.restype = ctypes.c_int32
        self.sec.SecItemUpdate.argtypes = [pointer, pointer]
        self.sec.SecItemUpdate.restype = ctypes.c_int32
        self.sec.SecItemDelete.argtypes = [pointer]
        self.sec.SecItemDelete.restype = ctypes.c_int32
        self._loaded = True

    def _constant(self, name):
        return ctypes.c_void_p.in_dll(self.sec, name).value

    def _dictionary(self, name, *, value=None, read=False):
        # Null callbacks do not retain objects; keep them alive until the
        # Security call has completed, then release each explicitly.
        dictionary = self.cf.CFDictionaryCreateMutable(None, 0, None, None)
        allocated = [dictionary]

        def string(value):
            ref = self.cf.CFStringCreateWithCString(None, value.encode("utf-8"), 0x08000100)
            allocated.append(ref)
            return ref

        self.cf.CFDictionarySetValue(dictionary, self._constant("kSecClass"), self._constant("kSecClassGenericPassword"))
        self.cf.CFDictionarySetValue(dictionary, self._constant("kSecAttrService"), string(self.service))
        self.cf.CFDictionarySetValue(dictionary, self._constant("kSecAttrAccount"), string(name))
        if value is not None:
            raw = value.encode("utf-8")
            data = self.cf.CFDataCreate(None, ctypes.cast(ctypes.c_char_p(raw), ctypes.c_void_p), len(raw))
            allocated.append(data)
            self.cf.CFDictionarySetValue(dictionary, self._constant("kSecValueData"), data)
        if read:
            truth = ctypes.c_void_p.in_dll(self.cf, "kCFBooleanTrue").value
            self.cf.CFDictionarySetValue(dictionary, self._constant("kSecReturnData"), truth)
            self.cf.CFDictionarySetValue(dictionary, self._constant("kSecMatchLimit"), self._constant("kSecMatchLimitOne"))
        return dictionary, allocated

    def _release(self, refs):
        for ref in reversed(refs):
            self.cf.CFRelease(ref)

    @staticmethod
    def _check(status):
        if status != 0:
            raise LibraryError(f"macOS Keychain denied Instagram credential access (code {status}); unlock the login keychain and retry")

    def get(self, name):
        with self._lock:
            if name in self._cache:
                return self._cache[name]
            self._load()
            query, refs = self._dictionary(name, read=True)
            result = ctypes.c_void_p()
            try:
                status = self.sec.SecItemCopyMatching(query, ctypes.byref(result))
                if status == -25300:  # errSecItemNotFound
                    return None
                self._check(status)
                raw = ctypes.string_at(self.cf.CFDataGetBytePtr(result), self.cf.CFDataGetLength(result))
                value = raw.decode("utf-8")
                self._cache[name] = value
                return value
            finally:
                if result.value:
                    self.cf.CFRelease(result)
                self._release(refs)

    def set(self, name, value):
        if not isinstance(value, str) or not value or len(value) > 65536 or "\x00" in value:
            raise LibraryError("Invalid Instagram credential")
        with self._lock:
            self._load()
            query, refs = self._dictionary(name)
            attributes = self.cf.CFDictionaryCreateMutable(None, 0, None, None)
            raw = value.encode("utf-8")
            data = self.cf.CFDataCreate(None, ctypes.cast(ctypes.c_char_p(raw), ctypes.c_void_p), len(raw))
            try:
                self.cf.CFDictionarySetValue(attributes, self._constant("kSecValueData"), data)
                status = self.sec.SecItemUpdate(query, attributes)
                if status == -25300:
                    self.cf.CFDictionarySetValue(query, self._constant("kSecValueData"), data)
                    status = self.sec.SecItemAdd(query, None)
                self._check(status)
                self._cache[name] = value
            finally:
                self.cf.CFRelease(attributes)
                self.cf.CFRelease(data)
                self._release(refs)

    def delete(self, name):
        with self._lock:
            self._load()
            query, refs = self._dictionary(name)
            try:
                status = self.sec.SecItemDelete(query)
                if status != -25300:
                    self._check(status)
                self._cache.pop(name, None)
            finally:
                self._release(refs)
