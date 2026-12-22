"use strict";

(function () {
  const ABSTAIN_TEXT = "暂时找不到能直接支持这个问题的材料。可以试试旧地名，或分别查找两个人物。";

  const STOP_PHRASES = [
    "是什么关系", "什么关系", "哪几个地方", "有哪些", "是什么", "怎么回事", "怎么样",
    "如何兴起", "如何", "为什么", "哪几个", "哪些", "什么", "请问", "介绍一下",
    "介绍", "说说", "讲讲", "关系", "地方", "过哪", "发生过", "文献记载", "记载", "沿革"
  ];

  const LOCAL_EXPANSIONS = {
    "县治": ["治所", "东平陵", "高唐", "女郎山", "绣惠", "明水", "迁治", "移治"],
    "治所": ["县治", "东平陵", "高唐", "女郎山", "绣惠", "明水", "迁治", "移治"],
    "迁徙": ["治所", "县治", "东平陵", "女郎山", "绣惠", "明水", "迁治", "移治"],
    "城子崖": ["龙山文化", "黑陶", "东平陵", "城子崖遗址"],
    "东平陵": ["平陵城", "东平陵故城", "城子崖"],
    "百脉泉": ["墨泉", "梅花泉", "漱玉泉", "东麻湾", "西麻湾", "眼明泉", "明水", "李清照"],
    "李清照": ["漱玉泉", "明水", "百脉泉", "李格非", "易安居士"],
    "祥字号": ["旧军", "孟洛川", "瑞蚨祥", "谦祥益", "旧军孟"],
    "旧军": ["祥字号", "孟洛川", "瑞蚨祥", "谦祥益", "万盛炉"],
    "齐长城": ["锦阳关", "青野", "石门", "鸡爪顶", "三王峪", "垛庄", "文祖"]
  };

  const STRICT_SUBJECT_SYNONYMS = {
    "县治": ["县治", "治所", "迁治", "移治"],
    "治所": ["治所", "县治", "迁治", "移治"],
    "迁徙": ["迁徙", "迁治", "移治", "徙治", "迁驻"],
    "迁治": ["迁治", "移治", "县治", "治所", "迁徙"],
    "移治": ["移治", "迁治", "县治", "治所", "迁徙"],
    "故迹": ["故迹", "故里", "故居", "里籍"],
    "名泉": ["名泉", "泉群"],
    "故乡": ["故乡", "家乡", "故里", "原籍", "籍贯", "里籍"],
    "经过": ["经过", "沿线", "走向", "途经", "经由", "流经", "穿过", "过境"],
    "得名": ["得名", "名字", "命名", "原名", "名源", "取自", "取名", "旧名", "名称由来"],
    "锻打": ["锻打", "手工打制", "锤打", "锻造"],
    "名人": ["名人", "著名人物", "名士", "人物传", "名宦"]
  };

  const GENERIC_FRAMING_TERMS = [
    "章丘", "历代", "历史", "文献", "兴起", "起源", "由来", "变迁", "古代", "近代", "现代", "当代"
  ];

  const ragState = {
    initialized: false,
    healthRequest: null,
    apiAvailable: false,
    health: null,
    evidences: [],
    request: null
  };

  const byId = id => document.getElementById(id);

  function getApp() {
    return window.ZhangqiuApp || null;
  }

  function esc(val) {
    const app = getApp();
    if (app?.esc) return app.esc(val);
    return String(val ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  }

  function sourceTitleFor(sourceId) {
    const hit = getApp()?.state?.sources.get(sourceId);
    return hit?.short_title || hit?.title || sourceId || "地方文献";
  }

  function populateEraOptions() {
    const select = byId("rag-era-filter");
    const eras = getApp()?.state?.eras || [];
    if (!select) return;
    const prev = select.value;
    const opts = ['<option value="">全部时期</option>'];
    eras.forEach(era => {
      opts.push(`<option value="${esc(era.era_id)}">${esc(era.short_label || era.label)}</option>`);
    });
    select.innerHTML = opts.join("");
    if ([...select.options].some(o => o.value === prev)) select.value = prev;
  }

  function updateModeBanner() {
    const app = getApp();
    const badge = byId("rag-mode-badge");
    const tip = byId("rag-tip-banner");
    if (!badge || !tip) return;

    badge.classList.remove("is-fallback", "is-public");

    if (!app?.localMode) {
      badge.textContent = app?.state?.entries.length ? "检索公开文章" : "公开资料准备中";
      badge.classList.add("is-public");
      tip.hidden = false;
      tip.textContent = app?.state?.entries.length ? "只在已公开的文章中查找，点击页码可查看出处。" : "目前还没有获准公开的文章。可以先从时空地图探索章丘。";
      return;
    }

    if (ragState.apiAvailable && ragState.health) {
      const h = ragState.health;
      badge.textContent = `本机检索（${Number(h.indexed_books || 0)} 份 · ${Number(h.indexed_pages || 0).toLocaleString("zh-CN")} 页）`;
      tip.hidden = false;
      tip.textContent = `可查 ${h.loaded_entries ?? 0} 条单书摘记和 ${h.collation_items ?? 0} 条校勘记录。点页码看原文摘录，传说和史料分开列出。`;
      return;
    }

    badge.textContent = "本地卡片离线检索";
    badge.classList.add("is-fallback");
    tip.hidden = false;
    tip.textContent = "当前只查单书摘记和校勘注记。全文检索服务尚未连接。";
  }

  function probeHealth() {
    if (!getApp()?.localMode) {
      updateModeBanner();
      return Promise.resolve(false);
    }
    if (!ragState.healthRequest) {
      ragState.healthRequest = fetch("/api/health", { cache: "no-store", mode: "same-origin", redirect: "error" })
        .then(async resp => {
          if (!resp.ok) return false;
          const data = await resp.json();
          if (data?.service !== "zhangqiu-local-rag" || data.ok !== true || data.loopback_only !== true) return false;
          ragState.health = data;
          ragState.apiAvailable = true;
          return true;
        }).catch(() => false).finally(() => {
          if (!ragState.apiAvailable) ragState.healthRequest = null;
          updateModeBanner();
        });
    }
    return ragState.healthRequest;
  }

  // Score aliases freely, but require each subject in the same record for a joint claim.
  const relations = [
    /见过?面|相见|相遇|会面|会晤|相识|结识|交往|往来书信/g,
    /夫妻|夫妇|丈夫|妻子|婚配|配偶|成婚|婚姻|嫁给|娶妻/g,
    /参加|参与|主持|领队|带队/g,
    /发现|發現/g,
    /出土|掘出/g
  ];

  function planQuestion(raw) {
    const text = window.ZhangqiuLookup.fold(raw.trim());
    const relationsAsked = relations.filter(pattern => text.search(pattern) !== -1);
    const known = new Set();
    let rest = text;
    const formation = text.match(/(章丘[县市区])(?:是|最早|最初|于|在|始于|从|何时|哪一年|哪年|什么时候){0,4}(?:设立|成立|建立|设置|始置|设的|建的)/);
    if (formation) {
      const name = formation[1];
      known.add(name);
      rest = rest.replace(formation[0], " ");
      const end = String.raw`(?=$|[，,、。！；：\s()（）…]|名|以|至|于|后|时|年份|的(?:时间|年代))`;
      relationsAsked.unshift(new RegExp(`(?:置|建|设立|设|改称|更名为|改名为?|改[一-鿿]{0,6}?为|始称|成立)(?:县级)?${name}${end}|(?<!撤销)(?<!撤)${name}(?:始置|始建|始设|成立|设立)${end}`,"g"));
    }
    rest = rest.replace(/(?:为何|为什么|怎么|因何)(?:会|要)?叫(?:作|做)?|(?:名字|名称|县名|地名)(?:是|的)?(?:怎么|如何|从哪[里儿])来|(?:地名|县名|名称|名字)的?(?:由来|来历|起源)|得名/g, " 得名 ");
    if (/铁锅|炒勺|铁器|打铁/.test(rest)) rest = rest.replace(/(?:是)?(?:怎么|如何)打出?来?的/g, " 锻打 ");
    if (rest.includes("得名") && rest.includes("章丘")) known.add("章丘");
    const separate = !relationsAsked.length && /分别|各自/.test(text);
    for (const head of Object.keys(LOCAL_EXPANSIONS)) {
      if (rest.includes(head)) {
        known.add(head);
        rest = rest.replaceAll(head, " ");
      }
    }
    for (const word of [...STOP_PHRASES, ...GENERIC_FRAMING_TERMS, "分别", "各自", "在哪里", "哪一年", "何时", "何地", "是否", "出过", "这个", "那个"]) {
      rest = rest.replaceAll(word, " ");
    }
    for (const re of relationsAsked) rest = rest.replace(re, " ");
    for (const word of Object.keys(STRICT_SUBJECT_SYNONYMS)) {
      if (!rest.includes(word)) continue;
      known.add(word);
      rest = rest.replaceAll(word, " ");
    }
    rest = rest.replace(/[吗呢呀吧]/g, " ");
    for (const word of rest.split(/[^\p{L}\p{N}]+|[的与和及在是有为过之]/u)) {
      if (word.length >= 2) known.add(word);
    }
    const groups = [...known].map(k => STRICT_SUBJECT_SYNONYMS[k] || [k]);
    const terms = [...new Set([...groups.flat(), ...[...known].flatMap(t => LOCAL_EXPANSIONS[t] || [])])];
    const hits = (sentence, group) => group.some(word => sentence.includes(word));
    function coveredBy(text) {
      const matched = groups.map(group => hits(text, group));
      if (!groups.length || (separate ? !matched.some(Boolean) : !matched.every(Boolean))) return null;
      if (relationsAsked.length && !text.split(/[。！？；\n]/).some(sentence =>
        Array.from(sentence.matchAll(relationsAsked[0])).some(m => {
          const segment = sentence.slice(Math.max(0, m.index - 55), m.index + m[0].length + 55);
          return groups.every(group => hits(segment, group)) && relationsAsked.every(re => segment.search(re) !== -1);
        }))) return null;
      return matched;
    }
    return { groups, terms, coveredBy };
  }

  function runClientFallbackAsk(payload) {
    const app = getApp();
    const visible = app ? app.visibleStoryEntries() : [];
    const eras = app?.state?.eras || [];
    const eraObj = payload.era_id ? eras.find(e => e.era_id === payload.era_id) : null;
    const { fold } = window.ZhangqiuLookup;
    const placeFilter = fold((payload.place_name || "").trim());
    const recordFilter = payload.record_type || "";
    const { groups, terms, coveredBy } = planQuestion(payload.question);

    const scored = [];
    visible.forEach(entry => {
      if (recordFilter && (entry.record_type || "historical_record") !== recordFilter) return;
      if (payload.era_id) {
        const range = app.historicalRange(entry.start_year, entry.end_year);
        if (!eraObj || !range || range[0] > eraObj.end_year || range[1] < eraObj.start_year) return;
      }

      const placeBlob = [
        ...(entry.place_names || []),
        ...(entry.canonical_places || []),
        ...(entry.search_aliases || []),
        ...(entry.places || []).flatMap(p => [p.name, p.township, ...(p.aliases || [])])
      ].join(" ").toLowerCase();

      if (placeFilter && !fold(placeBlob).includes(placeFilter) && !fold(entry.title).includes(placeFilter)) {
        return;
      }

      const title = fold(entry.title);
      const summary = fold(entry.summary);
      const body = fold(entry.body);
      const tags = (entry.tags || []).join(" ").toLowerCase();

      let score = 0;
      let hitTerms = 0;
      terms.forEach(rawTerm => {
        const t = rawTerm.toLowerCase();
        let matched = false;
        if (title.includes(t)) { score += 12; matched = true; }
        if (placeBlob.includes(t)) { score += 10; matched = true; }
        if (tags.includes(t)) { score += 7; matched = true; }
        if (summary.includes(t)) { score += 5; matched = true; }
        else if (body.includes(t)) { score += 2; matched = true; }
        if (matched) hitTerms += 1;
      });

      if (!hitTerms) return;
      const matched = coveredBy([title, summary, body].join("\n"));
      if (matched) scored.push({ score, entry, matched });
    });

    scored.sort((a, b) => b.score - a.score);
    const witnesses = groups.map((_, index) => scored.find(item => item.matched[index]));
    const chosen = [...new Set([...witnesses.filter(Boolean), ...scored])].slice(0, 8);
    const top = chosen.map(({ entry }) => ({
      ...entry,
      focus_match: Boolean(coveredBy(window.ZhangqiuLookup.fold([entry.title, entry.summary].join("\n")))),
      citations: (entry.citations || []).map(c => ({ ...c, source_title: sourceTitleFor(c.source_id) }))
    }));

    if (!top.length || witnesses.some(w => !chosen.includes(w))) {
      return {
        ok: true,
        question: payload.question,
        abstained: true,
        expanded_terms: terms,
        answer_blocks: [],
        answer_text: ABSTAIN_TEXT,
        matched_entries: [],
        page_evidences: [],
        collation_warnings: [],
        record_type_notice: ""
      };
    }

    // Aggregate collation warnings from matched cards
    const colMap = new Map();
    top.forEach(entry => {
      (entry.collation_notes || []).forEach(note => {
        if (!note || typeof note !== "object") return;
        const principle = note.principle || "P2";
        const topic = note.topic || "";
        const warning = note.warning || "";
        const key = note.id || `${principle}|${topic}|${warning}`;
        if (!colMap.has(key)) {
          colMap.set(key, {
            ...(note.id ? { id: note.id } : {}),
            principle,
            topic,
            warning
          });
        }
      });
    });

    return {
      ok: true, question: payload.question, abstained: false, expanded_terms: terms,
      matched_entries: top, page_evidences: [], collation_warnings: [...colMap.values()].slice(0, 6)
    };
  }

  function renderResults(data, filters) {
    const out = byId("rag-results");
    const app = getApp();
    if (!out) return;

    if (!data || data.ok === false) {
      out.innerHTML = `<div class="rag-abstain-box"><strong>本次检索未完成</strong>${esc(data?.error || "请检查本地服务或稍后再试。")}</div>`;
      return;
    }

    if (data.abstained) {
      const limited = filters.era_id || filters.place_name || filters.record_type;
      out.innerHTML = `
        <div class="rag-abstain-box">
          <strong>暂无直接文献证据<span class="sr-only"> · 严格拒答</span></strong>
          <p>${esc(ABSTAIN_TEXT)}</p>
          ${limited ? '<button type="button" class="rag-cite-btn" data-reset-filters>取消限定，再查一次 ↗</button>' : ""}
        </div>
        ${Array.isArray(data.expanded_terms) && data.expanded_terms.length ? `<p class="rag-terms-foot">本次检索词：${esc(data.expanded_terms.join(" / "))}</p>` : ""}
      `;
      return;
    }

    const entries = Array.isArray(data.matched_entries) ? data.matched_entries : [];
    const evidences = Array.isArray(data.page_evidences) ? data.page_evidences : [];
    const warnings = Array.isArray(data.collation_warnings) ? data.collation_warnings : [];
    ragState.evidences = evidences;
    if (!entries.length && !evidences.length) {
      out.innerHTML = `<p class="rag-answer-text">${esc(data.answer_text || ABSTAIN_TEXT)}</p>`;
      return;
    }

    const focus = (data.expanded_terms || []).filter(t => typeof t === "string" && t.length > 1 &&
      t.length <= 30 && data.question?.includes(t)).slice(0, 12).sort((a, b) => b.length - a.length);
    function highlight(raw) {
      let text = String(raw ?? ""), result = "";
      while (text && focus.length) {
        let start = text.length, match = "";
        for (const key of focus) {
          const pos = text.indexOf(key);
          if (pos !== -1 && pos < start) { start = pos; match = key; }
        }
        if (!match) break;
        result += esc(text.slice(0, start)) + `<mark>${esc(match)}</mark>`;
        text = text.slice(start + match.length);
      }
      return result + esc(text);
    }
    function citation(c, index) {
      const page = c.physical_page ?? c.pdf_page;
      const source = app.state.sources.get(c.source_id);
      const label = [sourceTitleFor(c.source_id), page && app.pageLabel(source || c, page)].filter(Boolean).join(" · ");
      const ev = index === undefined ? (c.anchor_kind === "image" ? 'data-figure="true"' : "") : `data-excerpt="${index}"`;
      return `<button type="button" class="rag-cite-btn" data-rag-source="${esc(c.source_id)}" data-rag-page="${esc(page)}" ${ev}>${esc(label)} ↗</button>`;
    }
    function card(e) {
      return `<article class="rag-entry-card">
        <div class="badge-row">${app.recordTypeBadge(e.record_type)}
          <span>${esc(e.time_label || "年代待考")}</span>
        </div>
        <h4><button type="button" data-rag-story="${esc(e.entry_id)}">${highlight(e.title)} ↗</button></h4>
        <p>${highlight(e.summary)}</p>
        <div class="rag-citations">${(e.citations || []).slice(0, 2).map(c => citation(c)).join("")}</div>
      </article>`;
    }
    const kinds = ["historical_record", "oral_history", "folklore"];
    const groups = kinds.map(kind => entries.filter(e => (e.record_type || "historical_record") === kind));
    const separate = /分别|各自/.test(data.question);
    function byFocus(items, render, unit) {
      const hits = [], related = [];
      items.forEach((item, i) => {
        if (item.focus_match || separate) hits.push(render(item, i));
        else related.push(render(item, i));
      });
      const tip = !separate && hits.length && related.length ?
        `<p class="rag-group-note">${hits.length} ${unit}同时命中所查词语</p>` : "";
      const extra = related.length ? `<details class="rag-related" ${!hits.length ? "open" : ""}>
        <summary>延伸阅读 · ${related.length} ${unit}</summary>
        <p class="rag-group-note">含部分相关词，请结合上下文判断。</p>${related.join("")}</details>` : "";
      return tip + hits.join("") + extra;
    }
    const pages = byFocus(evidences, (ev, i) =>
      `<article class="rag-evidence-card">${citation(ev, i)}
        <p class="rag-evidence-excerpt">${highlight(ev.excerpt)}</p>
        ${ev.p1_warning ? `<small class="rag-p1-inline-badge">${esc(ev.p1_warning)}</small>` : ""}
      </article>`, "段");
    const warningBasis = { subject: "与提问同题", linked: "所引书页或摘记关联", related: "同卷相关线索" };
    const alerts = warnings.map(w => {
      const meta = [w.id, w.principle, warningBasis[w.basis] || "相关线索"].filter(Boolean).map(esc).join(" · ");
      const heading = w.id && app.localMode && app.state.notes.has(w.id)
        ? `<button type="button" data-note="${esc(w.id)}">${esc(w.topic)} ↗</button>`
        : esc(w.topic);
      return `<article class="rag-note"><small>${meta}</small>
        <h4>${heading}</h4>
        <p>${esc(w.warning)}</p></article>`;
    }).join("");
    const lists = [
      ["cards", "命中知识卡", entries.length, byFocus(groups.flat(), card, "条")],
      ["pages", "原页摘录", evidences.length, pages],
      ["notes", "校勘与歧说", warnings.length, alerts]
    ].filter(([, , n]) => n);
    const leadIndex = evidences.findIndex(ev => ev.focus_match && !ev.p1_warning);
    const lead = evidences[leadIndex];
    const passage = entries.length && lead && !separate ?
      `<section class="rag-lead"><h3>先读一段原文 <small>识别或汇编文本 · 待核</small></h3>
        <blockquote>${highlight(lead.excerpt)}</blockquote>${citation(lead, leadIndex)}</section>` : "";
    const tabs = lists.map(([id, title, count], i) =>
      `<button type="button" data-result-view="${id}" aria-controls="rag-${id}" aria-pressed="${i === 0}">${title} ${count}</button>`).join("");
    const panels = lists.map(([id, title, , content], i) =>
      `<section id="rag-${id}" aria-label="${title}" ${i ? "hidden" : ""}>${content}</section>`).join("");
    const notes = [];
    if (app.localMode) notes.push("含待核材料，请按页码回查原件。");
    if (groups[1].length) notes.push("口述回忆可与志书对照。");
    if (groups[2].length) notes.push("传说不作史实依据。");
    if (separate) notes.push("分项检索，不能由此推断彼此有联系。");
    const ids = new Set(entries.filter(e => e.focus_match).map(e => e.entry_id));
    const references = new Set(evidences.filter(p => p.focus_match).map(p => p.source_id + "/" + p.physical_page));
    const essays = app.state.essays.map(e => ({
      e, score: (e.evidence_entry_ids || []).filter(id => ids.has(id)).length * 2 +
        e.citations.filter(c => c.basis !== "collation" && references.has(c.source_id + "/" + c.physical_page)).length
    })).filter(hit => hit.score).sort((a, b) => b.score - a.score).slice(0, 2);
    const reading = essays.length ? `<div class="rag-reading"><span>引用这些材料的专题</span>
      ${essays.map(({ e }) => `<button type="button" data-rag-story="${esc(e.entry_id)}">${esc(e.title.split("：")[0])} ↗</button>`).join("")}</div>` : "";
    const variant = warnings.find(w => w.basis === "subject" && w.principle === "P2");
    const pointer = variant?.id && app.localMode && app.state.notes.has(variant.id) ?
      `<button type="button" class="rag-variant" data-note="${esc(variant.id)}">
        <strong>同题有不同记载 · 对读 ↗</strong><span>${esc(variant.topic)}</span></button>` : "";
    out.innerHTML = `${pointer}${passage}${reading}<div class="rag-switch" role="group" aria-label="选择结果类型">${tabs}</div>
      ${notes.length ? `<p class="rag-caution">${esc(notes.join(""))}</p>` : ""}${panels}`;
  }

  function collectionResult(payload) {
    if (payload.record_type || payload.place_name) return "";
    const question = payload.question;
    const distance = window.ZhangqiuSpacetimeMap.matchDistance(question);
    if (distance) {
      const params = new URLSearchParams({ place: distance.from.key, to: distance.to.key });
      return `<section class="rag-map-result">${window.ZhangqiuRuler.summary(distance)}
        <a href="#map?${htmlParams(params)}" data-show-result>在地图上看两地 ↗</a></section>`;
    }
    if (payload.era_id) return "";
    const photos = window.ZhangqiuRoom.photoQuestion(question);
    if (!photos) return "";
    const { query, group, images, all } = photos;
    const q = query || "章丘";
    const count = images.length;
    const heading = count ? `${esc(q)} · ${count} 张${group === "全部" ? "相关影像" : group}` :
      `暂未找到与“${esc(q)}”匹配的${group === "全部" ? "影像" : group}。`;
    const params = new URLSearchParams();
    if (all) params.set("q", query);
    if (count && group !== "全部") params.set("group", group);
    const action = count ? "在影像志里看" : all ? `查看 ${all} 张相关影像` : "浏览影像志";
    return `<section class="rag-map-result"><h4>${heading}</h4>
      <div class="rag-images">${images.slice(0, 3).map(p =>
        `<a href="#photos?${htmlParams(new URLSearchParams([...params, ["image", p.asset_id]]))}" data-show-result>
          <img src="${esc(p.path)}" alt="${esc(p.title)}"><span>${esc(p.title)}</span></a>`
      ).join("")}</div><a href="#photos?${htmlParams(params)}" data-show-result>${action} ↗</a></section>`;
  }

  const htmlParams = params => esc(params.toString());

  function clearSearch() {
    ragState.request?.abort();
    ragState.request = null;
    ragState.evidences = [];
    byId("rag-submit").disabled = false;
    byId("rag-results").replaceChildren();
  }

  async function ask(question, opts = {}) {
    const q = String(question || "").trim();
    clearSearch();
    if (!q) return;

    const app = getApp();
    const out = byId("rag-results");
    const submitBtn = byId("rag-submit");
    byId("rag-dialog").scrollTop = 0;
    const controller = new AbortController();
    ragState.request = controller;
    if (submitBtn) submitBtn.disabled = true;
    if (out) out.innerHTML = `<p class="place-empty">正在按章丘文献出处检索证据……</p>`;

    const payload = {
      question: q,
      era_id: opts.eraId !== undefined ? (opts.eraId || null) : (byId("rag-era-filter")?.value || null),
      place_name: opts.placeName !== undefined ? (opts.placeName || null) : (byId("rag-place-filter")?.value.trim() || null),
      record_type: opts.recordType !== undefined ? (opts.recordType || null) : (byId("rag-record-filter")?.value || null),
      max_citations: 6
    };

    const display = result => {
      if (!controller.signal.aborted) renderResults(result, payload);
    };
    try {
      const fromCollection = collectionResult(payload);
      if (fromCollection) {
        out.innerHTML = fromCollection;
        return;
      }
      if (!app?.localMode) {
        // Public mode: NEVER call /api/*
        display(runClientFallbackAsk(payload));
        return;
      }

      await probeHealth();
      if (controller.signal.aborted) return;
      if (ragState.apiAvailable) {
        const resp = await fetch("/api/ask", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload), signal: controller.signal,
          cache: "no-store", mode: "same-origin", redirect: "error"
        });
        if (!resp.ok && resp.status >= 400 && resp.status < 500 && resp.status !== 404) {
          const error = await resp.json();
          display({ ok: false, error: error.error || `HTTP ${resp.status}` });
          return;
        }
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        display(data);
      } else {
        display(runClientFallbackAsk(payload));
      }
    } catch {
      if (controller.signal.aborted) return;
      ragState.healthRequest = null;
      ragState.apiAvailable = false;
      updateModeBanner();
      display(runClientFallbackAsk(payload));
    } finally {
      if (ragState.request === controller) {
        ragState.request = null;
        if (submitBtn) submitBtn.disabled = false;
      }
    }
  }

  function open(prefill = {}) {
    init();
    populateEraOptions();
    probeHealth();

    const dialog = byId("rag-dialog");
    const qInput = byId("rag-question");
    const eraSelect = byId("rag-era-filter");
    const placeInput = byId("rag-place-filter");
    if (prefill.question || (prefill.eraId !== undefined && eraSelect.value !== prefill.eraId) ||
        (prefill.placeName !== undefined && placeInput.value !== prefill.placeName)) clearSearch();
    if (prefill.question) byId("rag-record-filter").value = prefill.recordType || "";

    if (eraSelect && prefill.eraId !== undefined) {
      eraSelect.value = prefill.eraId || "";
    }
    if (placeInput && prefill.placeName !== undefined) {
      placeInput.value = prefill.placeName || "";
    }
    if (qInput && prefill.question) {
      qInput.value = prefill.question;
    }

    if (dialog && !dialog.open) dialog.showModal();
    qInput?.focus();

    if (prefill.question && prefill.autoSubmit !== false) {
      ask(prefill.question, {
        eraId: prefill.eraId,
        placeName: prefill.placeName
      });
    }
  }

  function init() {
    if (ragState.initialized) return;
    ragState.initialized = true;

    const dialog = byId("rag-dialog");
    byId("open-rag-btn")?.addEventListener("click", () => {
      const currentEra = byId("view-map").hidden ? "" : window.ZhangqiuSpacetimeMap?.getCurrentEraId?.() || "";
      open({ eraId: currentEra, placeName: "", autoSubmit: false });
    });

    byId("close-rag-dialog")?.addEventListener("click", () => dialog?.close());
    dialog?.addEventListener("click", event => {
      if (event.target === dialog) {
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
          dialog.close();
        }
      }
    });

    for (const chip of byId("rag-starters").querySelectorAll("[data-q]")) {
      chip.title = chip.dataset.q;
      chip.setAttribute("aria-label", chip.dataset.q);
    }
    byId("rag-starters")?.addEventListener("click", event => {
      const chip = event.target.closest("[data-q]");
      if (!chip) return;
      const q = chip.dataset.q;
      byId("rag-form").reset();
      const input = byId("rag-question");
      if (input) input.value = q;
      ask(q);
    });

    byId("rag-form").addEventListener("input", clearSearch);
    dialog.addEventListener("close", () => { if (!dialog.open && ragState.request) clearSearch(); });
    byId("rag-form")?.addEventListener("submit", event => {
      event.preventDefault();
      const q = byId("rag-question")?.value || "";
      ask(q);
    });

    byId("rag-results")?.addEventListener("click", event => {
      if (event.target.closest("[data-show-result]")) {
        dialog.close();
        return;
      }
      if (event.target.closest("[data-reset-filters]")) {
        const q = byId("rag-question").value;
        byId("rag-form").reset();
        byId("rag-question").value = q;
        ask(q);
        return;
      }
      const tab = event.target.closest("[data-result-view]");
      if (tab) {
        for (const b of byId("rag-results").querySelectorAll("[data-result-view]")) {
          b.setAttribute("aria-pressed", String(b === tab));
          byId(b.getAttribute("aria-controls")).hidden = b !== tab;
        }
        return;
      }
      const srcBtn = event.target.closest("[data-rag-source]");
      if (srcBtn) {
        const id = srcBtn.dataset.ragSource;
        const page = Number(srcBtn.dataset.ragPage);
        const result = ragState.evidences[Number(srcBtn.dataset.excerpt)];
        if (Number.isSafeInteger(page) && page > 0) getApp()?.showCitation({ source_id: id, physical_page: page, anchor_kind: srcBtn.dataset.figure ? "image" : null }, result);
        else getApp()?.showSource(id);
        return;
      }
      const storyBtn = event.target.closest("[data-rag-story]");
      if (storyBtn) {
        dialog?.close();
        getApp()?.showStory(storyBtn.dataset.ragStory);
      }
    });
  }

  function onDataLoaded() {
    init();
    populateEraOptions();
    probeHealth();
  }

  window.ZhangqiuRagAssistant = {
    available: () => ragState.healthRequest || Promise.resolve(false),
    hasOriginals: () => ragState.apiAvailable && ragState.health?.pdf_sources > 0,
    init,
    onDataLoaded,
    open,
    ask
  };
})();
