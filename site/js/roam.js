"use strict";

(() => {
  const PUBLIC_MEDIA_RE = /^assets\/genie\/(?:videos|posters)\/[\w-]+\.(?:webm|mp4|jpg|webp)$/;
  const LOCAL_MEDIA_RE = /^local\/genie\/(?:videos|posters)\/[\w-]+\.(?:webm|mp4|jpg|webp)$/;
  const LOCAL_MANIFEST_URL = "local/genie/roam-clips.json";
  const DEFAULT_DISCLAIMER = "AI 历史意象预录片，仅供空间氛围与感性体验，非考古复原或信史实景。";
  const roamState = {
    loaded: false,
    clips: [],
    activeId: "",
    eraFilter: "all",
    disclaimer: DEFAULT_DISCLAIMER,
    studioCmd: "",
    studioUrl: ""
  };

  const byId = id => document.getElementById(id);

  function safeMediaPath(raw, localMode) {
    if (typeof raw !== "string") return "";
    const trimmed = raw.trim();
    return PUBLIC_MEDIA_RE.test(trimmed) || (localMode && LOCAL_MEDIA_RE.test(trimmed))
      ? trimmed
      : "";
  }

  function activePlaybackRate() {
    const btn = document.querySelector('[data-roam-rate][aria-pressed="true"]');
    return Number(btn?.dataset.roamRate) || 1;
  }

  function formatSec(sec) {
    const val = Math.max(0, Number(sec) || 0);
    const m = Math.floor(val / 60);
    const s = Math.round(val % 60);
    return m > 0 ? `${m}:${String(s).padStart(2, "0")}` : `${val.toFixed(1)}s`;
  }

  async function fetchManifest(localMode) {
    if (!localMode) return null;
    try {
      const res = await fetch(LOCAL_MANIFEST_URL, { cache: "no-store" });
      if (!res.ok) return null;
      const payload = await res.json();
      if (payload && Array.isArray(payload.clips)) {
        return payload;
      }
    } catch {
      // Manifest absent is expected when no clips have been recorded yet
    }
    return null;
  }

  function safeLoopbackUrl(raw) {
    if (typeof raw !== "string") return "";
    const trimmed = raw.trim();
    if (!trimmed) return "";
    try {
      const parsed = new URL(trimmed);
      if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return "";
      const host = parsed.hostname.toLowerCase();
      if (host !== "127.0.0.1" && host !== "localhost" && host !== "[::1]") return "";
      return parsed.href.replace(/\/$/, "");
    } catch {
      return "";
    }
  }

  function renderLocalHint(el, localMode) {
    if (!el) return;
    el.textContent = "";
    el.hidden = !localMode;
    if (!localMode) return;
    const studioCmd = roamState.studioCmd;
    const studioUrl = roamState.studioUrl;
    if (studioCmd || studioUrl) {
      el.append("本机开发模式：可");
      if (studioCmd) {
        el.append("启动 ");
        const cmd = document.createElement("code");
        cmd.textContent = studioCmd;
        el.append(cmd);
        if (studioUrl) {
          el.append("（");
          const url = document.createElement("code");
          url.textContent = studioUrl;
          el.append(url, "）");
        }
      } else {
        el.append("在 ");
        const url = document.createElement("code");
        url.textContent = studioUrl;
        el.append(url, " 打开本机录制工作台");
      }
      el.append("录制章丘场景并点「发布到 AI 章丘网站展窗」，随后点右上角「刷新片段清单」即可在此反复播放。");
      return;
    }
    el.append("本机开发模式：可启动本机录制工作台（详见本地配置文件）录制章丘场景并点「发布到 AI 章丘网站展窗」，随后点右上角「刷新片段清单」即可在此反复播放。");
  }

  function selectClip(clipId, updateUrl = false) {
    const app = window.ZhangqiuApp;
    const localMode = Boolean(app?.localMode);
    const clip = roamState.clips.find(c => c.clip_id === clipId) || roamState.clips[0];
    if (!clip) return;
    roamState.activeId = clip.clip_id;

    const video = byId("roam-player");
    const videoSrc = safeMediaPath(clip.video_src, localMode);
    const posterSrc = safeMediaPath(clip.poster_src, localMode);
    if (video && videoSrc) {
      if (video.getAttribute("src") !== videoSrc) {
        video.src = videoSrc;
        video.playbackRate = activePlaybackRate();
      }
      if (posterSrc) video.poster = posterSrc; else video.removeAttribute("poster");
      video.loop = Boolean(byId("roam-loop-check")?.checked);
    }

    byId("roam-active-era").textContent = `${clip.era_label || "章丘"} · ${clip.place_name || "历史意象"}`;
    byId("roam-active-title").textContent = clip.title || "章丘历史意象漫游";
    byId("roam-active-summary").textContent = clip.summary || clip.subtitle || "本段为预先录制的 AI 历史意象漫游片段，可反复免费回放。";
    byId("roam-active-meta").textContent = `时长 ${formatSec(clip.duration_sec)} · 预录静态视频（0 API 费用）`;

    const markerWrap = byId("roam-markers-wrap");
    const markerList = byId("roam-marker-list");
    const markers = Array.isArray(clip.steering_markers) ? clip.steering_markers : [];
    markerList.innerHTML = "";
    markerWrap.hidden = markers.length === 0;
    markers.forEach(item => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "roam-marker-btn";
      btn.textContent = `${formatSec(item.at_sec)} · ${item.label}`;
      btn.addEventListener("click", () => {
        if (!video) return;
        video.currentTime = Math.max(0, Number(item.at_sec) || 0);
        void video.play().catch(() => {});
      });
      markerList.appendChild(btn);
    });

    const mapLink = byId("roam-map-link");
    if (mapLink) {
      if (clip.place_id) {
        mapLink.hidden = false;
        mapLink.href = `#map?place=${encodeURIComponent(clip.place_id)}`;
      } else {
        mapLink.hidden = true;
      }
    }

    const askBtn = byId("roam-ask-btn");
    if (askBtn) {
      askBtn.dataset.roamPlace = clip.place_name || "";
      askBtn.dataset.roamEra = clip.era_id || "";
    }

    document.querySelectorAll(".roam-card").forEach(card => {
      card.classList.toggle("active", card.dataset.clipId === clip.clip_id);
    });

    if (updateUrl && app?.updateHash) {
      app.updateHash("roam", { clip: clip.clip_id }, true);
    }
  }

  function renderGrid() {
    const app = window.ZhangqiuApp;
    const localMode = Boolean(app?.localMode);
    const esc = app ? app.esc : (v => String(v ?? ""));
    const grid = byId("roam-grid");
    const filtered = roamState.eraFilter === "all"
      ? roamState.clips
      : roamState.clips.filter(c => c.era_id === roamState.eraFilter);

    grid.innerHTML = "";
    filtered.forEach(clip => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `roam-card${clip.clip_id === roamState.activeId ? " active" : ""}`;
      btn.dataset.clipId = clip.clip_id;
      const posterSrc = safeMediaPath(clip.poster_src, localMode);
      btn.innerHTML = `
        <div class="roam-card-thumb">
          ${posterSrc ? `<img src="${esc(posterSrc)}" alt="${esc(clip.title)}" loading="lazy">` : ""}
          <span class="roam-card-duration">${esc(formatSec(clip.duration_sec))}</span>
        </div>
        <div class="roam-card-body">
          <strong>${esc(clip.title)}</strong>
          <small>${esc(clip.era_label || "")} · ${esc(clip.place_name || "章丘")}</small>
        </div>
      `;
      btn.addEventListener("click", () => {
        selectClip(clip.clip_id, true);
        const video = byId("roam-player");
        if (video) void video.play().catch(() => {});
      });
      grid.appendChild(btn);
    });
  }

  function renderEraFilters() {
    const host = byId("roam-era-filters");
    if (!host) return;
    const seen = new Map();
    roamState.clips.forEach(clip => {
      if (clip.era_id && !seen.has(clip.era_id)) {
        seen.set(clip.era_id, clip.era_label || clip.era_id);
      }
    });
    host.innerHTML = "";
    if (seen.size <= 1) {
      roamState.eraFilter = "all";
      host.hidden = true;
      return;
    }
    if (roamState.eraFilter !== "all" && !seen.has(roamState.eraFilter)) {
      roamState.eraFilter = "all";
    }
    host.hidden = false;
    const items = [["all", "全部片段"], ...seen.entries()];
    items.forEach(([id, label]) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = label;
      btn.setAttribute("aria-pressed", String(roamState.eraFilter === id));
      btn.addEventListener("click", () => {
        roamState.eraFilter = id;
        renderEraFilters();
        renderGrid();
      });
      host.appendChild(btn);
    });
  }

  function bindControls() {
    const video = byId("roam-player");
    if (video) {
      video.addEventListener("loadedmetadata", () => {
        video.playbackRate = activePlaybackRate();
      });
    }
    const loopCheck = byId("roam-loop-check");
    if (loopCheck && video) {
      loopCheck.addEventListener("change", () => {
        video.loop = loopCheck.checked;
      });
    }
    document.querySelectorAll("[data-roam-rate]").forEach(btn => {
      btn.addEventListener("click", () => {
        const rate = Number(btn.dataset.roamRate) || 1;
        if (video) video.playbackRate = rate;
        document.querySelectorAll("[data-roam-rate]").forEach(other => {
          other.setAttribute("aria-pressed", String(other === btn));
        });
      });
    });
    const askBtn = byId("roam-ask-btn");
    if (askBtn) {
      askBtn.addEventListener("click", () => {
        const place = askBtn.dataset.roamPlace || "";
        const eraId = askBtn.dataset.roamEra || "";
        window.ZhangqiuRagAssistant?.open({
          question: place ? `${place}在章丘地方文献中有哪些记载？` : "",
          placeName: place,
          eraId
        });
      });
    }
    const refreshBtn = byId("roam-refresh-btn");
    if (refreshBtn) {
      refreshBtn.addEventListener("click", () => {
        roamState.loaded = false;
        void render(new URLSearchParams());
      });
    }
  }

  async function render(params) {
    const app = window.ZhangqiuApp;
    const localMode = Boolean(app?.localMode);
    if (!roamState.loaded) {
      const payload = await fetchManifest(localMode);
      roamState.clips = (payload?.clips || []).filter(c => safeMediaPath(c.video_src, localMode));
      roamState.disclaimer = (typeof payload?.disclaimer === "string" && payload.disclaimer.trim())
        ? payload.disclaimer.trim()
        : DEFAULT_DISCLAIMER;
      roamState.studioCmd = typeof payload?.studio_cmd === "string" ? payload.studio_cmd.trim() : "";
      roamState.studioUrl = safeLoopbackUrl(payload?.studio_url);
      if (!roamState.clips.length || !roamState.clips.some(c => c.clip_id === roamState.activeId)) {
        roamState.activeId = "";
      }
      roamState.loaded = true;
    }

    byId("roam-disclaimer-text").textContent = roamState.disclaimer;
    const stageShell = byId("roam-stage-shell");
    const listWrap = byId("roam-library-wrap");
    const emptyBox = byId("roam-empty");
    const emptyDesc = byId("roam-empty-desc");
    const refreshBtn = byId("roam-refresh-btn");
    if (refreshBtn) refreshBtn.hidden = !localMode;
    if (emptyDesc) {
      emptyDesc.textContent = localMode
        ? "为避免公开访客反复触发按秒计费的世界模型，本页仅播放预先录制并筛选后的静态穿越片段（上线后反复观看零费用）。"
        : "本页为本机实验性预录片段展窗，仅播放预先录制并筛选后的静态视频，公开版暂不开放。";
    }
    renderLocalHint(byId("roam-local-hint"), localMode);

    if (!roamState.clips.length) {
      pause();
      const video = byId("roam-player");
      if (video) {
        if (video.hasAttribute("src")) {
          video.removeAttribute("src");
          video.load();
        }
        video.removeAttribute("poster");
      }
      roamState.activeId = "";
      roamState.eraFilter = "all";
      stageShell.hidden = true;
      listWrap.hidden = true;
      emptyBox.hidden = false;
      return;
    }

    stageShell.hidden = false;
    listWrap.hidden = false;
    emptyBox.hidden = true;

    const requestedParam = params?.get("clip") || "";
    const requested = requestedParam || roamState.activeId || roamState.clips[0].clip_id;
    const invalidRequested = Boolean(requestedParam && !roamState.clips.some(c => c.clip_id === requestedParam));
    renderEraFilters();
    renderGrid();
    selectClip(requested, invalidRequested);
  }

  function pause() {
    const video = byId("roam-player");
    if (video && !video.paused) video.pause();
  }

  window.ZhangqiuRoam = {
    init: bindControls,
    render,
    pause
  };
})();
