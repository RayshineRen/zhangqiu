"use strict";

window.ZhangqiuRuler = (() => {
  const fold = value => window.ZhangqiuLookup.fold(value).replace(/\s/g, "");
  const html = value => window.ZhangqiuApp.esc(value);

  function distanceKm(a, b) {
    const rad = Math.PI / 180;
    const [lon, lat] = a.coordinates, [east, north] = b.coordinates;
    const h = Math.sin((north - lat) * rad / 2) ** 2 +
      Math.cos(lat * rad) * Math.cos(north * rad) * Math.sin((east - lon) * rad / 2) ** 2;
    return 12742.0176 * Math.asin(Math.sqrt(Math.min(1, h)));
  }

  function label(km) {
    if (km < .1) return "不足 100 米";
    if (km < .95) return `约 ${Math.round(km * 10) * 100} 米`;
    return `约 ${km < 10 ? Math.round(km * 10) / 10 : Math.round(km)} 公里`;
  }

  function pair(a, b) {
    if (!a || !b || a.place_id === b.place_id) return null;
    const km = distanceKm(a, b);
    if (km === 0) return null;
    return { from: a, to: b, km, label: label(km) };
  }

  function question(text, points) {
    if (!text || text.length > 96) return null;
    const query = fold(text).replace(/^(?:请问|想问一下|查一下)?从?/, "").replace(/[呢吗啊呀?？。]+$/, "");
    const suffix = /(?:两地)?(?:之间)?的?(?:相距|相隔)?(?:直线)?(?:距离)?(?:大约|大概|约)?(?:是|有)?(?:多远|多少公里|多少千米|几公里|几千米|多少米|多少)$|(?:之间)?的?直线距离$/;
    if (!suffix.test(query) || !/距离|相距|相隔|多远|公里|千米|多少米/.test(query)) return null;
    const names = query.replace(suffix, "");
    const matches = name => points.filter(point => point.terms.includes(name));
    const solutions = [];
    for (const m of names.matchAll(/距离|相距|到|至|距|离|与|和|跟/g)) {
      const a = matches(names.slice(0, m.index)), b = matches(names.slice(m.index + m[0].length));
      if (a.length && b.length && (a.length > 1 || b.length > 1)) return null;
      const hit = pair(a[0], b[0]);
      if (hit) solutions.push(hit);
    }
    return solutions.length === 1 ? solutions[0] : null;
  }

  function directory(places, features, precision) {
    const records = new Map(), byKey = new Map();
    function add(key, point) {
      if (!window.ZhangqiuApp.isMapPlace(point) || point.place_id.startsWith("shape-") ||
          ["river", "great_wall", "migration"].includes(point.category)) return;
      const name = point.name.replace(/（.*$/, "").trim();
      const terms = [name, point.name, point.short_name, ...(point.aliases || [])].filter(Boolean).map(fold);
      const item = { key, name, terms, place_id: point.place_id, coordinates: point.coordinates,
        accuracy: precision[point.precision] || "参考位置", verified: point.verified, isDraft: point.isDraft };
      const existing = records.get(item.place_id);
      if (!existing) records.set(item.place_id, item);
      else existing.terms = [...new Set([...existing.terms, ...terms])];
      byKey.set(key, item);
    }
    // Preserve the selected layer at the origin. Collapse duplicate IDs in the destination list.
    places.forEach((point, key) => add(key, point));
    features.forEach((point, key) => { if (key.includes(":")) add(key, point); });
    return { points: [...records.values()], get: k => byKey.get(k) || records.get(k) };
  }

  function summary(hit) {
    const describe = p => `${html(p.accuracy)}${p.verified ? " · 已核" : p.isDraft ? " · 待核" : " · 底图示意"}`;
    return `<div class="measure-summary">
      <strong>两点直线距离${hit.label}</strong>
      <p>甲　${html(hit.from.name)} <small>${describe(hit.from)}</small></p>
      <p>乙　${html(hit.to.name)} <small>${describe(hit.to)}</small></p>
      <small>按图上参考点估算。实际道路里程及古道走向须另查。</small></div>`;
  }

  function createPicker(container, origin, points, hit, select) {
    if (!origin) return;
    const choices = points.map(p => pair(origin, p)).filter(Boolean).sort((a, b) => a.km - b.km);
    if (!choices.length) return;
    container.innerHTML = `${hit ? summary(hit) : ""}
      <div class="measure-actions"><button type="button" data-picker aria-expanded="false" aria-controls="measure-options">
        ${hit ? "换个终点" : "量一量两地距离"} ↓</button>
        ${hit ? '<button type="button" data-swap>互换两地</button><button type="button" data-clear>清除</button>' : ""}
      </div><div id="measure-options" hidden><input type="search" id="measure-search" maxlength="50"
        aria-label="搜索终点地名或别名" placeholder="搜索终点，留空看附近" autocomplete="off">
        <div class="measure-list" aria-label="可选地点"></div></div>`;
    const trigger = container.querySelector("[data-picker]"), box = trigger.parentElement.nextElementSibling;
    const input = box.querySelector("input"), list = box.querySelector(".measure-list");
    function render() {
      const q = fold(input.value);
      const results = q ? choices.filter(({ to }) => to.terms.some(s => s.includes(q)))
        .sort((a, b) => Number(b.to.terms.includes(q)) - Number(a.to.terms.includes(q))) : choices;
      list.innerHTML = results.slice(0, 7).map(({ to, label }) =>
        `<button type="button" data-destination="${html(to.key)}"><span>${html(to.name)}
        <small>${html(to.accuracy)}</small></span><span>${label}</span></button>`
      ).join("") || "<p>没找到终点。试试其他地名，或切回全时段。</p>";
    }
    trigger.onclick = () => {
      box.hidden = !box.hidden;
      trigger.setAttribute("aria-expanded", String(!box.hidden));
      if (!box.hidden) { render(); input.focus(); }
    };
    input.oninput = render;
    box.onkeydown = e => {
      if (e.isComposing) return;
      const btn = e.target.closest("[data-destination]");
      if (e.key === "Escape") { trigger.click(); trigger.focus(); }
      else if (e.key === "ArrowDown") { e.preventDefault(); (btn ? btn.nextElementSibling : list.querySelector("button"))?.focus(); }
      else if (e.key === "ArrowUp") { e.preventDefault(); (btn?.previousElementSibling || input).focus(); }
      else if (e.key === "Enter" && e.target === input) { e.preventDefault(); list.querySelector("button")?.click(); }
    };
    list.onclick = e => {
      const key = e.target.closest("[data-destination]")?.dataset.destination;
      if (key) select(origin.key, key);
    };
    if (hit) {
      container.querySelector("[data-clear]").onclick = () => select(origin.key);
      container.querySelector("[data-swap]").onclick = () => select(hit.to.key, origin.key);
    }
  }

  return { directory, question, pair, summary, createPicker };
})();
