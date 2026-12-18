"""Strict, byte-bounded validation for this experiment's published artifacts."""

import hashlib
import json
import pathlib
import struct

ROOT = pathlib.Path(__file__).resolve().parents[1]
MARKER = b"===CUT_HERE_TO_RELEASE_THE_PENGUIN==="


def require(condition, message):
    if not condition:
        raise ValueError(message)


def field(data, fmt, offset):
    size = struct.calcsize(fmt)
    require(isinstance(offset, int) and 0 <= offset <= len(data) - size, "Field outside file")
    return struct.unpack_from(fmt, data, offset)


def extract(data, manifest):
    require(len(data) == manifest["originalSize"], "Original length mismatch")
    require(hashlib.sha256(data).hexdigest() == manifest["originalSha256"], "Original hash mismatch")
    require(data.count(MARKER) == 1, "Expected exactly one cut marker")
    offset = data.index(MARKER)
    cut = offset + len(MARKER)
    require(offset == manifest["markerOffset"] and cut == manifest["cutOffset"], "Cut offset mismatch")
    result = data[cut:]
    require(result[:4] == b"\x7fELF", "ELF must immediately follow the marker")
    require(len(result) == manifest["linuxSize"], "Linux length mismatch")
    require(hashlib.sha256(result).hexdigest() == manifest["linuxSha256"], "Linux hash mismatch")
    return result


