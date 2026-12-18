import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { MARKER, markerOffsets, sha256, validateManifest, verifyArtifact } from "../site/bytes.mjs";

const original = new Uint8Array(await readFile(new URL("../site/assets/release-the-penguin.exe", import.meta.url)));
const linux = new Uint8Array(await readFile(new URL("../site/assets/penguin-linux", import.meta.url)));
const manifest = JSON.parse(await readFile(new URL("../site/assets/manifest.json", import.meta.url), "utf8"));

test("the browser extracts exactly the native ELF without mutating its input", async () => {
  const before = original.slice();
  const result = await verifyArtifact(original, manifest);
  assert.deepEqual(result.linux, linux);
  assert.deepEqual(result.original, original);
  result.original[0] = 0;
  assert.deepEqual(original, before);
  assert.equal(await sha256(result.linux), manifest.linuxSha256);
});

test("the same renderer, palette and native scene data survive the cut", async () => {
  const { core, panes, penguin } = await verifyArtifact(original, manifest);
  const shifted = manifest.linuxRegions.find(region => region.kind === "shared");
  assert.deepEqual(original.slice(core.start, core.end), linux.slice(shifted.start, shifted.end));
  const art = manifest.regions.find(region => region.kind === "penguin");
  const overlay = manifest.regions.find(region => region.kind === "panes");
  assert.equal(art.end, overlay.start);
  assert.equal(overlay.end - art.start, (penguin.length + panes.length) * 5);
  assert.equal(penguin.filter(rect => !rect.reuse).length, 5);
  assert.equal(panes.filter(rect => !rect.reuse).length, 1);
  assert.deepEqual(panes.map(rect => [rect.x + rect.dx, rect.width + rect.dw]),
    [[24, 16], [160, 16], [24, 16], [160, 16]]);
  assert.equal(penguin.filter(rect => rect.dy === -32).length, 2);
});

test("unrelated, misaligned or redirected shared spans fail closed", async () => {
  const wrongMap = structuredClone(manifest);
  wrongMap.linuxRegions.find(r => r.kind === "shared").kind = "metadata";
  assert.throws(() => validateManifest(wrongMap), /shifted/);
  await assert.rejects(verifyArtifact(original, { ...manifest, sharedSha256: "0".repeat(64) }), /Shared code/);
  const calls = { ...manifest.calls, linux_draw_call: manifest.calls.windows_draw_call };
  await assert.rejects(verifyArtifact(original, { ...manifest, calls }), /linux call/);
  const redirected = original.slice();
  redirected[manifest.calls.windows_draw_call + 1] ^= 1;
  await assert.rejects(verifyArtifact(redirected, {
    ...manifest, originalSha256: await sha256(redirected), linuxSha256: await sha256(redirected.slice(manifest.cutOffset)),
  }), /windows call/);
});

test("invalid geometry cannot read outside the palette", async () => {
  const altered = original.slice();
  altered[manifest.regions.find(r => r.kind === "panes").start] = 254;
  await assert.rejects(verifyArtifact(altered, {
    ...manifest, originalSha256: await sha256(altered), linuxSha256: await sha256(altered.slice(manifest.cutOffset)),
  }), /drawing record/);
});

test("the decoder rejects stale brush state or pane motion in the shared picture", async () => {
  const start = manifest.regions.find(r => r.kind === "penguin").start;
  for (const flag of [0x80, 0x20]) {
    const altered = original.slice();
    altered[start] |= flag;
    await assert.rejects(verifyArtifact(altered, {
      ...manifest, originalSha256: await sha256(altered), linuxSha256: await sha256(altered.slice(manifest.cutOffset)),
    }), /brush reuse|drawing record/);
  }
});

test("changed and truncated binaries are refused", async () => {
  const corrupt = original.slice();
  corrupt[corrupt.length - 1] ^= 1;
  await assert.rejects(verifyArtifact(corrupt, manifest), /checksum/);
  await assert.rejects(verifyArtifact(original.slice(1), manifest), /length/);
});

test("marker detection distinguishes absent, exact, and duplicate matches", () => {
  const marker = new TextEncoder().encode(MARKER);
  assert.deepEqual(markerOffsets(new Uint8Array(100)), []);
  assert.deepEqual(markerOffsets(original), [manifest.markerOffset]);
  assert.equal(markerOffsets(new Uint8Array([...original, ...marker])).length, 2);
});

test("invalid cut offsets and lengths are refused", () => {
  for (const cutOffset of [-1, 0, NaN, Infinity, Number.MAX_SAFE_INTEGER + 1, manifest.cutOffset + 1]) {
    assert.throws(() => validateManifest({ ...manifest, cutOffset }));
  }
  assert.throws(() => validateManifest({ ...manifest, linuxSize: 0 }));
  assert.throws(() => validateManifest({ ...manifest, originalSize: 4097 }), /budget/);
});

test("region gaps, overlaps, and unsafe style names are refused", () => {
  for (const change of [{ start: 1 }, { end: 0 }, { kind: "marker onclick=bad" }]) {
    const altered = structuredClone(manifest);
    Object.assign(altered.regions[0], change);
    assert.throws(() => validateManifest(altered));
  }
});

test("a valid outer digest cannot excuse the wrong ELF header or payload", async () => {
  const badHeader = original.slice();
  badHeader[manifest.cutOffset] = 0;
  await assert.rejects(verifyArtifact(badHeader, { ...manifest, originalSha256: await sha256(badHeader) }), /ELF64/);
  const wrongDigest = { ...manifest, linuxSha256: "0".repeat(64) };
  await assert.rejects(verifyArtifact(original, wrongDigest), /ELF checksum/);
});
