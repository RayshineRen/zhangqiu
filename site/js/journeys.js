(function () {
  "use strict";

  const labels = ["一", "二", "三", "四", "五"];
  const routes = [
    {
      id: "seats", title: "老县城在哪里？",
      intro: "从城子崖到明水，看城址与治所如何变换。",
      stops: [
        { key: "seat:zq-place-chengziya", name: "城子崖",
          question: "先找到遗址旁的河道。沿河往北看，东平陵故城在哪一岸？" },
        { key: "seat:zq-place-dongpingling", name: "东平陵故城",
          question: "把两座城址放在一起看。翻到秦汉，这一带又出现了哪些地名？" },
        { key: "seat:zq-place-xiuhui", name: "绣惠老县城",
          question: "找到绣江河，再找女郎山。山、河与老县城，谁在谁的哪一边？" },
        { key: "seat:zq-place-bucun", name: "埠村",
          question: "把年份调到 1950 年。此时标出的治所，和绣惠老县城相隔多远？" },
        { key: "seat:zq-place-mingshui", name: "明水",
          question: "回到今天，沿泉水找明水湖和双山。再缩小地图，回望刚走过的几座城。" }
      ]
    },
    {
      id: "springs", title: "从百脉泉出发",
      intro: "在明水的泉眼、河湾和湖泊之间，找一条读水的路。",
      stops: [
        { key: "water:zq-place-baimaiquan", name: "百脉泉",
          question: "以百脉泉为起点。把地图放大，试着找出墨泉和梅花泉。" },
        { key: "water:zq-place-moquan", name: "墨泉",
          question: "墨泉离哪一处泉眼更近？点开泉名，看看地方志怎样写它。" },
        { key: "water:zq-place-shuyuquan", name: "漱玉泉",
          question: "沿着泉名去翻书。哪些记述谈到泉本身，哪些又说起了人？" },
        { key: "water:zq-place-dongmawan", name: "东麻湾",
          question: "找到西麻湾。两处水湾之间，还有哪些叫得出名字的泉？" },
        { key: "water:zq-place-yanmingquan", name: "眼明泉",
          question: "从眼明泉回看百脉泉。哪一处更靠近绣江河？" }
      ]
    },
    {
      id: "wall", title: "沿山寻齐长城",
      intro: "顺着山脊的起伏，在长城线上寻找关口。",
      stops: [
        { key: "wall:zq-place-qichangcheng", name: "齐长城章丘段",
          question: "先看整条山脊。虚线只标出大致走向，不能用来辨认每一段墙体。" },
        { key: "wall:zq-place-sijieshou", name: "四界首",
          question: "沿线找到七星台和长城岭。这几个地名里，哪些让你想起了山势？" },
        { key: "wall:zq-place-jinyangguan", name: "锦阳关",
          question: "看看关口两侧的地形，再翻到下方书证。志书里如何描述这里的路？" },
        { key: "wall:zq-place-shimen", name: "石门",
          question: "从石门往两边看。相邻的关口有多远？用左下角的比例尺估一估。" },
        { key: "wall:zq-place-qingshiguan", name: "青石关",
          question: "缩小地图，找回起点四界首。两座关口之间，哪一段山势变化最大？" }
      ]
    },
    {
      id: "waters", title: "从河谷到黄河",
      intro: "从山前平原往北，沿途看河流、湖泊与村镇。",
      stops: [
        { key: "water:zq-place-xiuyuanhe", name: "绣源河",
          question: "沿着河道找一找。绣源河、西巴漏河这两个名字，在文献里怎么用？" },
        { key: "water:zq-place-xiujianghe", name: "绣江河",
          question: "从明水往北看，沿河能找到哪几处老城和村庄？" },
        { key: "water:zq-place-baiyunhu", name: "白云湖",
          question: "把白云湖和芽庄湖放在同一张图上。两处水面之间有哪些村镇？" },
        { key: "water:zq-place-huanghe", name: "黄河",
          question: "看一看黄河与小清河的走向，再回望南部山地。一路上的地势有何变化？" }
      ]
    }
  ];

  function render(container, { routeId, step, onNavigate }) {
    const esc = window.ZhangqiuApp.esc;
    const route = routes.find(r => r.id === routeId);
    const dot = '<span class="jw-dot" aria-hidden="true"></span>';
    function directory() {
      const count = routes.reduce((sum, r) => sum + r.stops.length, 0);
      return `<header class="jw-head">
        <div class="jw-bar"><span class="jw-seal">专题漫游</span><span class="jw-note">${routes.length} 条路线 · ${count} 站</span></div>
        <h3 class="jw-title">从哪里开始？</h3>
        <p class="jw-sub">选一条路线，逐站读图。地名下方可以查阅相关书证。</p>
      </header>
      <ul class="jw-track jw-dir">${routes.map((r, i) =>
        `<li class="jw-node"><button type="button" data-route="${esc(r.id)}" class="jw-dir-btn">
          ${dot}<span class="jw-dir-top"><span class="jw-idx">${labels[i]}</span>
          <span class="jw-dir-title">${esc(r.title)}</span><span class="jw-count">${r.stops.length} 站 ›</span></span>
          <span class="jw-dir-intro">${esc(r.intro)}</span>
          <span class="jw-trail">${r.stops.map(s => esc(s.name)).join(" — ")}</span>
        </button></li>`).join("")}</ul>`;
    }
    function itinerary() {
      const count = route.stops.length;
      return `<header class="jw-head">
        <div class="jw-bar"><span class="jw-note">第${labels[step - 1]}站 / 共${labels[count - 1]}站</span>
          <button type="button" data-route="" class="jw-exit">其他路线</button></div>
        <h3 class="jw-title">${esc(route.title)}</h3>
      </header>
      <ol class="jw-track jw-steps" aria-label="漫游站点">${route.stops.map((s, i) => {
        const active = i + 1 === step;
        return `<li class="jw-node${active ? " is-active" : i + 1 < step ? " is-done" : ""}">
          <button type="button" class="jw-stop-btn" data-step="${i + 1}" ${active ? 'aria-current="step"' : ""}>
            ${dot}<span class="jw-step-no">${String(i + 1).padStart(2, "0")}</span><span class="jw-stop-name">${esc(s.name)}</span>
          </button>
          ${active ? `<div class="jw-fold"><p class="jw-question">${esc(s.question)}</p></div>` : ""}
        </li>`;
      }).join("")}</ol>
      <nav class="jw-nav" aria-label="上下站切换">
        <button type="button" class="jw-nav-btn" data-step="${step - 1}" ${step === 1 ? "disabled" : ""}>← 上一站</button>
        ${step === count ? '<button type="button" class="jw-nav-btn is-next" data-route="">完成漫游</button>' :
          `<button type="button" class="jw-nav-btn is-next" data-step="${step + 1}">下一站 →</button>`}
      </nav>`;
    }

    container.innerHTML = `<section class="jw-root" aria-label="专题漫游">${route ? itinerary() : directory()}</section>`;
    container.onclick = event => {
      const button = event.target.closest("[data-route], [data-step]");
      if (button) onNavigate(button.dataset.route ?? route.id, Number(button.dataset.step || 1));
    };
    container.onkeydown = event => {
      if (!event.target.matches(".jw-stop-btn")) return;
      const delta = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[event.key];
      if (!delta) return;
      const buttons = [...container.querySelectorAll(".jw-stop-btn")];
      event.preventDefault();
      buttons[(buttons.indexOf(event.target) + delta + buttons.length) % buttons.length].focus();
    };
  }

  window.ZhangqiuJourneys = { routes, render };
})();
