#!/usr/bin/env python3
from pathlib import Path
import argparse
import shutil
import struct


GAME_DLL = Path("/home/myuan/.local/share/Steam/steamapps/common/WulinSH/GameAssembly.dll")
BACKUP_DLL = Path("backups/GameAssembly.dll.original")

# GameManager.CouldQuickLoad RVA 0x409E20.
# PE section il2cpp: VMA 0x180349000, file offset 0x347A00.
COULD_QUICK_LOAD_FILE_OFFSET = 0x409E20 - 0x349000 + 0x347A00
COULD_QUICK_LOAD_ORIGINAL_PREFIX = bytes.fromhex("48 83 EC 28 80 3D 81 6F 29 03 00")
COULD_QUICK_LOAD_PATCH = bytes.fromhex("B0 01 C3")  # mov al, 1; ret

IMAGE_BASE = 0x180000000
IL2CPP_VA = 0x180349000
IL2CPP_FILE_OFFSET = 0x347A00

# HotKeyManager.Update gets the first 5 bytes replaced by a jump to a small
# static hook placed in the zero padding at the end of the il2cpp raw section.
HOTKEY_MANAGER_UPDATE_VA = 0x182B0FD20
HOTKEY_MANAGER_UPDATE_FILE_OFFSET = HOTKEY_MANAGER_UPDATE_VA - IL2CPP_VA + IL2CPP_FILE_OFFSET
HOTKEY_MANAGER_UPDATE_ORIGINAL = bytes.fromhex("48 89 5C 24 10")
HOTKEY_MANAGER_UPDATE_RETURN_VA = HOTKEY_MANAGER_UPDATE_VA + len(HOTKEY_MANAGER_UPDATE_ORIGINAL)

HOTKEY_UPDATE_HOOK_VA = 0x182B678DC
HOTKEY_UPDATE_HOOK_FILE_OFFSET = HOTKEY_UPDATE_HOOK_VA - IL2CPP_VA + IL2CPP_FILE_OFFSET
HOTKEY_UPDATE_HOOK_SIZE = 0x80

INPUT_GET_KEY_DOWN_VA = 0x182AF5AF0
GAME_MANAGER_QUICK_LOAD_VA = 0x1804123A0

IL2CPP_SECTION_NAME = b"il2cpp\x00\x00"
IL2CPP_SECTION_VSIZE_PATCHED = HOTKEY_UPDATE_HOOK_VA - IL2CPP_VA + HOTKEY_UPDATE_HOOK_SIZE


def rel32(src_va: int, dst_va: int, instruction_size: int = 5) -> bytes:
    return struct.pack("<i", dst_va - (src_va + instruction_size))


def jump(src_va: int, dst_va: int) -> bytes:
    return b"\xE9" + rel32(src_va, dst_va)


def call(src_va: int, dst_va: int) -> bytes:
    return b"\xE8" + rel32(src_va, dst_va)


def build_hotkey_update_hook() -> bytes:
    code = bytearray()
    code += b"\x51"  # push rcx; preserve HotKeyManager this
    code += b"\x48\x83\xEC\x20"  # sub rsp, 0x20; Windows x64 shadow space
    code += b"\xB9\x21\x01\x00\x00"  # mov ecx, 289; UnityEngine.KeyCode.F8
    code += b"\x33\xD2"  # xor edx, edx
    code += call(HOTKEY_UPDATE_HOOK_VA + len(code), INPUT_GET_KEY_DOWN_VA)
    code += b"\x84\xC0"  # test al, al
    code += b"\x74\x0D"  # je continue_original
    code += b"\x33\xC9"  # xor ecx, ecx
    code += call(HOTKEY_UPDATE_HOOK_VA + len(code), GAME_MANAGER_QUICK_LOAD_VA)
    code += b"\x48\x83\xC4\x20"  # add rsp, 0x20
    code += b"\x59"  # pop rcx
    code += b"\xC3"  # ret
    code += b"\x48\x83\xC4\x20"  # continue_original: add rsp, 0x20
    code += b"\x59"  # pop rcx
    code += HOTKEY_MANAGER_UPDATE_ORIGINAL
    code += jump(HOTKEY_UPDATE_HOOK_VA + len(code), HOTKEY_MANAGER_UPDATE_RETURN_VA)
    return bytes(code)


