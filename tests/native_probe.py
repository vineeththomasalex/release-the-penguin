"""Exercise only this project's GUI windows, without whole-desktop capture."""

import argparse
import ctypes as C
import hashlib
import json
import os
import pathlib
import struct
import subprocess
import time
import zlib


def png(path, width, height, rgba):
    def chunk(kind, value):
        return struct.pack(">I", len(value)) + kind + value + struct.pack(">I", zlib.crc32(kind + value))
    rows = b"".join(b"\0" + rgba[y * width * 4:(y + 1) * width * 4] for y in range(height))
    path.write_bytes(b"\x89PNG\r\n\x1a\n" +
                     chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)) +
                     chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


def wait_for(check, process, timeout=8):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = check()
        if value:
            return value
        if process.poll() is not None:
            raise RuntimeError(f"Native process exited before GUI readiness: {process.returncode}")
        time.sleep(0.05)
    raise TimeoutError("Native window did not become ready")


def declare(library, name, result, *arguments):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = arguments
    return function


def left_edge(pixels, width, color):
    positions = [i // 4 % width for i in range(0, len(pixels), 4) if pixels[i:i + 4] == color]
    assert positions, "Expected drawing color not found"
    return min(positions)


def penguin_digest(pixels, width, shift):
    # The area between the open panes should exactly match the Linux drawing.
    digest = hashlib.sha256()
    for y in range(16, 156):
        start = 4 * (y * width + 40 + shift)
        digest.update(pixels[start:start + 120 * 4])
    return digest.hexdigest()


def windows(binary, output):
    from ctypes import wintypes as W
    user = C.WinDLL("user32.dll", winmode=0x800)
    gdi = C.WinDLL("gdi32.dll", winmode=0x800)
    kernel = C.WinDLL("kernel32.dll", winmode=0x800)
    psapi = C.WinDLL("psapi.dll", winmode=0x800)
    ptr = C.c_void_p
    callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    enum = declare(user, "EnumWindows", W.BOOL, callback, W.LPARAM)
    get_pid = declare(user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
    get_class = declare(user, "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
    get_rect = declare(user, "GetClientRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
    get_dc = declare(user, "GetDC", ptr, W.HWND)
    release_dc = declare(user, "ReleaseDC", C.c_int, W.HWND, ptr)
    compatible = declare(gdi, "CreateCompatibleDC", ptr, ptr)
    bitmap = declare(gdi, "CreateCompatibleBitmap", ptr, ptr, C.c_int, C.c_int)
    select = declare(gdi, "SelectObject", ptr, ptr, ptr)
    print_window = declare(user, "PrintWindow", W.BOOL, W.HWND, ptr, W.UINT)
    dibits = declare(gdi, "GetDIBits", C.c_int, ptr, ptr, W.UINT, W.UINT, ptr, ptr, W.UINT)
    delete_object = declare(gdi, "DeleteObject", W.BOOL, ptr)
    delete_dc = declare(gdi, "DeleteDC", W.BOOL, ptr)
    post = declare(user, "PostMessageW", W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
    invalidate = declare(user, "InvalidateRect", W.BOOL, W.HWND, ptr, W.BOOL)
    update = declare(user, "UpdateWindow", W.BOOL, W.HWND)

    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
    process = subprocess.Popen([str(binary)], env=environment)
    hwnd = None
    try:
        def find():
            matches = []
            @callback
            def visit(handle, _):
                pid = W.DWORD()
                get_pid(handle, C.byref(pid))
                name = C.create_unicode_buffer(128)
                get_class(handle, name, len(name))
                if pid.value == process.pid and name.value == "Penguin":
                    matches.append(handle)
                return True
            enum(visit, 0)
            return matches[0] if matches else None
        hwnd = wait_for(find, process)
        time.sleep(0.3)

        def capture(name):
            rect = W.RECT()
            assert get_rect(hwnd, C.byref(rect))
            width, height = rect.right, rect.bottom
            assert 0 < width <= 1024 and 0 < height <= 1024
            source = get_dc(hwnd)
            memory = compatible(source)
            image = bitmap(source, width, height)
            old = select(memory, image)
            try:
                assert print_window(hwnd, memory, 3), "Project-window capture failed"
                select(memory, old)
                info = C.create_string_buffer(44)
                struct.pack_into("<IiiHHIIiiII", info, 0, 40, width, -height, 1, 32, 0, 0, 0, 0, 0, 0)
                pixels = C.create_string_buffer(width * height * 4)
                assert dibits(memory, image, 0, height, pixels, info, 0) == height
                raw = pixels.raw
                rgba = bytearray(len(raw))
                for i in range(0, len(raw), 4):
                    rgba[i:i + 4] = bytes((raw[i + 2], raw[i + 1], raw[i], 255))
                png(output / name, width, height, rgba)
                return bytes(rgba)
            finally:
                delete_object(image)
                delete_dc(memory)
                release_dc(hwnd, source)
        before = capture("windows-before.png")
        blue = bytes((0, 120, 232, 255))
        rect = W.RECT()
        assert get_rect(hwnd, C.byref(rect))
        assert before.count(blue) == 4 * 56 * 64, "Window panes were not drawn"
        orange = bytes((255, 174, 34, 255))
        assert before.count(orange) == (16 + 12 + 12) * 12, "Expected the beak and inner edges of both feet"
        assert post(hwnd, 0x201, 1, (80 << 16) | 80)
        assert post(hwnd, 0x202, 0, (80 << 16) | 80)
        time.sleep(0.2)
        after = capture("windows-after.png")
        assert after.count(blue) == 4 * 16 * 64, "Click did not open both sides"
        assert after.count(orange) == (16 + 32 + 32) * 12, "Feet should appear when the panes open"
        invalidate(hwnd, None, True)
        update(hwnd)
        assert capture("windows-repaint.png") == after, "Repaint lost the clicked state"

        open_process = declare(kernel, "OpenProcess", ptr, W.DWORD, W.BOOL, W.DWORD)
        close_handle = declare(kernel, "CloseHandle", W.BOOL, ptr)
        modules = declare(psapi, "EnumProcessModules", W.BOOL, ptr, C.POINTER(ptr), W.DWORD, C.POINTER(W.DWORD))
        class Memory(C.Structure):
            _fields_ = [("base", ptr), ("allocation", ptr), ("allocation_protect", W.DWORD),
                        ("partition", W.WORD), ("size", C.c_size_t), ("state", W.DWORD),
                        ("protect", W.DWORD), ("type", W.DWORD)]
        query = declare(kernel, "VirtualQueryEx", C.c_size_t, ptr, ptr, C.POINTER(Memory), C.c_size_t)
        handle = open_process(0x410, False, process.pid)
        assert handle
        try:
            module_list = (ptr * 256)()
            needed = W.DWORD()
            assert modules(handle, module_list, C.sizeof(module_list), C.byref(needed))
            base = module_list[0]
            assert base != 0x140000000, "ASLR did not relocate the test image"
            protections = {}
            for name, offset, expected in (("code", 0x1000, 0x20), ("metadata", 0x2000, 2), ("data", 0x3000, 4)):
                memory = Memory()
                assert query(handle, base + offset, C.byref(memory), C.sizeof(memory))
                assert memory.protect & 255 == expected, (name, memory.protect)
                protections[name] = memory.protect
        finally:
            close_handle(handle)
        assert post(hwnd, 0x10, 0, 0)
        assert process.wait(timeout=5) == 0
        return {"platform": "Windows", "nativeGui": True, "click": True, "repaint": True,
                "penguinDigest": penguin_digest(after, rect.right, left_edge(after, rect.right, blue) - 24),
                "leftEdges": [left_edge(frame, rect.right, blue) for frame in (before, after)],
                "cleanClose": True, "relocated": True, "pageProtections": protections}
    finally:
        if process.poll() is None:
            if hwnd:
                post(hwnd, 0x10, 0, 0)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def linux(binary, output):
    assert os.getuid() != 0, "Do not run native tests as root"
    x = C.CDLL("libX11.so.6")
    ptr, ul, integer = C.c_void_p, C.c_ulong, C.c_int
    open_display = declare(x, "XOpenDisplay", ptr, C.c_char_p)
    close_display = declare(x, "XCloseDisplay", integer, ptr)
    root_window = declare(x, "XDefaultRootWindow", ul, ptr)
    query_tree = declare(x, "XQueryTree", integer, ptr, ul, C.POINTER(ul), C.POINTER(ul), C.POINTER(C.POINTER(ul)), C.POINTER(C.c_uint))
    fetch_name = declare(x, "XFetchName", integer, ptr, ul, C.POINTER(ptr))
    free = declare(x, "XFree", integer, ptr)
    get_image = declare(x, "XGetImage", ptr, ptr, ul, integer, integer, C.c_uint, C.c_uint, ul, integer)
    get_pixel = declare(x, "XGetPixel", ul, ptr, integer, integer)
    destroy_image = declare(x, "XDestroyImage", integer, ptr)
    send_event = declare(x, "XSendEvent", integer, ptr, ul, integer, C.c_long, ptr)
    flush = declare(x, "XSync", integer, ptr, integer)
    atom = declare(x, "XInternAtom", ul, ptr, C.c_char_p, integer)
    clear = declare(x, "XClearArea", integer, ptr, ul, integer, integer, C.c_uint, C.c_uint, integer)
    display = open_display(None)
    assert display, "Test X display is unavailable"
    root = root_window(display)

    def children(parent_window=root, depth=0):
        root_out, parent, count = ul(), ul(), C.c_uint()
        values = C.POINTER(ul)()
        assert query_tree(display, parent_window, C.byref(root_out), C.byref(parent), C.byref(values), C.byref(count))
        assert count.value <= 1024
        result = set(values[i] for i in range(count.value))
        if values:
            free(values)
        if depth < 3:
            for child in tuple(result):
                result.update(children(child, depth + 1))
        return result
    existing = children()
    environment = {key: os.environ[key] for key in ("DISPLAY", "XAUTHORITY", "HOME") if key in os.environ}
    environment.update(PATH="/usr/bin:/bin", LANG="C.UTF-8")
    process = subprocess.Popen([str(binary)], env=environment)
    try:
        def find():
            flush(display, 0)
            for window in children() - existing:
                name = ptr()
                if fetch_name(display, window, C.byref(name)) and name:
                    value = C.string_at(name)
                    free(name)
                    if value == b"Linux - click the penguin":
                        return window
            return None
        window = wait_for(find, process)
        time.sleep(0.2)

        def capture(name):
            flush(display, 0)
            image = get_image(display, window, 0, 0, 200, 192, ul(-1), 2)
            assert image
            try:
                rgba = bytearray()
                for y in range(192):
                    for column in range(200):
                        value = get_pixel(image, column, y)
                        rgba.extend(((value >> 16) & 255, (value >> 8) & 255, value & 255, 255))
                png(output / name, 200, 192, rgba)
                return bytes(rgba)
            finally:
                destroy_image(image)
        before = capture("linux-before.png")
        assert before.count(bytes((255, 174, 34, 255))) > 100, "Penguin was not drawn"
        event = C.create_string_buffer(192)
        struct.pack_into("<i", event, 0, 4)
        struct.pack_into("<QQ", event, 24, display, window)
        struct.pack_into("<Q", event, 40, root)
        struct.pack_into("<iiiiIIi", event, 64, 80, 80, 80, 80, 0, 1, 1)
        assert send_event(display, window, 0, 4, event)
        flush(display, 0)
        time.sleep(0.2)
        after = capture("linux-after.png")
        ink = bytes((24, 24, 24, 255))
        edges = [left_edge(frame, 200, ink) for frame in (before, after)]
        wing = 4 * (56 * 200 + edges[0])
        assert before[wing:wing + 4] != ink and after[wing:wing + 4] == ink, "Click did not raise the flippers"
        clear(display, window, 0, 0, 0, 0, 1)
        flush(display, 0)
        time.sleep(0.2)
        assert capture("linux-repaint.png") == after, "Linux repaint lost state"
        maps = pathlib.Path(f"/proc/{process.pid}/maps").read_text()
        assert not any("rwx" in line.split()[1] for line in maps.splitlines()), "RWX process mapping"
        own = [line for line in maps.splitlines() if str(binary) in line]
        assert own and any("r-xp" in line for line in own)
        assert any("r--p" in line for line in own), "RELRO was not applied"
        base = int(own[0].split("-")[0], 16)
        function_address = base + 0x3000
        mapping = next(line for line in maps.splitlines()
                       if int(line.split("-")[0], 16) <= function_address <
                       int(line.split()[0].split("-")[1], 16))
        assert mapping.split()[1] == "r--p", "Resolved X11 function table is writable"
        event = C.create_string_buffer(192)
        struct.pack_into("<i", event, 0, 33)
        struct.pack_into("<QQ", event, 24, display, window)
        struct.pack_into("<Q", event, 40, atom(display, b"WM_PROTOCOLS", 0))
        struct.pack_into("<i", event, 48, 32)
        struct.pack_into("<Q", event, 56, atom(display, b"WM_DELETE_WINDOW", 0))
        assert send_event(display, window, 0, 0, event)
        flush(display, 0)
        assert process.wait(timeout=5) == 0
        return {"platform": "Linux", "nativeGui": True, "click": True, "repaint": True,
                "penguinDigest": penguin_digest(before, 200, edges[0] - 44),
                "leftEdges": edges,
                "cleanClose": True, "pie": True, "relro": True, "functionTableReadOnly": True,
                "rwxMappings": False}
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        close_display(display)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=pathlib.Path)
    parser.add_argument("--output", type=pathlib.Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    binary = args.binary.resolve(strict=True)
    result = (windows if os.name == "nt" else linux)(binary, args.output)
    result["sha256"] = hashlib.sha256(binary.read_bytes()).hexdigest()
    (args.output / "native-result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
