"use strict";

window.ZhangqiuRoom = (() => {
  const app = () => window.ZhangqiuApp;
  const el = id => document.getElementById(id);
  const html = value => app().esc(value);
  const key = () => `zhangqiu:reading:${app().localMode ? "local" : "public"}`;
  const groups = {
    全部: () => true,
    史前与考古: e => /遗址|考古|汉墓/.test(e.type + e.title),
    村镇与古城: e => /建置|地名|村|镇|城|街道/.test(e.type + e.title),
    山泉河湖: e => /泉|水文|水利|风物|河|湖|山/.test(e.type + e.title),
    人物与乡俗: e => /人物|非遗|风俗|民俗|商业|手工|传说/.test(e.type + e.title)
  };
  const isAnyAerial = a => Boolean(a.is_local_aerial || a.is_preview_aerial);
  const isDirectSlide = a => Boolean(a?.is_direct_gallery);
  const isSpecialSlide = a => isAnyAerial(a) || isDirectSlide(a);
  const basePhotoGroups = {
    全部: () => true,
    旧影与图版: a => !isSpecialSlide(a) && (a.roles?.includes("historical_photo") || /图版|旧影/.test(a.title)),
    泉水与风景: a => !isSpecialSlide(a) && /泉|山脊|远眺|河|湖|湿地/.test(a.title),
    考古与馆藏: a => !isSpecialSlide(a) && /考古|发掘|陶|墓|遗址|出土|图版|博物馆/.test(a.title),
    村镇与建筑: a => !isSpecialSlide(a) && /街|村|镇|楼|建筑|城门|古城|戏台|民居|祠/.test(a.title)
  };
  const LOCAL_AERIAL_MANIFEST_URL = "local/aerial/panoramas.json";
  const PREVIEW_AERIAL_MANIFEST_URL = "data/aerial_preview.json";
  const DEFAULT_AERIAL_NOTICE = "本机私有参考模式：高空全景素材版权受限（copyrighted_reference_only / not_cleared），仅限本机回环 ?local=1 核对空间方位与原图地名标注，严禁进入公开构建或对外分发。";
  const DEFAULT_PREVIEW_AERIAL_NOTICE = "内测参考素材（版权归原作者所有）：以下高空航拍仅作章丘空间方位与原图地名标注参考，保留原作者署名与原链接，如涉版权异议请联系即删。";
  const recordLabels = { historical_record: "史料记载", oral_history: "口述回忆", folklore: "民间传说" };
  const shelf = { saved: [], recent: [], marks: Object.create(null) };
  let reading, frame = 0;
  let gallery = [];
  let basePhotos = [];
  const aerialState = { loaded: false, loading: null, slides: [], landmarks: [], notice: DEFAULT_AERIAL_NOTICE };
  let citationRequest;
  let reportEntry;
  let photoGroup = "全部";
  let photoLandmark = "全部";

  function hasDirectGallery() {
    return Boolean(!app().localMode && app().state.directGallery?.slides?.length);
  }

  function directCollections() {
    return hasDirectGallery() && Array.isArray(app().state.directGallery.collections)
      ? app().state.directGallery.collections
      : [];
  }

  function aerialMode() {
    if (app().localMode) return "local";
    if (hasDirectGallery()) return null;
    if (app().state.catalog?.preview_aerial_manifest === PREVIEW_AERIAL_MANIFEST_URL) return "preview";
    return null;
  }

  function activePhotoGroups() {
    if (hasDirectGallery()) {
      const directGroups = { 全部: isDirectSlide };
      for (const col of directCollections()) {
        if (col?.group_label && col?.collection_id) {
          const cid = col.collection_id;
          directGroups[col.group_label] = a => Boolean(a?.is_direct_gallery && a.collection_id === cid);
        }
      }
      return directGroups;
    }
    const next = { ...basePhotoGroups };
    if (aerialMode()) {
      next.高空全景 = isAnyAerial;
    }
    return next;
  }

  function saveShelf() {
    try {
      localStorage.setItem(key(), JSON.stringify(shelf));
      return true;
    } catch {
      el("shelf-note").textContent = "浏览器未允许写入。书签和阅读记录仅保留到本次浏览结束。";
      return false;
    }
  }

  function prepare() {
    const { records, essays } = app().state;
    try {
      const saved = JSON.parse(localStorage.getItem(key()) || "{}");
      for (const name of ["saved", "recent"]) {
        if (Array.isArray(saved[name])) shelf[name] = [...new Set(saved[name])].filter(id => records.has(id));
      }
      for (const id of [...shelf.saved, ...shelf.recent]) {
        const mark = saved.marks?.[id];
        if (Number.isInteger(mark?.position) && Number.isInteger(mark.total) &&
            mark.position > 0 && mark.position <= mark.total) {
          shelf.marks[id] = { position: mark.position, total: mark.total };
        }
      }
    } catch {
      el("shelf-note").textContent = "此浏览器无法读取本机书签。";
    }
    if (hasDirectGallery()) {
      basePhotos = [];
      aerialState.loaded = false;
      aerialState.loading = null;
      aerialState.slides = [];
      aerialState.landmarks = [];
      app().state.photos = [...app().state.directGallery.slides];
      return;
    }
    const byAsset = new Map();
    for (const entry of [...essays, ...app().visibleStoryEntries()]) {
      for (const asset of app().approvedAssets(entry)) {
        const k = asset.asset_id || asset.path;
        const score = entry.title.includes(asset.place_name) ? 2 : 1;
        const previous = byAsset.get(k);
        if (!previous || (score > previous._score && essays.includes(entry))) {
          byAsset.set(k, { ...asset, _sourceEntryId: entry.entry_id, _score: score });
        }
      }
    }
    basePhotos = [...byAsset.values()].sort((a, b) => (a.captured_year || 9999) - (b.captured_year || 9999));
    app().state.photos = [...basePhotos, ...aerialState.slides];
  }

  async function ensureAerialLoaded() {
    const mode = aerialMode();
    if (!mode || hasDirectGallery() || aerialState.loaded) return;
    if (aerialState.loading) return aerialState.loading;
    aerialState.loading = (async () => {
      try {
        const manifestUrl = mode === "local" ? LOCAL_AERIAL_MANIFEST_URL : PREVIEW_AERIAL_MANIFEST_URL;
        const res = await fetch(manifestUrl, { cache: "no-store", redirect: "error", mode: "same-origin" });
        if (!res.ok) return;
        const payload = await res.json();
        const validRoot = mode === "local" ? payload?.local_only === true : payload?.preview_reference === true;
        if (!payload || !validRoot || !Array.isArray(payload.items)) return;
        const slides = [];
        const seenLandmarks = new Set();
        const orderedLandmarks = [];
        const addLandmark = lm => {
          if (typeof lm === "string" && lm.trim() && !seenLandmarks.has(lm.trim())) {
            seenLandmarks.add(lm.trim());
            orderedLandmarks.push(lm.trim());
          }
        };
        (payload.landmarks || []).forEach(addLandmark);
        for (const item of payload.items) {
          if (!item || typeof item !== "object" || !Array.isArray(item.slides)) continue;
          const total = Number(item.slide_count) || item.slides.length;
          item.slides.forEach((slide, idx) => {
            if (!slide || typeof slide !== "object") return;
            const slideLandmarks = Array.isArray(slide.landmarks) && slide.landmarks.length
              ? slide.landmarks.filter(v => typeof v === "string" && v.trim())
              : (Array.isArray(item.landmarks) ? item.landmarks.filter(v => typeof v === "string" && v.trim()) : []);
            const annotations = Array.isArray(slide.original_annotations)
              ? slide.original_annotations.filter(v => typeof v === "string" && v.trim())
              : [];
            const candidate = {
              is_local_aerial: mode === "local",
              is_preview_aerial: mode === "preview",
              asset_id: String(slide.slide_id || slide.asset_id || `${item.item_id}--${idx + 1}`),
              item_id: String(item.item_id || ""),
              platform: String(slide.platform || item.platform || ""),
              index: Number(slide.index) || (idx + 1),
              frame_number: Number(slide.frame_number) || (idx + 1),
              slide_count: total,
              filename: String(slide.filename || `slide_${String(idx + 1).padStart(2, "0")}.jpg`),
              path: String(slide.path || ""),
              sha256: String(slide.sha256 || ""),
              width: Number(slide.width) || 1600,
              height: Number(slide.height) || 900,
              title: String(slide.title || item.title || "章丘高空航拍全景"),
              caption: String(slide.caption || item.summary || ""),
              author: String(slide.author || item.author || ""),
              origin_url: String(slide.origin_url || item.origin_url || ""),
              captured_year: slide.captured_year ?? item.captured_year ?? "unknown",
              time_label: String(slide.time_label || item.time_label || "拍摄年份未知"),
              license: String(slide.license || item.license || ""),
              public_status: String(slide.public_status || item.public_status || ""),
              landmarks: slideLandmarks,
              original_annotations: annotations,
              place_id: typeof slide.place_id === "string" ? slide.place_id : null,
              place_name: String(slide.place_name || slideLandmarks[0] || "章丘")
            };
            const accepted = mode === "local"
              ? app().isLocalAerialSlide(candidate)
              : app().isPreviewAerialSlide?.(candidate);
            if (accepted) {
              slides.push(candidate);
              slideLandmarks.forEach(addLandmark);
            }
          });
        }
        if (hasDirectGallery()) return;
        aerialState.slides = slides;
        aerialState.landmarks = orderedLandmarks;
        if (mode === "local") {
          aerialState.notice = (typeof payload.copyright_notice === "string" && payload.copyright_notice.trim())
            ? payload.copyright_notice.trim()
            : DEFAULT_AERIAL_NOTICE;
        } else {
          aerialState.notice = (typeof payload.notice === "string" && payload.notice.trim())
            ? payload.notice.trim()
            : DEFAULT_PREVIEW_AERIAL_NOTICE;
        }
        app().state.photos = [...basePhotos, ...slides];
      } catch {
        // Absent or uninitialized aerial manifest is expected before sync
      } finally {
        aerialState.loaded = true;
        aerialState.loading = null;
      }
    })();
    return aerialState.loading;
  }

  function toggleSave(eid) {
    const found = shelf.saved.includes(eid);
    shelf.saved = found ? shelf.saved.filter(id => id !== eid) : [eid, ...shelf.saved];
    const stored = saveShelf();
    app().showToast(found ? "已从书签移除" : stored ? "已加入书签" : "本次浏览期间已收藏");
    const button = el("reader").querySelector("[aria-pressed].rd-btn");
    if (button) {
      button.textContent = found ? "收藏" : "已收藏";
      button.setAttribute("aria-pressed", String(!found));
      button.classList.toggle("rd-is-saved", !found);
    }
  }

  function readableSummary(text) {
    return String(text || "").replace(/[（(]\s*ZQ-S\d+[^）)]*[）)]/g, "")
      .replace(/[*\x60#]/g, "").replace(/([。！？])\s*[。，]/g, "$1").trim();
  }

  function mainPhoto(entry) {
    const photos = app().approvedAssets(entry);
    const score = item => (entry.title.includes(item.place_name) ? 3 : 0) +
      (item.width > item.height ? 2 : 0) + (/远眺|全景|风貌|实景|外景|遗址/.test(item.title) ? 1 : 0);
    return photos.sort((a, b) => score(b) - score(a))[0];
  }

  function progressLabel(id) {
    const mark = shelf.marks[id];
    if (!mark) return "";
    if (mark.position === mark.total) return "正文读完";
    return `接着读 · ${Math.min(99, Math.round(100 * mark.position / mark.total))}%`;
  }

  function updateProgress() {
    frame = 0;
    if (!reading || app().state.view !== "read") return;
    const mark = reading.tracker.update();
    if (mark.position > 0) shelf.marks[reading.id] = mark;
  }

  function leaveReader() {
    cancelAnimationFrame(frame);
    if (!reading) return;
    updateProgress();
    reading = null;
    saveShelf();
  }

  function restoreProgress() {
    if (reading?.tracker.restore(shelf.marks[reading.id])) {
      app().showToast("已回到上次读到的段落");
      return true;
    }
    return false;
  }

  function card(entry) {
    const picture = mainPhoto(entry);
    const pending = app().isLocalDraft(entry);
    const refs = new Set(entry.citations.map(c => c.source_id)).size;
    const title = entry.title.split("：")[0];
    return `<article class="story-card${picture ? " with-photo" : ""}">
      <a class="story-link" href="${app().readerUrl(entry.entry_id)}" data-read="${html(entry.entry_id)}">
        ${picture ? `<figure><img src="${html(picture.path)}" loading="lazy" alt="${html(picture.title)}">
          <figcaption>${html(picture.title)}</figcaption></figure>` : ""}
        <div class="story-copy">
          <div class="kicker"><span>${html(entry.type || recordLabels[entry.record_type])}</span>
            ${pending ? '<span class="pending">待核</span>' : ""}
            ${entry.record_type !== "historical_record" ? app().recordTypeBadge(entry.record_type) : ""}</div>
          <h2>${html(title)}</h2><p>${html(readableSummary(entry.summary))}</p>
          <div class="article-foot"><span>${refs} 份来源 · ${entry.citations.length} 处引文</span><span>${app().state.view === "shelf" && progressLabel(entry.entry_id) || "阅读全文"} ↗</span></div>
        </div>
      </a>
    </article>`;
  }

  function renderShelf() {
    const records = app().state.records;
    const saved = shelf.saved.map(id => records.get(id)).filter(Boolean);
    const recent = shelf.recent.map(id => records.get(id)).filter(Boolean);
    el("saved-list").innerHTML = saved.map(card).join("");
    el("saved-empty").hidden = Boolean(saved.length);
    el("recent-section").hidden = el("clear-recent").hidden = !recent.length;
    el("recent-list").innerHTML = recent.map(entry => `<a data-read="${html(entry.entry_id)}" href="${app().readerUrl(entry.entry_id)}">${html(entry.title)} <small>${html(progressLabel(entry.entry_id) || entry.type)}</small></a>`).join("");
  }

  function groupButtons(filters, items, current, alwaysShow = new Set()) {
    return Object.entries(filters).map(([name, includes]) => {
      const count = items.filter(includes).length;
      return count || current === name || alwaysShow.has(name)
        ? `<button type="button" data-group="${html(name)}" aria-pressed="${current === name}">${html(name)}<small>${count}</small></button>`
        : "";
    }).join("");
  }

  function landmarkFilterActive() {
    return hasDirectGallery() || (Boolean(aerialMode()) && photoGroup === "高空全景");
  }

  function syncPhotosHash(id) {
    const q = el("photo-search").value.trim();
    const group = photoGroup === "全部" ? "" : photoGroup;
    const landmark = landmarkFilterActive() && photoLandmark !== "全部" ? photoLandmark : "";
    app().updateHash("photos", { group, landmark, q, image: id });
  }

  function matchesPhoto(photo, query) {
    if (!query) return true;
    const { fold } = window.ZhangqiuLookup;
    return fold([
      photo.title, photo.caption, photo.place_name, photo.captured_year, photo.time_label, photo.group_label,
      photo.attribution, photo.author, ...(photo.landmarks || []), ...(photo.original_annotations || [])
    ].join(" ")).includes(fold(query));
  }

  function matchesLandmark(photo) {
    if (!landmarkFilterActive() || photoLandmark === "全部") return true;
    return Array.isArray(photo.landmarks) && photo.landmarks.includes(photoLandmark);
  }

  function photoQuestion(text) {
    const q = window.ZhangqiuLookup.fold(text).replace(/[?？。呀吗呢]+$/, "");
    const m = q.match(/^(?:请|能否|我想|想)?(?:帮我)?(?:看看|找找|看一下|查一下|看|找|给我看)?(.{0,24}?)(?:的|有|有哪些)?(老照片|旧照|旧影|照片|影像|图片|实景|航拍|高空全景)$/);
    if (!m) return null;
    const query = m[1] === "章丘" ? "" : m[1];
    const groupsMap = activePhotoGroups();
    let group = "全部";
    if (/航拍|高空全景/.test(m[2])) {
      const directAerialCol = directCollections().find(c => /高空|航拍/.test(c.group_label));
      if (directAerialCol && Object.hasOwn(groupsMap, directAerialCol.group_label)) group = directAerialCol.group_label;
      else if (aerialMode()) group = "高空全景";
    } else if (/老照片|旧影|旧照/.test(m[2])) {
      const directOldCol = directCollections().find(c => /老照片|2008|四中/.test(c.group_label));
      if (directOldCol && Object.hasOwn(groupsMap, directOldCol.group_label)) group = directOldCol.group_label;
      else if (Object.hasOwn(groupsMap, "旧影与图版")) group = "旧影与图版";
    }
    const photos = app().state.photos.filter(p => matchesPhoto(p, query));
    return { query, group, all: photos.length, images: photos.filter(groupsMap[group] || (() => true)) };
  }

  function platformSourceLabel(platform) {
    return ({
      douyin: "抖音原链接 ↗",
      bilibili: "B站原链接 ↗",
      youtube: "YouTube原链接 ↗",
      weixin: "微信原链接 ↗"
    })[String(platform || "").trim().toLowerCase()] || "原始来源 ↗";
  }

  function renderDirectCollectionsSummary() {
    const summaryHost = el("photo-collections-summary");
    if (!summaryHost) return;
    const collections = directCollections();
    summaryHost.hidden = !collections.length;
    if (!collections.length) {
      summaryHost.innerHTML = "";
      return;
    }
    summaryHost.innerHTML = collections.map(col => {
      const active = photoGroup === col.group_label;
      const originHref = app().safeUrl(col.origin_url);
      const yearLabel = col.captured_year === "unknown" ? "拍摄年份：unknown" : `拍摄时间：${col.time_label}`;
      return `<article class="photo-collection-banner${active ? " is-active" : ""}">
        <div class="photo-collection-head">
          <button type="button" data-collection-group="${html(col.group_label)}" aria-pressed="${active}">${html(col.title)}</button>
          <span class="photo-collection-count">${col.slide_count} 张</span>
        </div>
        <div class="photo-collection-meta">
          <span>署名：${html(col.author)}</span>
          <span>${html(yearLabel)}</span>
          ${originHref ? `<a href="${html(originHref)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${html(platformSourceLabel(col.platform))}</a>` : ""}
        </div>
      </article>`;
    }).join("");
  }

  function activeLandmarkPool(scopedPhotos) {
    if (hasDirectGallery()) {
      const all = app().state.directGallery.landmarks || [];
      return all.filter(lm => lm === photoLandmark || scopedPhotos.some(p => Array.isArray(p.landmarks) && p.landmarks.includes(lm)));
    }
    if (aerialMode() && photoGroup === "高空全景") {
      return aerialState.landmarks;
    }
    return [];
  }

  function renderLandmarkFilters(scopedPhotos) {
    const toolbar = el("photo-landmark-toolbar");
    const host = el("photo-landmarks");
    if (!toolbar || !host) return;
    const pool = activeLandmarkPool(scopedPhotos);
    const showBar = landmarkFilterActive() && pool.length > 0;
    toolbar.hidden = !showBar;
    if (!showBar) {
      host.innerHTML = "";
      return;
    }
    const items = [["全部", "全部地标", scopedPhotos.length]];
    for (const lm of pool) {
      const cnt = scopedPhotos.filter(p => Array.isArray(p.landmarks) && p.landmarks.includes(lm)).length;
      items.push([lm, lm, cnt]);
    }
    host.innerHTML = items.map(([val, label, cnt]) =>
      `<button type="button" data-landmark="${html(val)}" aria-pressed="${photoLandmark === val}">${html(label)}<small>${cnt}</small></button>`
    ).join("");
  }

  function filterPhotosByLandmark(landmark) {
    if (hasDirectGallery()) {
      const known = app().state.directGallery.landmarks || [];
      const nextLm = landmark && known.includes(landmark) ? landmark : "全部";
      const groupsMap = activePhotoGroups();
      const groupHasMatch = nextLm === "全部" || app().state.photos.some(
        p => groupsMap[photoGroup]?.(p) && Array.isArray(p.landmarks) && p.landmarks.includes(nextLm)
      );
      if (!groupHasMatch) photoGroup = "全部";
      photoLandmark = nextLm;
      if (app().state.view !== "photos") {
        app().updateHash("photos", {
          group: photoGroup === "全部" ? "" : photoGroup,
          landmark: photoLandmark === "全部" ? "" : photoLandmark
        }, false);
        return;
      }
      void renderPhotos();
      return;
    }
    if (!aerialMode()) return;
    photoGroup = "高空全景";
    photoLandmark = landmark && aerialState.landmarks.includes(landmark) ? landmark : "全部";
    if (app().state.view !== "photos") {
      app().updateHash("photos", {
        group: photoGroup,
        landmark: photoLandmark === "全部" ? "" : photoLandmark
      }, false);
      return;
    }
    void renderPhotos();
  }

  async function renderPhotos(params) {
    const mode = aerialMode();
    const hasAerial = Boolean(mode);
    const hasDirect = hasDirectGallery();
    if (hasAerial && !aerialState.loaded) {
      await ensureAerialLoaded();
    }
    const groupsMap = activePhotoGroups();
    if (params) {
      el("photo-search").value = params.get("q") || "";
      photoGroup = Object.hasOwn(groupsMap, params.get("group")) ? params.get("group") : "全部";
      const reqLandmark = params.get("landmark") || "";
      if (hasDirect) {
        const directLandmarks = app().state.directGallery.landmarks || [];
        photoLandmark = reqLandmark && directLandmarks.includes(reqLandmark) ? reqLandmark : "全部";
      } else {
        photoLandmark = hasAerial && photoGroup === "高空全景" && reqLandmark && aerialState.landmarks.includes(reqLandmark) ? reqLandmark : "全部";
      }
    } else if (!hasDirect && (!hasAerial || photoGroup !== "高空全景")) {
      photoLandmark = "全部";
    }

    renderDirectCollectionsSummary();

    const photos = app().state.photos;
    const q = el("photo-search").value.trim().toLowerCase();
    const alwaysShow = new Set();
    if (hasAerial) alwaysShow.add("高空全景");
    for (const col of directCollections()) {
      if (col.group_label) alwaysShow.add(col.group_label);
    }
    el("photo-groups").innerHTML = (photos.length || hasAerial || hasDirect) ? groupButtons(groupsMap, photos, photoGroup, alwaysShow) : "";

    const groupFiltered = photos.filter(a => groupsMap[photoGroup](a) && matchesPhoto(a, q));
    renderLandmarkFilters(groupFiltered);
    gallery = groupFiltered.filter(matchesLandmark);

    const noticeEl = el("photo-aerial-notice");
    if (noticeEl) {
      const hasVisibleAerial = !hasDirect && hasAerial && photoGroup === "高空全景";
      noticeEl.hidden = !hasVisibleAerial;
      noticeEl.textContent = hasVisibleAerial ? aerialState.notice : "";
    }
    el("photo-grid").classList?.toggle("is-aerial-grid", !hasDirect && hasAerial && photoGroup === "高空全景");
    el("photo-grid").classList?.toggle("is-direct-gallery-grid", hasDirect);

    el("photo-count").textContent = `${gallery.length} 张影像`;
    el("photo-empty").hidden = gallery.length > 0;
    const emptyDesc = el("photo-empty-desc");
    if (emptyDesc && gallery.length === 0) {
      emptyDesc.textContent = (hasAerial && photoGroup === "高空全景" && !aerialState.slides.length)
        ? (mode === "local"
          ? "本机尚未同步高空全景私有目录。请按 docs/WORKFLOW.md 拉取 Drive 媒体图片并运行 python scripts/prepare_local_reader.py。"
          : "暂无高空全景参考影像。")
        : "从地名和旧地图里找找线索。";
    }

    el("photo-grid").innerHTML = gallery.map((a, i) => {
      if (isDirectSlide(a)) {
        const originHref = app().safeUrl(a.origin_url);
        const yearLabel = a.captured_year === "unknown" ? "拍摄年份未知（unknown）" : a.time_label;
        const lmChips = (a.landmarks || []).map(lm =>
          `<button type="button" class="photo-card-chip" data-card-landmark="${html(lm)}">${html(lm)}</button>`
        ).join("");
        const annLine = a.original_annotations?.length
          ? `<span class="photo-card-annotations">原图地名标注：${html(a.original_annotations.join("、"))}</span>`
          : "";
        const descLine = a.caption
          ? `<p class="photo-card-desc">${html(a.caption)}</p>`
          : "";
        const frameBadge = `${a.group_short_label || a.group_label || "图集"} · ${a.frame_number}/${a.slide_count}`;
        return `<figure class="photo-card-direct" data-collection="${html(a.collection_id)}">
          <div class="photo-thumb-wrap">
            <button type="button" data-image="${i}" aria-label="放大查看${html(a.title)}">
              <img src="${html(a.path)}" alt="${html(a.title)}" width="${Number(a.width) || 1200}" height="${Number(a.height) || 900}" decoding="async">
            </button>
            <span class="photo-frame-badge">${html(frameBadge)}</span>
          </div>
          <figcaption>
            <span>${html([a.place_name, yearLabel].filter(Boolean).join(" · "))}</span>
            <strong>${html(a.title)}</strong>
            ${descLine}
            ${lmChips ? `<div class="photo-card-chips">${lmChips}</div>` : ""}
            ${annLine}
            <small class="photo-card-credit">
              <span class="photo-group-tag">${html(a.group_label)}</span>
              <span>署名：${html(a.author)}</span>
              ${originHref ? `<a href="${html(originHref)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${html(platformSourceLabel(a.platform))}</a>` : ""}
              <button type="button" data-image="${i}">放大查看</button>
            </small>
          </figcaption></figure>`;
      }
      if (isAnyAerial(a)) {
        const originHref = app().safeUrl(a.origin_url);
        const yearLabel = a.captured_year === "unknown" ? "年份未知（unknown）" : a.time_label;
        const lmChips = (a.landmarks || []).map(lm =>
          `<button type="button" class="photo-card-chip" data-card-landmark="${html(lm)}">${html(lm)}</button>`
        ).join("");
        const annLine = a.original_annotations?.length
          ? `<span class="photo-card-annotations">原图地名标注：${html(a.original_annotations.join("、"))}</span>`
          : '<span class="photo-card-annotations">原图地名标注：已原样保留</span>';
        const badgeLabel = a.is_preview_aerial ? "内测参考 · 版权归原作者" : "版权受限 · 仅本机参考";
        return `<figure class="photo-card-aerial">
          <div class="photo-thumb-wrap">
            <button type="button" data-image="${i}" aria-label="放大查看${html(a.title)}">
              <img src="${html(a.path)}" alt="${html(a.title)}" width="${Number(a.width) || 1600}" height="${Number(a.height) || 900}" loading="lazy" decoding="async">
            </button>
            <span class="photo-frame-badge">高空全景 · ${a.frame_number}/${a.slide_count}</span>
          </div>
          <figcaption>
            <span>${html([a.place_name, yearLabel].filter(Boolean).join(" · "))}</span>
            <strong>${html(a.title)}</strong>
            ${lmChips ? `<div class="photo-card-chips">${lmChips}</div>` : ""}
            ${annLine}
            <small class="photo-card-credit">
              <span class="photo-restricted-tag">${badgeLabel}</span>
              <span>署名：${html(a.author)}</span>
              ${originHref ? `<a href="${html(originHref)}" target="_blank" rel="noopener noreferrer" referrerpolicy="no-referrer">${html(platformSourceLabel(a.platform))}</a>` : ""}
              <button type="button" data-image="${i}">高分缩放查看</button>
            </small>
          </figcaption></figure>`;
      }
      return `<figure>
        <button type="button" data-image="${i}" aria-label="放大查看${html(a.title)}">
          <img src="${html(a.path)}" alt="${html(a.title)}" width="${Number(a.width) || 800}" height="${Number(a.height) || 600}" loading="lazy" decoding="async">
        </button><figcaption><span>${html([a.place_name, a.time_label].filter(Boolean).join(" · "))}</span>
        <strong>${html(a.title)}</strong>
        <small>${html(a.license)} · <button type="button" data-image="${i}">查看署名</button></small>
        </figcaption></figure>`;
    }).join("");
    if (!params) syncPhotosHash();
    if (params?.get("image")) {
      const index = gallery.findIndex(a => a.asset_id === params.get("image"));
      if (index !== -1) app().openPhotoLightbox(gallery[index], { index, gallery });
      else app().showToast("当前影像集中没有这张照片。");
    }
  }

  async function showCitation(c, result) {
    const { state, pageLabel, localMode, safeUrl } = app();
    const s = state.sources.get(c.source_id);
    const page = c.physical_page ?? c.pdf_page;
    if (!s || !Number.isSafeInteger(page)) return;
    const dialog = el("evidence-dialog");
    const link = safeUrl(c.public_url);
    const scan = localMode && s.page_kind === "pdf";
    const notes = (c.references || []).join("、");
    el("evidence-body").innerHTML = `<p class="eyebrow">${c.basis === "collation" ? "校勘旁证" : c.basis === "unlinked" ? "原稿所列 · 引文待核" : "资料出处"} · ${html(c.source_id)}</p>
      <h2 id="evidence-title">${html(s.title)}</h2>
      <p class="evidence-page">${html(pageLabel(s, page))}${c.printed_page ? " · 印刷第 " + html(c.printed_page) + " 页" : ""}</p>
      ${c.section ? `<p>${html(c.section)}</p>` : ""}
      ${notes ? `<p class="mode-note">来自校勘记录 ${html(notes)}。所引页在该记录的页码范围内，尚需核对具体说法。</p>` : ""}
      <div id="citation-preview" aria-live="polite"></div>
      <div class="evidence-actions">
      ${scan ? '<button type="button" class="primary-button" id="open-page-image" hidden>查看这一页书影</button>' : ""}
      <button type="button" class="secondary-button" data-book="${html(c.source_id)}">查看书目</button>
      <button type="button" class="secondary-button" id="copy-citation">复制出处</button>
      ${link ? `<a href="${html(link)}" target="_blank" rel="noreferrer">公开来源 ↗</a>` : ""}</div>`;
    el("copy-citation").onclick = () => app().copyText([s.title, pageLabel(s, page), c.section, c.source_id,
      c.basis === "unlinked" && "出处待核", c.basis === "collation" && "校勘旁证"].filter(Boolean).join(" · "), "已复制出处");
    if (!dialog.open) dialog.showModal();
    const box = el("citation-preview");
    citationRequest?.abort();
    if (!localMode) return;
    const api = await window.ZhangqiuRagAssistant.available();
    if (!dialog.open || !box.isConnected) return;
    if (scan && window.ZhangqiuRagAssistant.hasOriginals()) {
      const button = el("open-page-image");
      button.hidden = false;
      button.onclick = () => window.ZhangqiuSourcePage.show(s, page);
    }
    if (c.basis === "unlinked") {
      box.textContent = "此页标在原稿中，尚未与所引书证对应。查看原件不会改变核验状态。";
      return;
    }
    if (c.anchor_kind === "image") {
      box.textContent = "这一页只有图版，暂无文字摘录。图像内容待核，请按页码查看原件。";
      return;
    }
    if (!api) {
      box.textContent = "本页摘录需连接本机文献服务。仍可查看书目与页码。";
      return;
    }
    function showExcerpt(text, warnings) {
      const kind = pageLabel(s).startsWith("汇编") ? "汇编" : "识别文本";
      box.innerHTML = `<blockquote>${html(text)}</blockquote><small>${kind}摘录 · 仅供定位，请核对原件</small>` +
        warnings.map(x => `<p class="mode-note">${html(x.warning)}</p>`).join("");
    }
    if (result?.source_id === c.source_id && result.physical_page === page && result.excerpt) {
      showExcerpt(result.excerpt, result.p1_warning ? [{ warning: result.p1_warning }] : []);
      return;
    }
    citationRequest = new AbortController();
    box.textContent = "正在核对页码…";
    fetch("/api/citation", {
      method: "POST", mode: "same-origin", redirect: "error", cache: "no-store", signal: citationRequest.signal,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ source_id: c.source_id, physical_page: page })
    }).then(async response => {
      if (!response.ok) throw new Error("no page");
      const data = await response.json();
      if (!data.ok || data.source_id !== c.source_id || data.physical_page !== page || !data.excerpt) throw new Error("no excerpt");
      showExcerpt(data.excerpt, data.collation_warnings || []);
    }).catch(err => {
      if (err.name !== "AbortError") box.textContent = "本机暂无此页摘录，请按页码核对原件。";
    });
  }

  function relatedReading(entry) {
    const { state, localMode, readerUrl } = app();
    const pageKey = c => c.source_id + "/" + (c.physical_page ?? c.pdf_page);
    const pages = new Map(entry.citations.filter(c => c.basis !== "collation").map(c => [pageKey(c), c]));
    const places = new Map((entry.places || []).map(p => [p.place_id, p.name]));
    const pool = localMode ? state.essays : state.entries;
    const related = [];
    for (const row of pool) {
      if (row.entry_id === entry.entry_id) continue;
      const used = Boolean(row.evidence_entry_ids?.includes(entry.entry_id));
      const overlap = new Set(row.citations.filter(c => c.basis !== "collation" && pages.has(pageKey(c))).map(pageKey));
      const common = (row.places || []).filter(p => places.has(p.place_id));
      if (!used && !overlap.size && !common.length) continue;
      const why = used ? "引用了这条摘记" : overlap.size ? `同引 ${overlap.size} 个书页` : `同写${common[0].name}`;
      related.push({ row, why, used, overlap, places: common.length });
    }
    related.sort((a, b) => Number(b.used) - Number(a.used) || b.overlap.size - a.overlap.size || b.places - a.places);
    const links = related.slice(0, 3).map(({ row, why, overlap }) => {
      const shared = [...overlap].map(key => {
        const c = pages.get(key), source = state.sources.get(c.source_id);
        const label = [source.short_title || source.title, app().pageLabel(source, c.physical_page ?? c.pdf_page)].join(" · ");
        return `<button type="button" data-shared="${html(key)}">${html(label)} ↗</button>`;
      });
      return `<div><a href="${readerUrl(row.entry_id)}" data-read="${html(row.entry_id)}"><span>${html(row.title)} ↗</span>
        <small>${html(why)}</small></a>
        ${shared.length ? `<details><summary>核对共引页码</summary>${shared.join("")}</details>` : ""}</div>`;
    });
    el("after-reading").onclick = event => {
      const c = pages.get(event.target.closest("[data-shared]")?.dataset.shared);
      if (c) showCitation(c);
    };
    return links.length ? `<nav class="apparatus more-reading" aria-label="延伸阅读"><h2>接着读</h2>${links.join("")}</nav>` : "";
  }

  function extraNotes(entry) {
    const notes = entry.collation_notes || [];
    const { unlinked = [], alternatives = [] } = entry.local_review || {};
    const cards = (entry.evidence_entry_ids || []).map(id => app().state.records.get(id)).filter(Boolean);
    const group = (name, list, render) => list.length ? `<details class="reading-notes"><summary>${name} <small>${list.length}</small></summary>
      <ul>${list.map(item => `<li>${render(item)}</li>`).join("")}</ul></details>` : "";
    const details = [
      group("引文待核", unlinked, c => `<button type="button" data-check-ref="${html(c.source_id)}" data-page="${html(c.physical_page)}">${html(c.source_id)} · ${html(app().pageLabel(app().state.sources.get(c.source_id), c.physical_page))} ↗</button>，未在本篇书证或所引校勘页中找到。`),
      group("地点对照", alternatives, item => {
        const pin = entry.places.find(p => p.place_id === item.place_id);
        if (!pin) return "";
        return `<strong>${html(pin.name)}</strong> · 两处相距 ${Number(item.distance_km).toFixed(2)} 公里
          <p>地图暂用 ${html(pin.coordinates.join(", "))} · ${html(pin.evidence)}</p>
          <p>原稿记录 ${html(item.coordinates.join(", "))} · ${html(item.evidence)}</p>
          <a href="${window.ZhangqiuChecks.placeUrl(pin.place_id, entry.entry_id)}">在地图上对照 ↗</a>`;
      }),
      group("异文与校勘", notes, note => {
        const title = [note.id, note.topic || note.principle].filter(Boolean).map(html).join(" · ");
        const link = note.id && app().state.notes.has(note.id) ?
          `<button type="button" data-note="${html(note.id)}">${title} ↗</button>` : `<strong>${title}</strong>`;
        return link + (note.warning ? `<p>${html(note.warning)}</p>` : "");
      }),
      group("单书摘记", cards, e => `${app().recordTypeBadge(e.record_type)}
        <a href="${app().readerUrl(e.entry_id)}" data-read="${html(e.entry_id)}">${html(e.title)} ↗</a>`)
    ].join("");
    const apparatus = details ? `<section class="apparatus"><h2>再看一层书证</h2>${details}</section>` : "";
    el("after-reading").innerHTML = relatedReading(entry) + apparatus;
  }

  function renderReader(id) {
    const { state, showToast, pageLabel, isMapPlace } = app();
    const entry = state.records.get(id);
    if (!entry) {
      el("reader").innerHTML = '<div class="empty-state"><h1>这篇文章在当前版本中不可读</h1><a href="#stories">回到读章丘 →</a></div>';
      el("after-reading").replaceChildren();
      el("after-reading").onclick = null;
      return;
    }
    document.title = `${entry.title} · AI 章丘`;
    shelf.recent = [id, ...shelf.recent.filter(x => x !== id)].slice(0, 16);
    for (const oldId of Object.keys(shelf.marks)) {
      if (!shelf.saved.includes(oldId) && !shelf.recent.includes(oldId)) delete shelf.marks[oldId];
    }
    saveShelf();
    const pictures = app().approvedAssets(entry);
    const hero = mainPhoto(entry);
    if (hero) pictures.sort((a, b) => Number(b.path === hero.path) - Number(a.path === hero.path));
    const tracker = window.ZhangqiuReader.render(el("reader"), entry, {
      sources: state.sources, notes: state.notes, pageLabel, photos: pictures, saved: shelf.saved.includes(id),
      recordLabel: recordLabels[entry.record_type] || "文献",
      hasHeritage: app().localMode || state.catalog?.public_layers?.includes("heritage"),
      onBack: () => {
        if (history.state?.fromCollection) history.back();
        else location.hash = "stories";
      },
      onCite: showCitation,
      onPlace: p => {
        if (isMapPlace(p)) location.hash = `map?place=${encodeURIComponent(p.place_id)}`;
        else showToast("此处暂未定位，保留文字记录。");
      },
      onPhoto: index => app().openPhotoLightbox(pictures[index], { gallery: pictures, index }),
      onShare: () => window.ZhangqiuShareCard.openForStory(entry),
      onSave: () => toggleSave(id),
      onCopy: () => app().copyText(location.href, app().localMode ? "已复制本机阅读链接，仅在本机有效" : "已复制阅读链接"),
      onReport: () => {
        const dialog = el("correction-dialog");
        if (reportEntry !== entry) el("correction-form").reset();
        reportEntry = entry;
        el("correction-result").textContent = "";
        el("correction-subject").textContent = entry.title;
        dialog.showModal();
      }
    });
    reading = tracker ? { id, tracker } : null;
    extraNotes(entry);
    if (entry.local_review?.unlinked?.length) {
      const message = el("reader").querySelector(".rd-warn-bar");
      if (message) message.textContent += ` 另有 ${entry.local_review.unlinked.length} 处正文引文待核，请见文末。`;
    }
  }

  function init() {
    window.addEventListener("scroll", () => {
      if (reading && !frame) frame = requestAnimationFrame(updateProgress);
    }, { passive: true });
    window.addEventListener("pagehide", () => { if (reading) saveShelf(); });
    document.addEventListener("visibilitychange", () => { if (reading && document.hidden) saveShelf(); });
    el("evidence-dialog").addEventListener("close", () => citationRequest?.abort());
    el("evidence-dialog").addEventListener("click", event => {
      const button = event.target.closest("[data-book]");
      if (!button) return;
      el("evidence-dialog").close();
      app().showSource(button.dataset.book);
    });
    el("correction-form").addEventListener("submit", async e => {
      e.preventDefault();
      const form = new FormData(e.currentTarget);
      const detail = form.get("detail").trim();
      if (!detail) return;
      const text = [`《${reportEntry.title}》 · ${reportEntry.entry_id}`, detail, form.get("source").trim()].filter(Boolean).join("\n");
      const copied = await app().copyText(text);
      el("correction-result").textContent = copied ? "已复制，尚未发送。" : text;
    });
    el("clear-recent").addEventListener("click", () => {
      shelf.recent = [];
      shelf.marks = Object.create(null);
      saveShelf();
      renderShelf();
    });
    el("photo-grid").addEventListener("click", event => {
      const lmBtn = event.target.closest("[data-card-landmark]");
      if (lmBtn) {
        filterPhotosByLandmark(lmBtn.dataset.cardLandmark);
        return;
      }
      const button = event.target.closest("[data-image]");
      if (!button) return;
      const index = Number(button.dataset.image);
      app().openPhotoLightbox(gallery[index], { index, gallery });
    });
    if (el("photo-collections-summary")) {
      el("photo-collections-summary").addEventListener("click", event => {
        const btn = event.target.closest("[data-collection-group]");
        if (!btn) return;
        const targetGroup = btn.dataset.collectionGroup;
        photoGroup = photoGroup === targetGroup ? "全部" : targetGroup;
        photoLandmark = "全部";
        void renderPhotos();
      });
    }
    el("photo-groups").addEventListener("click", event => {
      const button = event.target.closest("[data-group]");
      if (!button) return;
      photoGroup = button.dataset.group;
      photoLandmark = "全部";
      void renderPhotos();
      el("photo-groups").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
    });
    if (el("photo-landmarks")) {
      el("photo-landmarks").addEventListener("click", event => {
        const button = event.target.closest("[data-landmark]");
        if (!button) return;
        photoLandmark = button.dataset.landmark;
        if (photoLandmark !== "全部" && !hasDirectGallery() && photoGroup !== "高空全景") photoGroup = "高空全景";
        void renderPhotos();
        el("photo-landmarks").querySelector('[aria-pressed="true"]')?.focus({ preventScroll: true });
      });
    }
    el("photo-search").addEventListener("input", () => { void renderPhotos(); });
    el("photo-lightbox").addEventListener("close", () => {
      if (location.hash.startsWith("#photos?") && !el("photo-lightbox").open) syncPhotosHash();
    });
  }
  return { init, prepare, renderReader, leaveReader, restoreProgress, photoQuestion, renderPhotos, filterPhotosByLandmark, syncPhotosHash, renderShelf, showCitation, groups, groupButtons, card, mainPhoto, readableSummary };
})();
