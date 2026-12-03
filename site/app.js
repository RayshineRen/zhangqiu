"use strict";

const DEFAULT_ERAS = [
  { era_id: "prehistoric", label: "史前 · 后李至龙山文化", short_label: "史前龙山", start_year: -6500, end_year: -1600, active_seat_place_ids: ["zq-place-chengziya"], seat_label: "城子崖 / 焦家中心聚落", headline: "从后李、大汶口到城子崖龙山黑陶，章丘是海岱早期文明核心腹地。", summary: "" },
  { era_id: "shang-zhou", label: "商周 · 谭国与齐国东境", short_label: "商周齐国", start_year: -1599, end_year: -222, active_seat_place_ids: ["zq-place-chengziya", "zq-place-dongpingling"], seat_label: "谭国城子崖 / 齐平陵邑", headline: "谭国故城与东周齐国平陵邑、南部齐长城共同构成章丘早期山河格局。", summary: "" },
  { era_id: "qin-han", label: "秦汉 · 东平陵郡国时代", short_label: "秦汉平陵", start_year: -221, end_year: 220, active_seat_place_ids: ["zq-place-dongpingling"], seat_label: "东平陵故城（济南郡治）", headline: "东平陵成为济南郡与济南国治所，洛庄、危山汉墓见证两汉繁盛。", summary: "" },
  { era_id: "weijin-suitang", label: "魏晋隋唐 · 定名章丘", short_label: "魏晋隋唐", start_year: 221, end_year: 907, active_seat_place_ids: ["zq-place-gaotang", "zq-place-nvlangshan"], seat_label: "高唐 → 女郎山北章丘故城", headline: "隋开皇十六年（596年）高唐改名章丘，县治由女郎山北逐步奠定。", summary: "" },
  { era_id: "song-jin-yuan", label: "宋金元 · 绣惠建城与百脉文风", short_label: "宋金元", start_year: 908, end_year: 1367, active_seat_place_ids: ["zq-place-xiuhui"], seat_label: "绣惠旧县城", headline: "北宋景德三年（1006年）移治绣惠，李清照、辛弃疾文脉流芳百世。", summary: "" },
  { era_id: "ming", label: "明代 · 中麓戏曲与绣惠兴盛", short_label: "明代", start_year: 1368, end_year: 1643, active_seat_place_ids: ["zq-place-xiuhui"], seat_label: "绣惠县城", headline: "明代绣惠城池定型，李开先曲学与地方宗族书院兴盛一时。", summary: "" },
  { era_id: "qing", label: "清代 · 铁匠之乡与旧军祥字号", short_label: "清代", start_year: 1644, end_year: 1911, active_seat_place_ids: ["zq-place-xiuhui"], seat_label: "绣惠县城", headline: "章丘铁匠与旧军孟氏瑞蚨祥、谦祥益商帮辐射全国，胶济铁路开通。", summary: "" },
  { era_id: "republic", label: "民国 · 城子崖发掘与烽火岁月", short_label: "民国", start_year: 1912, end_year: 1949, active_seat_place_ids: ["zq-place-xiuhui"], seat_label: "绣惠县城", headline: "1930年城子崖科学发掘震惊中外，章丘军民历经抗战与解放风雨。", summary: "" },
  { era_id: "prc-1949-1985", label: "1949—1985 · 移治明水与县域建设", short_label: "1949-1985", start_year: 1950, end_year: 1985, active_seat_place_ids: ["zq-place-mingshui"], seat_label: "明水镇（1958年移治）", headline: "1958年章丘与历城合县后分置并迁治明水，水利煤矿与乡镇全面建设。", summary: "" },
  { era_id: "contemporary", label: "1986—今 · 撤县设市至济南章丘区", short_label: "1986-今", start_year: 1986, end_year: 2026, active_seat_place_ids: ["zq-place-mingshui", "zq-place-shuangshan"], seat_label: "明水 / 双山新城", headline: "1992年撤县设市、2016年撤市设区，焦家等新考古不断续写千年章丘。", summary: "" }
];

