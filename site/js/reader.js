(function () {
  'use strict';
  const IMG_RE = /^assets\/photos\/ZQ-IMG-\d{4,}\.webp$/;
  const CITE_PART = 'ZQ-S\\d{3}\\s*p\\.\\s*\\d{1,4}';
  const INLINE_RE = new RegExp(`[（(]\\s*(${CITE_PART}(?:\\s*[、，,;；]\\s*${CITE_PART})*)\\s*[）)]|(${CITE_PART})|\\x60([^\\x60]+)\\x60|\\*\\*([^*]+)\\*\\*|(ZQ-CL-\\d{3,4})(?!\\d)|(zq-wb-x?\\d+)(?!\\d)`, 'gi');
  const LORE_RE = /传说|神话|轶闻/;

  const el = (tag, cls, txt) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt !== undefined && txt !== null) n.textContent = String(txt);
    return n;
  };
  const fire = (fn, arg) => { if (typeof fn === 'function') fn(arg); };
  const normPg = (p) => String(p ?? '').trim().replace(/^pp?\.?\s*/i, '');
  const stripMd = (s) => s.replace(/`([^`]+)`|\*\*([^*]+)\*\*/g, '$1$2').trim();
  const jiazhu = (a, b, warn) => {
    const w = el('span', warn ? 'rd-jiazhu rd-jiazhu-warn' : 'rd-jiazhu');
    w.append(el('span', 'rd-jz-line', a), el('span', 'rd-jz-line', b));
    return w;
  };

  function makeCiteEngine(entry, opts) {
    const lookup = new Map();
    const rawList = Array.isArray(entry.citations) ? entry.citations : [];
    rawList.forEach((c) => {
      if (!c || !c.source_id || (c.physical_page ?? c.pdf_page) == null) return;
      const k = `${c.source_id}::${normPg(c.physical_page ?? c.pdf_page)}`;
      if (!lookup.has(k)) lookup.set(k, c);
    });
    const ordered = [];
    const nums = new Map();
    const assign = (c) => {
      if (!nums.has(c)) { ordered.push(c); nums.set(c, ordered.length); }
      return nums.get(c);
    };
    const describe = c => {
      const src = opts.sources.get(c.source_id);
      const name = src?.short_title || src?.title || c.source_id;
      const desc = `${name} · ${opts.pageLabel(src, c.physical_page ?? c.pdf_page)}`;
      return [desc, c.section, c.basis === "collation" ? "校勘旁证" : c.anchor_kind === "image" ? "图版待核" : ""].filter(Boolean).join(" · ");
    };
    const appendInline = (parent, text) => {
      const str = String(text || "");
      let last = 0;
      for (const m of str.matchAll(INLINE_RE)) {
        parent.append(str.slice(last, m.index));
        if (m[1] || m[2]) {
          const group = el("sup", "rd-sup");
          for (const part of (m[1] || m[2]).split(/[、，,;；]/)) {
            const [, sid, num] = /(ZQ-S\d{3})\s*p\.\s*(\d+)/i.exec(part);
            const hit = lookup.get(`${sid.toUpperCase()}::${Number(num)}`);
            if (hit) {
              const n = assign(hit);
              const btn = el("button", "rd-cite-btn", `[${n}]`);
              btn.type = "button";
              btn.title = describe(hit);
              btn.setAttribute("aria-label", `引文 ${n}，${btn.title}`);
              btn.addEventListener("click", () => opts.onCite(hit));
              group.append(btn);
            } else {
              const src = opts.sources.get(sid.toUpperCase());
              const pending = entry.local_review?.unlinked?.find(c =>
                c.source_id === sid.toUpperCase() && c.physical_page === Number(num));
              const label = `${sid} ${opts.pageLabel(src, Number(num))} · 待核`;
              const badge = el(pending ? "button" : "span", "rd-cite-miss", "〔出处待核〕");
              badge.title = label;
              badge.setAttribute("aria-label", label);
              if (pending) {
                badge.type = "button";
                badge.addEventListener("click", () => opts.onCite({ ...pending, basis: "unlinked" }));
              }
              group.append(badge);
            }
          }
          parent.append(group);
        } else if (m[5]) {
          const id = m[5].toUpperCase();
          if (opts.notes?.has(id) && entry.collation_ids?.includes(id)) {
            const button = el("button", "rd-cl", m[5]);
            button.type = "button";
            button.dataset.note = id;
            button.title = opts.notes.get(id).topic;
            parent.append(button);
          } else parent.append(m[5]);
        } else if (m[6]) {
          const id = m[6].toLowerCase();
          if (opts.hasHeritage && entry.tags?.includes("heritage:" + id)) {
            const link = el("a", "rd-cl", m[6]);
            link.href = "#map?place=heritage%3A" + encodeURIComponent(id);
            link.title = "在地图上看文保单位";
            parent.append(link);
          } else parent.append(m[6]);
        } else {
          const node = m[3] ? el("code", "rd-code") : el("strong", "rd-em");
          appendInline(node, m[3] || m[4]);
          parent.append(node);
        }
        last = m.index + m[0].length;
      }
      if (last < str.length) parent.append(str.slice(last));
    };
    const flushAll = () => { rawList.forEach((c) => { if (c && c.source_id) assign(c); }); };
    return { appendInline, ordered, describe, flushAll };
  }

  function buildFigure(item, isHero, onPhoto) {
    const { a, i } = item;
    const fig = el('figure', isHero ? 'rd-fig rd-fig-hero' : 'rd-fig');
    const btn = el('button', 'rd-fig-btn');
    btn.type = 'button';
    const alt = a.title || a.caption || '';
    btn.setAttribute('aria-label', alt ? `查看大图：${alt}` : '查看大图');
    const img = el('img', 'rd-img');
    img.src = a.path;
    img.alt = alt;
    img.decoding = 'async';
    if (!isHero) img.loading = 'lazy';
    if (Number(a.width) > 0) img.width = Number(a.width);
    if (Number(a.height) > 0) img.height = Number(a.height);
    btn.append(img);
    btn.addEventListener('click', () => fire(onPhoto, i));
    const cap = el('figcaption', 'rd-figcap');
    const txt = el('div', 'rd-fig-text');
    if (a.title) txt.append(el('strong', 'rd-fig-title', a.title));
    if (a.caption) txt.append(el('span', 'rd-fig-desc', a.caption));
    cap.append(txt);
    if (a.attribution && a.license) cap.append(jiazhu(a.attribution, a.license));
    else if (a.attribution || a.license) cap.append(el('span', 'rd-fig-cred', a.attribution || a.license));
    fig.append(btn, cap);
    return fig;
  }

  function render(root, entry, options) {
    if (!(root instanceof Element) || !entry) return;
    const opts = options || {};
    const verified = entry.status === 'published' && entry.verification_status === 'reviewed';
    const photos = (Array.isArray(opts.photos) ? opts.photos : [])
      .map((a, i) => ({ a, i })).filter((x) => x.a && IMG_RE.test(String(x.a.path || '')));
    const cites = makeCiteEngine(entry, opts);

    const summary = el('p', 'rd-summary');
    if (entry.summary) cites.appendInline(summary, entry.summary);
    const prose = el('div', 'rd-prose'), headings = [];
    let box = prose, list = null;
    String(entry.body || '').split(/\r?\n/).forEach((raw) => {
      const line = raw.trim();
      if (!line) { list = null; return; }
      const hm = /^(#{3,4})\s+(.+)$/.exec(line);
      if (hm) {
        list = null;
        const isSub = hm[1].length === 4, txt = hm[2].trim();
        if (!isSub) {
          const lore = LORE_RE.test(txt);
          box = el('section', lore ? 'rd-sec rd-sec-lore' : 'rd-sec');
          const h3 = el('h3', 'rd-h3');
          h3.tabIndex = -1;
          cites.appendInline(h3, txt);
          if (lore) h3.append(jiazhu('民间传说', '仅作掌故'));
          else if (/口述|回忆/.test(txt)) h3.append(jiazhu('口述回忆', '分源对读'));
          box.append(h3);
          prose.append(box);
          headings.push({ node: h3, label: stripMd(txt), sub: false });
        } else {
          const h4 = el('h4', 'rd-h4');
          h4.tabIndex = -1;
          cites.appendInline(h4, txt);
          box.append(h4);
          headings.push({ node: h4, label: stripMd(txt), sub: true });
        }
      } else if (/^-\s+/.test(line)) {
        if (!list) { list = el('ul', 'rd-list'); box.append(list); }
        const li = el('li', 'rd-li');
        cites.appendInline(li, line.replace(/^-\s+/, ''));
        list.append(li);
      } else {
        list = null;
        const p = el('p', 'rd-p');
        cites.appendInline(p, line);
        box.append(p);
      }
    });
    cites.flushAll();

    const wrap = el('div', 'rd-root');
    const bar = el('header', 'rd-toolbar'), leftG = el('div', 'rd-bar-group'), rightG = el('div', 'rd-bar-group');
    const mkAct = (lbl, fn, cls) => {
      const b = el('button', cls ? `rd-btn ${cls}` : 'rd-btn', lbl);
      b.type = 'button';
      b.addEventListener('click', () => fire(fn));
      return b;
    };
    leftG.append(mkAct('返回', opts.onBack), el('span', verified ? 'rd-badge-ok' : 'rd-badge-warn', verified ? '已核' : '待核'));
    let mobDet = null;
    const tocMap = new Map();
    const jump = (node) => {
      const noAnim = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      node.scrollIntoView({ behavior: noAnim ? 'auto' : 'smooth', block: 'start' });
      node.focus({ preventScroll: true });
      if (mobDet) mobDet.open = false;
    };
    if (headings.length) {
      mobDet = el('details', 'rd-mob-toc');
      mobDet.append(el('summary', 'rd-btn', '目录'));
      const mNav = el('nav', 'rd-mob-nav');
      mNav.setAttribute('aria-label', '章节跳转');
      headings.forEach((h) => {
        const mb = el('button', h.sub ? 'rd-toc-btn rd-toc-sub' : 'rd-toc-btn', h.label);
        mb.type = 'button';
        mb.addEventListener('click', () => jump(h.node));
        mNav.append(mb);
        tocMap.set(h.node, [mb]);
      });
      mobDet.append(mNav);
      rightG.append(mobDet);
    }
    const saveBtn = mkAct(opts.saved ? '已收藏' : '收藏', opts.onSave, opts.saved ? 'rd-is-saved' : '');
    saveBtn.setAttribute('aria-pressed', String(Boolean(opts.saved)));
    rightG.append(saveBtn, mkAct('分享', opts.onShare), mkAct('复制链接', opts.onCopy), mkAct('纠错', opts.onReport));
    bar.append(leftG, rightG);

    const layout = el('div', 'rd-layout'), sheet = el('article', 'rd-sheet'), col = el('div', 'rd-col');
    const sm = el('div', 'rd-shumei');
    sm.append(el('span', '', [entry.type, opts.recordLabel].filter(Boolean).join(' · ')),
      el('span', '', entry.time_label || '年代待考'));
    col.append(sm);
    const head = el('header', 'rd-head'), tRow = el('div', 'rd-title-row');
    tRow.append(el('h1', 'rd-title', entry.title || ''));
    head.append(tRow);
    if (!verified) head.append(el('div', 'rd-warn-bar', '本机试读稿，史实、引文和位置仍待复核。'));
    const places = (entry.places || []).filter(p => p?.name && p.coordinates);
    if (places.length) {
      const meta = el('div', 'rd-meta');
      meta.append(el('span', 'rd-place-intro', '在图上看'));
      places.forEach((pl) => {
        const pb = el('button', 'rd-place', pl.name);
        pb.type = 'button';
        pb.addEventListener('click', () => fire(opts.onPlace, pl));
        meta.append(pb);
      });
      head.append(meta);
    }
    if (entry.summary) head.append(summary);
    if (photos.length) head.append(buildFigure(photos[0], true, opts.onPhoto));
    col.append(head, prose);

    const unc = Array.isArray(entry.uncertainties) ? entry.uncertainties.filter(Boolean) : [];
    if (unc.length) {
      const uSec = el('section', 'rd-uncertain'), uHd = el('h2', 'rd-subhead', '不同说法与待核事项');
      const ul = el('ul', 'rd-list');
      unc.forEach((u) => ul.append(el('li', 'rd-li', u)));
      uSec.append(uHd, ul);
      col.append(uSec);
    }
    if (cites.ordered.length) {
      const fSec = el('details', 'rd-footnotes'), fList = el('ol', 'rd-fn-list');
      fSec.open = cites.ordered.length <= 5;
      cites.ordered.forEach((c, idx) => {
        const li = el('li', 'rd-fn-li'), fb = el('button', 'rd-fn-btn', `[${idx + 1}] ${cites.describe(c)}`);
        fb.type = 'button';
        fb.addEventListener('click', () => fire(opts.onCite, c));
        li.append(fb);
        fList.append(li);
      });
      fSec.append(el('summary', 'rd-subhead', '资料出处 · ' + cites.ordered.length + ' 处'), fList);
      col.append(fSec);
    }
    if (photos.length > 1) {
      const gSec = el('section', 'rd-gallery'), grid = el('div', 'rd-gal-grid');
      photos.slice(1).forEach((item) => grid.append(buildFigure(item, false, opts.onPhoto)));
      gSec.append(el('h2', 'rd-subhead', '相关图版'), grid);
      col.append(gSec);
    }
    sheet.append(col);
    layout.append(sheet);

    let currentHeading = null;
    function activate(target) {
      if (target === currentHeading) return;
      currentHeading = target;
      tocMap.forEach((btns, n) => btns.forEach(b => {
        b.classList.toggle('rd-is-active', n === target);
        if (n === target) b.setAttribute('aria-current', 'location'); else b.removeAttribute('aria-current');
      }));
    }
    if (headings.length) {
      const aside = el('aside', 'rd-aside'), nav = el('nav', 'rd-toc');
      nav.setAttribute('aria-label', '篇章目录');
      nav.append(el('div', 'rd-toc-title', '目录'));
      headings.forEach((h) => {
        const tb = el('button', h.sub ? 'rd-toc-btn rd-toc-sub' : 'rd-toc-btn', h.label);
        tb.type = 'button';
        tb.addEventListener('click', () => jump(h.node));
        nav.append(tb);
        tocMap.get(h.node).push(tb);
      });
      aside.append(nav);
      layout.append(aside);
      activate(headings[0].node);
    }
    wrap.append(bar, layout);
    root.replaceChildren(wrap);

    const blocks = [...prose.querySelectorAll('h3,h4,p,li')];
    if (blocks.length < 3) return null;
    const meter = el('div', 'rd-progress');
    meter.setAttribute('aria-hidden', 'true');
    bar.append(meter);
    const total = blocks.length;
    function update() {
      const line = bar.offsetHeight + 20;
      let lo = 0, hi = total;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (blocks[mid].getBoundingClientRect().top <= line) lo = mid + 1;
        else hi = mid;
      }
      const section = headings.findLast(h => h.node.getBoundingClientRect().top <= line) || headings[0];
      if (section) activate(section.node);
      const complete = prose.getBoundingClientRect().bottom <= line;
      const position = complete ? total : Math.max(0, lo - 1);
      meter.style.transform = `scaleX(${position / total})`;
      return { position, total };
    }
    function restore(mark) {
      if (mark?.total !== total || !Number.isInteger(mark.position) || mark.position < 1 || mark.position >= total) return false;
      const block = blocks[mark.position];
      block.tabIndex = -1;
      window.scrollBy({ top: block.getBoundingClientRect().top - bar.offsetHeight - 12, behavior: 'instant' });
      block.focus({ preventScroll: true });
      return true;
    }
    return { update, restore };
  }

  window.ZhangqiuReader = { render };
})();
