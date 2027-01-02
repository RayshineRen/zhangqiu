"use strict";

const DEFAULT_ERAS = [
  ["prehistoric", "史前", -6500, -1600],
  ["shang-zhou", "商周战国", -1599, -222],
  ["qin-han", "秦汉", -221, 220],
  ["weijin-suitang", "魏晋隋唐", 221, 907],
  ["song-jin-yuan", "宋金元", 908, 1367],
  ["ming", "明代", 1368, 1643],
  ["qing", "清代", 1644, 1911],
  ["republic", "民国", 1912, 1949],
  ["prc-1949-1985", "1950–1985", 1950, 1985],
  ["contemporary", "1986–今", 1986, 2026]
].map(([era_id, label, start_year, end_year]) => ({
  era_id, label, short_label: label, start_year, end_year, active_seat_place_ids: [],
  seat_label: "见治所图层", headline: "断代说明暂未加载。"
}));

const state = {
  catalog: null, sources: new Map(), records: new Map(), notes: new Map(), entries: [], essays: [], photos: [],
  directGallery: null, eras: [...DEFAULT_ERAS], category: "全部资料", query: "", view: "map", dataLoaded: false,
  scope: "essays", topic: "全部", pageSize: 24, lightboxGallery: [], lightboxIndex: 0
};
const views = new Set(["map", "sources", "stories", "read", "photos", "shelf", "about"]);
const room = window.ZhangqiuRoom;
const { pageLabel, validEntries } = window.ZhangqiuCollection;
const readerUrl = id => "#read?id=" + encodeURIComponent(id);
const localRequested = new URLSearchParams(location.search).get("local") === "1";
const loopbackHosts = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);
const localMode = localRequested && loopbackHosts.has(location.hostname.toLowerCase());
if (localMode) { views.add("checks"); views.add("roam"); }
document.body.toggleAttribute("data-local", localMode);
const roamNav = document.querySelector('.main-nav [data-view="roam"]');
if (roamNav) roamNav.hidden = !localMode;
const catalogPath = localMode ? "data/catalog.local.json" : "data/catalog.json";
const entriesPath = localMode ? "data/entries.local.json" : "data/entries.json";
const statusNames = { queued: "待解析", processing: "解析中", done: "解析完成", needs_ocr: "待文字识别", needs_review: "待检查", failed: "解析待重试" };
const recordTypeMeta = {
  historical_record: { label: "史料记载", cls: "record-historical" },
  oral_history: { label: "口述回忆", cls: "record-oral" },
  folklore: { label: "民间传说 · 非信史", cls: "record-folklore" }
};
const byId = id => document.getElementById(id);
const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const countLabel = value => Number.isFinite(value) ? value.toLocaleString("zh-CN") : "待统计";
const safeUrl = value => { try { const u = new URL(value); return ["http:", "https:"].includes(u.protocol) ? u.href : null; } catch { return null; } };
const PUBLIC_ASSET_PATH_RE = /^assets\/photos\/ZQ-IMG-\d{4,}\.webp$/;
const LOCAL_AERIAL_PATH_RE = /^local\/aerial\/images\/[\w-]+\/[\w-]+\.(?:jpg|jpeg|png|webp)$/;
const safeAssetPath = value => typeof value === "string" && PUBLIC_ASSET_PATH_RE.test(value) ? value : null;
const safeLocalAerialPath = value => localMode && typeof value === "string" && LOCAL_AERIAL_PATH_RE.test(value) ? value : null;
const isReadyPhoto = asset => asset?.public_status === "approved" && safeAssetPath(asset.path) &&
  asset.path === `assets/photos/${asset.asset_id}.webp` && /^[a-f0-9]{64}$/.test(asset.sha256) &&
  typeof asset.attribution === "string" && asset.attribution.trim() &&
  typeof asset.license === "string" && asset.license.trim() &&
  !/^(?:GFDL\b|copyrighted_reference_only$|all_rights_reserved$|not_cleared$)/i.test(asset.license.trim());
const isLocalAerialSlide = asset => Boolean(localMode && asset?.is_local_aerial === true &&
  safeLocalAerialPath(asset.path) && /^[a-f0-9]{64}$/.test(asset.sha256) &&
  typeof asset.author === "string" && asset.author.trim() &&
  asset.license === "copyrighted_reference_only" && asset.public_status === "not_cleared");
const PREVIEW_AERIAL_MANIFEST = "data/aerial_preview.json";
const PREVIEW_AERIAL_PATH_RE = /^assets\/aerial\/[\w-]+\/[\w-]+\.(?:jpg|jpeg|png|webp)$/;
const DIRECT_GALLERY_MANIFEST = "data/direct_gallery.json";
const DIRECT_GALLERY_PATH_RE = /^assets\/gallery\/[a-z0-9][a-z0-9_-]{0,63}\/slide_\d{2,3}\.(?:webp|jpg|jpeg|png)$/;
const hasDirectGallery = () => Boolean(!localMode && state.directGallery?.slides?.length);
const safePreviewAerialPath = value =>
  !localMode && !hasDirectGallery() && state.catalog?.preview_aerial_manifest === PREVIEW_AERIAL_MANIFEST &&
  typeof value === "string" && PREVIEW_AERIAL_PATH_RE.test(value) ? value : null;
const isPreviewAerialSlide = asset => Boolean(
  !localMode && !hasDirectGallery() && state.catalog?.preview_aerial_manifest === PREVIEW_AERIAL_MANIFEST &&
  asset?.is_preview_aerial === true &&
  safePreviewAerialPath(asset.path) && /^[a-f0-9]{64}$/.test(asset.sha256) &&
  typeof asset.author === "string" && asset.author.trim() &&
  typeof asset.origin_url === "string" && Boolean(safeUrl(asset.origin_url))
);
const isAerialSlide = asset => isLocalAerialSlide(asset) || isPreviewAerialSlide(asset);
const safeDirectGalleryPath = value =>
  !localMode && typeof value === "string" && DIRECT_GALLERY_PATH_RE.test(value) ? value : null;
const isDirectGallerySlide = asset => Boolean(
  !localMode && asset?.is_direct_gallery === true &&
  safeDirectGalleryPath(asset.path) && /^[a-f0-9]{64}$/.test(asset.sha256) &&
  typeof asset.author === "string" && asset.author.trim() &&
  typeof asset.origin_url === "string" && Boolean(safeUrl(asset.origin_url))
);
const isViewablePhoto = asset => isReadyPhoto(asset) || isAerialSlide(asset) || isDirectGallerySlide(asset);
const approvedAssets = entry => Array.isArray(entry?.assets) ? entry.assets.filter(isReadyPhoto) : [];
const directGalleryPhotosForPlace = placeId =>
  (!localMode && placeId && Array.isArray(state.directGallery?.slides))
    ? state.directGallery.slides.filter(s => s.place_id === placeId)
    : [];

