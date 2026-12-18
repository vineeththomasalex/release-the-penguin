import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { createHash } from "node:crypto";
import { readFile, writeFile, mkdir, mkdtemp, access } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const results = path.join(root, "test-results", "browser");
await mkdir(results, { recursive: true });
const profile = await mkdtemp(path.join(results, "profile-"));
const downloads = await mkdtemp(path.join(results, "downloads-"));
const base = process.env.PENGUIN_PREVIEW_URL || "http://127.0.0.1:8765";
const executable = process.env.PENGUIN_BROWSER || "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe";
await access(executable);
const manifest = JSON.parse(await readFile(path.join(root, "site", "assets", "manifest.json"), "utf8"));
const expected = await readFile(path.join(root, "site", "assets", "release-the-penguin.exe"));
const browser = spawn(executable, ["--headless=new", "--remote-debugging-address=127.0.0.1",
  "--remote-debugging-port=0", `--user-data-dir=${profile}`, "--no-first-run",
  "--no-default-browser-check", "--disable-background-networking", "--disable-extensions",
  "--disable-component-update", "--disable-sync", "about:blank"], { stdio: "ignore" });

const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(check, label, timeout = 10000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const result = await check();
    if (result) return result;
    await sleep(100);
  }
  throw new Error(`Timed out: ${label}`);
}

let socket;
let sequence = 0;
const pending = new Map();
const handlers = [];
const errors = [];
const requests = new Set();
function send(method, params = {}, sessionId) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`CDP timeout: ${method}`));
    }, 10000);
    pending.set(id, { resolve, reject, timer });
    socket.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
  });
}

