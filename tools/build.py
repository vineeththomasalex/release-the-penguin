"""Link one address-relative drawing core for two native views of one file."""

import hashlib
import json
import pathlib
import shutil
import struct
import subprocess

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / "build"
ASSETS = ROOT / "site" / "assets"
MARKER = b"===CUT_HERE_TO_RELEASE_THE_PENGUIN==="
WIN_BASE = 0x140000000
CUT = 512
TEXT_RVA = 0x1000
RDATA_RVA = 0x2000
TEXT_SIZE = 5 * 512
RDATA_SIZE = 2 * 512
BODY_SIZE = TEXT_SIZE + RDATA_SIZE
ORIGIN = 16


def align(value, boundary):
    return (value + boundary - 1) & -boundary


def run(*args):
    executable = shutil.which(str(args[0]))
    if executable is None:
        raise FileNotFoundError(f"Required tool not found: {args[0]}")
    result = subprocess.run(
        [executable, *(str(arg) for arg in args[1:])], capture_output=True, text=True
    )
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed ({result.returncode}):\n{result.stderr}\n{result.stdout}")
    return result.stdout


def assemble(address, symbols, origin, output):
    output.mkdir(parents=True, exist_ok=True)
    objects = []
    for name in ("windows", "shared", "linux"):
        obj = output / f"{name}.o"
        defines = [f"-DDRAW_ORIGIN={origin}"] if name == "shared" else []
        run("clang", "-c", "-target", "x86_64-linux-gnu", *defines,
            ROOT / "src" / f"{name}.S", "-o", obj)
        objects.append(obj)
    linked = output / "combined.linked"
    raw = output / "combined.text"
    args = ["ld.lld", "--entry=start", "--image-base=0",
            f"--section-start=.text={address:#x}", "-o", linked, *objects]
    args.extend(f"--defsym={key}={value:#x}" for key, value in symbols.items())
    run(*args)
    run("llvm-objcopy", "-O", "binary", "--only-section=.text", linked, raw)
    names = {}
    for line in run("llvm-nm", "--defined-only", "--extern-only", linked).splitlines():
        fields = line.split()
        if len(fields) == 3:
            names[fields[2]] = int(fields[0], 16)
    return raw.read_bytes(), names


def windows_imports():
    imports = {
        "KERNEL32.dll": ["GetModuleHandleA", "ExitProcess"],
        "USER32.dll": [
            "RegisterClassA", "CreateWindowExA", "GetMessageA", "DispatchMessageA",
            "DefWindowProcA", "InvalidateRect", "PostQuitMessage", "BeginPaint",
            "EndPaint", "FillRect", "MessageBoxA",
        ],
        "GDI32.dll": ["GetStockObject", "SetDCBrushColor"],
    }
    data = bytearray(20 * (len(imports) + 1))
    # Link in ELF coordinates. The PE maps the entire code span TEXT_RVA higher.
    symbols = {"state": 0x3000 - TEXT_RVA}
    table_size = sum((len(functions) + 1) * 8 for functions in imports.values())
    lookup = len(data)
    iat = lookup + table_size
    data.extend(bytes(2 * table_size))
    for index, (dll, functions) in enumerate(imports.items()):
        name_rva = RDATA_RVA + len(data)
        data.extend(dll.encode("ascii") + b"\0")
        hints = []
        for function in functions:
            data.extend(bytes(len(data) % 2))
            symbols[function] = RDATA_RVA + iat + 8 * len(hints) - TEXT_RVA
            hints.append(RDATA_RVA + len(data))
            data.extend(b"\0\0" + function.encode("ascii") + b"\0")
        table = struct.pack(f"<{len(hints) + 1}Q", *hints, 0)
        data[lookup:lookup + len(table)] = table
        data[iat:iat + len(table)] = table
        struct.pack_into("<IIIII", data, index * 20, RDATA_RVA + lookup,
                         0, 0, name_rva, RDATA_RVA + iat)
        lookup += len(table)
        iat += len(table)
    data.extend(b"\0" * (align(len(data), 8) - len(data)))
    symbols["callback_address"] = RDATA_RVA + len(data) - TEXT_RVA
    directories = {1: (RDATA_RVA, 20 * (len(imports) + 1)), 12: (RDATA_RVA + lookup, table_size)}
    return data, symbols, directories