def pe(data):
    require(data[:2] == b"MZ", "Missing MZ header")
    offset, = field(data, "<I", 60)
    require(data[offset:offset + 4] == b"PE\0\0", "Missing PE signature")
    machine, count, timestamp, _, _, optional_size, flags = field(data, "<HHIIIHH", offset + 4)
    require(machine == 0x8664 and count == 3 and timestamp == 0, "Unexpected PE architecture or layout")
    optional = offset + 24
    require(optional_size == 240 and field(data, "<H", optional)[0] == 0x20B, "Expected PE32+")
    require(field(data, "<H", optional + 68)[0] == 2, "Expected Windows GUI subsystem")
    dll_flags, = field(data, "<H", optional + 70)
    require(dll_flags & 0x160 == 0x160 and not flags & 1, "DEP / ASLR requirements missing")
    sections = []
    for index in range(count):
        name, size, rva, raw_size, raw, _, _, _, _, protection = field(
            data, "<8sIIIIIIHHI", optional + optional_size + index * 40)
        require(not (protection & 0x20000000 and protection & 0x80000000), "Writable executable PE section")
        require(raw_size == 0 or (raw >= 512 and raw % 512 == 0 and raw + raw_size <= len(data)),
                "Invalid PE file range")
        sections.append((name.rstrip(b"\0").decode(), size, rva, raw_size, raw, protection))

    def rva_offset(address, size):
        for _, _, rva, raw_size, raw, _ in sections:
            if rva <= address and address + size <= rva + raw_size:
                return raw + address - rva
        raise ValueError("PE RVA is not backed by file bytes")

    exception, exception_size = field(data, "<II", optional + 112 + 24)
    require(exception_size == 60, "Missing runtime function table")
    table = rva_offset(exception, exception_size)
    previous_end = 0
    frames = []
    for index in range(exception_size // 12):
        begin, end, unwind = field(data, "<III", table + index * 12)
        require(previous_end <= begin < end, "Unsorted or overlapping runtime functions")
        previous_end = end
        start = rva_offset(begin, end - begin)
        frames.append((start, start + end - begin))
        unwind_offset = rva_offset(unwind, 8)
        require(data[unwind_offset] == 1, "Invalid unwind version")
    relocation, relocation_size = field(data, "<II", optional + 112 + 40)
    require(relocation_size >= 12, "Missing actual ASLR relocation")
    relocation_offset = rva_offset(relocation, relocation_size)
    page, block_size, entry = field(data, "<IIH", relocation_offset)
    require(block_size == 12 and entry >> 12 == 10, "Invalid DIR64 relocation")
    anchor = rva_offset(page + (entry & 4095), 8)
    image_base, = field(data, "<Q", optional + 24)
    callback, = field(data, "<Q", anchor)
    require(image_base + 0x1000 <= callback < image_base + 0x2000, "Invalid relocated callback")
    _, size, rva, raw_size, raw, protection = sections[0]
    require(protection & 0xE0000000 == 0x60000000, "Expected readable executable PE code")
    entry = rva_offset(field(data, "<I", optional + 16)[0], 1)
    require(entry == frames[0][0], "Unexpected PE entry point")
    return {"architecture": "x86-64", "dep": True, "aslr": True, "unwindFunctions": len(frames),
            "entry": entry, "rx": (raw, raw + min(size, raw_size)), "rendererFrame": frames[-1],
            "sections": [entry[0] for entry in sections]}


def elf(data):
    header = field(data, "<16sHHIQQQIHHHHHH", 0)
    require(header[0][:7] == b"\x7fELF\x02\x01\x01" and header[1:4] == (3, 62, 1),
            "Expected little-endian x86-64 PIE ELF")
    require(header[8:11] == (64, 56, 7), "Unexpected ELF header dimensions")
    entries = [field(data, "<IIQQQQQQ", header[5] + i * 56) for i in range(header[10])]
    require(any(p[0] == 6 and p[2] == header[5] and p[3] == header[5]
                and p[5] == header[9] * header[10] for p in entries),
            "Missing PIE program-header mapping")
    loads = []
    for kind, flags, offset, address, _, file_size, memory_size, alignment in entries:
        require(offset + file_size <= len(data), "ELF segment exceeds file")
        require(memory_size >= file_size, "ELF memory size is smaller than file size")
        if kind == 1:
            require(flags & 3 != 3, "Writable executable ELF segment")
            require(alignment == 4096 and address % alignment == offset % alignment,
                    "Invalid ELF page congruence")
            loads.append((address // 4096, (address + memory_size + 4095) // 4096))
    require(len(loads) == 2 and loads[0][1] <= loads[1][0], "Overlapping ELF virtual pages")
    require(any(p[0] == 0x6474E551 and p[1] == 6 for p in entries), "Executable or unspecified stack")
    relro = next((p for p in entries if p[0] == 0x6474E552), None)
    require(relro is not None, "Missing RELRO")
    dynamic = next(p for p in entries if p[0] == 2)
    tags = [field(data, "<qQ", offset) for offset in range(dynamic[2], dynamic[2] + dynamic[5], 16)]
    require(not any(tag in (15, 22, 29) for tag, _ in tags), "Unsafe search path or text relocations")
    values = dict(tags)
    require(values.get(30, 0) & 8 and values.get(0x6FFFFFFB, 0) & 0x08000001 == 0x08000001,
            "PIE or eager binding missing")
    for offset in range(values[7], values[7] + values[8], values[9]):
        target, info, _ = field(data, "<QQq", offset)
        require(info & 0xFFFFFFFF == 6, "Unexpected ELF relocation")
        require(relro[3] <= target and target + 8 <= relro[3] + relro[6], "GOT outside RELRO")
    rx = next((p for p in entries if p[0] == 1 and p[1] == 5), None)
    require(rx is not None and rx[3] <= header[4] < rx[3] + rx[5], "ELF entry not in RX bytes")
    return {"architecture": "x86-64", "pie": True, "relro": True, "bindNow": True,
            "entry": rx[2] + header[4] - rx[3], "rx": (rx[2], rx[2] + rx[5]),
            "executableStack": False, "sectionTableRequired": False}


def shared(data, manifest, windows, linux):
    cut = manifest["cutOffset"]
    require(manifest["schema"] == 3 and windows["rx"][0] == cut,
            "ELF header must begin at the start of the PE code section")
    regions = manifest["regions"]
    cores = [r for r in regions if r["kind"] == "shared"]
    require(len(cores) == 1, "Expected one shared code range")
    start, end = cores[0]["start"], cores[0]["end"]
    toggle = manifest["toggleOffset"]
    require(cut <= start < toggle < end <= len(data), "Invalid shared range")
    require(windows["rendererFrame"] == (start, toggle), "Renderer unwind range mismatch")
    require(any(r["kind"] == "shared" and (r["start"], r["end"]) == (start - cut, end - cut)
                for r in manifest["linuxRegions"]), "Shared range differs after the cut")
    code = data[start:end]
    require(data.count(code) == 1 and hashlib.sha256(code).hexdigest() == manifest["sharedSha256"],
            "Shared code must match its digest and occur once")
    artwork = next(r for r in regions if r["kind"] == "penguin")
    panes = next(r for r in regions if r["kind"] == "panes")
    require(end <= artwork["start"] < artwork["end"] == panes["start"] < panes["end"] <= len(data),
            "Expected a common drawing followed by the Windows overlay")
    require(data.count(data[artwork["start"]:artwork["end"]]) == 1, "Duplicated penguin geometry")
    previous = None
    color_changes = {}
    changes = 0
    for region, platform in ((artwork, "linux"), (panes, "windows")):
        require((region["end"] - region["start"]) % 5 == 0, "Partial drawing record")
        for pos in range(region["start"], region["end"], 5):
            flags = data[pos]
            index = flags & 15
            require(index < 5 and (flags & 0x70) in ((0, 0x10) if platform == "linux" else (0x20, 0x60)),
                    "Invalid palette or motion")
            require(bool(flags & 0x80) == (previous == index), "Invalid brush reuse")
            changes += int(index != previous)
            previous = index
        color_changes[platform] = changes
    for platform, image, base in (("windows", windows, 0), ("linux", linux, cut)):
        lo, hi = (n + base for n in image["rx"])
        entry = image["entry"] + base
        require(lo <= start and end <= hi, f"Shared code outside {platform} executable mapping")
        require(any(r["kind"] == platform and r["start"] == entry for r in regions),
                f"Unexpected {platform} adapter entry")
        for routine, target in (("draw", start), ("toggle", toggle)):
            site = manifest["calls"][f"{platform}_{routine}_call"]
            require(lo <= site and site + 5 <= hi and any(
                r["kind"] == platform and r["start"] == entry and entry <= site and site + 5 <= r["end"]
                for r in regions), f"Unexpected {platform} call site")
            opcode, displacement = field(data, "<Bi", site)
            require(opcode == 0xE8 and site + 5 + displacement == target,
                    f"{platform} does not call the shared {routine}")
    return {"peOffset": start, "elfOffset": start - cut, "instructionBytes": len(code),
            "drawingBytes": panes["end"] - artwork["start"], "colorChanges": color_changes}


def main():
    assets = ROOT / "site" / "assets"
    manifest = json.loads((assets / "manifest.json").read_text(encoding="utf-8"))
    original = (assets / "release-the-penguin.exe").read_bytes()
    linux = extract(original, manifest)
    require(linux == (assets / "penguin-linux").read_bytes(), "Standalone ELF differs from extracted file")
    result = {"windows": pe(original), "linux": elf(linux),
              "originalBytes": len(original), "linuxBytes": len(linux)}
    result["shared"] = shared(original, manifest, result["windows"], result["linux"])
    require(len(original) <= 4096, f"Size budget exceeded: {len(original)} > 4096")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
