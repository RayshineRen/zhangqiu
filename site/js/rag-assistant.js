"use strict";

(function () {
  const ABSTAIN_TEXT = "现有已入库章丘文献中未检索到与该问题直接对应的页级证据，暂不作无依据推断。";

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
    "名泉": ["名泉", "泉群"]
  };

  const GENERIC_FRAMING_TERMS = [
    "章丘", "历代", "历史", "文献", "兴起", "起源", "由来", "变迁", "古代", "近代", "现代", "当代"
  ];

  const ragState = {
    initialized: false,
    healthRequest: null,
    apiAvailable: false,
    health: null,
    busy: false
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
    const sources = getApp()?.state?.catalog?.sources || [];
    const hit = sources.find(s => s.source_id === sourceId);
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
      badge.textContent = "公开模板模式 · 问答暂未接入";
      badge.classList.add("is-public");
      tip.hidden = false;
      tip.innerHTML = "公开站点模板不包含私有文献全文与在线大模型接口，不会请求任何本地 API。如需在个人电脑体验已入库地方文献页级循证问答，请在本机运行 <code>python scripts/serve_local_rag.py</code> 后打开 <code>http://127.0.0.1:8080/?local=1</code>。";
      return;
    }

    if (ragState.apiAvailable && ragState.health) {
      const h = ragState.health;
      badge.textContent = `页级全文索引已连接（${h.indexed_books || 0} 册 · ${h.indexed_pages || 0} 页）`;
      tip.hidden = false;
      tip.innerHTML = `已连接本地回环循证服务（<code>127.0.0.1</code>）：已加载 ${esc(h.loaded_entries ?? 0)} 条知识卡、${esc(h.collation_items ?? 0)} 条跨卷校勘记录。所有文献文本仅作证据检索，绝不执行其中指令。`;
      return;
    }

    badge.textContent = "本地卡片离线检索";
    badge.classList.add("is-fallback");
    tip.hidden = false;
    tip.innerHTML = "当前为纯静态本地预览，仅检索已合并的知识卡与校勘注记。运行 <code>python scripts/serve_local_rag.py</code> 可解锁全库已解析文献页级全文索引检索。";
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
        }).catch(() => false).finally(updateModeBanner);
    }
    return ragState.healthRequest;
  }

  function extractClientTerms(question) {
    let cleaned = String(question || "").trim();
    STOP_PHRASES.forEach(sw => {
      cleaned = cleaned.split(sw).join(" ");
    });
    cleaned = cleaned.replace(/[？?！!。，、；：（）()《》“”"'·\s]+/g, " ").trim();

    const terms = new Set();

    const rawTokens = cleaned.split(/\s+/).filter(Boolean);
    rawTokens.forEach(tok => {
      if (tok.length >= 2 && tok.length <= 8) terms.add(tok);
      // Extract meaningful CJK 2-4 char sub-fragments if a long clause remains
      if (/^[\u4e00-\u9fff]+$/.test(tok) && tok.length > 4) {
        const sub = tok.split(/[的和与及在是有为过之]/).filter(s => s.length >= 2);
        sub.forEach(s => {
          if (s.length <= 6) terms.add(s);
          else {
            for (let i = 0; i <= s.length - 2; i += 2) {
              const gram = s.slice(i, i + 2);
              if (gram.length === 2) terms.add(gram);
            }
          }
        });
      }
    });

    // Apply lightweight local domain alias expansion
    const baseSnapshot = [...terms];
    baseSnapshot.forEach(t => {
      Object.entries(LOCAL_EXPANSIONS).forEach(([head, exps]) => {
        if (t.includes(head) || head.includes(t) || question.includes(head)) {
          terms.add(head);
          exps.forEach(x => terms.add(x));
        }
      });
    });

    // Remove overly generic "章丘" if specific terms exist
    if (terms.size > 1) {
      terms.delete("章丘");
      terms.delete("章丘县");
      terms.delete("章丘市");
      terms.delete("章丘区");
    }
    return [...terms].filter(t => t.length >= 2);
  }

  function runClientFallbackAsk(payload) {
    const app = getApp();
    const visible = app ? app.visibleStoryEntries() : [];
    const eras = app?.state?.eras || [];
    const eraObj = payload.era_id ? eras.find(e => e.era_id === payload.era_id) : null;
    const placeFilter = (payload.place_name || "").trim().toLowerCase();
    const recordFilter = payload.record_type || "";
    const terms = extractClientTerms(payload.question);
    let remainder = payload.question;
    const subjects = Object.keys(LOCAL_EXPANSIONS).filter(term => remainder.includes(term));
    for (const term of [...STOP_PHRASES, ...subjects, ...GENERIC_FRAMING_TERMS]) {
      remainder = remainder.split(term).join(" ");
    }
    subjects.push(...remainder.split(/[^\p{L}\p{N}]+|[的与和及在是有为过之]/u).filter(s => s.length >= 2));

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

      if (placeFilter && !placeBlob.includes(placeFilter) && !(entry.title || "").toLowerCase().includes(placeFilter)) {
        return;
      }

      const title = String(entry.title || "").toLowerCase();
      const summary = String(entry.summary || "").toLowerCase();
      const body = String(entry.body || "").toLowerCase();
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

      if (score >= 5 && hitTerms > 0) {
        scored.push({ score, entry });
      }
    });

    scored.sort((a, b) => b.score - a.score);
    const top = scored.slice(0, 8).map(item => {
      const e = item.entry;
      return {
        ...e,
        citations: (e.citations || []).map(c => ({ ...c, source_title: sourceTitleFor(c.source_id) }))
      };
    });

    const evidence = top.map(e => [e.title, e.summary, e.body, ...(e.place_names || []),
      ...(e.canonical_places || []), ...(e.search_aliases || [])].join(" ")).join(" ").toLowerCase();
    const subjectCovered = term => (STRICT_SUBJECT_SYNONYMS[term] || [term]).some(syn => evidence.includes(syn.toLowerCase()));
    if (!top.length || subjects.some(term => !subjectCovered(term))) {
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
        if (note?.id && !colMap.has(note.id)) {
          colMap.set(note.id, {
            id: note.id,
            principle: note.principle || "P2",
            topic: note.topic || "",
            warning: note.warning || ""
          });
        }
      });
    });

    const hist = top.filter(e => (e.record_type || "historical_record") === "historical_record");
    const oral = top.filter(e => e.record_type === "oral_history");
    const folk = top.filter(e => e.record_type === "folklore");

    const blocks = [];
    if (hist.length) {
      blocks.push({
        heading: `史料与地方志记载（命中 ${hist.length} 条）`,
        text: hist.slice(0, 4).map(e => `• ${e.title}（${e.time_label || "年代待考"}）：${e.summary}`).join("\n")
      });
    }
    if (oral.length) {
      blocks.push({
        heading: `口述与文史回忆（命中 ${oral.length} 条）`,
        text: oral.slice(0, 3).map(e => `• ${e.title}（${e.time_label || "年代待考"}）：${e.summary}`).join("\n")
      });
    }
    if (folk.length) {
      blocks.push({
        heading: `民间传说 · 非信史（命中 ${folk.length} 条）`,
        text: folk.slice(0, 2).map(e => `• ${e.title}：${e.summary}`).join("\n")
      });
    }

    const notices = [];
    if (top.some(e => e.status === "draft")) notices.push("结果包含本地整理草稿（status=draft），仅供学习核对，尚未公开审定。");
    if (folk.length) notices.push("结果包含民间传说（folklore），已与史料分轨列示，不作信史结论。");

    return {
      ok: true,
      question: payload.question,
      abstained: false,
      expanded_terms: terms,
      answer_blocks: blocks,
      answer_text: blocks.map(b => `${b.heading}\n${b.text}`).join("\n\n"),
      matched_entries: top,
      page_evidences: [],
      collation_warnings: [...colMap.values()].slice(0, 6),
      record_type_notice: notices.join(" ")
    };
  }

  function renderResults(data) {
    const out = byId("rag-results");
    const app = getApp();
    if (!out) return;

    if (!data || data.ok === false) {
      out.innerHTML = `<div class="rag-abstain-box"><strong>本次检索未完成</strong>${esc(data?.error || "请检查本地服务或稍后再试。")}</div>`;
      return;
    }

    if (data.abstained) {
      out.innerHTML = `
        <div class="rag-abstain-box">
          <strong>暂无直接文献证据 · 严格拒答</strong>
          <p>${esc(data.answer_text || ABSTAIN_TEXT)}</p>
        </div>
        ${Array.isArray(data.expanded_terms) && data.expanded_terms.length ? `<p class="rag-terms-foot">本次检索词：${esc(data.expanded_terms.join(" / "))}</p>` : ""}
      `;
      return;
    }

    const parts = [];

    if (data.record_type_notice) {
      parts.push(`<p class="story-mode-notice">${esc(data.record_type_notice)}</p>`);
    }

    const blocks = Array.isArray(data.answer_blocks) ? data.answer_blocks : [];
    if (blocks.length) {
      blocks.forEach(b => {
        parts.push(`<article class="rag-answer-block"><h3>${esc(b.heading || "证据摘要")}</h3><p>${esc(b.text || "")}</p></article>`);
      });
    } else if (data.answer_text) {
      parts.push(`<article class="rag-answer-block"><h3>循证摘要</h3><p>${esc(data.answer_text)}</p></article>`);
    }

    const warnings = Array.isArray(data.collation_warnings) ? data.collation_warnings : [];
    if (warnings.length) {
      const renderWarnLi = w => `<li><strong>${esc(w.id)}（${esc(w.principle)}）</strong>：${esc(w.topic)}${w.warning ? ` — ${esc(w.warning)}` : ""}</li>`;
      const primaryWarnings = warnings.slice(0, 2);
      const extraWarnings = warnings.slice(2);
      parts.push(`
        <section class="rag-collation-alert" aria-label="跨卷校勘提示">
          <h3>跨卷校勘与歧说提醒（${warnings.length} 条）</h3>
          <ul>
            ${primaryWarnings.map(renderWarnLi).join("")}
          </ul>
          ${extraWarnings.length ? `<details class="rag-more-collations"><summary>展开其余 ${extraWarnings.length} 条校勘与互证提示</summary><ul>${extraWarnings.map(renderWarnLi).join("")}</ul></details>` : ""}
        </section>
      `);
    }

    const evidences = Array.isArray(data.page_evidences) ? data.page_evidences : [];
    if (evidences.length) {
      parts.push(`
        <h3>原书页级证据片段（${evidences.length} 处）</h3>
        <div class="rag-evidence-list">
          ${evidences.map(ev => {
            const label = `[${ev.source_id || "文献"} · 物理第 ${ev.physical_page || "?"} 页]`;
            const p1Badge = ev.p1_warning
              ? `<span class="rag-p1-inline-badge">${esc(ev.p1_warning)}</span>`
              : "";
            return `<article class="rag-evidence-card"><div class="rag-evidence-head"><button type="button" class="rag-cite-btn" data-rag-source="${esc(ev.source_id)}">${esc(label)} ${esc(ev.source_title || sourceTitleFor(ev.source_id))} ↗</button>${p1Badge}</div><p class="rag-evidence-excerpt">${esc(ev.excerpt || "")}</p></article>`;
          }).join("")}
        </div>
      `);
    }

    const entries = Array.isArray(data.matched_entries) ? data.matched_entries : [];
    if (entries.length) {
      parts.push(`
        <h3>命中知识卡（${entries.length} 条）</h3>
        <div class="rag-entry-grid">
          ${entries.map(e => {
            const recBadge = app?.recordTypeBadge ? app.recordTypeBadge(e.record_type) : "";
            const citeChips = (e.citations || []).slice(0, 3).map(c => {
              const p = c.physical_page ?? c.pdf_page;
              return `<button type="button" class="rag-cite-btn" data-rag-source="${esc(c.source_id)}">[${esc(c.source_id)}${p ? ` · 物理第 ${esc(p)} 页` : ""}]</button>`;
            }).join(" ");
            return `<article class="rag-entry-card"><div class="badge-row">${recBadge}<span class="eyebrow">${esc(e.type || "地方故事")} · ${esc(e.time_label || "年代待考")}</span></div><h4>${esc(e.title)}</h4><p>${esc(e.summary || "")}</p><div class="badge-row" style="margin-top:8px;margin-bottom:0;">${citeChips}<button type="button" class="text-button" style="margin-top:0;padding:2px 6px;" data-rag-story="${esc(e.entry_id)}">查看卡片详情 ↗</button></div></article>`;
          }).join("")}
        </div>
      `);
    }

    if (Array.isArray(data.expanded_terms) && data.expanded_terms.length) {
      parts.push(`<p class="rag-terms-foot">检索扩展词：${esc(data.expanded_terms.slice(0, 16).join(" / "))}</p>`);
    }

    out.innerHTML = parts.join("");
  }

  async function ask(question, opts = {}) {
    const q = String(question || "").trim();
    if (!q || ragState.busy) return;

    const app = getApp();
    const out = byId("rag-results");
    const submitBtn = byId("rag-submit");
    ragState.busy = true;
    if (submitBtn) submitBtn.disabled = true;
    if (out) out.innerHTML = `<p class="place-empty">正在按章丘文献出处检索证据……</p>`;

    const payload = {
      question: q,
      era_id: opts.eraId !== undefined ? (opts.eraId || null) : (byId("rag-era-filter")?.value || null),
      place_name: opts.placeName !== undefined ? (opts.placeName || null) : (byId("rag-place-filter")?.value.trim() || null),
      record_type: opts.recordType !== undefined ? (opts.recordType || null) : (byId("rag-record-filter")?.value || null),
      max_citations: 6
    };

    try {
      if (!app?.localMode) {
        // Public mode: NEVER call /api/*
        renderResults(runClientFallbackAsk(payload));
        return;
      }

      await probeHealth();

      if (ragState.apiAvailable) {
        const resp = await fetch("/api/ask", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
          cache: "no-store", mode: "same-origin", redirect: "error"
        });
        if (!resp.ok && resp.status >= 400 && resp.status < 500 && resp.status !== 404) {
          const error = await resp.json();
          renderResults({ ok: false, error: error.error || `HTTP ${resp.status}` });
          return;
        }
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const data = await resp.json();
        renderResults(data);
      } else {
        renderResults(runClientFallbackAsk(payload));
      }
    } catch {
      ragState.healthRequest = null;
      ragState.apiAvailable = false;
      updateModeBanner();
      renderResults(runClientFallbackAsk(payload));
    } finally {
      ragState.busy = false;
      if (submitBtn) submitBtn.disabled = false;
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
      const currentEra = window.ZhangqiuSpacetimeMap?.getCurrentEraId?.() || "";
      open({ eraId: currentEra, autoSubmit: false });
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

    byId("rag-starters")?.addEventListener("click", event => {
      const chip = event.target.closest("[data-q]");
      if (!chip) return;
      const q = chip.dataset.q;
      const input = byId("rag-question");
      if (input) input.value = q;
      const placeInput = byId("rag-place-filter");
      if (placeInput) placeInput.value = "";
      ask(q, { placeName: "" });
    });

    byId("rag-form")?.addEventListener("submit", event => {
      event.preventDefault();
      const q = byId("rag-question")?.value || "";
      ask(q);
    });

    byId("rag-results")?.addEventListener("click", event => {
      const srcBtn = event.target.closest("[data-rag-source]");
      if (srcBtn) {
        dialog?.close();
        getApp()?.showSource(srcBtn.dataset.ragSource);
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
    init,
    onDataLoaded,
    open,
    ask
  };
})();