function renderPhotoLightboxFrame() {
  const asset = state.lightboxGallery[state.lightboxIndex];
  if (!asset) return false;
  const isLocalAerial = isLocalAerialSlide(asset);
  const isPreviewAerial = isPreviewAerialSlide(asset);
  const isAerial = isLocalAerial || isPreviewAerial;
  const isDirect = isDirectGallerySlide(asset);
  const hasRichMeta = isAerial || isDirect;
  const path = isLocalAerial
    ? safeLocalAerialPath(asset.path)
    : (isPreviewAerial
      ? safePreviewAerialPath(asset.path)
      : (isDirect ? safeDirectGalleryPath(asset.path) : safeAssetPath(asset.path)));
  if (!path) return false;
  const img = byId("photo-lightbox-img");
  img.src = path;
  img.alt = asset.title || asset.caption || asset.asset_id || "章丘实景照片";
  const unknownYear = asset.captured_year === "unknown" || asset.captured_year == null;
  const timeText = isAerial
    ? (unknownYear ? "拍摄年份未知（unknown）" : `${asset.captured_year}年`)
    : (isDirect
      ? (asset.time_label || (unknownYear ? "拍摄年份未知（unknown）" : `${asset.captured_year}年`))
      : (asset.time_label || (Number.isFinite(asset.captured_year) ? `${asset.captured_year}年` : "年代待考")));
  const placeText = asset.place_name || "章丘";
  const frameUnit = isAerial ? "帧" : "张";
  const framePart = hasRichMeta && Number.isFinite(asset.slide_count)
    ? ` · 第 ${asset.frame_number || asset.index || (state.lightboxIndex + 1)}/${asset.slide_count} ${frameUnit}`
    : "";
  byId("photo-lightbox-eyebrow").textContent = `${timeText} · ${placeText}${framePart}`;
  const licEl = byId("photo-lightbox-license");
  licEl.textContent = isLocalAerial
    ? "版权受限 · 仅本机参考"
    : (isPreviewAerial
      ? "内测参考 · 版权归原作者"
      : (isDirect ? (asset.group_label || "") : asset.license));
  licEl.classList.toggle("is-restricted", isAerial);
  licEl.hidden = !licEl.textContent;
  byId("photo-lightbox-title").textContent = asset.title || "章丘实景与老照片";
  const descEl = byId("photo-lightbox-desc");
  descEl.textContent = asset.caption && asset.caption !== asset.title ? asset.caption : "";
  descEl.hidden = !descEl.textContent;

  const warnEl = byId("photo-lightbox-copyright-warn");
  if (warnEl) {
    warnEl.hidden = !isAerial;
    warnEl.textContent = isLocalAerial
      ? `版权受限（仅本机参考）：${asset.license} / ${asset.public_status}。未获公开授权，仅限本机回环 ?local=1 模式核对空间方位，严禁纳入公开站点或外发。`
      : (isPreviewAerial
        ? "内测参考素材（版权归原作者所有）：仅作章丘空间方位与原图地名标注参考展示，保留原作者署名与原始来源链接；如涉版权异议请联系即删。"
        : "");
  }

  const lmWrap = byId("photo-lightbox-landmarks-wrap");
  const lmHost = byId("photo-lightbox-landmarks");
  if (lmWrap && lmHost) {
    const landmarks = hasRichMeta && Array.isArray(asset.landmarks) ? asset.landmarks.filter(Boolean) : [];
    lmWrap.hidden = !landmarks.length;
    lmHost.innerHTML = landmarks.map(lm =>
      `<button type="button" class="photo-chip" data-lightbox-landmark="${esc(lm)}">${esc(lm)}</button>`
    ).join("");
  }

  const annWrap = byId("photo-lightbox-annotations-wrap");
  const annHost = byId("photo-lightbox-annotations");
  if (annWrap && annHost) {
    const annotations = hasRichMeta && Array.isArray(asset.original_annotations) ? asset.original_annotations.filter(Boolean) : [];
    annWrap.hidden = isDirect ? !annotations.length : !isAerial;
    annHost.innerHTML = annotations.length
      ? annotations.map(ann => `<span class="photo-chip is-annotation">${esc(ann)}</span>`).join("")
      : (isAerial ? '<span class="photo-annotation-note">原图内嵌地名标注已原样保留，可点击“＋ / 放大细看”拖动核对。</span>' : "");
  }

  byId("photo-lightbox-attr").textContent = hasRichMeta ? `署名作者：${asset.author}` : (asset.attribution || "");
  const originLink = byId("photo-lightbox-origin-link");
  if (originLink) {
    const href = hasRichMeta ? safeUrl(asset.origin_url) : null;
    originLink.hidden = !href;
    if (href) {
      originLink.href = href;
      originLink.textContent = `来源链接：${asset.origin_url} ↗`;
    } else {
      originLink.removeAttribute("href");
    }
  }
  const yearEl = byId("photo-lightbox-year");
  if (yearEl) {
    yearEl.hidden = !hasRichMeta;
    yearEl.textContent = isAerial
      ? `拍摄年份：${unknownYear ? "未知（unknown）" : `${asset.captured_year} 年`}`
      : (isDirect
        ? `拍摄时间：${unknownYear ? "未知（unknown）" : (asset.time_label || `${asset.captured_year} 年`)}`
        : "");
  }
  byId("photo-lightbox-id").textContent = isLocalAerial
    ? `私有条目 ${asset.item_id} · ${asset.filename}`
    : (isPreviewAerial
      ? `内测参考 · ${asset.filename}`
      : (isDirect
        ? `${asset.group_label || "图集"} · ${asset.filename}`
        : (asset.asset_id ? `资产编号 ${asset.asset_id}` : "")));

  const total = state.lightboxGallery.length;
  const navEl = byId("photo-lightbox-nav");
  const prevBtn = byId("photo-lightbox-prev");
  const nextBtn = byId("photo-lightbox-next");
  const stagePrev = byId("photo-stage-prev");
  const stageNext = byId("photo-stage-next");
  const counterEl = byId("photo-lightbox-counter");
  const storyBtn = byId("photo-lightbox-story-btn");
  const footerEl = byId("photo-lightbox-footer");
  const showNav = total > 1;
  const showStoryBtn = Boolean(!hasRichMeta && asset._sourceEntryId && location.hash !== readerUrl(asset._sourceEntryId));
  const mapLink = byId("photo-on-map");
  const canLocate = Boolean(
    asset.place_id && (
      state.entries.some(e => e.places?.some(p => p.place_id === asset.place_id && isMapPlace(p))) ||
      (isDirect && window.ZhangqiuSpacetimeMap?.hasPlace?.(asset.place_id))
    )
  );
  mapLink.hidden = !canLocate;
  if (canLocate) mapLink.href = `#map?place=${encodeURIComponent(asset.place_id)}`;
  if (navEl) navEl.hidden = !showNav;
  if (prevBtn) prevBtn.textContent = isAerial ? "← 上一帧" : "← 上一张";
  if (nextBtn) nextBtn.textContent = isAerial ? "下一帧 →" : "下一张 →";
  if (stagePrev) stagePrev.hidden = !showNav;
  if (stageNext) stageNext.hidden = !showNav;
  if (counterEl && showNav) counterEl.textContent = isAerial ? `第 ${state.lightboxIndex + 1} / ${total} 帧` : `${state.lightboxIndex + 1} / ${total}`;
  if (storyBtn) {
    storyBtn.hidden = !showStoryBtn;
    storyBtn.dataset.jumpLightboxStory = showStoryBtn ? asset._sourceEntryId : "";
  }
  if (footerEl) footerEl.hidden = !showNav && !showStoryBtn && !canLocate;
  window.ZhangqiuPhotoViewer.reset();
  document.querySelector(".photo-lightbox-details").scrollTop = 0;
  if (state.view === "photos") room.syncPhotosHash(asset.asset_id);
  return true;
}