const state = { catalog: null, entries: [], eras: [...DEFAULT_ERAS], category: "全部资料", query: "", view: "sources", dataLoaded: false, activeStoryAssets: [], lightboxGallery: [], lightboxIndex: 0 };
const views = new Set(["sources", "map", "stories", "about"]);
const localRequested = new URLSearchParams(location.search).get("local") === "1";
const loopbackHosts = new Set(["localhost", "127.0.0.1", "::1", "[::1]"]);
const localMode = localRequested && loopbackHosts.has(location.hostname.toLowerCase());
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
const safeAssetPath = value => {
  if (typeof value !== "string") return null;
  const norm = value.trim().replace(/\\/g, "/");
  if (!norm.startsWith("assets/") || norm.includes("..") || norm.includes(":") || norm.startsWith("//")) return null;
  return norm;
};
const approvedAssets = entry => {
  if (!entry || !Array.isArray(entry.assets)) return [];
  return entry.assets
    .filter(asset => asset && typeof asset === "object" && asset.public_status === "approved" && safeAssetPath(asset.path))
    .map(asset => ({ ...asset, path: safeAssetPath(asset.path) }));
};

function renderPhotoLightboxFrame() {
  const asset = state.lightboxGallery[state.lightboxIndex];
  if (!asset) return false;
  const path = safeAssetPath(asset.path);
  if (!path) return false;
  const img = byId("photo-lightbox-img");
  img.src = path;
  img.alt = asset.title || asset.caption || asset.asset_id || "章丘实景照片";
  const timeText = asset.time_label || (Number.isFinite(asset.captured_year) ? `${asset.captured_year}年` : "年代待考");
  const placeText = asset.place_name || "章丘";
  byId("photo-lightbox-eyebrow").textContent = `${timeText} · ${placeText}`;
  const licEl = byId("photo-lightbox-license");
  licEl.textContent = asset.license || "CC BY 4.0";
  licEl.hidden = !licEl.textContent;
  byId("photo-lightbox-title").textContent = asset.title || "章丘实景与老照片";
  const descEl = byId("photo-lightbox-desc");
  descEl.textContent = asset.caption && asset.caption !== asset.title ? asset.caption : "";
  descEl.hidden = !descEl.textContent;
  byId("photo-lightbox-attr").textContent = asset.attribution || "";
  byId("photo-lightbox-id").textContent = asset.asset_id ? `资产编号 ${asset.asset_id}` : "";

  const total = state.lightboxGallery.length;
  const navEl = byId("photo-lightbox-nav");
  const counterEl = byId("photo-lightbox-counter");
  const storyBtn = byId("photo-lightbox-story-btn");
  const footerEl = byId("photo-lightbox-footer");
  const showNav = total > 1;
  const showStoryBtn = Boolean(asset._sourceEntryId && !byId("story-dialog")?.open);
  if (navEl) navEl.hidden = !showNav;
  if (counterEl && showNav) counterEl.textContent = `${state.lightboxIndex + 1} / ${total}`;
  if (storyBtn) {
    storyBtn.hidden = !showStoryBtn;
    storyBtn.dataset.jumpLightboxStory = showStoryBtn ? asset._sourceEntryId : "";
  }
  if (footerEl) footerEl.hidden = !showNav && !showStoryBtn;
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
  const validGallery = rawGallery.filter(item => item && safeAssetPath(item.path));
  if (!validGallery.length) return;
  const idx = Number.isInteger(options.index) && options.index >= 0 && options.index < validGallery.length ? options.index : 0;
  state.lightboxGallery = validGallery;
  state.lightboxIndex = idx;
  if (!renderPhotoLightboxFrame()) return;
  if (!dialog.open) dialog.showModal();
}

let toastTimer = null;
let pendingHashStory = null;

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

function parseHash() {
  const raw = location.hash.startsWith("#") ? location.hash.slice(1) : location.hash;
  const qIndex = raw.indexOf("?");
  const viewRaw = qIndex >= 0 ? raw.slice(0, qIndex) : raw;
  const queryRaw = qIndex >= 0 ? raw.slice(qIndex + 1) : "";
  const view = views.has(viewRaw) ? viewRaw : "sources";
  return { view, params: new URLSearchParams(queryRaw) };
}

function updateHash(view, paramsObj = {}, replace = true) {
  const safeView = views.has(view) ? view : "sources";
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
    history.replaceState(null, "", `${location.pathname}${location.search}${nextHash}`);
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
  return state.entries.filter(entry => isLocalDraft(entry) || (entry.status === "published" && entry.verification_status === "reviewed" && Array.isArray(entry.citations) && entry.citations.length > 0));
}