try {
  const activePort = path.join(profile, "DevToolsActivePort");
  await until(async () => {
    if (browser.exitCode !== null) throw new Error(`Browser exited: ${browser.exitCode}`);
    return access(activePort).then(() => true, error => {
      if (error.code === "ENOENT") return false;
      throw error;
    });
  }, "browser debugging endpoint");
  const [port, endpoint] = (await readFile(activePort, "utf8")).trim().split(/\r?\n/);
  socket = new WebSocket(`ws://127.0.0.1:${port}${endpoint}`);
  await new Promise((resolve, reject) => {
    socket.addEventListener("open", resolve, { once: true });
    socket.addEventListener("error", reject, { once: true });
  });
  socket.addEventListener("message", event => {
    const message = JSON.parse(event.data);
    if (message.id) {
      const request = pending.get(message.id);
      if (!request) return;
      clearTimeout(request.timer);
      pending.delete(message.id);
      if (message.error) request.reject(new Error(JSON.stringify(message.error)));
      else request.resolve(message.result);
    } else {
      for (const handler of handlers) handler(message);
    }
  });
  const { targetId } = await send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
  const call = (method, params) => send(method, params, sessionId);
  await Promise.all([call("Page.enable"), call("Runtime.enable"), call("Log.enable"), call("Network.enable")]);
  await send("Browser.setDownloadBehavior", { behavior: "allow", downloadPath: downloads });
  handlers.push(message => {
    if (message.method === "Runtime.exceptionThrown") errors.push(JSON.stringify(message.params.exceptionDetails));
    if (message.method === "Log.entryAdded" && message.params.entry.level === "error") errors.push(message.params.entry.text);
    if (message.method === "Network.requestWillBeSent") requests.add(message.params.request.url);
  });
  async function evaluate(expression) {
    const response = await call("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
    if (response.exceptionDetails) throw new Error(JSON.stringify(response.exceptionDetails));
    return response.result.value;
  }
  async function navigate(url) {
    await call("Page.navigate", { url });
    await until(() => evaluate("document.getElementById('cut')?.disabled === false"), "verified artifact");
  }
  async function matchNativeFrames() {
    const matches = await evaluate(`(async () => {
      const results = [];
      for (const [button, platform] of [['preview','windows'],['preview-linux','linux']]) {
        const control = document.getElementById(button);
        const frame = control.querySelector('canvas');
        const clicked = control.getAttribute('aria-pressed') === 'true';
        const img = document.getElementById(platform + (clicked ? '-clicked' : '-capture'));
        await img.decode();
        const reference = document.createElement('canvas');
        reference.width = img.naturalWidth;
        reference.height = img.naturalHeight;
        reference.getContext('2d').drawImage(img, 0, 0);
        const pixels = canvas => canvas.getContext('2d').getImageData(0, 0, canvas.width, canvas.height).data;
        const actual = pixels(frame), expected = pixels(reference);
        results.push(actual.length === expected.length && actual.every((value, i) => value === expected[i]));
      }
      return results;
    })()`);
    assert.deepEqual(matches, [true, true], "Both simulated frames must match the native captures");
  }
  await call("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await navigate(`${base}/`);
  assert.equal(await evaluate("document.querySelectorAll('.hex-row').length"), Math.ceil(manifest.originalSize / 16));
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  assert.equal(await evaluate("document.getElementById('cut').getBoundingClientRect().bottom <= 720"), true);
  await matchNativeFrames();
  assert.equal(await evaluate("[...document.querySelectorAll('.hex-column-head .hex-data span')].every((label, index) => Math.abs(label.getBoundingClientRect().left - document.querySelectorAll('.hex-row:first-child .hex-data span')[index].getBoundingClientRect().left) < 1)"), true);
  await evaluate("document.getElementById('preview').focus()");
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: " ", code: "Space", windowsVirtualKeyCode: 32 });
  assert.equal(await evaluate("document.getElementById('preview').getAttribute('aria-pressed')"), "true");
  assert.equal(await evaluate("document.getElementById('preview-linux').getAttribute('aria-pressed')"), "false");
  await matchNativeFrames();
  await evaluate("document.getElementById('preview-linux').click()");
  await matchNativeFrames();
  const targetRow = () => evaluate("Number(document.querySelector('.hex-row.target').dataset.offset)");
  const core = manifest.regions.find(r => r.kind === "shared");
  const row = offset => Math.floor(offset / 16) * 16;
  const displayedCore = () => evaluate("[...document.querySelectorAll('.hex-data .byte.shared')].map(b => b.textContent).join('')");
  const coreBytes = expected.subarray(core.start, core.end).toString("hex").toUpperCase();
  await evaluate("document.getElementById('show-marker').click()");
  assert.equal(await targetRow(), row(manifest.markerOffset));
  await evaluate("document.getElementById('show-core').click()");
  assert.equal(await targetRow(), row(core.start));
  assert.equal(await displayedCore(), coreBytes);
  assert.equal(await evaluate("document.querySelectorAll('.hex-data .proof-byte').length"), 1);
  assert.equal(await evaluate("document.getElementById('compare').disabled"), false);
  await evaluate("document.getElementById('compare').click()");
  await evaluate("Promise.all([...document.querySelectorAll('.evidence-pair img')].map(img=>img.decode()))");
  assert.equal(await evaluate("document.getElementById('windows-x').textContent"), "x = 32");
  assert.equal(await evaluate("document.getElementById('linux-x').textContent"), "x = 52");
  assert.equal(await evaluate("[...document.querySelectorAll('.evidence-pair img')].every(img=>img.src.includes('-shifted') && img.naturalWidth > 0)"), true);
  await evaluate("document.getElementById('compare').click()");
  assert.equal(await evaluate("document.getElementById('windows-x').textContent"), "x = 24");
  assert.equal(await evaluate("document.getElementById('linux-x').textContent"), "x = 44");
  await matchNativeFrames();
  await evaluate("document.getElementById('download-windows').click(); document.getElementById('download-linux').click()");
  for (const [name, digest] of [["release-the-penguin.exe", manifest.originalSha256], ["penguin-linux", manifest.linuxSha256]]) {
    const file = path.join(downloads, name);
    await until(() => access(file).then(() => true, error => {
      if (error.code === "ENOENT") return false;
      throw error;
    }), `download ${name}`);
    assert.equal(createHash("sha256").update(await readFile(file)).digest("hex"), digest);
  }
  await evaluate("document.getElementById('cut').click()");
  assert.equal(await evaluate("scrollY"), 0, "Cutting should not scroll the page away from the artifact");
  assert.equal(await evaluate("document.querySelector('.hex-data .byte').textContent"), "7F");
  assert.equal(await evaluate("document.getElementById('file-name').textContent"), "penguin-linux");
  assert.equal(await evaluate("document.getElementById('cut').disabled"), false);
  assert.equal(await evaluate("document.getElementById('cut-label').textContent"), "Restore original");
  assert.equal(await evaluate("document.getElementById('preview-linux').getAttribute('aria-current')"), "true");
  assert.equal(await evaluate("document.getElementById('show-marker').disabled"), true);
  await matchNativeFrames();
  assert.equal(await evaluate("document.activeElement.id"), "cut");
  assert.equal(await targetRow(), row(core.start - manifest.cutOffset));
  assert.equal(await displayedCore(), coreBytes);
  assert.equal(await evaluate("document.querySelectorAll('.hex-data .byte.marker').length"), 0);
  assert.equal(await evaluate("document.querySelectorAll('.hex-data .byte.windows').length > 0"), true);
  assert.equal(await evaluate("document.querySelectorAll('.hex-row').length"), Math.ceil(manifest.linuxSize / 16));
  const desktop = await call("Page.captureScreenshot", { format: "png" });
  await writeFile(path.join(results, "desktop.png"), Buffer.from(desktop.data, "base64"));
  await call("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r" });
  await call("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
  assert.equal(await evaluate("document.getElementById('cut-label').textContent"), "Cut at the marker");
  assert.equal(await evaluate("document.getElementById('format-badge').textContent"), "PE32+");
  assert.equal(await targetRow(), row(core.start));
  assert.equal(await displayedCore(), coreBytes);
  const art = manifest.regions.find(r => r.kind === "penguin");
  await evaluate("document.getElementById('show-art').click(); document.getElementById('cut').click()");
  assert.equal(await targetRow(), row(art.start - manifest.cutOffset));
  await evaluate("document.getElementById('reset').click()");
  assert.equal(await targetRow(), row(art.start));
  assert.equal(await evaluate("document.querySelector('.hex-data .byte').textContent"), "4D");

  await call("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await navigate(`${base}/release-the-penguin/`);
  assert.equal(await evaluate("document.documentElement.scrollWidth <= innerWidth"), true);
  assert.equal(await evaluate("document.getElementById('cut').getBoundingClientRect().bottom <= innerHeight"), true);
  assert.equal(await evaluate("document.getElementById('preview-linux').getBoundingClientRect().top < document.getElementById('hex-scroll').getBoundingClientRect().top"), true);
  await matchNativeFrames();
  const mobile = await call("Page.captureScreenshot", { format: "png" });
  await writeFile(path.join(results, "mobile.png"), Buffer.from(mobile.data, "base64"));
  await evaluate("document.getElementById('preview-linux').click()");
  await matchNativeFrames();
  await evaluate("document.getElementById('cut').click()");
  assert.equal(await evaluate("document.getElementById('cut-label').textContent"), "Restore original");
  await evaluate("document.getElementById('cut').click()");
  assert.equal(await evaluate("document.getElementById('file-name').textContent"), "release-the-penguin.exe");
  assert.equal(await evaluate("document.querySelector('.hex-data .byte').textContent"), "4D");
  const contrast = await evaluate(`(() => {
    const rgb = value => value.match(/[\\d.]+/g).slice(0,3).map(Number);
    const luminance = value => rgb(value).map(v => {v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4})
      .reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0);
    return ['.intro p','.status','.download-note','.primary-button','.hex-foot'].map(selector => {
      const element=document.querySelector(selector); let parent=element, background;
      while(parent){background=getComputedStyle(parent).backgroundColor;if(background!=='rgba(0, 0, 0, 0)')break;parent=parent.parentElement;}
      const a=luminance(getComputedStyle(element).color),b=luminance(background);
      return {selector,ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05)};
    });
  })()`);
  assert.ok(contrast.every(item => item.ratio >= 4.5), JSON.stringify(contrast));

  await call("Fetch.enable", { patterns: [{ urlPattern: "*assets/release-the-penguin.exe", requestStage: "Request" }] });
  const changed = Buffer.from(expected);
  changed[changed.length - 1] ^= 1;
  handlers.push(message => {
    if (message.method === "Fetch.requestPaused") {
      call("Fetch.fulfillRequest", { requestId: message.params.requestId, responseCode: 200,
        responseHeaders: [{ name: "Content-Type", value: "application/octet-stream" }],
        body: changed.toString("base64") }).catch(error => errors.push(error.message));
    }
  });
  await call("Page.navigate", { url: `${base}/` });
  await until(() => evaluate("document.getElementById('status')?.textContent.includes('checksum mismatch')"), "tamper rejection");
  assert.equal(await evaluate("['cut','download-windows','download-linux'].every(id=>document.getElementById(id).disabled)"), true);
  await call("Fetch.disable");
  assert.deepEqual(errors, []);
  assert.ok([...requests].every(url => url.startsWith(base) || url === "about:blank" || url.startsWith("blob:")), [...requests].join("\n"));
  const result = { desktop: true, mobile: true, keyboard: true, cutAndReset: true, sharedBytes: true, nativeComparison: true,
    nativePixelMatch: true, exactDownloads: true, projectSubpath: true, tamperRejected: true, consoleErrors: errors,
    thirdPartyRequests: false, contrast };
  await writeFile(path.join(results, "browser-result.json"), JSON.stringify(result, null, 2) + "\n");
  console.log(JSON.stringify(result, null, 2));
  await send("Browser.close");
} finally {
  if (socket) socket.close();
  for (const item of pending.values()) clearTimeout(item.timer);
  if (browser.exitCode === null) {
    await Promise.race([new Promise(resolve => browser.once("exit", resolve)), sleep(3000)]);
    if (browser.exitCode === null) browser.kill();
  }
}