function stepPhotoLightbox(delta) {
  const total = state.lightboxGallery.length;
  if (total <= 1) return;
  state.lightboxIndex = (state.lightboxIndex + delta + total) % total;
  renderPhotoLightboxFrame();
}

function openPhotoLightbox(asset, options = {}) {
  const dialog = byId("photo-lightbox");
  if (!dialog || !asset) return;
  const rawGallery = Array.isArray(options.gallery) && options.gallery.length ? options.gallery : [asset];
  const allowItem = state.view === "photos" && hasDirectGallery() ? isDirectGallerySlide : isViewablePhoto;
  const validGallery = rawGallery.filter(allowItem);
  if (!validGallery.length) return;
  const requested = Number.isInteger(options.index) && options.index >= 0 && options.index < rawGallery.length
    ? rawGallery[options.index]
    : asset;
  const matchedIdx = validGallery.indexOf(requested);
  const idx = matchedIdx >= 0 ? matchedIdx : 0;
  state.lightboxGallery = validGallery;
  state.lightboxIndex = idx;
  if (!renderPhotoLightboxFrame()) return;
  if (!dialog.open) dialog.showModal();
}

let toastTimer = null;

function showToast(message) {
  const el = byId("site-toast");
  if (!el || !message) return;
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 2400);
}

async function copyText(text, successMsg) {
  const val = String(text || "");
  if (!val) return false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(val);
      if (successMsg) showToast(successMsg);
      return true;
    }
  } catch {
    // Fallback below for non-HTTPS loopback browsers
  }
  try {
    const area = document.createElement("textarea");
    area.value = val;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    const ok = document.execCommand("copy");
    area.remove();
    if (ok && successMsg) showToast(successMsg);
    return ok;
  } catch {
    showToast("复制失败，请手动选中复制");
    return false;
  }
}

function defaultView() {
  return hasDirectGallery() ? "photos" : "map";
}

function parseHash() {
  const raw = location.hash.startsWith("#") ? location.hash.slice(1) : location.hash;
  const qIndex = raw.indexOf("?");
  const viewRaw = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  const queryRaw = qIndex >= 0 ? raw.slice(qIndex + 1) : "";
  const view = views.has(viewRaw) ? viewRaw : defaultView();
  return { view, params: new URLSearchParams(queryRaw) };
}

function updateHash(view, paramsObj = {}, replace = true) {
  const safeView = views.has(view) ? view : "map";
  const sp = new URLSearchParams();
  Object.entries(paramsObj || {}).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== "") {
      sp.set(k, String(v));
    }
  });
  const qs = sp.toString();
  const nextHash = `#${safeView}${qs ? `?${qs}` : ""}`;
  if (location.hash === nextHash) return;
  if (replace && history.replaceState) {
    history.replaceState(history.state, "", `${location.pathname}${location.search}${nextHash}`);
  } else {
    location.hash = nextHash;
  }
}

function readableEntries() {
  return state.entries.filter(entry => entry.status === "published" && entry.verification_status === "reviewed" && Array.isArray(entry.citations) && entry.citations.length > 0);
}

function isLocalDraft(entry) {
  return localMode && entry.status === "draft" && ["source_checked", "pending_review"].includes(entry.verification_status) && Array.isArray(entry.citations) && entry.citations.length > 0;
}

function visibleStoryEntries() {
  return state.entries;
}

function storyCollection() {
  return state.scope === "essays" && state.essays.length ? state.essays : state.entries;
}

function statusChip(status) {
  const key = Object.prototype.hasOwnProperty.call(statusNames, status) ? status : "queued";
  return `<span class="status-chip status-${key}">${statusNames[key]}</span>`;
}

function recordTypeBadge(recordType) {
  const meta = Object.hasOwn(recordTypeMeta, recordType) ? recordTypeMeta[recordType] : recordTypeMeta.historical_record;
  return `<span class="record-badge ${meta.cls}">${meta.label}</span>`;
}

function collationBadge(entry) {
  const notes = Array.isArray(entry.collation_notes) ? entry.collation_notes : [];
  if (!notes.length) return "";
  const hasP1 = notes.some(n => n.principle === "P1");
  return `<span class="collation-badge ${hasP1 ? "collation-p1" : ""}">${hasP1 ? "校勘纠错留痕" : "跨卷互证"} · ${notes.length}</span>`;
}

function populateStoryPeriodOptions() {
  const select = byId("story-period");
  if (!select) return;
  const current = select.value || "all";
  const broadOptions = [
    ["all", "全部时间"],
    ["ancient", "公元前"],
    ["imperial", "公元 1—1911 年"],
    ["modern", "1912 年以后"],
    ["unknown", "年代待考"]
  ].map(([val, label]) => `<option value="${val}">${label}</option>`).join("");

  const eraOptions = (state.eras || [])
    .map(era => `<option value="era:${esc(era.era_id)}">${esc(era.short_label || era.label)}（${era.start_year < 0 ? `前${Math.abs(era.start_year)}` : era.start_year}—${era.end_year < 0 ? `前${Math.abs(era.end_year)}` : era.end_year}）</option>`)
    .join("");

  select.innerHTML = `<optgroup label="宏观时段">${broadOptions}</optgroup>${eraOptions ? `<optgroup label="按历史断代">${eraOptions}</optgroup>` : ""}`;
  if ([...select.options].some(opt => opt.value === current)) select.value = current;
}

function populateStorySourceOptions() {
  const select = byId("story-source");
  if (!select || !state.catalog) return;
  const current = select.value || "all";
  const counts = new Map();
  storyCollection().forEach(entry => {
    const sids = new Set((entry.citations || []).map(c => c.source_id).filter(Boolean));
    sids.forEach(sid => counts.set(sid, (counts.get(sid) || 0) + 1));
  });
  const options = ['<option value="all">全部来源</option>'];
  state.catalog.sources.forEach(src => {
    const cnt = counts.get(src.source_id) || 0;
    if (cnt > 0) {
      options.push(`<option value="${esc(src.source_id)}">${esc(src.short_title || src.title)}（${cnt}）</option>`);
    }
  });
  select.innerHTML = options.join("");
  if ([...select.options].some(opt => opt.value === current)) select.value = current;
}