function statusChip(status) {
  const key = Object.prototype.hasOwnProperty.call(statusNames, status) ? status : "queued";
  return `<span class="status-chip status-${key}">${statusNames[key]}</span>`;
}

function recordTypeBadge(recordType) {
  const meta = recordTypeMeta[recordType] || recordTypeMeta.historical_record;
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
  visibleStoryEntries().forEach(entry => {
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

async function loadOptionalEras() {
  try {
    const resp = await fetch("data/eras.json", { cache: "no-store" });
    if (!resp.ok) return;
    const data = await resp.json();
    if (data && Array.isArray(data.eras) && data.eras.length) {
      state.eras = data.eras;
    }
  } catch {
    // Keep DEFAULT_ERAS fallback so #sources/#stories never break
  }
}

async function loadData() {
  byId("load-error").hidden = true;
  byId("mode-label").textContent = localMode ? "本地资料预览" : "通用站点模板";
  try {
    const [catalogResponse, entriesResponse] = await Promise.all([
      fetch(catalogPath, { cache: "no-store" }),
      fetch(entriesPath, { cache: "no-store" }),
      loadOptionalEras()
    ]);
    if (!catalogResponse.ok || !entriesResponse.ok) throw new Error("Data response failed");
    const catalog = await catalogResponse.json();
    const content = await entriesResponse.json();
    if (!Array.isArray(catalog.sources) || !Array.isArray(content.entries)) throw new Error("Invalid data structure");
    if (catalog.sources.some(source => !source.source_id || !source.title)) throw new Error("Invalid source catalog");
    state.catalog = catalog;
    state.entries = content.entries;
    state.dataLoaded = true;

    renderStats();
    renderCategories();
    renderSources();
    populateStoryPeriodOptions();
    populateStorySourceOptions();
    applyRouteFiltersFromHash();
    renderStories();

    window.ZhangqiuSpacetimeMap?.onDataLoaded?.();
    window.ZhangqiuRagAssistant?.onDataLoaded?.();

    const { view, params } = parseHash();
    if (view === "map") {
      window.ZhangqiuSpacetimeMap?.applyRouteParams?.(params);
    }
    if (pendingHashStory) {
      const targetId = pendingHashStory;
      pendingHashStory = null;
      showStory(targetId);
    }
  } catch (error) {
    byId("load-error").hidden = false;
    byId("load-error-message").textContent = localMode ? "本地资料模式尚未找到有效数据。请检查 data/catalog.local.json 与 data/entries.local.json，并通过仅绑定本机的 HTTP 服务打开。" : "请通过 HTTP 服务打开本站，或检查公共目录与条目文件是否有效。";
    byId("result-count").textContent = "加载未完成";
  }
}

function renderStats() {
  const sources = state.catalog.sources;
  byId("stat-sources").textContent = sources.length;
  byId("stat-parsed").textContent = sources.filter(source => source.status === "done").length;
  byId("stat-entries").textContent = readableEntries().length;
  byId("catalog-count").textContent = String(sources.length).padStart(2, "0");
  const doneCount = sources.filter(source => source.status === "done").length;
  byId("batch-label").textContent = !sources.length ? "通用模板 · 等待导入" : doneCount === sources.length ? "资料目录 · 解析完成" : "资料目录 · 处理中";
}

function renderCategories() {
  const categories = ["全部资料", ...new Set(state.catalog.sources.map(source => source.category || "其他资料"))];
  byId("category-filters").innerHTML = categories.map(category => `<button type="button" data-category="${esc(category)}" class="${state.category === category ? "active" : ""}" aria-pressed="${state.category === category}">${esc(category)}</button>`).join("");
}

function renderSources() {
  if (!state.catalog) return;
  const query = state.query.trim().toLocaleLowerCase("zh-CN");
  const sources = state.catalog.sources.filter(source => {
    const searchable = [source.title, source.subtitle, source.category, source.source_id, ...(source.suggested_topics || [])].join(" ").toLocaleLowerCase("zh-CN");
    return (state.category === "全部资料" || source.category === state.category) && (!query || searchable.includes(query));
  });
  byId("result-count").textContent = `${sources.length} 本资料`;
  const catalogEmpty = state.catalog.sources.length === 0;
  byId("catalog-import").hidden = !catalogEmpty;
  byId("source-empty").hidden = catalogEmpty || sources.length !== 0;
  byId("catalog-note").hidden = catalogEmpty;
  byId("source-search").disabled = catalogEmpty;
  if (catalogEmpty) {
    byId("catalog-import-message").textContent = localMode ? "本地目录已加载，但还没有资料条目。按照导入说明补充目录后，重新加载页面。" : "公开模板不包含私人资料。将目录保存为 data/catalog.local.json，再在本机通过 ?local=1 打开资料模式。";
    byId("local-mode-link").hidden = !loopbackHosts.has(location.hostname.toLowerCase()) || localMode;
  }
  byId("source-grid").innerHTML = sources.map(source => {
    const index = state.catalog.sources.findIndex(item => item.source_id === source.source_id) + 1;
    return `<article class="source-card"><div class="source-card-top"><div class="source-card-kicker"><span>${esc(source.category || "其他资料")} / 资料来源</span><span class="card-index">${String(index).padStart(2, "0")}</span></div><h3>${esc(source.short_title || source.title)}</h3><p class="source-card-subtitle">${esc(source.subtitle || "")}</p></div><div class="source-card-body"><p class="direction-label">拟整理方向</p><p class="source-card-description">${esc(source.description || "具体内容待阅读核对。")}</p><div class="card-tags">${(source.suggested_topics || []).map(topic => `<span>${esc(topic)}</span>`).join("")}</div><div class="source-card-footer">${statusChip(source.status)}<button class="source-detail-button" type="button" data-source="${esc(source.source_id)}" aria-label="查看${esc(source.title)}的来源详情">来源详情<span aria-hidden="true">↗</span></button></div></div></article>`;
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
  const bibliographyEvidence = evidence.map(item => typeof item === "string" ? item : [item.field, item.pdf_page ? `PDF 物理第 ${item.pdf_page} 页` : "", item.note].filter(Boolean).join(" · ")).filter(Boolean);
  const relatedCount = visibleStoryEntries().filter(entry => (entry.citations || []).some(c => c.source_id === source.source_id)).length;
  const jumpButton = relatedCount ? `<div class="source-story-jump"><button class="primary-button" type="button" data-jump-source="${esc(source.source_id)}">阅读本书整理的 ${relatedCount} 条知识卡 <span>↗</span></button></div>` : "";
  byId("dialog-body").innerHTML = `<p class="eyebrow">SOURCE NOTES · ${esc(source.category)}</p><h2 id="detail-title">${esc(source.title)}</h2><p class="detail-subtitle">${esc(source.subtitle || "")}</p><dl class="detail-meta"><div><dt>资料处理进度</dt><dd>${statusChip(source.status)}</dd></div><div><dt>内容核验</dt><dd>待逐条复核</dd></div><div><dt>PDF 物理页数</dt><dd>${countLabel(source.page_count)}</dd></div><div><dt>提取图像数</dt><dd>${countLabel(source.images_count)}</dd></div><div><dt>出版年份</dt><dd>${year}</dd></div><div><dt>已整理卡片</dt><dd>${relatedCount ? `${relatedCount} 条` : "待整理"}</dd></div>${bibliographyRows}</dl>${jumpButton}${bibliographyEvidence.length ? `<h3>书目信息的核对依据</h3><ul class="citation-list">${bibliographyEvidence.map(item => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}<h3>计划从这份资料读到什么</h3><p class="detail-copy">${esc(source.description || "具体主题待阅读核对。")}</p><div class="card-tags">${(source.suggested_topics || []).map(topic => `<span>${esc(topic)}</span>`).join("")}</div><p class="detail-warning">“解析完成”只表示已产出文字、图片与页码对应关系。OCR 可能有误，具体历史信息仍需核对。本站当前仅展示来源目录，不提供整本扫描件或识别全文。</p><small class="detail-id">来源编号 ${esc(source.source_id)}</small>`;
  const dialog = byId("source-dialog");
  if (!dialog.open) dialog.showModal();
}

function matchesStoryPeriod(entry, period) {
  if (!period || period === "all") return true;
  const year = Number.isFinite(entry.start_year) ? entry.start_year : null;
  const endYear = Number.isFinite(entry.end_year) ? entry.end_year : year;
  if (period === "unknown") return year === null;
  if (period === "ancient") return year !== null && year < 0;
  if (period === "imperial") return year !== null && year <= 1911 && endYear >= 1;
  if (period === "modern") return year !== null && endYear >= 1912;
  if (period.startsWith("era:")) {
    const eraId = period.slice(4);
    const era = (state.eras || []).find(item => item.era_id === eraId);
    if (!era) return true;
    return year !== null && year <= era.end_year && endYear >= era.start_year;
  }
  return true;
}

function renderStories() {
  const query = byId("story-search").value.trim().toLowerCase();
  const period = byId("story-period").value;
  const recordFilter = byId("story-record-type")?.value || "all";
  const sourceFilter = byId("story-source")?.value || "all";
  const onlyPhotosEl = byId("story-only-photos");
  const onlyPhotos = Boolean(onlyPhotosEl?.checked);
  const visible = visibleStoryEntries();
  const totalWithPhotos = visible.filter(e => approvedAssets(e).length > 0).length;
  const photosWrap = byId("story-photos-filter-wrap");
  if (photosWrap) {
    photosWrap.hidden = totalWithPhotos === 0;
    const labelEl = byId("story-photos-filter-label");
    if (labelEl) labelEl.textContent = `仅看含实景图（${totalWithPhotos}）`;
  }
  byId("story-mode-notice").hidden = !localMode;
  const entries = visible.filter(entry => {
    const text = [entry.title, entry.summary, entry.type, ...(entry.tags || []), ...(entry.place_names || []), ...(entry.canonical_places || []), ...(entry.search_aliases || [])].join(" ").toLowerCase();
    const matchesPeriod = matchesStoryPeriod(entry, period);
    const matchesRecord = recordFilter === "all" || (entry.record_type || "historical_record") === recordFilter;
    const matchesSource = sourceFilter === "all" || (entry.citations || []).some(c => c.source_id === sourceFilter);
    const matchesPhoto = !onlyPhotos || approvedAssets(entry).length > 0;
    return matchesPeriod && matchesRecord && matchesSource && matchesPhoto && (!query || text.includes(query));
  });
  const countEl = byId("story-result-count");
  if (countEl) countEl.textContent = visible.length ? `显示 ${entries.length} / ${visible.length} 条` : "";
  byId("story-empty").hidden = entries.length > 0;
  byId("story-list").innerHTML = entries.map(entry => {
    const photoCount = approvedAssets(entry).length;
    const photoBadge = photoCount ? `<span class="photo-count-badge">实景图 · ${photoCount}</span>` : "";
    return `<article class="story-card"><div class="badge-row">${recordTypeBadge(entry.record_type)}${collationBadge(entry)}${photoBadge}${isLocalDraft(entry) ? `<span class="draft-badge">整理草稿 · 待复核</span>` : ""}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h3>${esc(entry.title)}</h3><p>${esc(entry.summary)}</p><button class="text-button" type="button" data-story="${esc(entry.entry_id)}">${isLocalDraft(entry) ? "阅读草稿与出处" : "阅读故事与出处"} ↗</button></article>`;
  }).join("");
  if (!entries.length && visible.length) {
    byId("story-empty").querySelector("h2").textContent = "这个范围内，暂时没有故事。";
    byId("story-empty").querySelector("p:not(.eyebrow)").textContent = "调整关键词或时间范围，再试一次。";
  } else if (!entries.length) {
    byId("story-empty").querySelector("h2").innerHTML = "故事尚在书页间，<br>这里等待下一篇。";
    byId("story-empty").querySelector("p:not(.eyebrow)").textContent = localMode ? "本地条目目录尚为空。补充有出处的整理草稿后，可以在这里阅读和复核。" : "当前没有已发布的故事。经过复核、有明确来源的内容，将在这里与读者相见。";
  }
}

function showStory(entryId) {
  const entry = visibleStoryEntries().find(item => item.entry_id === entryId);
  if (!entry) return;
  const draft = isLocalDraft(entry);
  const citations = entry.citations.map(citation => {
    const source = state.catalog?.sources.find(item => item.source_id === citation.source_id);
    const url = safeUrl(citation.public_url);
    const physicalPage = citation.physical_page ?? citation.pdf_page;
    const label = `${source?.title || citation.source_id || "来源"}${physicalPage ? ` · PDF 物理第 ${physicalPage} 页` : ""}${citation.printed_page ? ` · 印刷页 ${citation.printed_page}` : ""}${citation.section ? ` · ${citation.section}` : ""}`;
    return `<li>${url ? `<a href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>` : esc(label)}</li>`;
  }).join("");
  const uncertainties = Array.isArray(entry.uncertainties) ? entry.uncertainties : [];
  const collationNotes = Array.isArray(entry.collation_notes) ? entry.collation_notes : [];
  const collationBlock = collationNotes.length ? `<h3>跨卷校勘与互证提示</h3><ul class="citation-list">${collationNotes.map(note => `<li><strong>${esc(note.id)}（${esc(note.principle)}）</strong>：${esc(note.topic)}${note.warning ? `<br><small>${esc(note.warning)}</small>` : ""}</li>`).join("")}</ul>` : "";

  const geoPlaces = (entry.places || []).filter(p => p?.place_id && p.name && Array.isArray(p.coordinates) && p.coordinates.length === 2);
  let placesLine = "";
  if (geoPlaces.length) {
    placesLine = `<div class="card-tags">${geoPlaces.map(p => `<button type="button" class="place-jump-chip" data-jump-place="${esc(p.place_id)}">📍 ${esc(p.name)} ↗</button>`).join("")}</div>`;
  } else if (Array.isArray(entry.place_names) && entry.place_names.length) {
    placesLine = `<div class="card-tags">${entry.place_names.map(p => `<span>📍 ${esc(p)}</span>`).join("")}</div>`;
  }

  const photos = approvedAssets(entry);
  state.activeStoryAssets = photos;
  const photosBlock = photos.length
    ? `<section class="story-photo-gallery" aria-label="实景与老照片"><h3>实景与老照片（${photos.length}）</h3><div class="story-photo-grid">${photos.map((photo, idx) => {
        const pTime = photo.time_label || (Number.isFinite(photo.captured_year) ? `${photo.captured_year}年` : "");
        const pMeta = [pTime, photo.license].filter(Boolean).join(" · ");
        return `<figure class="story-photo-card"><button type="button" class="story-photo-trigger" data-open-photo-idx="${idx}" aria-label="放大查看 ${esc(photo.title || photo.asset_id || "照片")}"><img src="${esc(photo.path)}" alt="${esc(photo.title || photo.caption || "章丘实景照片")}" loading="lazy"></button><figcaption><strong>${esc(photo.title || photo.asset_id || "实景照片")}</strong>${photo.caption && photo.caption !== photo.title ? `<p>${esc(photo.caption)}</p>` : ""}<small>${esc(pMeta)}${photo.attribution ? `${pMeta ? " · " : ""}${esc(photo.attribution)}` : ""}</small></figcaption></figure>`;
      }).join("")}</div></section>`
    : "";

  const actionBar = `<div class="story-action-bar"><button type="button" class="secondary-button" data-copy-story-link="${esc(entry.entry_id)}">复制本条链接</button><button type="button" class="secondary-button" data-copy-story-summary="${esc(entry.entry_id)}">复制带出处摘要</button><button type="button" class="primary-button" style="margin-top:0;min-height:36px;padding:7px 14px;gap:8px;" data-share-story="${esc(entry.entry_id)}">生成分享卡片 <span>↗</span></button></div>`;

  byId("story-dialog-body").innerHTML = `<div class="badge-row">${recordTypeBadge(entry.record_type)}${collationBadge(entry)}${draft ? `<span class="draft-badge">整理草稿 · 待复核</span>` : ""}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h2 id="story-detail-title">${esc(entry.title)}</h2>${placesLine}${draft ? `<p class="detail-warning">仅供本地阅读与整理。来源抽样检查不等于内容已完整复核，这条草稿尚未发布。</p>` : ""}<div class="detail-story-body">${esc(entry.body || entry.summary || "")}</div>${photosBlock}${actionBar}<h3>资料出处</h3><ul class="citation-list">${citations}</ul>${collationBlock}${uncertainties.length ? `<h3>仍需复核的地方</h3><ul class="citation-list">${uncertainties.map(item => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}<small class="detail-id">条目编号 ${esc(entry.entry_id)}</small>`;
  const dialog = byId("story-dialog");
  if (!dialog.open) dialog.showModal();
}

function applyRouteFiltersFromHash() {
  const { view, params } = parseHash();
  if (view === "stories") {
    const q = params.get("q");
    const era = params.get("era");
    const source = params.get("source");
    const record = params.get("record");
    const photosOnly = params.get("photos");
    const story = params.get("story");
    if (q !== null) byId("story-search").value = q;
    if (era) {
      const val = era.startsWith("era:") ? era : `era:${era}`;
      const periodEl = byId("story-period");
      if (periodEl && [...periodEl.options].some(o => o.value === val)) periodEl.value = val;
    }
    if (source && byId("story-source") && [...byId("story-source").options].some(o => o.value === source)) {
      byId("story-source").value = source;
    }
    if (record && byId("story-record-type") && [...byId("story-record-type").options].some(o => o.value === record)) {
      byId("story-record-type").value = record;
    }
    if (byId("story-only-photos") && photosOnly !== null) {
      byId("story-only-photos").checked = photosOnly === "1";
    }
    if (story) {
      if (state.dataLoaded) showStory(story);
      else pendingHashStory = story;
    }
  } else if (view === "sources") {
    const q = params.get("q");
    if (q !== null) {
      state.query = q;
      byId("source-search").value = q;
    }
  }
}

function syncStoriesHash() {
  if (state.view !== "stories") return;
  const params = {};
  const q = byId("story-search").value.trim();
  const period = byId("story-period").value;
  const source = byId("story-source")?.value || "all";
  const record = byId("story-record-type")?.value || "all";
  const onlyPhotos = Boolean(byId("story-only-photos")?.checked);
  if (q) params.q = q;
  if (period && period.startsWith("era:")) params.era = period.slice(4);
  if (source !== "all") params.source = source;
  if (record !== "all") params.record = record;
  if (onlyPhotos) params.photos = "1";
  updateHash("stories", params, true);
}

function route() {
  const { view: nextView, params } = parseHash();
  const changed = nextView !== state.view;
  state.view = nextView;
  views.forEach(view => { byId(`view-${view}`).hidden = view !== nextView; });
  document.querySelectorAll("[data-view]").forEach(link => {
    const active = link.dataset.view === nextView;
    link.classList.toggle("active", active);
    if (active) link.setAttribute("aria-current", "page"); else link.removeAttribute("aria-current");
  });
  const names = { sources: "资料书房", map: "探索地图", stories: "地方故事", about: "关于计划" };
  document.title = `${names[nextView]} · AI 章丘`;
  window.ZhangqiuSpacetimeMap?.onViewChange?.(nextView);

  if (state.dataLoaded) {
    applyRouteFiltersFromHash();
    if (nextView === "stories") renderStories();
    if (nextView === "sources") renderSources();
    if (nextView === "map") window.ZhangqiuSpacetimeMap?.applyRouteParams?.(params);
  } else if (nextView === "stories" && params.get("story")) {
    pendingHashStory = params.get("story");
  } else if (nextView === "map" && [...params.keys()].length) {
    window.ZhangqiuSpacetimeMap?.applyRouteParams?.(params);
  }

  if (changed) window.scrollTo({ top: 0, behavior: "instant" });
}

window.ZhangqiuApp = {
  state,
  localMode,
  esc,
  safeUrl,
  recordTypeBadge,
  collationBadge,
  readableEntries,
  isLocalDraft,
  visibleStoryEntries,
  showSource,
  showStory,
  approvedAssets,
  openPhotoLightbox,
  updateHash,
  copyText,
  showToast
};

byId("source-search").addEventListener("input", event => { state.query = event.target.value; renderSources(); });
byId("category-filters").addEventListener("click", event => { const button = event.target.closest("[data-category]"); if (button) { state.category = button.dataset.category; renderCategories(); renderSources(); } });
byId("clear-search").addEventListener("click", () => { state.query = ""; state.category = "全部资料"; byId("source-search").value = ""; renderCategories(); renderSources(); });
byId("source-grid").addEventListener("click", event => { const button = event.target.closest("[data-source]"); if (button) showSource(button.dataset.source); });
byId("story-list").addEventListener("click", event => { const button = event.target.closest("[data-story]"); if (button) showStory(button.dataset.story); });
byId("close-dialog").addEventListener("click", () => byId("source-dialog").close());
byId("close-story-dialog").addEventListener("click", () => byId("story-dialog").close());
byId("close-photo-lightbox")?.addEventListener("click", () => byId("photo-lightbox")?.close());
["source-dialog", "story-dialog", "photo-lightbox"].forEach(id => byId(id)?.addEventListener("click", event => { if (event.target === byId(id)) { const rect = byId(id).getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) byId(id).close(); } }));
byId("story-search").addEventListener("input", () => { renderStories(); syncStoriesHash(); });
byId("story-period").addEventListener("change", () => { renderStories(); syncStoriesHash(); });
byId("story-record-type")?.addEventListener("change", () => { renderStories(); syncStoriesHash(); });
byId("story-source")?.addEventListener("change", () => { renderStories(); syncStoriesHash(); });
byId("story-only-photos")?.addEventListener("change", () => { renderStories(); syncStoriesHash(); });
byId("photo-lightbox-prev")?.addEventListener("click", () => stepPhotoLightbox(-1));
byId("photo-lightbox-next")?.addEventListener("click", () => stepPhotoLightbox(1));
byId("photo-lightbox-story-btn")?.addEventListener("click", event => {
  const eid = event.currentTarget.dataset.jumpLightboxStory;
  if (!eid) return;
  byId("photo-lightbox")?.close();
  showStory(eid);
});

byId("dialog-body").addEventListener("click", event => {
  const btn = event.target.closest("[data-jump-source]");
  if (!btn) return;
  const sid = btn.dataset.jumpSource;
  byId("source-dialog").close();
  if (byId("story-source")) byId("story-source").value = sid;
  if (byId("story-record-type")) byId("story-record-type").value = "all";
  byId("story-period").value = "all";
  byId("story-search").value = "";
  updateHash("stories", { source: sid }, false);
  route();
  renderStories();
});

byId("story-dialog-body").addEventListener("click", event => {
  const photoBtn = event.target.closest("[data-open-photo-idx]");
  if (photoBtn) {
    const idx = Number(photoBtn.dataset.openPhotoIdx);
    if (Number.isInteger(idx) && state.activeStoryAssets[idx]) {
      openPhotoLightbox(state.activeStoryAssets[idx], { gallery: state.activeStoryAssets, index: idx });
    }
    return;
  }
  const copyLinkBtn = event.target.closest("[data-copy-story-link]");
  if (copyLinkBtn) {
    const eid = copyLinkBtn.dataset.copyStoryLink;
    const url = `${location.origin}${location.pathname}${location.search}#stories?story=${encodeURIComponent(eid)}`;
    copyText(url, "已复制本条文献深链");
    return;
  }
  const copySummaryBtn = event.target.closest("[data-copy-story-summary]");
  if (copySummaryBtn) {
    const entry = visibleStoryEntries().find(e => e.entry_id === copySummaryBtn.dataset.copyStorySummary);
    if (entry) window.ZhangqiuShareCard?.copyStorySummary?.(entry);
    return;
  }
  const shareBtn = event.target.closest("[data-share-story]");
  if (shareBtn) {
    const entry = visibleStoryEntries().find(e => e.entry_id === shareBtn.dataset.shareStory);
    if (entry) window.ZhangqiuShareCard?.openForStory?.(entry);
    return;
  }
  const placeBtn = event.target.closest("[data-jump-place]");
  if (placeBtn) {
    const pid = placeBtn.dataset.jumpPlace;
    byId("story-dialog").close();
    location.hash = `#map?place=${encodeURIComponent(pid)}`;
  }
});

byId("retry-load").addEventListener("click", loadData);
document.addEventListener("keydown", event => {
  if (byId("photo-lightbox")?.open) {
    if (event.key === "ArrowLeft") { event.preventDefault(); stepPhotoLightbox(-1); return; }
    if (event.key === "ArrowRight") { event.preventDefault(); stepPhotoLightbox(1); return; }
  }
  if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) && !document.querySelector("dialog[open]")) { event.preventDefault(); location.hash = "sources"; route(); byId("source-search").focus(); }
});
window.addEventListener("hashchange", route);

window.ZhangqiuSpacetimeMap?.init?.();
window.ZhangqiuRagAssistant?.init?.();
route();
loadData();
