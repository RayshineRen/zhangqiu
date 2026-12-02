"use strict";

const state = { catalog: null, entries: [], category: "全部资料", query: "", view: "sources" };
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

async function loadData() {
  byId("load-error").hidden = true;
  byId("mode-label").textContent = localMode ? "本地资料预览" : "通用站点模板";
  try {
    const [catalogResponse, entriesResponse] = await Promise.all([fetch(catalogPath, { cache: "no-store" }), fetch(entriesPath, { cache: "no-store" })]);
    if (!catalogResponse.ok || !entriesResponse.ok) throw new Error("Data response failed");
    const catalog = await catalogResponse.json();
    const content = await entriesResponse.json();
    if (!Array.isArray(catalog.sources) || !Array.isArray(content.entries)) throw new Error("Invalid data structure");
    if (catalog.sources.some(source => !source.source_id || !source.title)) throw new Error("Invalid source catalog");
    state.catalog = catalog;
    state.entries = content.entries;
    renderStats();
    renderCategories();
    renderSources();
    populateStorySourceOptions();
    renderStories();
    renderPlaces();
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

function renderStories() {
  const query = byId("story-search").value.trim().toLowerCase();
  const period = byId("story-period").value;
  const recordFilter = byId("story-record-type")?.value || "all";
  const sourceFilter = byId("story-source")?.value || "all";
  const visible = visibleStoryEntries();
  byId("story-mode-notice").hidden = !localMode;
  const entries = visible.filter(entry => {
    const text = [entry.title, entry.summary, entry.type, ...(entry.tags || []), ...(entry.place_names || []), ...(entry.canonical_places || []), ...(entry.search_aliases || [])].join(" ").toLowerCase();
    const year = Number.isFinite(entry.start_year) ? entry.start_year : null;
    const endYear = Number.isFinite(entry.end_year) ? entry.end_year : year;
    const matchesPeriod = period === "all" || (period === "unknown" && year === null) || (period === "ancient" && year !== null && year < 0) || (period === "imperial" && year !== null && year <= 1911 && endYear >= 1) || (period === "modern" && year !== null && endYear >= 1912);
    const matchesRecord = recordFilter === "all" || (entry.record_type || "historical_record") === recordFilter;
    const matchesSource = sourceFilter === "all" || (entry.citations || []).some(c => c.source_id === sourceFilter);
    return matchesPeriod && matchesRecord && matchesSource && (!query || text.includes(query));
  });
  const countEl = byId("story-result-count");
  if (countEl) countEl.textContent = visible.length ? `显示 ${entries.length} / ${visible.length} 条` : "";
  byId("story-empty").hidden = entries.length > 0;
  byId("story-list").innerHTML = entries.map(entry => `<article class="story-card"><div class="badge-row">${recordTypeBadge(entry.record_type)}${collationBadge(entry)}${isLocalDraft(entry) ? `<span class="draft-badge">整理草稿 · 待复核</span>` : ""}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h3>${esc(entry.title)}</h3><p>${esc(entry.summary)}</p><button class="text-button" type="button" data-story="${esc(entry.entry_id)}">${isLocalDraft(entry) ? "阅读草稿与出处" : "阅读故事与出处"} ↗</button></article>`).join("");
  if (!entries.length && visible.length) {
    byId("story-empty").querySelector("h2").textContent = "这个范围内，暂时没有故事。";
    byId("story-empty").querySelector("p:not(.eyebrow)").textContent = "调整关键词或时间范围，再试一次。";
  } else if (!entries.length) {
    byId("story-empty").querySelector("h2").innerHTML = "故事尚在书页间，<br>这里等待下一篇。";
    byId("story-empty").querySelector("p:not(.eyebrow)").textContent = localMode ? "本地条目目录尚为空。补充有出处的整理草稿后，可以在这里阅读和复核。" : "当前没有已发布的故事。经过复核、有明确来源的内容，将在这里与读者相见。";
  }
}

function verifiedPlaces() {
  const index = new Map();
  readableEntries().forEach(entry => (entry.places || []).forEach(place => {
    if (place.place_id && place.name && place.verification_status === "reviewed") index.set(place.place_id, place);
  }));
  return [...index.values()];
}

function renderPlaces() {
  const query = byId("place-search").value.trim().toLowerCase();
  const all = verifiedPlaces();
  const places = all.filter(place => [place.name, ...(place.aliases || [])].join(" ").toLowerCase().includes(query));
  byId("place-count").textContent = all.length;
  byId("place-list").innerHTML = places.length ? places.map(place => `<article class="place-item"><h3>${esc(place.name)}</h3><p>${esc((place.aliases || []).join(" / ") || "暂无别名记录")}</p><p>${esc(place.location_note || "定位依据待补充")}</p></article>`).join("") : `<p class="place-empty">${all.length ? "没有匹配的地点。" : "暂无已核验地点。<br>先从书页中寻找线索。"}</p>`;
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
  const placesLine = Array.isArray(entry.place_names) && entry.place_names.length ? `<div class="card-tags">${entry.place_names.map(p => `<span>📍 ${esc(p)}</span>`).join("")}</div>` : "";
  byId("story-dialog-body").innerHTML = `<div class="badge-row">${recordTypeBadge(entry.record_type)}${collationBadge(entry)}${draft ? `<span class="draft-badge">整理草稿 · 待复核</span>` : ""}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h2 id="story-detail-title">${esc(entry.title)}</h2>${placesLine}${draft ? `<p class="detail-warning">仅供本地阅读与整理。来源抽样检查不等于内容已完整复核，这条草稿尚未发布。</p>` : ""}<div class="detail-story-body">${esc(entry.body || entry.summary || "")}</div><h3>资料出处</h3><ul class="citation-list">${citations}</ul>${collationBlock}${uncertainties.length ? `<h3>仍需复核的地方</h3><ul class="citation-list">${uncertainties.map(item => `<li>${esc(item)}</li>`).join("")}</ul>` : ""}<small class="detail-id">条目编号 ${esc(entry.entry_id)}</small>`;
  byId("story-dialog").showModal();
}

function route() {
  const name = location.hash.slice(1).split("?")[0] || "sources";
  const nextView = views.has(name) ? name : "sources";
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
  if (changed) window.scrollTo({ top: 0, behavior: "instant" });
}

byId("source-search").addEventListener("input", event => { state.query = event.target.value; renderSources(); });
byId("category-filters").addEventListener("click", event => { const button = event.target.closest("[data-category]"); if (button) { state.category = button.dataset.category; renderCategories(); renderSources(); } });
byId("clear-search").addEventListener("click", () => { state.query = ""; state.category = "全部资料"; byId("source-search").value = ""; renderCategories(); renderSources(); });
byId("source-grid").addEventListener("click", event => { const button = event.target.closest("[data-source]"); if (button) showSource(button.dataset.source); });
byId("story-list").addEventListener("click", event => { const button = event.target.closest("[data-story]"); if (button) showStory(button.dataset.story); });
byId("close-dialog").addEventListener("click", () => byId("source-dialog").close());
byId("close-story-dialog").addEventListener("click", () => byId("story-dialog").close());
["source-dialog", "story-dialog"].forEach(id => byId(id).addEventListener("click", event => { if (event.target === byId(id)) { const rect = byId(id).getBoundingClientRect(); if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) byId(id).close(); } }));
byId("story-search").addEventListener("input", renderStories);
byId("story-period").addEventListener("change", renderStories);
byId("story-record-type")?.addEventListener("change", renderStories);
byId("story-source")?.addEventListener("change", renderStories);
byId("dialog-body").addEventListener("click", event => {
  const btn = event.target.closest("[data-jump-source]");
  if (!btn) return;
  const sid = btn.dataset.jumpSource;
  byId("source-dialog").close();
  if (byId("story-source")) byId("story-source").value = sid;
  if (byId("story-record-type")) byId("story-record-type").value = "all";
  byId("story-period").value = "all";
  byId("story-search").value = "";
  location.hash = "stories";
  route();
  renderStories();
});
byId("place-search").addEventListener("input", renderPlaces);
byId("retry-load").addEventListener("click", loadData);
document.addEventListener("keydown", event => { if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName) && !document.querySelector("dialog[open]")) { event.preventDefault(); location.hash = "sources"; route(); byId("source-search").focus(); } });
window.addEventListener("hashchange", route);
route();
loadData();
