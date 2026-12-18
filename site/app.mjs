import { verifyArtifact, hex } from "./bytes.mjs";

const $ = id => document.getElementById(id);
const styles = getComputedStyle(document.documentElement);
const aliases = { panes: "windows", penguin: "art" };
let manifest;
let artifact;
let proof;
let trimmed = false;
let highlighted;

function drawPreview(button, pressed) {
  const windows = button.id === "preview";
  const context = button.querySelector("canvas").getContext("2d");
  function draw(records, moving) {
    for (const { rgb, reuse, x, y, width, height, dx, dy, dw } of records) {
      if (!reuse) context.fillStyle = `#${hex(rgb, 6)}`;
      context.fillRect(x + (moving ? dx : 0), y + (moving ? dy : 0), width + (moving ? dw : 0), height);
    }
  }
  draw(artifact.penguin, !windows && pressed);
  if (windows) draw(artifact.panes, pressed);
  button.setAttribute("aria-pressed", String(pressed));
  button.querySelector(".preview-action").textContent = windows
    ? (pressed ? "Close panes" : "Open panes")
    : (pressed ? "Lower flippers" : "Raise flippers");
}

function jumpTo(offset) {
  if (highlighted) highlighted.classList.remove("target");
  highlighted = document.querySelector(`[data-offset="${Math.floor(offset / 16) * 16}"]`);
  if (highlighted) {
    highlighted.classList.add("target");
    const scroller = $("hex-scroll");
    scroller.scrollTop += highlighted.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 48;
  }
}

function showRegion(kind) {
  const regions = trimmed ? manifest.linuxRegions : manifest.regions;
  const offset = regions.find(region => region.kind === kind).start;
  $("jump").value = String(offset);
  jumpTo(offset);
}

function render() {
  const bytes = trimmed ? artifact.linux : artifact.original;
  const regions = trimmed ? manifest.linuxRegions : manifest.regions;
  $("file-name").textContent = trimmed ? "penguin-linux" : "release-the-penguin.exe";
  $("file-description").textContent = `${trimmed ? "Linux" : "Windows"} · ${bytes.length.toLocaleString("en-US")} bytes`;
  $("pe-core").setAttribute("aria-current", String(!trimmed));
  $("elf-core").setAttribute("aria-current", String(trimmed));
  document.querySelector(".legend-marker").hidden = trimmed;
  $("format-badge").textContent = trimmed ? "ELF64" : "PE32+";
  $("format-badge").classList.toggle("elf", trimmed);
  $("preview-heading").textContent = trimmed ? "The penguin is out." : "A window, for now.";
  $("preview").setAttribute("aria-current", String(!trimmed));
  $("preview-linux").setAttribute("aria-current", String(trimmed));
  $("show-marker").disabled = trimmed;
  $("cut-label").textContent = trimmed ? "Restore original" : "Cut at the marker";
  $("cut-icon").textContent = trimmed ? "↶" : "✂";
  $("reset").disabled = !trimmed;
  $("cut-detail").textContent = trimmed
    ? `Linux view · ${manifest.cutOffset} bytes removed from a copy.`
    : "Windows view · the original stays intact.";
  $("jump").replaceChildren(...regions.map(region => {
    const option = document.createElement("option");
    option.value = String(region.start);
    option.textContent = `${region.name} · 0x${hex(region.start)}`;
    return option;
  }));
  const fragment = document.createDocumentFragment();
  let regionIndex = 0;
  for (let offset = 0; offset < bytes.length; offset += 16) {
    const row = document.createElement("div");
    row.className = "hex-row";
    row.dataset.offset = String(offset);
    const address = document.createElement("span");
    address.className = "offset";
    address.textContent = hex(offset);
    const cells = document.createElement("span");
    cells.className = "hex-data";
    const ascii = document.createElement("span");
    ascii.className = "ascii-data";
    for (let i = offset; i < offset + 16; i++) {
      const cell = document.createElement("span");
      const character = document.createElement("span");
      if (i < bytes.length) {
        while (i >= regions[regionIndex].end) regionIndex++;
        const region = regions[regionIndex];
        cell.className = character.className = `byte ${region.kind}`;
        cell.textContent = hex(bytes[i], 2);
        character.textContent = bytes[i] >= 32 && bytes[i] <= 126 ? String.fromCharCode(bytes[i]) : ".";
        cell.title = `0x${hex(i)} · ${region.name}`;
        if (i + (trimmed ? manifest.cutOffset : 0) === proof?.byteOffset) {
          cell.classList.add("proof-byte");
          cell.title += " · X origin changed in the comparison build";
        }
      } else {
        cell.textContent = "\u00a0";
        character.textContent = " ";
      }
      cells.append(cell);
      ascii.append(character);
    }
    row.append(address, cells, ascii);
    fragment.append(row);
  }
  $("hex-rows").replaceChildren(fragment);
  $("hex-scroll").scrollTop = 0;
  const map = $("file-map");
  const context = map.getContext("2d");
  context.clearRect(0, 0, map.width, map.height);
  for (const region of regions) {
    context.fillStyle = styles.getPropertyValue(`--${aliases[region.kind] ?? region.kind}`).trim();
    context.fillRect(region.start / bytes.length * map.width, 0,
      (region.end - region.start) / bytes.length * map.width, map.height);
  }
  map.setAttribute("aria-label", regions.map(region => `${region.name}: ${region.end - region.start} bytes`).join("; "));
}