function historicalRange(start, end) {
  const first = start ?? end;
  const last = end ?? start;
  return Number.isSafeInteger(first) && Number.isSafeInteger(last) && first !== 0 && last !== 0 && first <= last
    ? [first, last] : null;
}

function isMapPlace(place) {
  const coords = place?.coordinates;
  return Boolean(typeof place?.place_id === "string" && place.place_id && typeof place.name === "string" && place.name &&
    place.crs === "WGS84" && Array.isArray(coords) &&
    coords.length === 2 && coords.every(Number.isFinite) && Math.abs(coords[0]) <= 180 && Math.abs(coords[1]) <= 90);
}

async function loadOptionalEras() {
  try {
    const resp = await fetch("data/eras.json", { cache: "no-store", redirect: "error", mode: "same-origin" });
    if (!resp.ok) return;
    const data = await resp.json();
    const ids = new Set();
    if (Array.isArray(data?.eras) && data.eras.length && data.eras.every((era, index) => {
      if (!era || typeof era.era_id !== "string" || !era.era_id || ids.has(era.era_id) ||
          era.start_year == null || era.end_year == null || !historicalRange(era.start_year, era.end_year) ||
          (index && era.start_year <= data.eras[index - 1].end_year) || !Array.isArray(era.active_seat_place_ids)) return false;
      ids.add(era.era_id);
      return true;
    })) {
      state.eras = data.eras;
    }
  } catch {
    // Keep DEFAULT_ERAS fallback so #sources/#stories never break
  }
}

async function loadOptionalDirectGallery() {
  if (localMode) {
    state.directGallery = null;
    return;
  }
  try {
    const resp = await fetch(DIRECT_GALLERY_MANIFEST, { cache: "no-store", redirect: "error", mode: "same-origin" });
    if (!resp.ok) {
      state.directGallery = null;
      return;
    }
    const payload = await resp.json();
    if (!payload || payload.direct_exhibition !== true || !Array.isArray(payload.collections)) {
      state.directGallery = null;
      return;
    }
    const slides = [];
    const collections = [];
    const seenLandmarks = new Set();
    const orderedLandmarks = [];
    const addLandmark = lm => {
      if (typeof lm === "string" && lm.trim() && !seenLandmarks.has(lm.trim())) {
        seenLandmarks.add(lm.trim());
        orderedLandmarks.push(lm.trim());
      }
    };
    (payload.landmarks || []).forEach(addLandmark);
    for (const col of payload.collections) {
      if (!col || typeof col !== "object" || !Array.isArray(col.slides)) continue;
      const cid = String(col.collection_id || "").trim();
      const groupLabel = String(col.group_label || col.title || cid).trim();
      const groupShort = String(col.group_short_label || groupLabel).trim();
      if (!cid || !groupLabel) continue;
      const total = Number(col.slide_count) || col.slides.length;
      const colSlides = [];
      col.slides.forEach((slide, idx) => {
        if (!slide || typeof slide !== "object") return;
        const slideLandmarks = Array.isArray(slide.landmarks)
          ? slide.landmarks.filter(v => typeof v === "string" && v.trim())
          : [];
        const annotations = Array.isArray(slide.original_annotations)
          ? slide.original_annotations.filter(v => typeof v === "string" && v.trim())
          : [];
        const candidate = {
          is_direct_gallery: true,
          asset_id: String(slide.slide_id || slide.asset_id || `${cid}--${idx + 1}`),
          collection_id: cid,
          group_label: groupLabel,
          group_short_label: groupShort,
          platform: String(slide.platform || col.platform || "douyin"),
          index: Number(slide.index) || (idx + 1),
          frame_number: Number(slide.frame_number) || (idx + 1),
          slide_count: total,
          filename: String(slide.filename || `slide_${String(idx + 1).padStart(2, "0")}.webp`),
          path: String(slide.path || ""),
          sha256: String(slide.sha256 || ""),
          width: Number(slide.width) || 1200,
          height: Number(slide.height) || 900,
          title: String(slide.title || col.title || "章丘影像"),
          caption: String(slide.caption || ""),
          author: String(slide.author || col.author || ""),
          origin_url: String(slide.origin_url || col.origin_url || ""),
          canonical_url: slide.canonical_url ? String(slide.canonical_url) : (col.canonical_url ? String(col.canonical_url) : null),
          captured_year: slide.captured_year ?? col.captured_year ?? "unknown",
          time_label: String(slide.time_label || col.time_label || "拍摄年份未知"),
          landmarks: slideLandmarks,
          original_annotations: annotations,
          place_id: typeof slide.place_id === "string" ? slide.place_id : null,
          place_name: String(slide.place_name || slideLandmarks[0] || "章丘")
        };
        if (isDirectGallerySlide(candidate)) {
          colSlides.push(candidate);
          slides.push(candidate);
          slideLandmarks.forEach(addLandmark);
        }
      });
      if (colSlides.length) {
        collections.push({
          collection_id: cid,
          group_label: groupLabel,
          group_short_label: groupShort,
          platform: String(col.platform || "douyin"),
          title: String(col.title || groupLabel),
          summary: String(col.summary || ""),
          author: String(col.author || colSlides[0].author),
          origin_url: String(col.origin_url || colSlides[0].origin_url),
          captured_year: col.captured_year ?? "unknown",
          time_label: String(col.time_label || colSlides[0].time_label),
          slide_count: colSlides.length
        });
      }
    }
    state.directGallery = slides.length
      ? { title: String(payload.title || "章丘实景与高空全景影像集"), collections, slides, landmarks: orderedLandmarks }
      : null;
  } catch {
    state.directGallery = null;
  }
}

