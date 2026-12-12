"use strict";

window.ZhangqiuChecks = (() => {
  const el = id => document.getElementById(id);
  const app = () => window.ZhangqiuApp;
  const html = text => app().esc(text);
  const read = row => `<a href="${app().readerUrl(row.entry_id)}" data-read="${html(row.entry_id)}">${html(row.title)} ↗</a>`;
  const key = ref => `${ref.source_id}/${ref.physical_page}`;

  function excerpt(entry, ref) {
    const text = [entry.summary, entry.body].join("\n");
    const match = [...text.matchAll(/(ZQ-S\d{3})\s*p\.\s*(\d{1,4})(?!\d)/gi)].find(m =>
      m[1].toUpperCase() === ref.source_id && Number(m[2]) === ref.physical_page);
    if (!match) return "";
    const start = Math.max(0, match.index - 75);
    const end = match.index + match[0].length;
    return `${start ? "…" : ""}${html(text.slice(start, match.index))}<mark>${html(match[0])}</mark>${html(text.slice(end, end + 20))}${text.length > end + 20 ? "…" : ""}`;
  }

  let areaNotes = new Map();

  function attachAreas(checks) {
    if (!app().localMode || !app().state.dataLoaded) return;
    areaNotes = new Map();
    for (const { places } of app().state.entries) {
      for (const point of places || []) {
        const check = checks?.[point.place_id];
        if (!check || check.declared !== point.township || !Array.isArray(check.located) ||
            !Array.isArray(check.mentions) || !Array.isArray(check.coordinates) ||
            !app().isMapPlace(point) || !point.coordinates.every((n, i) => n === check.coordinates[i])) continue;
        const mismatch = check.located.length !== 1 || check.located[0] !== check.declared;
        areaNotes.set(point.place_id, { ...check, mismatch, point });
      }
    }
    if (app().state.view === "checks") render(new URLSearchParams(location.hash.split("?")[1]));
  }

  function areaDescription(report) {
    const { declared, located, mentions, mismatch } = report;
    const position = located.length ? "落入" + located.join("、") : "未落入现有镇街边界";
    return [
      mismatch && `地名表记为${declared}，参考点${position}。`,
      mentions.length && `地名表备注另提到${mentions.join("、")}，请核对所指。`
    ].filter(Boolean).join("");
  }

  function areaNote(id) {
    const report = areaNotes.get(id);
    return report ? `<p class="mode-note">${html(areaDescription(report))} <a href="#checks?type=areas">查看镇街线索 ↗</a></p>` : "";
  }

  const verification = {
    model_conclusion_unverified: "模型整理 · 待人工核对",
    text_verified_pending_image: "已核文字 · 待核书影",
    image_verified: "清单标记已核书影"
  };
  const sourceTypes = {
    compiled_history_or_oral: "文史或口述",
    official_gazetteer_or_archive: "志书或档案",
    archaeological_or_epigraphic: "考古或碑刻",
    secondary_digest_or_index: "转述或索引",
    folklore_or_legend: "传说或掌故"
  };
  const principles = { P1: "多源校勘", P2: "保留异说", P3: "同源重收" };

  function showNote(id) {
    const { state, localMode, showSource } = app();
    const note = state.notes.get(id);
    if (!localMode || !note) return;
    const body = el("note-body");
    const reference = c => {
      const source = state.sources.get(c.source_id);
      if (!source) return `<span>${c.source_id === "SEED_DRAFT" ? "早期摘记" : "资料索引"} · 无原书页码</span>`;
      const kind = app().pageLabel(source).replace(/页$/, "");
      const pages = c.physical_pages ? `${kind}第 ${c.physical_pages} 页` : "页码待查";
      const numbers = (c.indexed_pages || []).filter(n => Number.isSafeInteger(n) && n > 0 &&
        n <= source.page_count && !source.excluded_from_knowledge_pages?.includes(n));
      const link = n => `<button type="button" data-note-page="${n}" data-id="${html(c.source_id)}">第 ${n} 页</button>`;
      const more = numbers.length > 4 ? `<details><summary>另 ${numbers.length - 3} 页</summary>
        ${numbers.slice(3).map(link).join("")}</details>` : "";
      return `<div class="note-reference"><button type="button" data-book="${html(c.source_id)}">${html(source.short_title || source.title)} · ${html(pages)} ↗</button>
        ${numbers.length ? `<div class="note-pages">${numbers.slice(0, more ? 3 : 4).map(link).join("")}${more}</div>` : ""}</div>`;
    };
    const backLinks = state.essays.filter(e => e.collation_ids?.includes(id));
    body.innerHTML = `<p class="eyebrow">${html(id)} · ${html(note.principle)} ${html(principles[note.principle])}</p>
      <h2 id="note-title">${html(note.topic)}</h2>
      <p class="mode-note">${html(verification[note.verification_status] || "待核")}。下列内容为整理摘要，请按出处核对原件。</p>
      ${note.variants.map(v => `<article><small>${html(sourceTypes[v.record_layer] || "文献记录")}</small>
        <h3>${html(v.label)}</h3><p>${html(v.summary)}</p>
        <div class="note-cites">${v.citations.map(reference).join("")}</div></article>`).join("")}
      ${backLinks.length ? `<details><summary>关联专题 · ${backLinks.length} 篇</summary><p>${backLinks.map(read).join("、")}</p></details>` : ""}`;
    body.onclick = e => {
      const hit = e.target.closest("[data-book]");
      if (hit) showSource(hit.dataset.book);
      const page = e.target.closest("[data-note-page]");
      if (page) app().showCitation({ source_id: page.dataset.id, physical_page: Number(page.dataset.notePage),
        basis: "collation", references: [id] });
      if (e.target.closest("[data-read]")) el("note-dialog").close();
    };
    const modal = el("note-dialog");
    if (!modal.open) modal.showModal();
    modal.scrollTop = 0;
  }

  function collect() {
    const { state, pageLabel } = app();
    const refs = [], places = new Map(), held = new Map(), pages = new Map();
    for (const card of state.entries) {
      for (const c of card.citations) {
        if (!pages.has(key(c))) pages.set(key(c), []);
        pages.get(key(c)).push(card);
      }
    }
    for (const entry of state.essays) {
      const review = entry.local_review;
      if (!review) continue;
      for (const c of review.unlinked || []) {
        const source = state.sources.get(c.source_id);
        refs.push({ entry, c, source, label: pageLabel(source, c.physical_page), related: pages.get(key(c)) || [] });
      }
      for (const old of review.alternatives || []) {
        const point = entry.places.find(p => p.place_id === old.place_id);
        if (!point) continue;
        const pair = JSON.stringify([old.place_id, old.coordinates, point.coordinates]);
        if (!places.has(pair)) places.set(pair, { old, point, entries: [] });
        places.get(pair).entries.push(entry);
      }
      for (const id of review.withheld || []) {
        if (!held.has(id)) held.set(id, []);
        held.get(id).push(entry);
      }
    }
    return { refs, places: [...places.values()].sort((a,b) => b.old.distance_km - a.old.distance_km), held: [...held.entries()] };
  }

  const placeUrl = (id, eid) => `#map?place=${encodeURIComponent(id)}&compare=${encodeURIComponent(eid)}`;

  function render(params) {
    if (!app().localMode || !app().state.dataLoaded) return;
    const essays = app().state.essays;
    el("check-filter").disabled = !essays.length;
    if (!essays.length) {
      el("check-tabs").replaceChildren();
      el("check-list").replaceChildren();
      el("check-explain").textContent = "本机尚未载入专题阅读版，暂时无法统计核对线索。";
      return;
    }
    const { refs, places, held } = collect();
    const areas = [...areaNotes.values()].sort((a,b) => Number(b.mismatch) - Number(a.mismatch));
    const panels = [
      { id: "citations", title: "引文缺口", items: refs,
        note: "正文标出的页码未在本篇所引的单书摘记或校勘记录中找到。这里保留上下文，同页的其他摘记只供查找。",
        text: r => [r.entry.title, r.source?.title, r.c.source_id, r.c.physical_page].join(" "),
        row: ({ entry, source, c, label, related }) => `<h2>${read(entry)}</h2>
          <button type="button" data-check-ref="${html(c.source_id)}" data-page="${html(c.physical_page)}">${html(source?.title || c.source_id)} · ${html(label)} ↗</button>
          <blockquote>${excerpt(entry, c)}</blockquote>
          ${related.length ? `<p>同页线索　${related.map(read).join("、")}</p>` : ""}` },
      { id: "places", title: "地点对照", items: places,
        note: "按两个位置的直线距离排序。试读地图沿用单书摘记的地名表，原稿坐标一并保留，距离不能判定哪一处正确。",
        text: r => [r.point.name, r.point.township, ...r.entries.map(e => e.title)].join(" "),
        row: ({ old, point, entries }) => `<h2>${html(point.name)} <small>相距 ${Number(old.distance_km).toFixed(2)} 公里</small></h2>
          <dl><div><dt>地名表</dt><dd>${html(point.coordinates.join(", "))} · ${html(point.evidence)}</dd></div>
          <div><dt>原稿</dt><dd>${html(old.coordinates.join(", "))} · ${html(old.evidence)}</dd></div></dl>
          <a class="compare-open" href="${placeUrl(point.place_id, entries[0].entry_id)}">在地图上对照 ↗</a>
          <details><summary>涉及 ${entries.length} 篇文章</summary><p>${entries.map(read).join("、")}</p></details>` },
      ...(areas.length ? [{
        id: "areas", title: "镇街线索", items: areas,
        note: `按本机底图对照，有 ${areas.filter(a => a.mismatch).length} 个参考点与地名表记录的镇街范围不一致，${areas.filter(a => a.mentions.length).length} 条位置备注提到其他镇街。两类可能重叠。地形跨界、行政区划变迁和底图简化都会影响结果。`,
        text: r => [r.point.name, r.declared, ...r.located, ...r.mentions].join(" "),
        row: r => `<h2><a href="#map?place=${encodeURIComponent(r.point.place_id)}">${html(r.point.name)} ↗</a></h2>
          <p>${html(areaDescription(r))}</p>
          <dl><div><dt>地名表</dt><dd>${html(r.declared)} · ${html(r.point.evidence)}</dd></div>
            <div><dt>参考点</dt><dd>${html(r.coordinates.join(", "))}</dd></div>
            ${r.mentions.length ? `<div><dt>原备注</dt><dd>${html(r.point.location_note)}</dd></div>` : ""}
          </dl>`
      }] : []),
      ...(app().state.notes.size ? [{
        id: "notes", title: "校勘记录", items: [...app().state.notes.values()],
        note: "按编号、校勘主题、核影状态、书目编号或异文摘要筛选。点击题目，逐卷对照来源与页码。",
        text: r => [r.id, r.principle, principles[r.principle], verification[r.verification_status], r.topic,
          ...r.variants.flatMap(v => [v.label, v.summary, ...v.citations.map(c => c.source_id)])].join(" "),
        row: r => `<p class="eyebrow">${html(r.id)} · ${html(principles[r.principle])} · ${html(verification[r.verification_status])}</p>
          <button class="note-open" type="button" data-note="${html(r.id)}">${html(r.topic)} ↗</button>`
      }] : []),
      { id: "photos", title: "暂缓影像", items: held,
        note: "当前版本未展示下列素材。核对授权和导出文件后，再由照片处理流程更新。",
        text: ([id, list]) => [id, ...list.map(e => e.title)].join(" "),
        row: ([id, list]) => `<h2>${html(id)}</h2><p>涉及文章　${list.map(read).join("、")}</p>` },
      { id: "articles", title: "专题底稿", items: essays,
        note: "逐篇查看直接书证与校勘旁证。这里的数量只说明引用关系。",
        text: e => [e.title, e.type, e.entry_id, ...e.citations.map(c => c.source_id)].join(" "),
        row: e => {
          const linked = e.citations.filter(c => c.basis === "collation").length;
          return `<h2>${read(e)} <small>${e.verification_status === "reviewed" ? "已核" : "待核"}</small></h2>
            <p>直接引文 ${e.citations.length - linked} 处　校勘旁证 ${linked} 处　引文缺口 ${e.local_review?.unlinked?.length || 0} 处　地点对照 ${e.local_review?.alternatives?.length || 0} 组</p>`;
        } }
    ];
    const panel = panels.find(p => p.id === params.get("type")) || panels[0];
    const input = el("check-filter");
    input.value = params.get("q") || "";
    el("check-tabs").innerHTML = panels.map(p =>
      `<a href="#checks?type=${p.id}" ${p === panel ? 'aria-current="page"' : ""}>${p.title} ${p.items.length}</a>`).join("");
    el("check-explain").textContent = panel.note;
    function draw() {
      const { fold } = window.ZhangqiuLookup;
      const q = fold(input.value.trim());
      const rows = panel.items.filter(item => fold(panel.text(item)).includes(q));
      el("check-list").innerHTML = rows.map(r => `<article>${panel.row(r)}</article>`).join("") || "<p>未找到匹配项。</p>";
    }
    input.oninput = () => {
      draw();
      app().updateHash("checks", { type: panel.id, q: input.value.trim() });
    };
    draw();
  }

  function pair(placeId, articleId) {
    if (!app().localMode || !articleId || !placeId) return null;
    const entry = app().state.records.get(articleId);
    const original = entry?.local_review?.alternatives?.find(r => r.place_id === placeId);
    const current = entry?.places?.find(p => p.place_id === placeId);
    if (!app().isMapPlace(current) || !app().isMapPlace({ ...current, coordinates: original?.coordinates })) return null;
    return { entry, original, current };
  }

  function describe({ entry, original, current }) {
    return `<div class="compare-box"><strong>相距 ${Number(original.distance_km).toFixed(2)} 公里 · 位置待核</strong>
      <p>甲　地名表　${html(current.coordinates.join(", "))}</p>
      <p>乙　原稿　${html(original.coordinates.join(", "))}</p>
      <p>两处均为候选位置。原稿见 ${read(entry)}</p>
      <a href="#checks?type=places">返回地点对照</a>
      <a href="#map?place=${encodeURIComponent(current.place_id)}">结束对照</a>
    </div>`;
  }

  return { render, placeUrl, pair, describe, attachAreas, areaNote, showNote };
})();
