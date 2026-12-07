"""Handle-based file access prevents symlink/junction substitution at commit time."""

import contextlib
import os
from pathlib import Path


@contextlib.contextmanager
def confined_file(root, target, write=False):
    root, target = Path(root).resolve(), Path(target)
    parts = target.relative_to(root).parts
    if not parts or any(part in {".", ".."} for part in parts):
        raise ValueError("File target required")
    if os.name == "nt":
        import ctypes
        import msvcrt
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.GetFileInformationByHandle.argtypes = [wintypes.HANDLE, wintypes.LPVOID]

        class FileInfo(ctypes.Structure):
            _fields_ = [
                ("attributes", wintypes.DWORD),
                ("creation", wintypes.FILETIME),
                ("access", wintypes.FILETIME),
                ("write", wintypes.FILETIME),
                ("volume", wintypes.DWORD),
                ("size_high", wintypes.DWORD),
                ("size_low", wintypes.DWORD),
                ("links", wintypes.DWORD),
                ("index_high", wintypes.DWORD),
                ("index_low", wintypes.DWORD),
            ]

        invalid = ctypes.c_void_p(-1).value
        handles = []

        def acquire(path, directory=False):
            flags = 0x00200000 | (
                0x02000000 if directory else 0x80
            )  # OPEN_REPARSE_POINT, BACKUP_SEMANTICS
            access = 0x80 if directory else 0x40000000 if write else 0x80000000
            handle = kernel.CreateFileW(
                str(path),
                access,
                3 if directory else 0,
                None,
                1 if write and not directory else 3,
                flags,
                None,
            )
            if handle == invalid:
                raise ctypes.WinError(ctypes.get_last_error())
            info = FileInfo()
            if (
                not kernel.GetFileInformationByHandle(handle, ctypes.byref(info))
                or info.attributes & 0x400
            ):
                kernel.CloseHandle(handle)
                raise PermissionError("Reparse target rejected")
            return handle

        try:
            current = root
            handles.append(acquire(current, True))
            for part in parts[:-1]:
                current = current / part
                if write:
                    current.mkdir(exist_ok=True)
                handles.append(acquire(current, True))
            handle = acquire(current / parts[-1])
            try:
                descriptor = msvcrt.open_osfhandle(
                    handle, os.O_WRONLY if write else os.O_RDONLY
                )
            except Exception:
                kernel.CloseHandle(handle)
                raise
            # File descriptor now owns the native handle. Parent handles exclude delete-sharing.
            with os.fdopen(descriptor, "wb" if write else "rb") as stream:
                yield stream
        finally:
            for handle in reversed(handles):
                kernel.CloseHandle(handle)
    else:
        directories = []
        directory_flags = getattr(os, "O_DIRECTORY") | getattr(os, "O_NOFOLLOW")
        nofollow = getattr(os, "O_NOFOLLOW")
        try:
            descriptor = os.open(root, os.O_RDONLY | directory_flags)
            directories.append(descriptor)
            for part in parts[:-1]:
                if write:
                    try:
                        os.mkdir(part, mode=0o700, dir_fd=descriptor)
                    except FileExistsError:
                        pass
                descriptor = os.open(
                    part, os.O_RDONLY | directory_flags, dir_fd=descriptor
                )
                directories.append(descriptor)
            flags = nofollow | (
                os.O_WRONLY | os.O_CREAT | os.O_EXCL if write else os.O_RDONLY
            )
            leaf = os.open(parts[-1], flags, mode=0o600, dir_fd=descriptor)
            with os.fdopen(leaf, "wb" if write else "rb") as stream:
                yield stream
        finally:
            for descriptor in reversed(directories):
                os.close(descriptor)
