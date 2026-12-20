"""Контроль доступа к локальному файлу ключа через DACL Windows."""

import logging
import msvcrt
import os
from pathlib import Path

import win32api
import win32con as con
import win32file as files
import win32security as security
import winerror

LOG = logging.getLogger(__name__)


def _private(handle, user) -> bool:
    sd = security.GetSecurityInfo(handle, security.SE_FILE_OBJECT, security.DACL_SECURITY_INFORMATION)
    acl = sd.GetSecurityDescriptorDacl()
    control, _ = sd.GetSecurityDescriptorControl()
    if not control & security.SE_DACL_PROTECTED or acl is None or acl.GetAceCount() != 1:
        return False
    return acl.GetAce(0) == ((security.ACCESS_ALLOWED_ACE_TYPE, 0), files.FILE_ALL_ACCESS, user)


def _grant(user):
    acl = security.ACL()
    acl.AddAccessAllowedAce(security.ACL_REVISION, files.FILE_ALL_ACCESS, user)
    return acl


def descriptor(path: Path, *, create: bool) -> int:
    """Проверяем права через тот же дескриптор, через который читаем или пишем файл."""
    try:
        token = security.OpenProcessToken(win32api.GetCurrentProcess(), con.TOKEN_QUERY)
        try:
            user = security.GetTokenInformation(token, security.TokenUser)[0]
        finally:
            token.Close()
        attrs = None
        if create:
            attrs = security.SECURITY_ATTRIBUTES()
            sd = attrs.SECURITY_DESCRIPTOR
            sd.SetSecurityDescriptorDacl(True, _grant(user), False)
            sd.SetSecurityDescriptorControl(security.SE_DACL_PROTECTED, security.SE_DACL_PROTECTED)
        handle = files.CreateFile(
            str(path),
            (files.GENERIC_WRITE if create else files.GENERIC_READ) | con.READ_CONTROL | con.WRITE_DAC,
            0 if create else files.FILE_SHARE_READ,
            attrs,
            files.CREATE_NEW if create else files.OPEN_EXISTING,
            files.FILE_FLAG_OPEN_REPARSE_POINT,
            None,
        )
        try:
            info = files.GetFileInformationByHandle(handle)
            if info[0] & con.FILE_ATTRIBUTE_REPARSE_POINT:
                raise PermissionError("Unexpected link for engineer secret")
            if not _private(handle, user):
                if info[7] != 1:
                    raise PermissionError("Cannot change permissions on a shared file")
                security.SetSecurityInfo(
                    handle, security.SE_FILE_OBJECT,
                    security.DACL_SECURITY_INFORMATION | security.PROTECTED_DACL_SECURITY_INFORMATION,
                    None, None, _grant(user), None,
                )
                if not _private(handle, user):
                    raise PermissionError("Cannot restrict access to the engineer secret")
                LOG.warning("engineer-link: restricted %s to the service account", path)
            flags = os.O_BINARY | (os.O_WRONLY if create else os.O_RDONLY)
            fd = msvcrt.open_osfhandle(int(handle), flags)
            handle.Detach()  # The CRT file descriptor owns the handle now.
            return fd
        except BaseException:
            handle.Close()
            if create:
                path.unlink(missing_ok=True)
            raise
    except security.error as exc:
        if create and exc.winerror in {winerror.ERROR_FILE_EXISTS, winerror.ERROR_ALREADY_EXISTS}:
            raise FileExistsError(str(path)) from exc
        raise OSError(exc.winerror, exc.strerror) from exc
