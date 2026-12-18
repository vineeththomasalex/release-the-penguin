export const MARKER = "===CUT_HERE_TO_RELEASE_THE_PENGUIN===";
const kinds = new Set(["header", "windows", "linux", "metadata", "marker", "shared", "palette", "panes", "penguin", "padding"]);

function require(condition, message) {
  if (!condition) throw new Error(message);
}

function regions(value, length) {
  require(Array.isArray(value) && value.length > 0 && value.length <= 32, "Invalid region list.");
  let end = 0;
  for (const region of value) {
    require(region && typeof region.name === "string" && region.name.length <= 100, "Invalid region name.");
    require(kinds.has(region.kind), "Unknown region kind.");
    require(Number.isSafeInteger(region.start) && Number.isSafeInteger(region.end)
      && region.start === end && region.end > region.start && region.end <= length, "Invalid region bounds.");
    end = region.end;
  }
  require(end === length, "The regions do not cover the complete file.");
}

function regionOf(regions, kind) {
  const matching = regions.filter(region => region.kind === kind);
  require(matching.length === 1, `Expected one ${kind} region.`);
  return matching[0];
}

export function validateManifest(manifest) {
  require(manifest && manifest.schema === 3 && manifest.architecture === "x86-64", "Unsupported artifact manifest.");
  for (const key of ["originalSize", "linuxSize", "markerOffset", "cutOffset", "budget"]) {
    require(Number.isSafeInteger(manifest[key]) && manifest[key] > 0, `Invalid ${key}.`);
  }
  require(manifest.budget === 4096 && manifest.originalSize <= manifest.budget, "Artifact exceeds the 4 KiB budget.");
  require(manifest.marker === MARKER && manifest.cutOffset === manifest.markerOffset + MARKER.length,
    "Invalid cut boundary.");
  require(manifest.originalSize - manifest.cutOffset === manifest.linuxSize && manifest.linuxSize >= 64,
    "Invalid ELF length.");
  for (const key of ["originalSha256", "linuxSha256", "sharedSha256"]) {
    require(typeof manifest[key] === "string" && /^[a-f0-9]{64}$/.test(manifest[key]), "Invalid SHA-256 digest.");
  }
  regions(manifest.regions, manifest.originalSize);
  regions(manifest.linuxRegions, manifest.linuxSize);
  const marker = regionOf(manifest.regions, "marker");
  require(marker.start === manifest.markerOffset && marker.end === manifest.cutOffset,
    "Marker annotation does not match the cut.");
  const suffix = manifest.regions.filter(region => region.start >= manifest.cutOffset);
  require(suffix.length === manifest.linuxRegions.length && suffix.every((region, index) => {
    const other = manifest.linuxRegions[index];
    return region.kind === other.kind && region.name === other.name &&
      region.start - manifest.cutOffset === other.start && region.end - manifest.cutOffset === other.end;
  }), "The ELF byte map must be the original map shifted by the cut.");
  return manifest;
}

function decodeDrawing(bytes, layout) {
  const palette = regionOf(layout, "palette");
  const body = regionOf(layout, "penguin");
  const overlay = regionOf(layout, "panes");
  require(palette.end === body.start && body.end === overlay.start && palette.end - palette.start === 20,
    "Invalid drawing layout.");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  const penguin = [], panes = [];
  let previous = -1;
  for (const scene of [body, overlay]) {
    const isPane = scene === overlay;
    require((scene.end - scene.start) % 5 === 0, "Partial drawing record.");
    for (let pos = scene.start; pos < scene.end; pos += 5) {
      const flags = bytes[pos], index = flags & 15, motion = flags & 0x70;
      const reuse = Boolean(flags & 0x80);
      require(index < 5 && (isPane ? [0x20, 0x60] : [0, 0x10]).includes(motion), "Invalid drawing record.");
      require(reuse === (index === previous), "Invalid brush reuse flag.");
      previous = index;
      (isPane ? panes : penguin).push({
        rgb: view.getUint32(palette.start + index * 4, true), reuse,
        x: view.getInt8(pos + 1) + 16, y: bytes[pos + 2], width: bytes[pos + 3], height: bytes[pos + 4],
        dx: motion === 0x60 ? 40 : 0, dy: motion === 0x10 ? -32 : 0, dw: isPane ? -40 : 0,
      });
    }
  }
  return { penguin, panes };
}

async function verifyCore(bytes, manifest) {
  const core = regionOf(manifest.regions, "shared");
  require(core.start >= manifest.cutOffset && Number.isSafeInteger(manifest.toggleOffset)
    && core.start < manifest.toggleOffset && manifest.toggleOffset < core.end, "Invalid shared code bounds.");
  require(await sha256(bytes.subarray(core.start, core.end)) === manifest.sharedSha256,
    "Shared code checksum mismatch.");
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.length);
  for (const platform of ["windows", "linux"]) {
    const adapter = regionOf(manifest.regions, platform);
    for (const [name, target] of [["draw", core.start], ["toggle", manifest.toggleOffset]]) {
      const call = manifest.calls?.[`${platform}_${name}_call`];
      require(Number.isSafeInteger(call) && call >= adapter.start && call + 5 <= adapter.end
        && bytes[call] === 0xe8 && call + 5 + view.getInt32(call + 1, true) === target,
      `Invalid ${platform} call to the shared ${name} routine.`);
    }
  }
  return core;
}

export function markerOffsets(bytes) {
  const marker = new TextEncoder().encode(MARKER);
  const offsets = [];
  for (let i = 0; i <= bytes.length - marker.length; i++) {
    if (marker.every((value, j) => bytes[i + j] === value)) offsets.push(i);
  }
  return offsets;
}

export async function sha256(bytes) {
  require(globalThis.crypto?.subtle, "SHA-256 needs HTTPS or localhost. Open this site through a local web server.");
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, value => value.toString(16).padStart(2, "0")).join("");
}

export async function verifyArtifact(input, manifest) {
  validateManifest(manifest);
  require(input instanceof Uint8Array && input.length === manifest.originalSize, "Original file length mismatch.");
  const original = input.slice();
  require(original[0] === 0x4d && original[1] === 0x5a, "The original does not start with MZ.");
  require(await sha256(original) === manifest.originalSha256, "Original checksum mismatch. Reload the page; do not run this file.");
  const offsets = markerOffsets(original);
  require(offsets.length === 1 && offsets[0] === manifest.markerOffset, "Cut marker is missing or ambiguous.");
  const linux = original.slice(manifest.cutOffset);
  require(linux[0] === 0x7f && linux[1] === 0x45 && linux[2] === 0x4c && linux[3] === 0x46
    && linux[4] === 2 && linux[5] === 1, "The cut does not expose an ELF64 header.");
  require(await sha256(linux) === manifest.linuxSha256, "Extracted ELF checksum mismatch. Downloads are disabled.");
  const core = await verifyCore(original, manifest);
  return { original, linux, core, ...decodeDrawing(original, manifest.regions) };
}

export function hex(value, width = 4) {
  return value.toString(16).toUpperCase().padStart(width, "0");
}