def patch_il2cpp_virtual_size(data: bytearray) -> None:
    pe_offset = struct.unpack_from("<I", data, 0x3C)[0]
    coff_offset = pe_offset + 4
    section_count = struct.unpack_from("<H", data, coff_offset + 2)[0]
    optional_header_size = struct.unpack_from("<H", data, coff_offset + 16)[0]
    section_table = coff_offset + 20 + optional_header_size

    for index in range(section_count):
        section_offset = section_table + index * 40
        name = data[section_offset : section_offset + 8]
        if name != IL2CPP_SECTION_NAME:
            continue
        old_size = struct.unpack_from("<I", data, section_offset + 8)[0]
        if old_size > IL2CPP_SECTION_VSIZE_PATCHED:
            return
        struct.pack_into("<I", data, section_offset + 8, IL2CPP_SECTION_VSIZE_PATCHED)
        return

    raise RuntimeError("il2cpp section not found")


def patch() -> None:
    if not BACKUP_DLL.exists():
        BACKUP_DLL.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(GAME_DLL, BACKUP_DLL)

    data = bytearray(GAME_DLL.read_bytes())
    start = COULD_QUICK_LOAD_FILE_OFFSET
    original = data[start : start + len(COULD_QUICK_LOAD_ORIGINAL_PREFIX)]
    already = data[start : start + len(COULD_QUICK_LOAD_PATCH)] == COULD_QUICK_LOAD_PATCH
    if not already and original != COULD_QUICK_LOAD_ORIGINAL_PREFIX:
        raise RuntimeError(
            f"unexpected bytes at 0x{start:x}: {original.hex(' ')}"
        )

    data[start : start + len(COULD_QUICK_LOAD_PATCH)] = COULD_QUICK_LOAD_PATCH

    patch_il2cpp_virtual_size(data)

    update_jump = jump(HOTKEY_MANAGER_UPDATE_VA, HOTKEY_UPDATE_HOOK_VA)
    start = HOTKEY_MANAGER_UPDATE_FILE_OFFSET
    original = data[start : start + len(HOTKEY_MANAGER_UPDATE_ORIGINAL)]
    already = data[start : start + len(update_jump)] == update_jump
    if not already and original != HOTKEY_MANAGER_UPDATE_ORIGINAL:
        raise RuntimeError(
            f"unexpected bytes at 0x{start:x}: {original.hex(' ')}"
        )
    data[start : start + len(update_jump)] = update_jump

    hook = build_hotkey_update_hook()
    start = HOTKEY_UPDATE_HOOK_FILE_OFFSET
    old_hook = data[start : start + len(hook)]
    if old_hook != hook and any(old_hook):
        raise RuntimeError(f"hook cave is not empty at 0x{start:x}")
    data[start : start + len(hook)] = hook

    GAME_DLL.write_bytes(data)
    print(f"patched CouldQuickLoad at file offset 0x{COULD_QUICK_LOAD_FILE_OFFSET:x}")
    print(f"patched HotKeyManager.Update at file offset 0x{HOTKEY_MANAGER_UPDATE_FILE_OFFSET:x}")
    print(f"wrote F8 quick-load hook at file offset 0x{HOTKEY_UPDATE_HOOK_FILE_OFFSET:x}")


def restore() -> None:
    if not BACKUP_DLL.exists():
        raise RuntimeError(f"backup not found: {BACKUP_DLL}")
    shutil.copy2(BACKUP_DLL, GAME_DLL)
    print(f"restored {GAME_DLL}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["patch", "restore"])
    args = parser.parse_args()
    if args.action == "patch":
        patch()
    else:
        restore()


if __name__ == "__main__":
    main()
