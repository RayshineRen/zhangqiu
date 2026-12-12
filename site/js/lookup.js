"use strict";

window.ZhangqiuLookup = (() => {
  const pairs = "邨村 誌志 窰窑 舖铺 檯台 臺台 裡里 裏里 巖岩 峯峰 谿溪 隄堤 菴庵 滙汇 蹟迹 跡迹 攷考 厓崖 歷历 濟济 鄒邹 萊莱 蕪芜 莊庄 鎮镇 鄉乡 縣县 區区 廟庙 觀观 遺遗 橋桥 樓楼 閣阁 館馆 書书 學学 舊旧 軍军 譜谱 記记 傳传 錄录 續续 輯辑 龍龙 脈脉 繡绣 錦锦 遠远 離离 幾几 兩两 線线 請请 問问 聖圣 範范 雲云 詞词 開开 寶宝 劍剑 齡龄 蔥葱 築筑 嶺岭 溝沟 灣湾 窪洼 窯窑 鐵铁 鋪铺 關关 門门 裡里 裏里 麼么 稱称 設设 為为 鍛锻 殼壳 東东 陽阳 陰阴 華华 興兴 慶庆 寧宁 樂乐 長长 張张 趙赵 劉刘 陳陈 楊杨 黃黄 孫孙 馬马 羅罗 鄭郑 謝谢 韓韩 馮冯 蕭萧 鄧邓 許许 呂吕 蘇苏 盧卢 蔣蒋 賈贾 葉叶 閻阎 鍾钟 譚谭 陸陆 賀贺 顧顾 萬万 圖图 寫写 藝艺 產产 專专 題题 單单 號号 證证 處处 禮礼 齋斋 園园 場场 廠厂 驛驿 閘闸 壩坝 墳坟 塚冢 齊齐 澗涧 濼泺 輿舆";
  const forms = Object.fromEntries(pairs.split(" ").map(([old, current]) => [old, current]));
  const fold = text => String(text ?? "").normalize("NFKC").toLowerCase().replaceAll("章邱", "章丘")
    .replace(/[\u3400-\u9fff]/g, ch => forms[ch] || ch);
  const kinds = ["地名", "文章", "文保", "书目", "摘记", "影像"];

  function rank(items, terms) {
    const hits = [];
    for (const row of items) {
      let score = 0;
      for (const t of terms) {
        const [title, alias, detail] = row.fields;
        const points = title === t ? 100 : title.startsWith(t) ? 90 : alias.includes(t) ? 82 :
          title.includes(t) ? 56 : alias.some(v => v.includes(t)) ? 36 : detail.includes(t) ? 16 : 0;
        if (!points) { score = 0; break; }
        score += points;
      }
      if (score) hits.push({ item: row.item, score });
    }
    hits.sort((a,b) => b.score - a.score || kinds.indexOf(a.item.kind) - kinds.indexOf(b.item.kind) ||
      a.item.title.length - b.item.title.length);
    return hits.map(h => h.item);
  }

  function highlight(node, text, terms) {
    const value = fold(text), active = new Uint8Array(text.length);
    for (const term of terms) {
      for (let i = value.indexOf(term); i >= 0; i = value.indexOf(term, i + 1)) {
        active.fill(1, i, i + term.length);
      }
    }
    for (let i = 0; i < text.length;) {
      let end = i + 1;
      while (end < text.length && active[i] === active[end]) end++;
      const target = active[i] ? node.appendChild(document.createElement("mark")) : node;
      target.append(text.slice(i, end));
      i = end;
    }
  }

  function snippet(item, terms) {
    const text = item.keywords || "";
    const direct = [item.title, ...item.aliases, item.detail].map(fold);
    const indirect = terms.find(t => !direct.some(f => f.includes(t)));
    const index = indirect ? fold(text).indexOf(indirect) : -1;
    if (index === -1) return item.detail;
    const start = Math.max(0, index - 14);
    return (start ? "…" : "") + text.slice(start, start + 65) + (text.length > start + 65 ? "…" : "");
  }

  function init({ button, getItems, onChoose, onAsk }) {
    const dialog = document.createElement("dialog");
    dialog.id = "lookup-dialog";
    dialog.className = "detail-dialog";
    dialog.setAttribute("aria-labelledby", "lookup-title");
    dialog.innerHTML = `<button type="button" class="dialog-close" aria-label="关闭搜索">×</button>
      <h2 id="lookup-title">查找章丘</h2>
      <input type="search" id="lookup-input" placeholder="地名、人物、文物、书名…" maxlength="100" autocomplete="off"
        role="combobox" aria-label="全站查找" aria-autocomplete="list" aria-controls="lookup-list" aria-expanded="false">
      <div id="lookup-groups" role="group" aria-label="结果类别"></div>
      <p id="lookup-count" role="status"></p>
      <div id="lookup-list" role="listbox" aria-label="查找结果"></div>
      <div class="lookup-footer">
        <button type="button" id="lookup-more">展开更多</button>
        <button type="button" id="lookup-ask">带着问题去问章丘 ↗</button>
      </div>`;
    document.body.append(dialog);
    const find = sel => dialog.querySelector(sel);
    const input = find("input"), groups = find("#lookup-groups"), count = find("#lookup-count");
    const list = find("#lookup-list"), ask = find("#lookup-ask"), more = find("#lookup-more");
    let rows, matches, visible, terms, group, limit, current;
    function select(n, scroll = true) {
      list.children[current]?.setAttribute("aria-selected", "false");
      current = n;
      const selected = list.children[n];
      selected.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", selected.id);
      if (scroll) selected.scrollIntoView({ block: "nearest" });
    }
    function render() {
      groups.replaceChildren();
      for (const kind of ["全部", ...kinds]) {
        const n = kind === "全部" ? matches.length : matches.filter(r => kind === r.kind).length;
        if (!n) continue;
        const filter = document.createElement("button");
        filter.type = "button";
        filter.textContent = `${kind} ${n}`;
        filter.setAttribute("aria-pressed", String(kind === group));
        filter.onclick = () => { group = kind; limit = 10; render(); input.focus(); };
        groups.append(filter);
      }
      const lead = new Map();
      if (group === "全部") {
        for (const hit of matches) if (!lead.has(hit.kind)) lead.set(hit.kind, hit);
      }
      const scoped = group === "全部" ?
        [...lead.values(), ...matches.filter(hit => lead.get(hit.kind) !== hit)] :
        matches.filter(m => m.kind === group);
      visible = scoped.slice(0, limit);
      count.textContent = !terms.length ? "输入关键词，用空格组合多个词。也可以试试旧地名。" :
        matches.length ? `找到 ${scoped.length} 条，显示 ${visible.length} 条` : "暂时没有匹配的资料，可试试旧称或减少关键词。";
      list.replaceChildren();
      visible.forEach((item, i) => {
        const option = document.createElement("div");
        option.id = `lookup-option-${i}`;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        const type = document.createElement("span"), title = document.createElement("strong"), note = document.createElement("small");
        type.textContent = item.kind;
        highlight(title, item.title, terms);
        highlight(note, snippet(item, terms), terms);
        option.append(type, title, note);
        option.addEventListener("click", () => { dialog.close(); onChoose(item); });
        list.append(option);
      });
      list.scrollTop = 0;
      more.hidden = visible.length >= scoped.length;
      ask.hidden = !terms.length;
      input.removeAttribute("aria-activedescendant");
      input.setAttribute("aria-expanded", String(Boolean(visible.length)));
      if (visible.length) select(0, false);
    }
    function query() {
      terms = [...new Set(fold(input.value).trim().split(/\s+/).filter(Boolean))];
      matches = terms.length ? rank(rows, terms) : [];
      group = "全部";
      limit = 10;
      render();
    }
    function open() {
      if (button.disabled || document.querySelector("dialog[open]")) return;
      rows = getItems().map(item => ({ item, fields: [
        fold(item.title), item.aliases.map(fold), fold([item.detail,item.keywords].join(" "))
      ] }));
      input.value = "";
      query();
      dialog.showModal();
      input.focus();
    }
    button.addEventListener("click", open);
    document.addEventListener("keydown", e => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) {
        e.preventDefault();
        open();
      }
    });
    find(".dialog-close").onclick = () => dialog.close();
    dialog.addEventListener("click", e => {
      if (e.target !== dialog) return;
      const r = dialog.getBoundingClientRect();
      if (e.clientY < r.top || e.clientY > r.bottom || e.clientX < r.left || e.clientX > r.right) dialog.close();
    });
    dialog.addEventListener("close", () => { rows = matches = visible = []; list.replaceChildren(); });
    input.addEventListener("input", query);
    input.addEventListener("keydown", event => {
      if (event.isComposing || !visible.length) return;
      if (event.key === "Enter") { event.preventDefault(); list.children[current].click(); }
      if (["ArrowDown", "ArrowUp"].includes(event.key)) {
        event.preventDefault();
        select((current + (event.key === "ArrowDown" ? 1 : -1) + visible.length) % visible.length);
      }
    });
    more.onclick = () => { const next = visible.length; limit += 20; render(); input.focus(); select(next); };
    ask.onclick = () => { const q = input.value.trim(); dialog.close(); onAsk(q); };
  }

  return { init, fold };
})();