async function loadData() {
  byId("mode-label").textContent = localMode ? "本机读取中" : "读取中";
  byId("load-error").hidden = true;
  byId("supplement-error").hidden = true;
  function reportFault(message) {
    const box = byId("supplement-error");
    box.hidden = false;
    box.textContent = message;
  }
  try {
    const fetchOpts = { cache: "no-store", redirect: "error", mode: "same-origin" };
    const fetchCatalog = async () => {
      const primary = await fetch(catalogPath, fetchOpts);
      if (localMode && primary.status === 404) {
        return fetch("data/catalog.json", fetchOpts);
      }
      return primary;
    };
    const [response, entries, essays] = await Promise.all([
      fetchCatalog(),
      window.ZhangqiuCollection.load(entriesPath, localMode),
      localMode ? window.ZhangqiuCollection.load("local/reading/entries.json", true).catch(() => {
        reportFault("专题分片未能完整加载。书目和单书摘记仍可用。");
        return [];
      }) : [],
      loadOptionalEras(),
      loadOptionalDirectGallery()
    ]);
    if (!response.ok) throw new Error("书目请求失败");
    const catalog = await response.json();
    if (!Array.isArray(catalog.sources) || catalog.sources.some(s => !s?.source_id || !s.title)) {
      throw new Error("书目格式错误");
    }
    const sources = new Map(catalog.sources.map(s => [s.source_id, s]));
    if (sources.size !== catalog.sources.length) throw new Error("书目编号重复");
    state.catalog = catalog;
    state.sources = sources;
    state.entries = validEntries(entries, sources, localMode);
    state.essays = validEntries(essays, sources, localMode);
    state.notes = await window.ZhangqiuCollection.loadNotes(state.essays).catch(() => {
      reportFault("校勘分片未能完整加载。下次刷新页面时将重新尝试。");
      return new Map();
    });
    const all = [...state.entries, ...state.essays];
    state.records = new Map(all.map(e => [e.entry_id, e]));
    if (state.records.size !== all.length) throw new Error("书证与文章编号冲突");
    state.dataLoaded = true;
    room.prepare();
    byId("open-lookup").disabled = false;
    byId("reading-switch").hidden = !state.essays.length;
    byId("open-checks").hidden = !localMode || !state.essays.length;
    const hasDirect = hasDirectGallery();
    byId("mode-label").textContent = localMode ? "本机试读 · 待核" : state.entries.length ? "公开版" : (hasDirect ? "影像与地图" : "地图版");
    const editionNote = byId("about-edition-note");
    if (editionNote) {
      editionNote.textContent = localMode
        ? "当前为本机试读环境，草稿与书影仅供本地核对，不对外公开。"
        : state.entries.length
          ? "当前为纯静态公开试读版，内容持续校订中，欢迎老乡指正。"
          : "当前为基础公开模板，核验完成的条目将按独立版本持续发布。";
    }
    byId("stat-sources").textContent = sources.size;
    byId("stat-parsed").textContent = catalog.sources.filter(s => s.status === "done").length;
    byId("stat-entries").textContent = readableEntries().length;
    const countPages = kind => catalog.sources.filter(s => pageLabel(s) === kind).reduce((n, s) => n + (s.page_count || 0), 0);
    byId("batch-label").textContent = sources.size ? [
      countPages("PDF 物理页") ? `${countLabel(countPages("PDF 物理页"))} 个 PDF 物理页` : "",
      countPages("汇编逻辑页") ? `${countLabel(countPages("汇编逻辑页"))} 个汇编逻辑页` : ""
    ].filter(Boolean).join("  ·  ") : "从书目开始，循页码读章丘。";
    byId("catalog-count").textContent = sources.size;
    populateStoryPeriodOptions();
    window.ZhangqiuSpacetimeMap.onDataLoaded();
    window.ZhangqiuRagAssistant.onDataLoaded();
    route({ keepDialogs: true });
  } catch (error) {
    state.dataLoaded = false;
    byId("mode-label").textContent = "加载未完成";
    byId("check-explain").textContent = "本机资料尚未加载完成，暂时无法统计核对线索。";
    byId("open-lookup").disabled = true;
    byId("load-error").hidden = false;
    byId("load-error-message").textContent = localMode ?
      "本机资料未完整加载。请检查书目、摘记与阅读分片。" : "资料未完整加载，请刷新页面或稍后再试。";
    byId("result-count").textContent = "加载未完成";
    console.error("无法载入资料", error);
  }
}

function renderCategories() {
  const counts = new Map();
  for (const source of state.catalog.sources) {
    const name = source.category || "其他资料";
    counts.set(name, (counts.get(name) || 0) + 1);
  }
  const categories = [["全部资料", state.sources.size], ...[...counts].sort((a, b) => b[1] - a[1])];
  byId("category-filters").innerHTML = categories.map(([name, count]) =>
    `<button type="button" data-category="${esc(name)}" aria-pressed="${name === state.category}">${esc(name)} <small>${count}</small></button>`
  ).join("");
}

function renderSources() {
  if (!state.catalog) return;
  const q = state.query.trim().toLowerCase();
  const sources = state.catalog.sources.filter(s => {
    const searchable = [s.title, s.short_title, s.author_or_editor, s.publisher, s.publication_year, s.subtitle, s.category,
      s.source_id, ...(s.suggested_topics || [])].join(" ").toLowerCase();
    return (state.category === "全部资料" || s.category === state.category) && (!q || searchable.includes(q));
  });
  const order = byId("source-order").value;
  if (order === "title") sources.sort((a, b) => a.title.localeCompare(b.title, "zh-CN"));
  if (["old", "new"].includes(order)) {
    const factor = order === "old" ? 1 : -1;
    sources.sort((a, b) => (factor * a.publication_year || Infinity) - (factor * b.publication_year || Infinity));
  }
  byId("result-count").textContent = `${sources.length} 份资料`;
  const empty = !state.sources.size;
  byId("catalog-import").hidden = !empty;
  byId("source-empty").hidden = empty || sources.length !== 0;
  byId("catalog-note").hidden = empty;
  byId("source-search").disabled = empty;
  if (empty) {
    byId("catalog-import-message").textContent = localMode ? "本机尚未导入书目。" : "首批书目核对中，先沿山河看一看章丘。";
    byId("local-mode-link").hidden = !loopbackHosts.has(location.hostname.toLowerCase()) || localMode;
  }
  byId("source-grid").innerHTML = sources.map(s => {
    const idx = state.catalog.sources.indexOf(s);
    const year = s.publication_year ? s.publication_year + " 年" : "年代待考";
    return `<button type="button" class="source-card" data-source="${esc(s.source_id)}" aria-label="查看${esc(s.title)}">
      <span class="binding tone-${idx % 5}"><span>${esc((s.short_title || s.title).slice(0, 9))}</span></span>
      <span class="source-info">
        <small>${esc(s.category)}　·　${esc(s.source_id)}</small><strong>${esc(s.short_title || s.title)}</strong>
        <span class="source-sub">${esc(s.subtitle || s.author_or_editor || s.description || "")}</span>
        <span class="source-details">${esc(year)} · ${countLabel(s.page_count)} ${pageLabel(s)} <i>↗</i></span>
      </span></button>`;
  }).join("");
}