def windows_headers(data, directories, names, text_length):
    anchor = len(data)
    data.extend(struct.pack("<Q", WIN_BASE + TEXT_RVA + names["window_proc"]))
    frames = [("start", 184, 7), ("window_proc", 168, 7), ("gdi_rect", 56, 4),
              ("fatal", 40, 4), ("draw_core", 88, 4)]
    exception_offset = len(data)
    directories[3] = (RDATA_RVA + exception_offset, 12 * len(frames))
    data.extend(bytes(12 * len(frames)))
    for index, (name, frame, prologue) in enumerate(frames):
        unwind_offset = len(data)
        if frame <= 128:
            data.extend(bytes([1, prologue, 1, 0, prologue, ((frame // 8 - 1) << 4) | 2, 0, 0]))
        else:
            data.extend(bytes([1, prologue, 2, 0, prologue, 1]) + struct.pack("<H", frame // 8))
        struct.pack_into("<III", data, exception_offset + index * 12,
                         TEXT_RVA + names[name], TEXT_RVA + names[f"{name}_end"], RDATA_RVA + unwind_offset)
    directories[5] = (RDATA_RVA + len(data), 12)
    data.extend(struct.pack("<IIHH", RDATA_RVA, 12, 0xA000 | anchor, 0))
    image = bytearray(CUT)
    image[:2] = b"MZ"
    struct.pack_into("<I", image, 0x3C, 0x40)
    image[0x40:0x44] = b"PE\0\0"
    struct.pack_into("<HHIIIHH", image, 0x44, 0x8664, 3, 0, 0, 0, 240, 0x22)
    optional = 0x58
    struct.pack_into("<HBBIIIIIQ", image, optional, 0x20B, 0, 0,
                     TEXT_SIZE, RDATA_SIZE, 4, TEXT_RVA + names["start"], TEXT_RVA, WIN_BASE)
    struct.pack_into("<IIHHHHHH", image, optional + 32, 4096, 512, 6, 0, 0, 0, 6, 0)
    struct.pack_into("<IIIIHHQQQQII", image, optional + 52,
                     0, 0x4000, 512, 0, 2, 0x160, 0x100000, 0x1000,
                     0x100000, 0x1000, 0, 16)
    for index, entry in directories.items():
        struct.pack_into("<II", image, optional + 112 + index * 8, *entry)
    section_offset = optional + 240
    sections = [
        (b".text", text_length, TEXT_RVA, TEXT_SIZE, CUT, 0x60000020),
        (b".rdata", RDATA_SIZE, RDATA_RVA, RDATA_SIZE, CUT + TEXT_SIZE, 0x40000040),
        (b".data", 4, 0x3000, 0, 0, 0xC0000080),
    ]
    for index, (name, size, rva, raw_size, raw, flags) in enumerate(sections):
        struct.pack_into("<8sIIIIIIHHI", image, section_offset + 40 * index,
                         name, size, rva, raw_size, raw, 0, 0, 0, 0, flags)
    if section_offset + 40 * len(sections) > CUT - len(MARKER):
        raise ValueError("Marker overlaps PE section headers")
    image[-len(MARKER):] = MARKER
    return image


def build_image(origin=ORIGIN, output=OUT):
    header_size = 64 + 7 * 56
    prefix = bytearray(header_size)
    interpreter_offset = len(prefix)
    interpreter = b"/lib64/ld-linux-x86-64.so.2\0"
    prefix.extend(interpreter)
    strings_offset = len(prefix)
    strings = b"\0libc.so.6\0libX11.so.6\0__libc_start_main\0dlsym\0"
    prefix.extend(strings)
    string_offsets = {name: strings.index(name.encode() + b"\0")
                      for name in ("libc.so.6", "libX11.so.6", "__libc_start_main", "dlsym")}
    prefix.extend(b"\0" * (align(len(prefix), 8) - len(prefix)))
    symbols_offset = len(prefix)
    prefix.extend(b"\0" * 24)
    for name in ("__libc_start_main", "dlsym"):
        prefix.extend(struct.pack("<IBBHQQ", string_offsets[name], 0x12, 0, 0, 0, 0))
    hash_offset = len(prefix)
    prefix.extend(struct.pack("<IIIIII", 1, 3, 1, 0, 2, 0))
    rela_offset = len(prefix)
    prefix.extend(b"\0" * 48)
    text_offset = len(prefix)
    entries = [
        (1, string_offsets["libc.so.6"]), (1, string_offsets["libX11.so.6"]),
        (4, hash_offset), (5, strings_offset), (6, symbols_offset),
        (10, len(strings)), (11, 24), (7, rela_offset), (8, 48), (9, 24),
        (21, 0), (30, 8), (0x6FFFFFFB, 0x08000001), (0, 0),
    ]
    dynamic = b"".join(struct.pack("<qQ", tag, value) for tag, value in entries)
    got_offset = BODY_SIZE - 16
    dynamic_offset = got_offset - len(dynamic)
    got_address = got_offset + 0x1000
    metadata, symbols, directories = windows_imports()
    symbols.update(libc_start=got_address, dlsym_slot=got_address + 8, functions=0x3000)
    code, names = assemble(text_offset, symbols, origin, output)
    code_end = text_offset + len(code)
    pe = windows_headers(metadata, directories, names, code_end)
    if code_end > TEXT_SIZE or len(metadata) > dynamic_offset - TEXT_SIZE:
        raise ValueError(f"Layout overflow: text {code_end}/{TEXT_SIZE}, "
                         f"PE tables {len(metadata)}/{dynamic_offset - TEXT_SIZE}")
    image = prefix + code
    image.extend(bytes(TEXT_SIZE - code_end))
    image.extend(metadata)
    image.extend(bytes(dynamic_offset - len(image)))
    image.extend(dynamic + bytes(16))
    for index in range(2):
        struct.pack_into("<QQq", image, rela_offset + index * 24,
                         got_address + index * 8, ((index + 1) << 32) | 6, 0)
    ident = b"\x7fELF\x02\x01\x01" + b"\0" * 9
    struct.pack_into("<16sHHIQQQIHHHHHH", image, 0, ident, 3, 62, 1,
                     names["linux_start"], 64, 0, 0, 64, 56, 7, 0, 0, 0)
    dynamic_address = 0x1000 + dynamic_offset
    program_headers = [
        (6, 4, 64, 64, 7 * 56, 7 * 56, 8),
        (3, 4, interpreter_offset, interpreter_offset, len(interpreter), len(interpreter), 1),
        (1, 5, 0, 0, code_end, code_end, 4096),
        (1, 6, dynamic_offset, dynamic_address, len(image) - dynamic_offset, 0x4000 - dynamic_address, 4096),
        (2, 6, dynamic_offset, dynamic_address, len(dynamic), len(dynamic), 8),
        (0x6474E551, 6, 0, 0, 0, 0, 16),
        (0x6474E552, 4, dynamic_offset, dynamic_address, len(image) - dynamic_offset, 0x2000 - dynamic_address, 1),
    ]
    for index, (kind, flags, offset, address, file_size, memory_size, alignment) in enumerate(program_headers):
        struct.pack_into("<IIQQQQQQ", image, 64 + index * 56,
                         kind, flags, offset, address, address, file_size, memory_size, alignment)
    original = bytes(pe + image)
    if original.count(MARKER) != 1:
        raise ValueError("Cut marker must occur exactly once")
    spans = [
        (0, "PE headers", "header"),
        (CUT - len(MARKER), "Cut marker", "marker"),
        (CUT, "ELF headers / interpreter", "header"),
        (CUT + strings_offset, "ELF dynamic symbols / relocations", "metadata"),
        (CUT + names["start"], "Windows adapter / GDI", "windows"),
        (CUT + names["draw_core"], "Shared renderer + click toggle", "shared"),
        (CUT + names["palette"], "Shared RGB palette", "palette"),
        (CUT + names["penguin"], "Shared penguin geometry", "penguin"),
        (CUT + names["panes"], "Windows pane overlay", "panes"),
        (CUT + names["scene_end"], "Linker alignment", "padding"),
        (CUT + names["linux_start"], "Linux adapter / Xlib", "linux"),
        (CUT + code_end, "PE file alignment", "padding"),
        (CUT + TEXT_SIZE, "Windows imports / unwind / relocations", "metadata"),
        (CUT + TEXT_SIZE + len(metadata), "Table alignment", "padding"),
        (CUT + dynamic_offset, "ELF dynamic table / GOT", "metadata"),
    ]
    regions = []
    for index, (start, name, kind) in enumerate(spans):
        end = spans[index + 1][0] if index + 1 < len(spans) else len(original)
        if start == end and kind == "padding":
            continue
        if start >= end:
            raise ValueError(f"Invalid byte range for {name}")
        regions.append({"start": start, "end": end, "name": name, "kind": kind})
    linux_regions = [{**r, "start": r["start"] - CUT, "end": r["end"] - CUT} for r in regions[2:]]
    core = image[names["draw_core"]:names["palette"]]
    manifest = {
        "schema": 3, "name": "Release the Penguin", "architecture": "x86-64",
        "marker": MARKER.decode("ascii"), "markerOffset": CUT - len(MARKER), "cutOffset": CUT,
        "originalSize": len(original), "linuxSize": len(image), "budget": 4096,
        "originalSha256": hashlib.sha256(original).hexdigest(),
        "linuxSha256": hashlib.sha256(image).hexdigest(),
        "sharedSha256": hashlib.sha256(core).hexdigest(),
        "calls": {key: CUT + names[key] for key in
                  ("windows_draw_call", "linux_draw_call", "windows_toggle_call", "linux_toggle_call")},
        "toggleOffset": CUT + names["toggle"],
        "regions": regions, "linuxRegions": linux_regions,
        "signed": False,
        "toolchain": {"clang": run("clang", "--version").splitlines()[0],
                      "lld": run("ld.lld", "--version").splitlines()[0]},
    }
    return original, manifest


def main():
    original, manifest = build_image()
    linux = original[CUT:]
    ASSETS.mkdir(parents=True, exist_ok=True)
    (OUT / "windows.exe").write_bytes(original)
    (OUT / "penguin-linux").write_bytes(linux)
    (ASSETS / "release-the-penguin.exe").write_bytes(original)
    (ASSETS / "penguin-linux").write_bytes(linux)
    (ASSETS / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: manifest[key] for key in
                     ("originalSize", "linuxSize", "cutOffset", "originalSha256", "linuxSha256")}, indent=2))


if __name__ == "__main__":
    main()
