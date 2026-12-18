# Release the Penguin

[Try the interactive hex explorer](https://vineeththomasalex.github.io/release-the-penguin/)

One x86-64 drawing loop, one pixel penguin, two native entry points. On Windows the penguin peeks through four blue panes. Click to slide them open or closed. Remove the marked prefix and the remaining file runs on Linux, where clicking raises or lowers the same penguin's flippers.

The program is **not a pair of executables concatenated at the marker**. The Windows code comes *after* the ELF header, and both entry paths call the same instruction bytes. The cut changes which header is at offset zero. It does not convert arbitrary Windows software to Linux, and the unchanged file is not simultaneously a native PE and ELF.

## What is delivered

- `site/assets/release-the-penguin.exe`: the complete 4,096-byte file.
- `site/assets/penguin-linux`: a reference copy of its 3,584-byte suffix. The viewer derives the Linux download directly from the original, not from this copy.
- `site/assets/manifest.json`: exact lengths, byte regions in both views, call sites, cut offset, SHA-256 hashes, and LLVM versions.
- `site/assets/proof.json`: the measured effect of changing one byte in a separate test build, tied to the original file's hash.
- `site/`: a framework-free GitHub Pages-ready byte explorer, safe local extraction, downloads, a labeled browser simulation, and actual native screenshots.

The original uses exactly **4 KiB**, including all headers, code, drawing data, linking tables, padding, and the marker. System libraries are **not** included. The manifest is the source of truth for the current build.

## How the same bytes draw both pictures

The first **512 bytes** are the PE headers and the 37-byte marker at the end of their alignment space. The ELF header starts at the first raw byte of the PE `.text` section. Both loaders map the renderer as executable, not writable. The original and trimmed offsets below are **file offsets**, not addresses in memory.

| Original | Trimmed | Contents |
|---|---|---|
| `0x0000` | removed | PE headers |
| `0x01DB` | removed | `===CUT_HERE_TO_RELEASE_THE_PENGUIN===` |
| `0x0200` | `0x0000` | ELF header, program headers, interpreter and symbol tables |
| `0x04A8` | `0x02A8` | Windows startup, event handler and GDI adapter |
| `0x0730` | `0x0530` | **169-byte shared drawing loop** |
| `0x07D9` | `0x05D9` | **4-byte shared click toggle** |
| `0x07DD` | `0x05DD` | 20-byte RGB palette |
| `0x07F1` | `0x05F1` | **55 bytes** for the common background and penguin |
| `0x0828` | `0x0628` | 20 bytes for the Windows pane overlay |
| `0x083C` | `0x063C` | Linux startup, event handler and Xlib adapter |
| `0x0C00` | `0x0A00` | PE imports, exception records, unwind data and relocation |
| `0x0F10` | `0x0D10` | ELF dynamic table and global offset table |

LLVM links `src/windows.S`, `src/shared.S` and `src/linux.S` in one pass. Both adapters call `draw_core` using a private convention: RCX supplies the rectangle callback, EDX the active motion mask, R8 the exclusive end of the drawing and R9 the context. Both start at `penguin`. Linux stops at `panes`; Windows continues to `scene_end`. GDI and Xlib use their own calling conventions outside that boundary.

Each rectangle occupies five bytes: flags/color, signed X relative to 16, Y, width and height. The low nibble selects the color; the upper bits indicate lift, narrow, right pane and reuse of the previous color (see `src/drawing.h`). The assembler marks consecutive same-color records so the adapters skip redundant brush updates. The 11 Linux rectangles require 5 color selections; Windows adds 4 panes in one color, for 6 selections across 15 rectangles. These are selections per draw, not a frame-rate benchmark.

The previous geometry used 16 seven-byte records plus two terminators (114 bytes). Sharing the background, packing flags, and passing end pointers brings that to **75 bytes**. The saved space accommodates the new behavior; the whole file still occupies 4 KiB because its sections are aligned.

`tools/verify.py` checks that the shared range occurs once, lies inside both executable mappings and matches the Windows unwind extent for the renderer. It decodes the signed relative calls from both adapters to the renderer and toggle. Prefix removal moves both ends of a relative call by the same amount, so no code patch is needed.

### Native proof

The comparison build changes `DRAW_ORIGIN` from 16 to 24. A byte comparison finds just one difference: the operand at original offset `0x0759` (trimmed `0x0559`) changes from `0x10` to `0x18`. The leftmost blue pane moves from x=24 to x=32, and the Linux penguin's leftmost black pixel moves from x=44 to x=52, in both click states. For each build the 120 × 140 pixels between the open panes match the Linux penguin at rest. **Show shifted build** switches all four native captures without running the program.

## Requirements

**Windows:** x86-64 Windows with standard `KERNEL32.dll`, `USER32.dll`, and `GDI32.dll`. The program runs without administrator privileges.

**Linux:** x86-64 Linux with the glibc interpreter `/lib64/ld-linux-x86-64.so.2`, glibc 2.34 or newer, and `libX11.so.6`. Use a local `DISPLAY` beginning with `:` and a 24-bit TrueColor X11 display, including XWayland. Native Wayland without XWayland is not supported. The local-display restriction is intentional; a TCP display such as `host:0` is rejected.

Native GUI checks have been exercised on Windows x64 and Ubuntu 24.04 under both an authenticated Xvfb server and WSLg. This is not a claim of compatibility with every Linux distribution or every window manager.

## Release the penguin by hand

1. Make a copy of the original executable.
2. Open that copy in a **hex/binary editor**, not a normal text editor.
3. Search for this exact marker as ASCII:

   ```text
   ===CUT_HERE_TO_RELEASE_THE_PENGUIN===
   ```

4. Delete everything from file offset zero through the marker's final `=`. Keep all following bytes unchanged. The marker appears exactly once, with no padding or newline between it and the ELF.
5. Save as `penguin-linux`. Its first four bytes must be `7F 45 4C 46`. Compare its full SHA-256 with the manifest; magic bytes alone are not sufficient validation.
6. On Linux, run:

   ```sh
   chmod u+x penguin-linux
   ./penguin-linux
   ```

The Linux file uses the ordinary Linux ELF loader. There is no embedded shell script, Wine, custom loader, or executable self-modification. Granting executable permission is separate from changing the file's bytes.

## Build locally

Use Python 3.10+ and an LLVM installation containing `clang`, `ld.lld`, `llvm-objcopy`, `llvm-nm`, and `llvm-readobj`, available on `PATH`. The generated manifest records the LLVM versions used for the current bytes. The build uses only Python's standard library and LLVM's assembler/linker; it does not download tools or copy platform binaries.

From this project directory:

```powershell
python tools\build.py
python tools\verify.py
python -m unittest discover -s tests -p "test_*.py"
node --test tests\bytes.test.mjs
```

The build is deterministic: no build timestamps, random padding, or host paths are embedded. Intermediate object files and linker outputs are kept in the ignored `build` directory. The assembly is shared with the public project; there are no opaque downloaded code stubs.

The Python layout writer emits documented structures. The linker uses the ELF view's coordinates. The PE maps the same contiguous instruction span at a relative virtual address 0x1000 higher; the build translates its entry point, external symbols and unwind records accordingly. The Linux code is position independent. Its dynamic loader resolves the C runtime entry and `dlsym`; X11 function pointers are resolved at startup and then protected read-only.

Windows import names and tables share the PE `.rdata` section with the Linux dynamic metadata. The ELF omits a section-header table, which is not required for execution, but retains program headers, dynamic-linking information, PIE load-bias metadata, eager binding, RELRO, and a non-executable stack.

Independent inspection commands:

```powershell
llvm-readobj --file-headers --sections --coff-imports build\windows.exe
llvm-readobj --file-headers --program-headers --dynamic-table build\penguin-linux
```

## Native checks

To regenerate the eight native captures (two platforms, two states, two builds) and the comparison report, run the following on Windows with the dedicated WSL environment described below. The test build stays under `build/proof`; neither download is replaced. Evidence is written to `site/assets` only after both builds pass on Windows, Xvfb and WSLg.

```powershell
python tools\prove_shared.py
```

The Windows probe captures only its own program window, checks click/repaint/close behavior, and inspects actual memory permissions and relocation:

```powershell
python tests\native_probe.py site\assets\release-the-penguin.exe --output test-results\windows
```

For the dedicated non-root `PenguinTest` WSL environment, with Python, Xlib, Xvfb, xauth, and WSLg available:

```powershell
python tools\test_wsl.py --distro PenguinTest
```

That tool transfers only the needed project files through a binary pipe. It does not mount Windows drives, install packages, create users, change configuration, or provision a distro. It expects `/home/penguin/project` to exist. The Linux test extracts from the full original, checks the exact suffix, exercises missing/remote-display errors, and observes both authenticated Xvfb and WSLg windows as a non-root user.

The test environment is deliberately separate from normal desktop use. WSL is not a security sandbox; X11 clients sharing a display are not mutually isolated.

## Preview the website

```powershell
python tools\serve.py --port 8765
```

Open `http://127.0.0.1:8765`. The server binds to loopback and serves only `site/`. It sets JavaScript MIME types explicitly because Windows MIME registration can otherwise cause module scripts to be served as plain text.

The website checks the bundled original, Linux suffix and shared-code hashes, decodes the relative call targets, and reads the actual geometry and palette bytes for two interactive previews. **Open panes** and **Raise flippers** work independently. Choose **Shared code** or **Penguin data**, then **Cut at the marker** to follow the same bytes as their offsets change. **Restore original** switches back without resetting either preview. There are no uploads, analytics, external scripts/fonts, or arbitrary-binary import feature. The browser does **not** execute the native program.

Browser tests use Node.js 22+ and an installed Microsoft Edge or Chromium browser through its local debugging protocol, with a fresh test profile and the browser sandbox enabled. Set `PENGUIN_BROWSER` to another Chromium executable if needed:

```powershell
node tests\browser.mjs
```

These checks cover desktop/mobile layout, keyboard interaction, exact downloads, cutting/resetting, altered-file rejection, local-only requests, and project-subpath URLs. Results and screenshots stay in the ignored `test-results` directory.

GitHub Pages serves the contents of `site/` from the root of the `gh-pages` branch. All resource paths are relative; no build service is required.

## Security and limitations

- Both artifacts are **unsigned demonstrations**. Hashes identify expected bytes; they do not establish publisher identity or guarantee safety. Review the source before running.
- Windows ASLR has actual relocation metadata, DEP/NX is enabled, and callback stack frames have unwind information. Linux uses PIE, eager binding, RELRO, a non-executable stack, and a read-only resolved-function table.
- Code and mutable data occupy separate virtual pages. Neither artifact requests writable executable pages.
- Native code has no persistence, subprocess launching, file-writing, or privilege-elevation functionality. The Linux program's display connection is limited to a local X11 display.
- Windows imports only standard system DLLs. Linux relies on system library resolution and has no current-directory or custom RPATH/RUNPATH. As with ordinary dynamically linked programs, hostile loader environment variables or a compromised system are outside the trust boundary.
- The browser accepts only its bundled, expected-hash artifact. It validates marker uniqueness and ranges, preserves the original, and renders annotations as text rather than HTML.
- The marker is a boundary, not a security mechanism. A header signature alone does not establish that a file is safe or correctly formed.
- Do not disable antivirus, change executable reputation settings, remove download-origin markings, or add exclusions to run this experiment. Stop and investigate any warning.
- Appending or code-signing the file afterward can change its hash, size, and extracted suffix. Regenerate and re-verify the final delivered artifact; a Windows signature would not transfer trust to the extracted ELF.
- The Linux program uses simple pixel coordinates and a local TrueColor X11 display. Artwork can differ under unusual color depths or accessibility/theme settings.

Format references: [Microsoft PE specification](https://learn.microsoft.com/en-us/windows/win32/debug/pe-format), [System V ELF specification](https://gabi.xinuos.com/elf/index.html), and [Xlib documentation](https://www.x.org/releases/current/doc/libX11/libX11/libX11.html).