function showSource(sourceId) {
  const source = state.catalog?.sources.find(item => item.source_id === sourceId);
  if (!source) return;
  const bibliographyChecked = ["reviewed", "verified"].includes(source.bibliographic_status);
  const year = source.publication_year ? `${esc(source.publication_year)} 年${bibliographyChecked ? "" : "（待核对）"}` : "待核对版权页";
  const alternateTitles = [...(Array.isArray(source.alternate_titles) ? source.alternate_titles : []), ...(source.alternate_title ? [source.alternate_title] : [])];
  const bibliographyRows = [
    ["原始题名", source.original_title],
    ["其他题名", alternateTitles.join(" / ")],
    ["版本", source.edition],
    ["出版者", source.publisher],
    ["编著者", source.author_or_editor]
  ].filter(([, value]) => value).map(([label, value]) => `<div><dt>${label}</dt><dd>${esc(value)}</dd></div>`).join("");
  const evidence = Array.isArray(source.bibliographic_evidence) ? source.bibliographic_evidence : source.bibliographic_evidence ? [source.bibliographic_evidence] : [];
  const bibliographyEvidence = evidence.map(item => typeof item === "string" ? item : [item.field, item.pdf_page ? pageLabel(source, item.pdf_page) : "", item.note].filter(Boolean).join(" · ")).filter(Boolean);
  const cited = e => e.citations.some(c => c.source_id === sourceId);
  const jumps = [["essays", state.essays, "专题文章"], ["cards", state.entries, localMode ? "单书摘记" : "文章"]]
    .map(([scope, list, label]) => {
      const count = list.filter(cited).length;
      return count ? `<button type="button" class="secondary-button" data-jump-source="${esc(sourceId)}" data-scope="${scope}">${label} · ${count} 篇 ↗</button>` : "";
    }).join("");
  byId("dialog-body").innerHTML = `<p class="eyebrow">${esc(source.category)}　·　${esc(source.source_id)}</p>
    <h2 id="detail-title">${esc(source.title)}</h2><p class="detail-subtitle">${esc(source.subtitle || "")}</p>
    <dl class="detail-meta"><div><dt>解析状态</dt><dd>${statusChip(source.status)}</dd></div>
    <div><dt>内容核验</dt><dd>${source.verification_status === "reviewed" ? "已核验" : "待逐条复核"}</dd></div>
    <div><dt>${pageLabel(source)}数</dt><dd>${countLabel(source.page_count)}</dd></div>
    <div><dt>出版年份</dt><dd>${year}</dd></div>${bibliographyRows}</dl>
    <p class="detail-copy">${esc(source.description || "")}</p>
    ${bibliographyEvidence.length ? `<h3>书目核对依据</h3><ul>${bibliographyEvidence.map(item => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}
    <div class="evidence-actions">${jumps}</div>
    <p class="mode-note">解析完成仅表示已处理资料。历史信息还需核对，书房不提供整本扫描件或识别全文。</p>`;
  const dialog = byId("source-dialog");
  if (!dialog.open) dialog.showModal();
}

function matchesStoryPeriod(entry, period) {
  if (!period || period === "all") return true;
  const [year, endYear] = historicalRange(entry.start_year, entry.end_year) || [null, null];
  if (period === "unknown") return year === null;
  if (period === "ancient") return year !== null && year < 0;
  if (period === "imperial") return year !== null && year <= 1911 && endYear >= 1;
  if (period === "modern") return year !== null && endYear >= 1912;
  if (period.startsWith("era:")) {
    const eraId = period.slice(4);
    const era = (state.eras || []).find(item => item.era_id === eraId);
    if (!era) return false;
    return year !== null && year <= era.end_year && endYear >= era.start_year;
  }
  return true;
}

function renderStories() {
  const query = window.ZhangqiuLookup.fold(byId("story-search").value.trim());
  const period = byId("story-period").value;
  const source = byId("story-source").value;
  const record = byId("story-record-type").value;
  const visible = storyCollection();
  document.querySelector("#view-stories .story-controls").hidden = !visible.length;
  byId("story-mode-notice").hidden = !localMode;
  const photos = visible.filter(e => approvedAssets(e).length).length;
  byId("story-photos-filter-wrap").hidden = !photos;
  byId("story-photos-filter-label").textContent = `含图 ${photos}`;
  const onlyPhotos = byId("story-only-photos").checked;
  function matchesFilters(e) {
    if (!matchesStoryPeriod(e, period) || (source !== "all" && !e.citations.some(c => c.source_id === source)) ||
        (record !== "all" && e.record_type !== record) || (onlyPhotos && !approvedAssets(e).length)) return false;
    if (!query) return true;
    return window.ZhangqiuLookup.fold([e.title, e.summary, e.type, e.body, ...(e.place_names || []),
      ...(e.canonical_places || []), ...(e.search_aliases || [])].join(" ")).includes(query);
  }
  const matches = visible.filter(matchesFilters);
  const entries = matches.filter(room.groups[state.topic]);
  byId("story-topics").innerHTML = visible.length ? room.groupButtons(room.groups, matches, state.topic) : "";
  byId("story-list").innerHTML = entries.slice(0, state.pageSize).map(room.card).join("");
  byId("more-stories").hidden = entries.length <= state.pageSize;
  byId("more-stories").textContent = `继续阅读 · 还有 ${Math.max(entries.length - state.pageSize, 0)} 篇`;
  byId("story-result-count").textContent = visible.length ? `${entries.length} / ${visible.length} 篇` : "";
  const empty = byId("story-empty");
  empty.hidden = Boolean(entries.length);
  empty.querySelector("h2").textContent = visible.length ? "没有匹配的文章" : "故事正在核对中";
  empty.querySelector("p").textContent = visible.length ? "试试缩短关键词，或重置筛选。" : "从地图上的古城、泉水和关隘开始读章丘。";
  const more = !entries.length && state.essays.length && state.scope === "essays" ?
    state.entries.filter(matchesFilters).length : 0;
  const next = empty.querySelector("a");
  if (more) {
    const params = new URLSearchParams({ ...storyFilters(), scope: "cards" });
    empty.querySelector("p").textContent = "单书摘记里还有相关材料，可以按原书出处继续读。";
    next.href = "#stories?" + params;
    next.textContent = `看 ${more} 条单书摘记 →`;
  } else {
    next.href = "#map";
    next.textContent = "回到时空地图 →";
  }
  for (const button of byId("reading-switch").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.scope === state.scope));
  }
}

function storyFilters() {
  const params = {};
  const q = byId("story-search").value.trim();
  const period = byId("story-period").value;
  const source = byId("story-source").value;
  const record = byId("story-record-type").value;
  if (q) params.q = q;
  if (period && period !== "all") params.era = period.replace(/^era:/, "");
  if (source !== "all") params.source = source;
  if (record !== "all") params.record = record;
  if (byId("story-only-photos").checked) params.photos = "1";
  return params;
}

function syncStoriesHash() {
  if (state.view !== "stories") return;
  const params = storyFilters();
  if (state.scope === "cards" && state.essays.length) params.scope = "cards";
  if (state.topic !== "全部") params.topic = state.topic;
  updateHash("stories", params);
}

function updateStories() {
  state.pageSize = 24;
  renderStories();
  syncStoriesHash();
}

function restoreStories(params) {
  state.scope = params.get("scope") === "cards" || !state.essays.length ? "cards" : "essays";
  state.topic = Object.hasOwn(room.groups, params.get("topic")) ? params.get("topic") : "全部";
  byId("story-search").value = params.get("q") || "";
  byId("story-only-photos").checked = params.get("photos") === "1";
  populateStorySourceOptions();
  const era = params.get("era");
  const period = ["ancient", "imperial", "modern", "unknown"].includes(era) ? era : `era:${(era || "").replace(/^era:/, "")}`;
  for (const [id, value] of [["story-period", period], ["story-source", params.get("source")], ["story-record-type", params.get("record")]]) {
    const select = byId(id);
    select.value = [...select.options].some(option => option.value === value) ? value : "all";
  }
  renderStories();
}

function lookupItems() {
  const items = [];
  const locations = new Map();
  for (const e of state.entries) {
    for (const place of e.places || []) {
      if (!isMapPlace(place)) continue;
      if (!locations.has(place.place_id)) locations.set(place.place_id, { place, count: 0 });
      locations.get(place.place_id).count++;
    }
  }
  for (const [id, { place, count }] of locations) {
    items.push({ kind: "地名", id, title: place.name, aliases: place.aliases || [],
      detail: [place.township, `${count} 条书证`, place.verification_status !== "reviewed" && "位置待核"].filter(Boolean).join(" · "),
      keywords: place.township || "" });
  }
  for (const item of window.ZhangqiuSpacetimeMap.lookupItems()) {
    const named = locations.get(item.id.split(":")[1])?.place;
    if (named && item.title === named.name) continue;
    items.push(item);
  }
  const articles = new Set(state.essays);
  for (const e of state.records.values()) {
    const kind = !localMode || articles.has(e) ? "文章" : "摘记";
    items.push({ kind, id: e.entry_id, title: e.title, aliases: e.search_aliases || [],
      detail: [e.type, e.time_label, isLocalDraft(e) && "待核"].filter(Boolean).join(" · "),
      keywords: [...(e.place_names || []), ...(e.canonical_places || []), e.summary].join(" ") });
  }
  for (const s of state.sources.values()) {
    items.push({ kind: "书目", id: s.source_id, title: s.title,
      aliases: [s.source_id, s.short_title, s.original_title, ...[s.alternate_titles || s.alternate_title].flat()].filter(Boolean),
      detail: [s.category, s.author_or_editor, s.publication_year].filter(Boolean).join(" · "),
      keywords: [s.author_or_editor, s.category, s.publisher, s.publication_year].join(" ") });
  }
  for (const a of state.photos) {
    const extraAliases = [a.asset_id, a.group_label, ...(a.landmarks || []), ...(a.original_annotations || [])].filter(Boolean);
    const kindNote = a.is_local_aerial
      ? "本机高空全景"
      : (a.is_preview_aerial ? "高空全景参考" : (a.is_direct_gallery ? a.group_label : ""));
    items.push({ kind: "影像", id: a.asset_id, title: a.title || a.caption || "章丘影像", aliases: extraAliases,
      detail: [a.place_name, a.time_label, kindNote].filter(Boolean).join(" · "),
      keywords: [a.caption, a.captured_year, a.author, a.group_label, ...(a.landmarks || []), ...(a.original_annotations || [])].join(" ") });
  }
  return items;
}

function chooseResult({ kind, id }) {
  if (kind === "文章" || kind === "摘记") showStory(id);
  else if (kind === "书目") showSource(id);
  else if (kind === "影像") updateHash("photos", { image: id }, false);
  else {
    updateHash("map", { place: id }, false);
    if (state.view === "map") byId("spacetime-stage").scrollIntoView({ block: "nearest" });
  }
}

function showStory(entryId) {
  if (!state.records.has(entryId)) return;
  const hash = readerUrl(entryId);
  if (location.hash === hash) return;
  history.replaceState({ ...history.state, returnY: window.scrollY, count: state.pageSize }, "", location.href);
  history.pushState({ fromCollection: true, resume: state.view === "shelf" }, "", hash);
  route();
}

function route({ keepDialogs = false } = {}) {
  const { view, params } = parseHash();
  const story = view === "stories" && params.get("story");
  if (story) {
    history.replaceState(null, "", readerUrl(story));
    route();
    return;
  }
  const changed = state.view !== view;
  if (state.view === "read") room.leaveReader();
  if (state.view === "roam" && view !== "roam") window.ZhangqiuRoam?.pause();
  if (!keepDialogs) document.querySelectorAll("dialog[open]").forEach(dlg => dlg.close());
  state.view = view;
  document.body.dataset.view = view;
  views.forEach(id => { byId(`view-${id}`).hidden = id !== view; });
  document.querySelectorAll(".main-nav [data-view]").forEach(link => {
    const active = link.dataset.view === (["read", "checks"].includes(view) ? "stories" : view);
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  });
  const names = { sources: "地方书房", map: "时空地图", stories: "读章丘", read: "阅读", photos: "影像志", roam: "时空穿行", shelf: "书签", about: "关于", checks: "核对线索" };
  document.title = `${names[view]} · AI 章丘`;
  window.ZhangqiuSpacetimeMap.onViewChange(view);
  if (view === "map") window.ZhangqiuSpacetimeMap.applyRouteParams(params);
  if (!state.dataLoaded) return;
  state.pageSize = history.state?.count || 24;
  if (view === "stories") restoreStories(params);
  if (view === "read") room.renderReader(params.get("id"));
  if (view === "photos") room.renderPhotos(params);
  if (view === "roam") void window.ZhangqiuRoam?.render(params);
  if (view === "shelf") room.renderShelf();
  if (view === "checks") window.ZhangqiuChecks.render(params);
  if (view === "sources") {
    state.category = params.get("category") || "全部资料";
    state.query = params.get("q") || "";
    byId("source-search").value = state.query;
    byId("source-order").value = ["title", "old", "new"].includes(params.get("order")) ? params.get("order") : "id";
    renderCategories();
    renderSources();
    if (params.get("book")) showSource(params.get("book"));
  }
  if (changed || view === "read") {
    const y = history.state?.returnY || 0;
    if (!y && view === "read" && history.state?.resume && room.restoreProgress()) return;
    window.scrollTo({ top: y, behavior: "instant" });
    if (!y) byId("main").focus({ preventScroll: true });
  }
}

function refreshSources() {
  renderSources();
  updateHash("sources", { q: state.query, category: state.category === "全部资料" ? "" : state.category, order: byId("source-order").value });
}

window.ZhangqiuApp = {
  state, localMode, historicalRange, isMapPlace, esc, safeUrl, pageLabel, readerUrl, recordTypeBadge,
  collationBadge, readableEntries, isLocalDraft, visibleStoryEntries, showSource, showStory, approvedAssets,
  isLocalAerialSlide, safeLocalAerialPath, isPreviewAerialSlide, isAerialSlide, safePreviewAerialPath,
  isDirectGallerySlide, safeDirectGalleryPath, directGalleryPhotosForPlace,
  openPhotoLightbox, updateHash, copyText, showToast, showCitation: room.showCitation
};

byId("source-search").addEventListener("input", e => { state.query = e.target.value; refreshSources(); });
byId("source-order").addEventListener("change", refreshSources);
byId("category-filters").addEventListener("click", event => {
  const target = event.target.closest("[data-category]");
  if (!target) return;
  state.category = target.dataset.category;
  renderCategories();
  refreshSources();
  byId("category-filters").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
});
byId("clear-search").addEventListener("click", () => {
  state.query = byId("source-search").value = "";
  state.category = "全部资料";
  renderCategories();
  refreshSources();
});
byId("source-grid").addEventListener("click", e => {
  const button = e.target.closest("[data-source]");
  if (button) showSource(button.dataset.source);
});
byId("close-dialog").onclick = () => byId("source-dialog").close();
byId("close-photo-lightbox").onclick = byId("photo-on-map").onclick = () => byId("photo-lightbox").close();
byId("photo-lightbox").addEventListener("close", () => {
  if (!byId("photo-lightbox").open) {
    state.lightboxGallery = [];
    state.lightboxIndex = 0;
  }
});
for (const dialog of document.querySelectorAll("dialog")) {
  dialog.addEventListener("click", event => {
    if (event.target.closest("[data-dismiss]")) dialog.close();
    if (event.target !== dialog) return;
    const r = dialog.getBoundingClientRect();
    if (event.clientX < r.left || event.clientX > r.right || event.clientY < r.top || event.clientY > r.bottom) dialog.close();
  });
}
byId("story-search").addEventListener("input", updateStories);
for (const id of ["story-period", "story-record-type", "story-source", "story-only-photos"]) {
  byId(id).addEventListener("change", updateStories);
}
byId("story-topics").addEventListener("click", e => {
  const button = e.target.closest("[data-group]");
  if (!button) return;
  state.topic = button.dataset.group;
  updateStories();
  byId("story-topics").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
});
byId("reading-switch").addEventListener("click", e => {
  const button = e.target.closest("[data-scope]");
  if (button) {
    state.scope = button.dataset.scope;
    state.topic = "全部";
    populateStorySourceOptions();
    updateStories();
  }
});
byId("clear-stories").onclick = () => {
  updateHash("stories", { scope: state.scope });
  restoreStories(parseHash().params);
};
byId("more-stories").onclick = () => {
  const count = state.pageSize;
  state.pageSize += 24;
  renderStories();
  byId("story-list").children[count]?.querySelector("a")?.focus();
};
byId("photo-lightbox-prev").onclick = () => stepPhotoLightbox(-1);
byId("photo-lightbox-next").onclick = () => stepPhotoLightbox(1);
if (byId("photo-stage-prev")) byId("photo-stage-prev").onclick = () => stepPhotoLightbox(-1);
if (byId("photo-stage-next")) byId("photo-stage-next").onclick = () => stepPhotoLightbox(1);
if (byId("photo-lightbox-landmarks")) {
  byId("photo-lightbox-landmarks").addEventListener("click", e => {
    const chip = e.target.closest("[data-lightbox-landmark]");
    if (!chip) return;
    byId("photo-lightbox").close();
    room.filterPhotosByLandmark?.(chip.dataset.lightboxLandmark);
  });
}
byId("photo-lightbox-story-btn").onclick = e => {
  byId("photo-lightbox").close();
  showStory(e.currentTarget.dataset.jumpLightboxStory);
};
byId("dialog-body").addEventListener("click", event => {
  const btn = event.target.closest("[data-jump-source]");
  if (!btn) return;
  byId("source-dialog").close();
  updateHash("stories", { source: btn.dataset.jumpSource, scope: btn.dataset.scope }, false);
});
document.addEventListener("click", e => {
  const pending = e.target.closest("[data-check-ref]");
  if (pending && localMode) room.showCitation({ source_id: pending.dataset.checkRef, physical_page: Number(pending.dataset.page), basis: "unlinked" });
  const note = e.target.closest("[data-note]");
  if (note && localMode) window.ZhangqiuChecks.showNote(note.dataset.note);
  if (e.target.closest("[data-ask]")) window.ZhangqiuRagAssistant.open({ autoSubmit: false });
  const link = e.target.closest("a[data-read]");
  if (!link || e.ctrlKey || e.shiftKey || e.altKey || e.metaKey || e.button) return;
  e.preventDefault();
  showStory(link.dataset.read);
});
byId("retry-load").addEventListener("click", loadData);
document.addEventListener("keydown", event => {
  if (byId("photo-lightbox").open) {
    const viewer = window.ZhangqiuPhotoViewer;
    const onStage = document.activeElement === byId("photo-stage");
    if (event.key === "[" || event.key === "PageUp" || (event.key === "ArrowLeft" && (!viewer.zoomed() || event.shiftKey))) {
      event.preventDefault();
      stepPhotoLightbox(-1);
      return;
    }
    if (event.key === "]" || event.key === "PageDown" || (event.key === "ArrowRight" && (!viewer.zoomed() || event.shiftKey))) {
      event.preventDefault();
      stepPhotoLightbox(1);
      return;
    }
    if (!onStage) {
      if (event.key === "+" || event.key === "=") { event.preventDefault(); viewer.zoomIn(); return; }
      if (event.key === "-" || event.key === "_") { event.preventDefault(); viewer.zoomOut(); return; }
      if (event.key === "0") { event.preventDefault(); viewer.reset(); return; }
      if (viewer.zoomed() && !event.shiftKey) {
        if (event.key === "ArrowLeft") { event.preventDefault(); viewer.panBy(-84, 0); return; }
        if (event.key === "ArrowRight") { event.preventDefault(); viewer.panBy(84, 0); return; }
        if (event.key === "ArrowUp") { event.preventDefault(); viewer.panBy(0, -84); return; }
        if (event.key === "ArrowDown") { event.preventDefault(); viewer.panBy(0, 84); return; }
      }
    }
  }
  if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) && !document.querySelector("dialog[open]")) {
    event.preventDefault();
    if (state.view !== "sources") location.hash = "sources";
    requestAnimationFrame(() => byId("source-search").focus());
  }
});
window.addEventListener("hashchange", route);
room.init();
window.ZhangqiuPhotoViewer.init(stepPhotoLightbox);
window.ZhangqiuLookup.init({
  button: byId("open-lookup"), getItems: lookupItems, onChoose: chooseResult,
  onAsk: question => window.ZhangqiuRagAssistant.open({ question, eraId: "", placeName: "" })
});
window.ZhangqiuSpacetimeMap.init();
window.ZhangqiuRagAssistant.init();
window.ZhangqiuRoam?.init();
route();
loadData();
