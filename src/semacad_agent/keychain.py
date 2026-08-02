from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass, field
from typing import Protocol


class CredentialStore(Protocol):
    def put(self, account: str, secret: str) -> None: ...

    def get(self, account: str) -> str | None: ...

    def delete(self, account: str) -> None: ...


@dataclass
class MemoryCredentialStore:
    """Test-only credential store. Production always uses MacKeychainStore."""

    values: dict[str, str] = field(default_factory=dict)

    def put(self, account: str, secret: str) -> None:
        self.values[account] = secret

    def get(self, account: str) -> str | None:
        return self.values.get(account)

    def delete(self, account: str) -> None:
        self.values.pop(account, None)


class MacKeychainStore:
    SERVICE = "com.semacad.desktop.provider"
    ERR_NOT_FOUND = -25300
    ERR_DUPLICATE = -25299

    def __init__(self, service: str | None = None) -> None:
        path = ctypes.util.find_library("Security")
        if path is None:
            raise RuntimeError("macOS Security framework is unavailable")
        self.service = (service or self.SERVICE).encode("utf-8")
        self.security = ctypes.CDLL(path)
        core_path = ctypes.util.find_library("CoreFoundation")
        if core_path is None:
            raise RuntimeError("CoreFoundation is unavailable")
        self.core = ctypes.CDLL(core_path)
        self.core.CFRelease.argtypes = [ctypes.c_void_p]
        self._configure()

    def _configure(self) -> None:
        self.security.SecKeychainFindGenericPassword.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.POINTER(ctypes.c_uint32),
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.security.SecKeychainFindGenericPassword.restype = ctypes.c_int32
        self.security.SecKeychainAddGenericPassword.argtypes = [
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_char_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        self.security.SecKeychainAddGenericPassword.restype = ctypes.c_int32
        self.security.SecKeychainItemModifyAttributesAndData.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_void_p,
        ]
        self.security.SecKeychainItemModifyAttributesAndData.restype = ctypes.c_int32
        self.security.SecKeychainItemDelete.argtypes = [ctypes.c_void_p]
        self.security.SecKeychainItemDelete.restype = ctypes.c_int32
        self.security.SecKeychainItemFreeContent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.security.SecKeychainItemFreeContent.restype = ctypes.c_int32

    @staticmethod
    def _checked(status: int, action: str) -> None:
        if status != 0:
            raise RuntimeError(f"Keychain {action} failed with OSStatus {status}")

    def _find(self, account: bytes, include_data: bool) -> tuple[int, ctypes.c_void_p, int, ctypes.c_void_p]:
        length = ctypes.c_uint32()
        data = ctypes.c_void_p()
        item = ctypes.c_void_p()
        status = self.security.SecKeychainFindGenericPassword(
            None,
            len(self.service),
            self.service,
            len(account),
            account,
            ctypes.byref(length) if include_data else None,
            ctypes.byref(data) if include_data else None,
            ctypes.byref(item),
        )
        return status, item, length.value, data

    def put(self, account: str, secret: str) -> None:
        if not account or not secret:
            raise ValueError("account and secret must not be empty")
        account_bytes = account.encode("utf-8")
        secret_bytes = secret.encode("utf-8")
        status, item, _, _ = self._find(account_bytes, include_data=False)
        buffer = ctypes.create_string_buffer(secret_bytes)
        if status == 0:
            try:
                result = self.security.SecKeychainItemModifyAttributesAndData(
                    item, None, len(secret_bytes), ctypes.cast(buffer, ctypes.c_void_p)
                )
                self._checked(result, "update")
            finally:
                self.core.CFRelease(item)
            return
        if status != self.ERR_NOT_FOUND:
            self._checked(status, "lookup")
        result = self.security.SecKeychainAddGenericPassword(
            None,
            len(self.service),
            self.service,
            len(account_bytes),
            account_bytes,
            len(secret_bytes),
            ctypes.cast(buffer, ctypes.c_void_p),
            None,
        )
        self._checked(result, "add")

    def get(self, account: str) -> str | None:
        account_bytes = account.encode("utf-8")
        status, item, length, data = self._find(account_bytes, include_data=True)
        if status == self.ERR_NOT_FOUND:
            return None
        self._checked(status, "lookup")
        try:
            return ctypes.string_at(data, length).decode("utf-8")
        finally:
            self.security.SecKeychainItemFreeContent(None, data)
            if item:
                self.core.CFRelease(item)

    def delete(self, account: str) -> None:
        status, item, _, _ = self._find(account.encode("utf-8"), include_data=False)
        if status == self.ERR_NOT_FOUND:
            return
        self._checked(status, "lookup")
        try:
            self._checked(self.security.SecKeychainItemDelete(item), "delete")
        finally:
            self.core.CFRelease(item)
