"""Automated tests for deployment-time direct gallery packaging, WebP-in-.jpg handling,
default-entry 46-photo rendering (without ?local=1 or catalog opt-in), missing-manifest
fallback, and public repository boundary protection.
"""
from __future__ import annotations

from functools import partial
import hashlib
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import build_direct_gallery as bdg  # noqa: E402
import build_public  # noqa: E402
import check_repo_boundary  # noqa: E402


def _make_webp_bytes(width: int = 160, height: int = 120, seed: int = 1, *, with_exif: bool = False) -> bytes:
    from PIL import Image

    color = ((seed * 37) % 190 + 30, (seed * 71) % 190 + 30, (seed * 113) % 190 + 30)
    img = Image.new("RGB", (width, height), color=color)
    img.putpixel((seed % width, seed % height), (252, 246, 224))
    buf = io.BytesIO()
    save_kwargs: dict[str, object] = {"format": "WEBP", "quality": 88}
    if with_exif:
        exif = Image.Exif()
        exif[0x010E] = "Synthetic private camera tag"
        save_kwargs["exif"] = exif.tobytes()
    img.save(buf, **save_kwargs)
    return buf.getvalue()


def _make_jpeg_bytes(width: int = 160, height: int = 120, seed: int = 1) -> bytes:
    from PIL import Image

    color = ((seed * 53) % 190 + 30, (seed * 97) % 190 + 30, (seed * 131) % 190 + 30)
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def _chromium() -> str | None:
    for name in ("chromium", "chromium-browser", "google-chrome", "msedge", "chrome"):
        if binary := shutil.which(name):
            return binary
    for base in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        for app in ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe"):
            path = Path(os.environ.get(base, "")) / app
            if path.is_file():
                return str(path)
    mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    return str(mac) if mac.is_file() else None


def _isolated_browser_args_and_env(profile_root: Path) -> tuple[list[str], dict[str, str]]:
    home_dir = profile_root / "home"
    config_dir = profile_root / "config"
    cache_dir = profile_root / "cache"
    data_dir = profile_root / "data"
    state_dir = profile_root / "state"
    for folder in (home_dir, config_dir, cache_dir, data_dir, state_dir):
        folder.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop("CHROME_CONFIG_HOME", None)
    env.pop("CHROME_USER_DATA_DIR", None)
    env["HOME"] = str(home_dir)
    env["XDG_CONFIG_HOME"] = str(config_dir)
    env["XDG_CACHE_HOME"] = str(cache_dir)
    env["XDG_DATA_HOME"] = str(data_dir)
    env["XDG_STATE_HOME"] = str(state_dir)
    extra_args = ["--password-store=basic", "--no-default-browser-check"]
    if not sys.platform.startswith("linux"):
        extra_args.append(f"--user-data-dir={profile_root / 'udd'}")
    return extra_args, env


class DirectGalleryPackagingAndFrontendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="zq-direct-gallery-")
        self.root = Path(self.tmp.name)
        self.staging_dir = self.root / "staging-media"
        self.sizhong_dir = self.staging_dir / "sizhong"
        self.aerial_dir = self.staging_dir / "aerial"
        self.reports_dir = self.staging_dir / "reports"
        self.sizhong_dir.mkdir(parents=True, exist_ok=True)
        self.aerial_dir.mkdir(parents=True, exist_ok=True)
        self.reports_dir.mkdir(parents=True, exist_ok=True)

        self.sizhong_raw: dict[str, bytes] = {}
        sizhong_slide_paths: list[str] = []
        for idx in range(1, 32):
            fname = f"slide_{idx:02d}.jpg"
            # Real staging files are RIFF/WEBP bytes saved under a .jpg extension.
            # Also mix in an EXIF-bearing WebP on slide_04 and real JPEG on slide_05 to test all paths.
            if idx == 4:
                blob = _make_webp_bytes(200, 150, seed=idx, with_exif=True)
            elif idx == 5:
                blob = _make_jpeg_bytes(200, 150, seed=idx)
            else:
                blob = _make_webp_bytes(200, 150, seed=idx)
            (self.sizhong_dir / fname).write_bytes(blob)
            self.sizhong_raw[fname] = blob
            sizhong_slide_paths.append(
                f"/data/internal/transcriber/20270102-082007-02-20270102-zhangqiu-douyin-sizhong/{fname}"
            )

        (self.sizhong_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "platform": "douyin",
                    "video_id": "7725890537546353946",
                    "title": "2008年的章丘四中生活圈。高中毕业后，08年初又回到章丘明水，拍了拍住校时常去地方：西北风面馆，清照路，网吧一条街，温馨生日屋.... #章丘 #章丘四中",
                    "author": "纪实的中登",
                    "is_image_note": True,
                    "total_slides": 31,
                    "downloaded_slides": 31,
                    "duplicate_of": "20270102-052407-01-20270102-zhangqiu-douyin-sizhong",
                    "slide_paths": sizhong_slide_paths,
                    "source_url": "https://www.douyin.com/video/7725890537546353946",
                    "resolved_url": "https://www.iesdouyin.com/share/note/7725890537546353946/?did=MS4wLjABAAAAnjG7zSBwlKMzn7-HKBU0OueUFoqDS19IyeZXdsfpbPR4bUQi1Pj83TAe-jdUg2QN",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.aerial_raw: dict[str, bytes] = {}
        aerial_slide_paths: list[str] = []
        for idx in range(1, 16):
            fname = f"slide_{idx:02d}.jpg"
            blob = _make_webp_bytes(180, 240, seed=100 + idx)
            (self.aerial_dir / fname).write_bytes(blob)
            self.aerial_raw[fname] = blob
            aerial_slide_paths.append(
                f"/data/internal/transcriber/20270102-082007-01-20270102-zhangqiu-douyin-aerial-/{fname}"
            )

        (self.aerial_dir / "metadata.json").write_text(
            json.dumps(
                {
                    "platform": "douyin",
                    "video_id": "7724342156693593833",
                    "title": "飞机上看章丘，明水古城、章丘政务区、大站水库、山大章丘龙山校区、章丘港、文祖街道…你看到了哪里？",
                    "author": "🌍我在地球的日子✈️",
                    "is_image_note": True,
                    "total_slides": 15,
                    "downloaded_slides": 15,
                    "duplicate_of": "20261229-102207-01-20261229-zhangqiu-douyin-aerial-",
                    "slide_paths": aerial_slide_paths,
                    "source_url": "https://www.douyin.com/video/7724342156693593833",
                    "resolved_url": "https://www.iesdouyin.com/share/note/7724342156693593833/?did=MS4wLjABAAAAnjG7zSBwlKMzn7-HKBU0OueUFoqDS19IyeZXdsfpbPR4bUQi1Pj83TAe-jdUg2QN",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        (self.reports_dir / "sizhong-report").write_text(
            "# 2008 四中报告\n> **疑似重复媒体投递**\n## 逐图说明\n**第 1 张**　百脉泉广场迎奥运拱门。\n## 提取链接（URLs）\n- https://v.douyin.com/wu6L-nfGbi4/\n",
            encoding="utf-8",
        )
        (self.reports_dir / "aerial-report").write_text(
            "# 高空航拍报告\n> **疑似重复媒体投递**\n## 逐图说明\n**第 1 张**　客机俯瞰章丘全域。\n## 提取链接（URLs）\n- https://v.douyin.com/N2H1wI4li5w/\n",
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_build_direct_gallery_handles_webp_in_jpg_preserves_order_and_blocks_leaks(self) -> None:
        out_site = self.root / "dist_site"
        summary = bdg.build_direct_gallery(
            site_output=out_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        self.assertEqual(summary["total_collections"], 2)
        self.assertEqual(summary["total_slides"], 46)

        # CLI --verify passes on the built output
        self.assertEqual(bdg.main(["--verify", "--site-output", str(out_site)]), 0)

        manifest_path = out_site / "data" / "direct_gallery.json"
        self.assertTrue(manifest_path.is_file())
        manifest_text = manifest_path.read_text(encoding="utf-8")
        manifest = json.loads(manifest_text)

        # Validate against schemas/direct_gallery.schema.json
        schema = json.loads((ROOT / "schemas" / "direct_gallery.schema.json").read_text(encoding="utf-8"))
        try:
            import jsonschema  # type: ignore

            validator = getattr(jsonschema, "Draft202012Validator", None)
            if validator is not None:
                validator(schema).validate(manifest)
        except ImportError:
            pass

        # Ensure empty public templates in out_site remain untouched (no catalog opt-in needed)
        self.assertEqual(
            json.loads((out_site / "data" / "catalog.json").read_text(encoding="utf-8")),
            check_repo_boundary.SITE_TEMPLATES["site/data/catalog.json"],
        )
        self.assertEqual(
            json.loads((out_site / "data" / "entries.json").read_text(encoding="utf-8")),
            check_repo_boundary.SITE_TEMPLATES["site/data/entries.json"],
        )

        # Verify 31 + 15 = 46 ordering, attribution, original links, and WebP normalization
        self.assertEqual(manifest["total_slides"], 46)
        c_sizhong, c_aerial = manifest["collections"]
        self.assertEqual(c_sizhong["collection_id"], "sizhong-2008")
        self.assertEqual(c_sizhong["slide_count"], 31)
        self.assertEqual(c_sizhong["author"], "纪实的中登")
        self.assertEqual(c_sizhong["origin_url"], "https://v.douyin.com/wu6L-nfGbi4/")
        self.assertEqual(c_sizhong["captured_year"], 2008)
        self.assertEqual(c_sizhong["time_label"], "2008 年初")
        self.assertEqual(
            [s["filename"] for s in c_sizhong["slides"]],
            [f"slide_{i:02d}.webp" for i in range(1, 32)],
        )

        self.assertEqual(c_aerial["collection_id"], "aerial-panorama")
        self.assertEqual(c_aerial["slide_count"], 15)
        self.assertEqual(c_aerial["author"], "🌍我在地球的日子✈️")
        self.assertEqual(c_aerial["origin_url"], "https://v.douyin.com/N2H1wI4li5w/")
        self.assertEqual(c_aerial["captured_year"], "unknown")
        self.assertEqual(
            [s["filename"] for s in c_aerial["slides"]],
            [f"slide_{i:02d}.webp" for i in range(1, 16)],
        )

        # Clean WebP-in-.jpg (e.g. slide_01.jpg) is preserved byte-exact as slide_01.webp
        s1_out = (out_site / "assets/gallery/sizhong-2008/slide_01.webp").read_bytes()
        self.assertEqual(s1_out, self.sizhong_raw["slide_01.jpg"])
        self.assertEqual(c_sizhong["slides"][0]["sha256"], hashlib.sha256(s1_out).hexdigest())

        # EXIF-bearing WebP (slide_04.jpg) and real JPEG (slide_05.jpg) are converted to clean EXIF-free WebP
        for idx in (4, 5):
            data = (out_site / f"assets/gallery/sizhong-2008/slide_{idx:02d}.webp").read_bytes()
            self.assertEqual(data[:4], b"RIFF")
            self.assertEqual(data[8:12], b"WEBP")
            self.assertFalse(bdg._webp_has_metadata_chunks(data))

        # No internal paths, resolved_url device tokens, Drive IDs, or server IPs leak into manifest
        self.assertNotIn("/data/internal/", manifest_text)
        self.assertNotIn("iesdouyin.com", manifest_text)
        self.assertNotIn("duplicate_of", manifest_text)

        # Refuses writing directly inside the Git-tracked site/ directory
        with self.assertRaisesRegex(ValueError, "Git-tracked site/"):
            bdg.build_direct_gallery(site_output=ROOT / "site", staging_dir=self.staging_dir)

        # Sensitive leak guard blocks Google Drive File IDs and server IPv4 addresses
        for leaked in (
            {**manifest, "title": "Leak 1SuItDWiO56enF9khHX2XhAB-l-z9pli2"},
            {**manifest, "title": "Server 198.51.100.42"},
            {**manifest, "drive_file_id": "abc"},
        ):
            with self.assertRaises(ValueError):
                bdg._check_no_sensitive_manifest_content(leaked)

        # Tampering with an exported WebP causes verify_direct_gallery to fail
        (out_site / "assets/gallery/aerial-panorama/slide_15.webp").write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "sha256 mismatch"):
            bdg.verify_direct_gallery(out_site)

    def test_repo_boundary_blocks_direct_gallery_manifest_images_and_drive_ids(self) -> None:
        fake_repo = self.root / "boundary_check"
        blocked_files = [
            "site/data/direct_gallery.json",
            "docs/direct_gallery.json",
            "site/assets/gallery/sizhong-2008/slide_01.webp",
            "site/assets/gallery/aerial-panorama/slide_01.jpg",
            "docs/leak_id.md",
        ]
        for rel in blocked_files:
            target = fake_repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            if rel.endswith(".md"):
                target.write_text("Leaked Drive ID 1SuItDWiO56enF9khHX2XhAB-l-z9pli2\n", encoding="utf-8")
            elif rel.endswith(".json"):
                target.write_text('{"direct_exhibition": true}\n', encoding="utf-8")
            else:
                target.write_bytes(self.sizhong_raw["slide_01.jpg"])

        errors = check_repo_boundary.scan_files(fake_repo, blocked_files)
        self.assertEqual(len(errors), len(blocked_files), errors)

    def test_default_entry_renders_46_photos_and_missing_manifest_falls_back_via_node(self) -> None:
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for frontend integration harness")

        deployed_site = self.root / "deployed_site"
        bdg.build_direct_gallery(
            site_output=deployed_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        plain_site = self.root / "plain_site"
        build_public.build_public_site(ROOT / "site", plain_site)

        harness_code = r"""
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeElement(id, doc) {
  const listeners = new Map();
  const classes = new Set();
  const attrs = new Map();
  return {
    id,
    tagName: "DIV",
    hidden: false,
    disabled: false,
    checked: false,
    open: false,
    value: "",
    src: "",
    href: "",
    alt: "",
    textContent: "",
    _innerHTML: "",
    dataset: {},
    children: [],
    complete: true,
    naturalWidth: 1600,
    naturalHeight: 1200,
    clientWidth: 900,
    clientHeight: 600,
    scrollLeft: 0,
    scrollTop: 0,
    options: [],
    style: {
      width: "",
      height: "",
      setProperty(k, v) { this[k] = v; },
      removeProperty(k) { this[k] = ""; }
    },
    classList: {
      add(...cs) { cs.forEach(c => classes.add(c)); },
      remove(...cs) { cs.forEach(c => classes.delete(c)); },
      toggle(c, force) {
        const next = force === undefined ? !classes.has(c) : Boolean(force);
        if (next) classes.add(c); else classes.delete(c);
        return next;
      },
      contains(c) { return classes.has(c); }
    },
    set innerHTML(val) {
      this._innerHTML = String(val ?? "");
      this.textContent = this._innerHTML.replace(/<[^>]*>/g, " ");
      if (id === "story-period" || id === "story-source" || id === "story-record-type" || id === "source-order") {
        const opts = [];
        const re = /<option\s+value="([^"]*)"/g;
        let m;
        while ((m = re.exec(this._innerHTML)) !== null) opts.push({ value: m[1] });
        this.options = opts;
      }
    },
    get innerHTML() { return this._innerHTML; },
    setAttribute(k, v) { attrs.set(k, String(v)); },
    getAttribute(k) { return attrs.has(k) ? attrs.get(k) : null; },
    removeAttribute(k) { attrs.delete(k); },
    toggleAttribute(k, force) {
      const next = force === undefined ? !attrs.has(k) : Boolean(force);
      if (next) attrs.set(k, ""); else attrs.delete(k);
    },
    addEventListener(type, fn) {
      if (!listeners.has(type)) listeners.set(type, []);
      listeners.get(type).push(fn);
    },
    emit(type, ev = {}) {
      for (const fn of (listeners.get(type) || [])) fn(ev);
    },
    showModal() { this.open = true; },
    close() { this.open = false; this.emit("close"); },
    focus() {},
    scrollTo(x, y) {
      if (typeof x === "object" && x) { this.scrollTop = x.top || 0; }
      else { this.scrollLeft = x || 0; this.scrollTop = y || 0; }
    },
    scrollIntoView() {},
    append(...nodes) { this.children.push(...nodes); },
    appendChild(node) { this.children.push(node); return node; },
    replaceChildren(...nodes) { this.innerHTML = ""; this.children = [...nodes]; },
    getBoundingClientRect() {
      const w = parseFloat(this.style.width) || 800;
      const h = parseFloat(this.style.height) || 600;
      return { left: 0, top: 0, right: w, bottom: h, width: w, height: h };
    },
    querySelector(sel) {
      if (typeof sel === "string" && sel.startsWith("#") && doc) return doc.getElementById(sel.slice(1));
      return makeElement(id + ":" + sel, doc);
    },
    querySelectorAll() { return []; },
    closest() { return null; }
  };
}

async function bootSite(siteDir, initialUrl) {
  const parsed = new URL(initialUrl);
  const elements = new Map();
  const fetches = [];
  const navLinks = ["map", "stories", "sources", "photos", "roam", "shelf", "about"].map(v => {
    const link = makeElement("nav-" + v);
    link.dataset.view = v;
    return link;
  });
  const doc = {
    title: "",
    activeElement: { tagName: "BODY" },
    documentElement: { dataset: {} },
    body: null,
    createElement(tag) {
      const el = makeElement("created-" + tag, doc);
      el.tagName = String(tag || "DIV").toUpperCase();
      return el;
    },
    getElementById(id) {
      if (!elements.has(id)) elements.set(id, makeElement(id, doc));
      return elements.get(id);
    },
    querySelector(sel) {
      if (sel === '.main-nav [data-view="roam"]') return navLinks.find(l => l.dataset.view === "roam");
      if (sel === ".photo-lightbox-details") return doc.getElementById("photo-lightbox-details");
      if (sel === "#view-stories .story-controls") return doc.getElementById("story-controls");
      return null;
    },
    querySelectorAll(sel) {
      if (sel === ".main-nav [data-view]") return navLinks;
      if (sel === "dialog[open]") return [...elements.values()].filter(e => e.open);
      if (sel === "dialog") return [];
      return [];
    },
    addEventListener() {}
  };
  doc.body = makeElement("body", doc);

  for (const v of ["map", "sources", "stories", "read", "photos", "roam", "shelf", "about", "checks"]) {
    doc.getElementById("view-" + v).hidden = v !== "map";
  }
  doc.getElementById("load-error").hidden = true;
  doc.getElementById("supplement-error").hidden = true;
  doc.getElementById("photo-aerial-notice").hidden = true;
  doc.getElementById("photo-collections-summary").hidden = true;
  doc.getElementById("photo-landmark-toolbar").hidden = true;
  doc.getElementById("photo-lightbox-copyright-warn").hidden = true;

  const locationObj = {
    href: parsed.href,
    origin: parsed.origin,
    protocol: parsed.protocol,
    host: parsed.host,
    hostname: parsed.hostname,
    pathname: parsed.pathname,
    search: parsed.search,
    hash: parsed.hash
  };

  const sandbox = {
    console,
    URL,
    URLSearchParams,
     Set, Map, Promise, Math, Number, String, Boolean, Array, Object, RegExp, Error, JSON,
    setTimeout, clearTimeout,
    requestAnimationFrame: fn => setTimeout(fn, 0),
    cancelAnimationFrame: id => clearTimeout(id),
    location: locationObj,
    history: {
      state: null,
      replaceState(st, _t, url) {
        this.state = st;
        if (url) {
          const u = new URL(url, locationObj.origin);
          locationObj.hash = u.hash;
          locationObj.search = u.search;
          locationObj.href = u.href;
        }
      },
      pushState(st, _t, url) { this.replaceState(st, _t, url); }
    },
    localStorage: { getItem: () => "{}", setItem() {} },
    navigator: {},
    document: doc,
    fetch: async (relUrl) => {
      const clean = String(relUrl).replace(/^\//, "");
      fetches.push(clean);
      const filePath = path.join(siteDir, clean);
      if (!fs.existsSync(filePath) || !fs.statSync(filePath).isFile()) {
        return { ok: false, status: 404, json: async () => { throw new Error("404"); } };
      }
      const raw = fs.readFileSync(filePath, "utf8");
      return { ok: true, status: 200, json: async () => JSON.parse(raw), text: async () => raw };
    }
  };
  sandbox.window = sandbox;
  sandbox.globalThis = sandbox;
  const winListeners = new Map();
  sandbox.addEventListener = (type, fn) => {
    if (!winListeners.has(type)) winListeners.set(type, []);
    winListeners.get(type).push(fn);
  };
  sandbox.emitWindow = (type, ev = {}) => {
    for (const fn of (winListeners.get(type) || [])) fn(ev);
  };
  sandbox.scrollTo = () => {};

  // Minimal stubs for sibling views not under photo gallery test
  sandbox.ZhangqiuChecks = { render() {}, showNote() {}, placeUrl: () => "#map", describe: () => "", areaNote: () => "" };
  sandbox.ZhangqiuReader = { render: () => null };
  sandbox.ZhangqiuShareCard = { openForStory() {}, openForPlace() {} };
  sandbox.ZhangqiuSourcePage = { show() {} };
  sandbox.ZhangqiuSpacetimeMap = {
    init() {},
    onDataLoaded() {},
    onViewChange() {},
    applyRouteParams() {},
    lookupItems: () => [],
    hasPlace: pid => ["zq-place-baimaiquan", "zq-place-mingshui", "zq-place-shuyuquan", "zq-place-longshan", "zq-place-xiaoqinghe", "zq-place-xiuyuanhe", "zq-place-shuangshan", "zq-place-wenzu"].includes(pid)
  };
  sandbox.ZhangqiuRagAssistant = { init() {}, onDataLoaded() {}, open() {}, available: async () => false, hasOriginals: () => false };
  sandbox.ZhangqiuRoam = { init() {}, pause() {}, render: async () => {} };

  const ctx = vm.createContext(sandbox);
  for (const scriptRel of ["js/collection.js", "js/lookup.js", "js/reading-room.js", "js/photo-viewer.js", "app.js"]) {
    const code = fs.readFileSync(path.join(siteDir, scriptRel), "utf8");
    vm.runInContext(code, ctx, { filename: scriptRel });
  }

  for (let i = 0; i < 50 && !sandbox.ZhangqiuApp?.state?.dataLoaded; i++) {
    await new Promise(r => setTimeout(r, 10));
  }
  await new Promise(r => setTimeout(r, 20));
  return { sandbox, doc, fetches, navLinks };
}

(async () => {
  const [deployedDir, plainDir] = process.argv.slice(2);

  // 1. Default entry (no ?local=1, no #hash, untouched empty catalog.json) with deployed direct gallery
  const deployed = await bootSite(deployedDir, "https://preview.example.test/");
  const app = deployed.sandbox.ZhangqiuApp;
  const room = deployed.sandbox.ZhangqiuRoom;
  const el = id => deployed.doc.getElementById(id);

  if (!app.state.dataLoaded) throw new Error("deployed site failed to load");
  if (app.state.view !== "photos" || el("view-photos").hidden || !el("view-map").hidden) {
    throw new Error("default entry did not open photos view directly: view=" + app.state.view);
  }
  if (el("photo-count").textContent !== "46 张影像") {
    throw new Error("expected 46 photos at default entry, got: " + el("photo-count").textContent);
  }

  // Verify exact order of all 46 rendered img src attributes: 31 sizhong followed by 15 aerial
  const gridHtml = el("photo-grid").innerHTML;
  const srcs = [...gridHtml.matchAll(/<img\s+src="([^"]+)"/g)].map(m => m[1]);
  if (srcs.length !== 46) throw new Error("expected 46 <img> tags, got: " + srcs.length);
  for (let i = 1; i <= 31; i++) {
    const expected = `assets/gallery/sizhong-2008/slide_${String(i).padStart(2, "0")}.webp`;
    if (srcs[i - 1] !== expected) throw new Error(`item ${i} mismatch: ${srcs[i - 1]} != ${expected}`);
  }
  for (let i = 1; i <= 15; i++) {
    const expected = `assets/gallery/aerial-panorama/slide_${String(i).padStart(2, "0")}.webp`;
    if (srcs[30 + i] !== expected) throw new Error(`item ${31 + i} mismatch: ${srcs[30 + i]} != ${expected}`);
  }

  // Verify authors, original links, and timestamps
  for (const requiredText of [
    "纪实的中登",
    "https://v.douyin.com/wu6L-nfGbi4/",
    "2008 年初",
    "🌍我在地球的日子✈️",
    "https://v.douyin.com/N2H1wI4li5w/",
    "拍摄年份未知（unknown）"
  ]) {
    if (!gridHtml.includes(requiredText) && !el("photo-collections-summary").innerHTML.includes(requiredText)) {
      throw new Error("missing required attribution/link/time: " + requiredText);
    }
  }

  // Verify NO restricted / local-only / preview-gate copy appears anywhere
  const combinedText = el("photo-collections-summary").innerHTML + "\n" + gridHtml;
  for (const forbidden of ["仅本机参考", "版权受限", "内测参考", "copyrighted_reference_only"]) {
    if (combinedText.includes(forbidden)) {
      throw new Error("forbidden gating copy leaked into direct gallery: " + forbidden);
    }
  }
  if (!el("photo-aerial-notice").hidden) throw new Error("restricted aerial notice must stay hidden");

  // Verify two group filters (31 and 15) and landmark filter
  await room.renderPhotos(new URLSearchParams("group=2008四中与明水老照片"));
  if (el("photo-count").textContent !== "31 张影像") {
    throw new Error("group 1 count mismatch: " + el("photo-count").textContent);
  }
  await room.renderPhotos(new URLSearchParams("group=当代章丘高空全景"));
  if (el("photo-count").textContent !== "15 张影像") {
    throw new Error("group 2 count mismatch: " + el("photo-count").textContent);
  }
  await room.renderPhotos(new URLSearchParams("group=当代章丘高空全景&landmark=明水古城"));
  if (el("photo-count").textContent !== "2 张影像") {
    throw new Error("landmark 明水古城 expected 2 aerial slides, got: " + el("photo-count").textContent);
  }

  // Verify lightbox opening, zoom/pan controls, prev/next switching, and clean non-gated metadata
  await room.renderPhotos(new URLSearchParams(""));
  app.openPhotoLightbox(app.state.photos[0], { gallery: app.state.photos, index: 0 });
  if (!el("photo-lightbox").open) throw new Error("lightbox failed to open");
  if (!el("photo-lightbox-attr").textContent.includes("纪实的中登")) throw new Error("lightbox author 1 mismatch");
  if (el("photo-lightbox-origin-link").href !== "https://v.douyin.com/wu6L-nfGbi4/") throw new Error("lightbox link 1 mismatch");
  if (!el("photo-lightbox-copyright-warn").hidden) throw new Error("lightbox copyright warn must be hidden");
  if (el("photo-lightbox-license").classList.contains("is-restricted")) throw new Error("lightbox license must not be marked restricted");

  const viewer = deployed.sandbox.ZhangqiuPhotoViewer;
  el("photo-zoom-in").emit("click");
  if (!viewer.zoomed() || viewer.getScale() < 2) throw new Error("viewer zoomIn failed");
  const beforeScrollLeft = el("photo-stage").scrollLeft;
  viewer.panBy(50, 30);
  if (el("photo-stage").scrollLeft !== beforeScrollLeft + 50) throw new Error("viewer panBy failed");
  viewer.reset();

  // Jump to slide 32 (first aerial slide) via next button from index 30
  app.openPhotoLightbox(app.state.photos[30], { gallery: app.state.photos, index: 30 });
  el("photo-lightbox-next").onclick();
  if (!el("photo-lightbox-attr").textContent.includes("🌍我在地球的日子✈️")) {
    throw new Error("stepping from slide 31 to slide 32 did not switch to aerial collection");
  }
  if (el("photo-lightbox-origin-link").href !== "https://v.douyin.com/N2H1wI4li5w/") {
    throw new Error("lightbox link 2 mismatch");
  }
  el("photo-lightbox").close();

  // Explicit #map navigation still renders the map view cleanly
  deployed.sandbox.location.hash = "#map";
  deployed.sandbox.emitWindow("hashchange");
  if (app.state.view !== "map" || el("view-map").hidden || !el("view-photos").hidden) {
    throw new Error("switching to #map failed when direct gallery is active");
  }

  // 2. Missing manifest fallback: plain public build works identically to baseline without errors
  const plain = await bootSite(plainDir, "https://preview.example.test/");
  if (!plain.sandbox.ZhangqiuApp.state.dataLoaded) throw new Error("plain site failed to load when manifest missing");
  if (plain.sandbox.ZhangqiuApp.state.view !== "map") {
    throw new Error("plain site without manifest should default to map view, got: " + plain.sandbox.ZhangqiuApp.state.view);
  }
  if (!plain.doc.getElementById("load-error").hidden || !plain.doc.getElementById("supplement-error").hidden) {
    throw new Error("missing direct_gallery.json should not trigger error banners");
  }
  await plain.sandbox.ZhangqiuRoom.renderPhotos(new URLSearchParams(""));
  if (plain.doc.getElementById("photo-count").textContent !== "0 张影像") {
    throw new Error("plain site expected 0 photos");
  }

  // 3. ?local=1 loopback isolation: does not fetch data/direct_gallery.json
  const localBoot = await bootSite(deployedDir, "http://127.0.0.1:8080/?local=1#map");
  if (localBoot.fetches.includes("data/direct_gallery.json")) {
    throw new Error("?local=1 mode must not fetch deployment direct_gallery.json");
  }

  console.log("DIRECT_GALLERY_FRONTEND_OK");
})().catch(err => {
  console.error(err);
  process.exit(1);
});
"""
        harness_path = self.root / "direct_gallery_harness.js"
        harness_path.write_text(harness_code, encoding="utf-8")
        proc = subprocess.run(
            [node, str(harness_path), str(deployed_site), str(plain_site)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("DIRECT_GALLERY_FRONTEND_OK", proc.stdout)

    def test_headless_browser_default_entry_46_photos_and_map_coexistence(self) -> None:
        browser = _chromium()
        if not browser:
            self.skipTest("Chromium/Chrome/Edge not installed in this environment")

        deployed_site = self.root / "browser_deployed"
        bdg.build_direct_gallery(
            site_output=deployed_site,
            staging_dir=self.staging_dir,
            build_public_first=True,
        )
        browser_check = """
(async () => {
  const assert = (ok, msg) => { if (!ok) throw new Error(msg); };
  const pause = ms => new Promise(r => setTimeout(r, ms));
  const el = id => document.getElementById(id);
  try {
    const app = window.ZhangqiuApp;
    for (let i = 0; i < 250 && !(app?.state?.dataLoaded && el("photo-grid").querySelectorAll(".photo-card-direct").length === 46); i++) {
      await pause(15);
    }
    assert(app.state.dataLoaded, "app did not finish loading");
    assert(app.state.view === "photos" && !el("view-photos").hidden, "default URL did not land on photos view");
    const cards = [...el("photo-grid").querySelectorAll(".photo-card-direct")];
    assert(cards.length === 46, "expected 46 direct cards, got " + cards.length);
    assert(cards.slice(0, 31).every(c => c.dataset.collection === "sizhong-2008"), "first 31 cards must be sizhong-2008");
    assert(cards.slice(31).every(c => c.dataset.collection === "aerial-panorama"), "last 15 cards must be aerial-panorama");
    const imgs = cards.map(c => c.querySelector("img"));
    for (let i = 0; i < 200 && !imgs.every(im => im.complete && im.naturalWidth > 0); i++) await pause(15);
    assert(imgs.every(im => im.complete && im.naturalWidth > 0), "not all 46 WebP images decoded cleanly");
    assert(!el("view-photos").textContent.includes("仅本机参考") && !el("view-photos").textContent.includes("内测参考"), "restricted copy visible");

    // Verify map layers still work when switching to #map
    location.hash = "map";
    for (let i = 0; i < 200 && (el("view-map").hidden || !el("map-status-line").textContent.includes("4/4")); i++) {
      await pause(15);
    }
    assert(!el("view-map").hidden && el("map-status-line").textContent.includes("4/4"), "map layers failed after direct gallery");
    document.documentElement.dataset.directGalleryBrowser = "ok";
  } catch (err) {
    document.documentElement.dataset.directGalleryBrowser = err.message || String(err);
  }
})();
"""
        index_html = deployed_site / "index.html"
        index_html.write_text(
            index_html.read_text(encoding="utf-8").replace("</body>", '<script src="direct-check.js" defer></script></body>'),
            encoding="utf-8",
        )
        (deployed_site / "direct-check.js").write_text(browser_check, encoding="utf-8")

        image_statuses: list[tuple[str, int]] = []

        class RecordingHandler(SimpleHTTPRequestHandler):
            def send_response(self, code: int, message: str | None = None) -> None:
                if self.path.startswith("/assets/gallery/"):
                    image_statuses.append((self.path, code))
                super().send_response(code, message)

            def log_message(self, *args) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), partial(RecordingHandler, directory=str(deployed_site)))
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            iso_args, browser_env = _isolated_browser_args_and_env(self.root / "browser_prof")
            cmd = [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--no-proxy-server",
                "--disable-background-networking",
                "--window-size=1280,900",
                "--virtual-time-budget=10000",
                *iso_args,
                "--dump-dom",
            ]
            if sys.platform.startswith("linux"):
                cmd.extend(["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"])
            # Bare default URL without ?local=1 and without #photos
            url = f"http://127.0.0.1:{server.server_port}/"
            proc = subprocess.run(
                [*cmd, url],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                env=browser_env,
                timeout=45,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr[-800:])
            match = re.search(r'data-direct-gallery-browser="([^"]+)"', proc.stdout)
            self.assertEqual("ok", match.group(1) if match else f"Browser check incomplete: {proc.stdout[-500:]}")
            ok_paths = {p for p, code in image_statuses if code == 200}
            self.assertEqual(len(ok_paths), 46)
        finally:
            server.shutdown()
            server.server_close()
            worker.join(timeout=5)


if __name__ == "__main__":
    unittest.main()