function download(bytes, name) {
  const url = URL.createObjectURL(new Blob([bytes], { type: "application/octet-stream" }));
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = name;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

for (const button of document.querySelectorAll(".preview-window")) {
  button.addEventListener("click", () => drawPreview(button, button.getAttribute("aria-pressed") !== "true"));
}
$("jump").addEventListener("change", event => jumpTo(Number(event.target.value)));
$("show-core").addEventListener("click", () => showRegion("shared"));
$("show-art").addEventListener("click", () => showRegion("penguin"));
$("show-marker").addEventListener("click", () => showRegion("marker"));
$("file-map").addEventListener("click", event => {
  if (!artifact) return;
  const bounds = event.currentTarget.getBoundingClientRect();
  const length = trimmed ? artifact.linux.length : artifact.original.length;
  const offset = Math.min(length - 1, Math.max(0, Math.floor((event.clientX - bounds.left) / bounds.width * length)));
  const regions = trimmed ? manifest.linuxRegions : manifest.regions;
  $("jump").value = String(regions.find(region => region.end > offset).start);
  jumpTo(offset);
});
function setTrimmed(next) {
  if (!artifact) return;
  const regions = trimmed ? manifest.linuxRegions : manifest.regions;
  const tracking = regions[$("jump").selectedIndex]?.kind;
  trimmed = next;
  render();
  if (tracking === "shared" || tracking === "penguin") showRegion(tracking);
  else if (trimmed) jumpTo(0);
  $("cut").focus({ preventScroll: true });
}
$("cut").addEventListener("click", () => setTrimmed(!trimmed));
$("reset").addEventListener("click", () => setTrimmed(false));
$("download-windows").addEventListener("click", () => {
  if (artifact) download(artifact.original, "release-the-penguin.exe");
});
$("download-linux").addEventListener("click", () => {
  if (artifact) download(artifact.linux, "penguin-linux");
});

function compareCaptures(shifted) {
  const variant = shifted ? "shifted" : "native";
  const edges = shifted ? proof.shifted : proof.baseline;
  for (const platform of ["windows", "linux"]) {
    $(`${platform}-capture`).src = `./assets/${platform}-${variant}.png`;
    $(`${platform}-clicked`).src = `./assets/${platform}-${variant}-clicked.png`;
  }
  $("windows-x").textContent = `x = ${edges.windows}`;
  $("linux-x").textContent = `x = ${edges.wslg}`;
  $("compare").setAttribute("aria-pressed", String(shifted));
  $("compare").textContent = shifted ? "Show original build" : "Show shifted build";
  $("proof-state").textContent = shifted
    ? "Shifted build · both left edges moved 8 px right."
    : "Original build · matching penguin pixels on Windows and Linux.";
}
$("compare").addEventListener("click", () => compareCaptures($("compare").getAttribute("aria-pressed") !== "true"));

async function loadProof() {
  try {
    const response = await fetch("./assets/proof.json", { credentials: "omit", cache: "no-cache" });
    if (!response.ok) throw new Error("Native comparison not available.");
    const result = await response.json();
    if (result.originalSha256 !== manifest.originalSha256 || result.samePenguin !== true || !Number.isSafeInteger(result.byteOffset)
      || result.byteOffset < artifact.core.start || result.byteOffset >= manifest.toggleOffset
      || result.from !== artifact.original[result.byteOffset] || result.to !== result.from + 8
      || !["windows", "xvfb", "wslg"].every(key => Number.isSafeInteger(result.baseline[key])
        && result.shifted[key] === result.baseline[key] + 8)) {
      throw new Error("The native comparison does not match this build.");
    }
    proof = result;
    $("proof-description").textContent = `Native captures · X origin 0x${hex(proof.from, 2)} → 0x${hex(proof.to, 2)} · +8 px`;
    $("proof-offset").textContent = `The only byte changed in the test build was at PE offset 0x${hex(proof.byteOffset)} (ELF 0x${hex(proof.byteOffset - manifest.cutOffset)}). We compared the 120 × 140 pixel area between the open panes with the Linux penguin at rest.`;
    document.querySelector(".evidence-pair").hidden = false;
    $("compare").disabled = false;
    compareCaptures(false);
  } catch (error) {
    $("proof-description").textContent = error.message;
    document.querySelector(".evidence-pair").hidden = true;
    $("proof-offset").parentElement.hidden = true;
  }
}

async function load() {
  try {
    const [metadata, binary] = await Promise.all([
      fetch("./assets/manifest.json", { credentials: "omit", cache: "no-cache" }),
      fetch("./assets/release-the-penguin.exe", { credentials: "omit", cache: "no-cache" }),
    ]);
    if (!metadata.ok || !binary.ok) throw new Error("The artifact could not be loaded. Reload or check the site's asset paths.");
    manifest = await metadata.json();
    artifact = await verifyArtifact(new Uint8Array(await binary.arrayBuffer()), manifest);
    $("total-size").textContent = `${manifest.originalSize / 1024} KiB`;
    const { start, end } = artifact.core;
    const { panes, penguin } = artifact;
    const changes = records => records.filter(record => !record.reuse).length;
    const windows = [...penguin, ...panes];
    $("core-size").textContent = `${end - start} shared code bytes · ${penguin.length * 5} penguin bytes`;
    $("packing").textContent = `Artwork: 114 → ${windows.length * 5} bytes. Color selections per frame: Windows ${windows.length} → ${changes(windows)}, Linux ${penguin.length} → ${changes(penguin)}. The file stays 4 KiB because of alignment.`;
    $("pe-core").textContent = `PE 0x${hex(start)}`;
    $("elf-core").textContent = `ELF 0x${hex(start - manifest.cutOffset)}`;
    $("call-proof").textContent = `In the original file, the Windows call at 0x${hex(manifest.calls.windows_draw_call)} and the Linux call at 0x${hex(manifest.calls.linux_draw_call)} both point to 0x${hex(start)}. Removing ${manifest.cutOffset} bytes moves the renderer to file offset 0x${hex(start - manifest.cutOffset)} without changing any instructions.`;
    $("shared-hash").textContent = manifest.sharedSha256;
    $("original-hash").textContent = manifest.originalSha256;
    $("linux-hash").textContent = manifest.linuxSha256;
    $("cut-offset").textContent = `${manifest.cutOffset} bytes · 0x${hex(manifest.cutOffset)} · marker itself is included`;
    await loadProof();
    render();
    showRegion("shared");
    drawPreview($("preview"), false);
    drawPreview($("preview-linux"), false);
    for (const id of ["cut", "jump", "show-core", "show-art", "preview", "preview-linux", "download-windows", "download-linux"]) $(id).disabled = false;
    $("status").textContent = "Hashes & calls verified";
  } catch (error) {
    artifact = undefined;
    for (const id of ["cut", "jump", "reset", "show-core", "show-art", "show-marker", "preview", "preview-linux", "compare", "download-windows", "download-linux"]) $(id).disabled = true;
    $("status").classList.add("error");
    $("status").textContent = `Downloads disabled: ${error instanceof Error ? error.message : "Artifact validation failed."}`;
  }
}
load();
