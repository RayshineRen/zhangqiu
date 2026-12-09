"use strict";

(function () {
  const SVG_NS = "http://www.w3.org/2000/svg";
  const VIEW_W = 820;
  const VIEW_H = 1000;
  const PAD_X = 48;
  const PAD_Y = 44;
  const REF_LAT_DEG = 36.72;
  const COS_LAT = Math.cos((REF_LAT_DEG * Math.PI) / 180);
  const KM_PER_DEG_LAT = 111.32;
  const MAX_SCALE = 24;

  const PRECISION_LABELS = {
    exact_site: "精确遗址/点位",
    village_center: "村落中心定位",
    township_center: "镇街驻地中心",
    approximate_area: "区域概略定位"
  };

  const CATEGORY_LABELS = {
    township: "现行镇街",
    historic_town: "历史古镇/旧治",
    ancient_seat: "历代治所",
    archaeological_site: "考古遗址",
    heritage: "文物古迹",
    heritage_site: "文物古迹",
    village: "历史村落",
    historic_village: "历史古村",
    fortification: "古长城遗存",
    spring: "泉群名泉",
    water: "河湖水系",
    river: "河流水系",
    lake: "湖泊湿地",
    mountain: "山岳地标",
    great_wall: "古齐长城",
    pass: "齐长城关隘",
    landmark: "地方地标"
  };

  const HERITAGE_LEVEL_STYLES = {
    "国家级": { color: "#a8321f", size: 9.25, rank: 0, national: true },
    "省级": { color: "#c8642a", size: 6.4, rank: 1 },
    "市级": { color: "#b8902c", size: 5.5, rank: 2 },
    "区级": { color: "#6c7f8c", size: 4.6, rank: 3 },
    "已消失": { color: "#7f867b", size: 4.4, rank: 4, vanished: true }
  };

  const DEFAULT_BOUNDS = { minLon: 117.13, maxLon: 117.77, minLat: 36.34, maxLat: 37.22 };

  const mapState = {
    initialized: false,
    layersLoaded: false,
    layers: {
      townships: null,
      seats: null,
      water: null,
      greatwall: null
    },
    layerVisibility: {
      townships: true,
      hillshade: true,
      historic: false,
      water: true,
      greatwall: true,
      seats: true,
      heritage: false,
      places: true
    },
    hillshadeMeta: null,
    historicMaps: [],
    activeHistoricMapId: null,
    historicOpacity: 0.6,
    heritage: null,
    heritageShow: { district: false, vanished: false },
    heritageGroups: new Map(),
    bounds: { ...DEFAULT_BOUNDS },
    proj: { minLon: 117.13, maxLat: 37.22, scalePxPerDegLat: 700, offsetX: 48, offsetY: 44 },
    viewport: { scale: 1, tx: 0, ty: 0 },
    eraMode: "all", // "all" | "era" | "year"
    activeEraId: "all",
    activeYear: 2026,
    focusMode: "all", // "all" | "focal"
    selectedKey: null, // place_id or feature key
    selectedFeature: null,
    aggregatedPlaces: new Map(), // place_id -> place record + matched entries
    featureLookup: new Map(), // place_id -> GeoJSON feature info (townships/seats/springs/passes)
    playTimer: null,
    pointers: new Map(),
    dragOrigin: null,
    pinchStart: null,
    didDrag: false,
    downFeatureKey: null,
    lastClusterBucket: null,
    pendingRouteParams: null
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

  function getEras() {
    return getApp()?.state?.eras || [];
  }

  function formatHistYear(year) {
    if (!Number.isFinite(year) || year === 0) return "年代待考";
    return year < 0 ? `公元前 ${Math.abs(year)} 年` : `公元 ${year} 年`;
  }

  function formatYearRange(start, end) {
    if (!Number.isFinite(start) && !Number.isFinite(end)) return "全时段";
    const s = Number.isFinite(start) ? start : end;
    const e = Number.isFinite(end) ? end : start;
    if (s === e) return formatHistYear(s);
    const sStr = s < 0 ? `前${Math.abs(s)}` : `${s}`;
    const eStr = e < 0 ? `前${Math.abs(e)}` : `${e}`;
    return `${s < 0 ? "公元" : "公元 "}${sStr}—${eStr}年`;
  }

  function yearCountNoZero(start, end) {
    if (start < 0 && end > 0) return Math.abs(start) + end;
    return Math.max(1, end - start + 1);
  }

  function addYearsNoZero(start, offset) {
    let y = start + offset;
    if (start < 0 && y >= 0) y += 1;
    if (y === 0) y = 1;
    return y;
  }

  function sliderToYear(sliderVal) {
    const eras = getEras();
    if (!eras.length) {
      const ratio = Math.max(0, Math.min(1, sliderVal / 1000));
      const total = yearCountNoZero(-6500, 2026);
      return addYearsNoZero(-6500, Math.round(ratio * (total - 1)));
    }
    const clamped = Math.max(0, Math.min(1000, Number(sliderVal) || 0));
    const segSize = 1000 / eras.length;
    const idx = Math.min(eras.length - 1, Math.floor(clamped / segSize));
    const era = eras[idx];
    const first = Math.ceil(idx * segSize);
    const last = idx === eras.length - 1 ? 1000 : Math.ceil((idx + 1) * segSize) - 1;
    const localRatio = (clamped - first) / Math.max(1, last - first);
    const count = yearCountNoZero(era.start_year, era.end_year);
    const offset = Math.round(localRatio * (count - 1));
    const y = addYearsNoZero(era.start_year, offset);
    return y === 0 ? 1 : y;
  }

  function yearToSlider(year) {
    const eras = getEras();
    const safeYear = year === 0 ? 1 : year;
    if (!eras.length) return 1000;
    const segSize = 1000 / eras.length;
    let idx = eras.findIndex(e => safeYear >= e.start_year && safeYear <= e.end_year);
    if (idx < 0) {
      idx = safeYear < eras[0].start_year ? 0 : eras.length - 1;
    }
    const era = eras[idx];
    const count = yearCountNoZero(era.start_year, era.end_year);
    let offset = 0;
    if (safeYear <= era.start_year) {
      offset = 0;
    } else if (safeYear >= era.end_year) {
      offset = count - 1;
    } else {
      offset = yearCountNoZero(era.start_year, safeYear) - 1;
    }
    const ratio = count > 1 ? offset / (count - 1) : 0.5;
    const first = Math.ceil(idx * segSize);
    const last = idx === eras.length - 1 ? 1000 : Math.ceil((idx + 1) * segSize) - 1;
    return first + Math.round(ratio * (last - first));
  }

  function eraForYear(year) {
    const eras = getEras();
    if (!eras.length) return null;
    const safeYear = year === 0 ? 1 : year;
    return eras.find(e => safeYear >= e.start_year && safeYear <= e.end_year) || eras[eras.length - 1];
  }

  function currentEraObj() {
    const eras = getEras();
    if (mapState.eraMode === "all") return null;
    if (mapState.eraMode === "year") return eraForYear(mapState.activeYear);
    return eras.find(e => e.era_id === mapState.activeEraId) || null;
  }

  function svgEl(tag, attrs = {}) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v !== undefined && v !== null) el.setAttribute(k, String(v));
    }
    if (attrs["data-feature-key"]) {
      el.setAttribute("tabindex", "0");
      el.setAttribute("role", "button");
      el.setAttribute("aria-label", attrs["data-tip-title"]);
    }
    return el;
  }

  function computeProjection() {
    let minLon = Infinity;
    let maxLon = -Infinity;
    let minLat = Infinity;
    let maxLat = -Infinity;

    function visitCoords(coords) {
      if (!Array.isArray(coords)) return;
      if (typeof coords[0] === "number" && typeof coords[1] === "number") {
        if (coords[0] >= 116.5 && coords[0] <= 118.5 && coords[1] >= 35.8 && coords[1] <= 37.8) {
          minLon = Math.min(minLon, coords[0]);
          maxLon = Math.max(maxLon, coords[0]);
          minLat = Math.min(minLat, coords[1]);
          maxLat = Math.max(maxLat, coords[1]);
        }
        return;
      }
      coords.forEach(visitCoords);
    }

    Object.values(mapState.layers).forEach(fc => {
      if (!fc || !Array.isArray(fc.features)) return;
      fc.features.forEach(f => {
        if (f?.geometry?.coordinates) visitCoords(f.geometry.coordinates);
      });
    });

    if (!Number.isFinite(minLon) || maxLon - minLon < 0.05) {
      ({ minLon, maxLon, minLat, maxLat } = DEFAULT_BOUNDS);
    } else {
      const lonPad = (maxLon - minLon) * 0.05;
      const latPad = (maxLat - minLat) * 0.05;
      minLon -= lonPad;
      maxLon += lonPad;
      minLat -= latPad;
      maxLat += latPad;
    }

    mapState.bounds = { minLon, maxLon, minLat, maxLat };
    const spanXDeg = (maxLon - minLon) * COS_LAT;
    const spanYDeg = maxLat - minLat;
    const usableW = VIEW_W - PAD_X * 2;
    const usableH = VIEW_H - PAD_Y * 2;
    const scalePxPerDegLat = Math.min(usableW / spanXDeg, usableH / spanYDeg);
    const drawnW = spanXDeg * scalePxPerDegLat;
    const drawnH = spanYDeg * scalePxPerDegLat;
    mapState.proj = {
      minLon,
      maxLat,
      scalePxPerDegLat,
      offsetX: (VIEW_W - drawnW) / 2,
      offsetY: (VIEW_H - drawnH) / 2
    };
  }

  function project(lon, lat) {
    const p = mapState.proj;
    const x = p.offsetX + (lon - p.minLon) * COS_LAT * p.scalePxPerDegLat;
    const y = p.offsetY + (p.maxLat - lat) * p.scalePxPerDegLat;
    return [x, y];
  }

  function unproject(x, y) {
    const p = mapState.proj;
    const lon = p.minLon + (x - p.offsetX) / (COS_LAT * p.scalePxPerDegLat);
    const lat = p.maxLat - (y - p.offsetY) / p.scalePxPerDegLat;
    return [lon, lat];
  }

  function ringToPath(ring) {
    if (!Array.isArray(ring) || !ring.length) return "";
    return ring
      .map((pt, idx) => {
        const [x, y] = project(pt[0], pt[1]);
        return `${idx === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`;
      })
      .join(" ");
  }

  function geometryToPath(geom) {
    if (!geom) return "";
    if (geom.type === "Polygon") {
      return (geom.coordinates || []).map(r => `${ringToPath(r)} Z`).join(" ");
    }
    if (geom.type === "MultiPolygon") {
      return (geom.coordinates || [])
        .map(poly => poly.map(r => `${ringToPath(r)} Z`).join(" "))
        .join(" ");
    }
    if (geom.type === "LineString") {
      return ringToPath(geom.coordinates || []);
    }
    if (geom.type === "MultiLineString") {
      return (geom.coordinates || []).map(line => ringToPath(line)).join(" ");
    }
    return "";
  }

  function geometryCenter(geom, fallbackCenter) {
    if (fallbackCenter) {
      return fallbackCenter;
    }
    if (geom.type === "Point") return geom.coordinates;
    const pts = [];
    function collect(c) {
      if (!Array.isArray(c)) return;
      if (typeof c[0] === "number" && typeof c[1] === "number") pts.push(c);
      else c.forEach(collect);
    }
    collect(geom.coordinates);
    const sum = pts.reduce((acc, p) => [acc[0] + p[0], acc[1] + p[1]], [0, 0]);
    return [sum[0] / pts.length, sum[1] / pts.length];
  }

  function getClusterBucket(scale) {
    if (scale < 1.35) return "z0";
    if (scale < 2.1) return "z1";
    if (scale < 3.2) return "z2";
    if (scale < 5.0) return "sp1";
    return "sp2";
  }

  function cullOverlappingLabels() {
    const vp = byId("map-viewport");
    const svg = byId("spacetime-svg");
    if (!vp || !svg) return;
    const scale = mapState.viewport.scale;
    const renderedPinIds = new Set();
    if (mapState.layerVisibility.places) {
      vp.querySelectorAll("#layer-places .pin-marker").forEach(el => {
        const fk = el.dataset.featureKey;
        if (fk) renderedPinIds.add(fk);
      });
    }

    const candidates = [];
    const registerLabel = (el, priority, isDuplicate) => {
      if (!el) return;
      if (isDuplicate) {
        el.style.display = "none";
        return;
      }
      const isMinor = el.dataset.minor === "1";
      const isWater = el.classList.contains("water-label");
      if (isMinor && scale < (isWater ? 1.45 : 1.85)) {
        el.style.display = "none";
        return;
      }
      el.style.display = "";
      candidates.push({ el, priority });
    };

    if (mapState.layerVisibility.places) {
      vp.querySelectorAll("#layer-places .pin-marker").forEach(grp => {
        const lbl = grp.querySelector(".pin-name-label");
        if (!lbl) return;
        const isSelected = grp.classList.contains("pin-selected");
        const cnt = Number(grp.dataset.entryCount || "1");
        registerLabel(lbl, isSelected ? 10000 : 100 + cnt, false);
      });
    }
    if (mapState.layerVisibility.seats) {
      vp.querySelectorAll("#layer-seats .seat-marker").forEach(grp => {
        const lbl = grp.querySelector(".seat-label");
        if (!lbl) return;
        const pid = grp.dataset.placeId || "";
        const isSelected = grp.dataset.featureKey === mapState.selectedKey;
        const isDup = !isSelected && Boolean(pid && renderedPinIds.has(pid));
        const isActive = grp.classList.contains("is-active");
        registerLabel(lbl, isSelected ? 9500 : isActive ? 80 : 45, isDup);
      });
    }
    if (mapState.layerVisibility.greatwall) {
      vp.querySelectorAll("#layer-greatwall .wall-pass").forEach(grp => {
        const lbl = grp.querySelector(".pin-name-label");
        if (!lbl) return;
        const pid = grp.dataset.placeId || "";
        const isSelected = grp.dataset.featureKey === mapState.selectedKey;
        const isDup = !isSelected && Boolean(pid && renderedPinIds.has(pid));
        registerLabel(lbl, isSelected ? 9200 : 40, isDup);
      });
    }
    if (mapState.layerVisibility.water) {
      vp.querySelectorAll("#layer-water .water-label").forEach(lbl => {
        const host = lbl.closest("[data-place-id]") || lbl;
        const pid = host.dataset.placeId || "";
        const featureHost = lbl.closest("[data-feature-key]");
        const isSelected = featureHost && featureHost.dataset.featureKey === mapState.selectedKey;
        const isDup = !isSelected && Boolean(pid && renderedPinIds.has(pid));
        registerLabel(lbl, isSelected ? 9100 : 30, isDup);
      });
    }

    const svgRect = svg.getBoundingClientRect();
    if (!svgRect || svgRect.width < 10 || svgRect.height < 10) return;

    candidates.sort((a, b) => b.priority - a.priority);
    const accepted = [];
    const pad = 2;
    candidates.forEach(item => {
      const r = item.el.getBoundingClientRect();
      if (!r || r.width < 1 || r.height < 1) return;
      const box = {
        left: r.left - pad,
        right: r.right + pad,
        top: r.top - pad,
        bottom: r.bottom + pad
      };
      const hits = item.priority < 9000 && accepted.some(
        b => !(box.right < b.left || box.left > b.right || box.bottom < b.top || box.top > b.bottom)
      );
      if (hits) {
        item.el.style.display = "none";
      } else {
        accepted.push(box);
      }
    });
  }

  function applyViewportTransform() {
    const vp = byId("map-viewport");
    if (!vp) return;
    const { scale, tx, ty } = mapState.viewport;
    const bucket = getClusterBucket(scale);
    if (mapState.layersLoaded && mapState.lastClusterBucket !== null && mapState.lastClusterBucket !== bucket) {
      renderPlacesLayer();
      renderHeritageLayer();
    }
    vp.setAttribute("transform", `translate(${tx.toFixed(2)} ${ty.toFixed(2)}) scale(${scale.toFixed(4)})`);

    // Counter-scale point symbols & labels so pins stay legible at every zoom level
    const inv = Math.max(0.14, Math.min(1.1, 1 / Math.pow(scale, 0.78)));
    vp.querySelectorAll(".map-point-group").forEach(group => {
      const gx = group.dataset.x;
      const gy = group.dataset.y;
      group.setAttribute("transform", `translate(${gx} ${gy}) scale(${inv.toFixed(3)})`);
    });
    vp.querySelectorAll(".township-label").forEach(lbl => {
      lbl.style.fontSize = `${(11 * inv).toFixed(2)}px`;
      lbl.style.strokeWidth = `${(3 * inv).toFixed(2)}px`;
    });
    vp.querySelectorAll("#layer-water > .water-label").forEach(lbl => {
      lbl.style.fontSize = `${(9.5 * inv).toFixed(2)}px`;
      lbl.style.strokeWidth = `${(2.5 * inv).toFixed(2)}px`;
    });

    cullOverlappingLabels();
    updateScaleBar();
  }

  function updateScaleBar() {
    const svg = byId("spacetime-svg");
    const barEl = byId("map-scale-bar");
    const labelEl = byId("map-scale-label");
    if (!svg || !barEl || !labelEl) return;
    const rect = svg.getBoundingClientRect();
    const cssPxPerSvgUnit = rect.width > 0 ? rect.width / VIEW_W : 1;
    const svgUnitsPerKm = mapState.proj.scalePxPerDegLat / KM_PER_DEG_LAT;
    const cssPxPerKm = svgUnitsPerKm * mapState.viewport.scale * cssPxPerSvgUnit;
    if (!Number.isFinite(cssPxPerKm) || cssPxPerKm <= 0) return;

    const candidates = [0.2, 0.5, 1, 2, 5, 10, 20, 50];
    let bestKm = 5;
    for (const km of candidates) {
      const px = km * cssPxPerKm;
      if (px >= 42 && px <= 120) {
        bestKm = km;
        break;
      }
      if (px < 42) bestKm = km;
    }
    const barWidth = Math.max(28, Math.min(130, Math.round(bestKm * cssPxPerKm)));
    barEl.style.width = `${barWidth}px`;
    labelEl.textContent = bestKm < 1 ? `${Math.round(bestKm * 1000)} m` : `${bestKm} km`;
  }

  function zoomAtSvgPoint(sx, sy, factor) {
    const v = mapState.viewport;
    const nextScale = Math.max(0.85, Math.min(MAX_SCALE, v.scale * factor));
    if (Math.abs(nextScale - v.scale) < 0.0001) return;
    const wx = (sx - v.tx) / v.scale;
    const wy = (sy - v.ty) / v.scale;
    v.scale = nextScale;
    v.tx = sx - wx * nextScale;
    v.ty = sy - wy * nextScale;
    applyViewportTransform();
  }

  function resetViewport() {
    mapState.viewport = { scale: 1, tx: 0, ty: 0 };
    applyViewportTransform();
  }

  function focusLonLat(lon, lat, targetMinScale) {
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return;
    const [wx, wy] = project(lon, lat);
    const scale = Math.max(mapState.viewport.scale, targetMinScale || 2.3);
    mapState.viewport.scale = Math.min(12, scale);
    mapState.viewport.tx = VIEW_W / 2 - wx * mapState.viewport.scale;
    mapState.viewport.ty = VIEW_H / 2 - wy * mapState.viewport.scale;
    applyViewportTransform();
  }

  function clientToSvgPoint(clientX, clientY) {
    const svg = byId("spacetime-svg");
    if (!svg) return [VIEW_W / 2, VIEW_H / 2];
    const ctm = svg.getScreenCTM?.();
    if (ctm) {
      const inv = ctm.inverse();
      return [clientX * inv.a + clientY * inv.c + inv.e, clientX * inv.b + clientY * inv.d + inv.f];
    }
    const rect = svg.getBoundingClientRect();
    return [((clientX - rect.left) / Math.max(1, rect.width)) * VIEW_W, ((clientY - rect.top) / Math.max(1, rect.height)) * VIEW_H];
  }

  function showTooltip(clientX, clientY, title, subtitle) {
    const tip = byId("map-tooltip");
    const stage = byId("spacetime-stage")?.querySelector(".svg-viewport-wrap");
    if (!tip || !stage) return;
    const rect = stage.getBoundingClientRect();
    tip.innerHTML = `<strong>${esc(title)}</strong>${subtitle ? `<span>${esc(subtitle)}</span>` : ""}`;
    tip.hidden = false;
    const x = Math.min(rect.width - 210, Math.max(10, clientX - rect.left + 14));
    const y = Math.min(rect.height - 64, Math.max(10, clientY - rect.top - 12));
    tip.style.left = `${x}px`;
    tip.style.top = `${y}px`;
  }

  function hideTooltip() {
    const tip = byId("map-tooltip");
    if (tip) tip.hidden = true;
  }

  function entryMatchesTime(entry) {
    const [s, e] = getApp().historicalRange(entry.start_year, entry.end_year) || [null, null];
    const span = s === null ? Infinity : yearCountNoZero(s, e) - 1;

    if (mapState.eraMode === "all") {
      if (mapState.focusMode === "focal") {
        return s !== null && span <= 120;
      }
      return true;
    }

    if (mapState.eraMode === "era") {
      const era = currentEraObj();
      if (!era) return true;
      if (s === null) return false;
      const overlaps = s <= era.end_year && e >= era.start_year;
      if (!overlaps) return false;
      if (mapState.focusMode === "focal") {
        return span <= 120 || (s >= era.start_year && s <= era.end_year && span <= 400);
      }
      return true;
    }

    // Exact year scrubber mode
    const y = mapState.activeYear;
    if (s === null) return false;
    return s <= y && y <= e && (mapState.focusMode !== "focal" || span <= 120);
  }

  function rebuildAggregatedPlaces() {
    const app = getApp();
    const visible = app ? app.visibleStoryEntries() : [];
    const readable = app ? app.readableEntries() : [];
    const readableSet = new Set(readable.map(e => e.entry_id));

    const map = new Map();
    const matchedEntriesSet = new Set();

    visible.forEach(entry => {
      if (!entryMatchesTime(entry)) return;
      const places = Array.isArray(entry.places) ? entry.places : [];
      let entryHasGeo = false;
      places.forEach(place => {
        if (!app.isMapPlace(place)) return;
        const coords = place.coordinates;
        const isReviewedPin = readableSet.has(entry.entry_id) && place.verification_status === "reviewed";
        if (!app.localMode && !isReviewedPin) return;
        entryHasGeo = true;
        let bucket = map.get(place.place_id);
        if (!bucket || (isReviewedPin && !bucket.verified)) {
          bucket = {
            place_id: place.place_id,
            name: place.name,
            aliases: [...new Set([...(bucket?.aliases || []), ...(place.aliases || [])])],
            category: place.category || "landmark",
            township: place.township || "",
            coordinates: [coords[0], coords[1]],
            crs: place.crs || "WGS84",
            precision: place.precision || "approximate_area",
            evidence: place.evidence || "",
            location_note: place.location_note || "",
            verification_status: isReviewedPin ? "reviewed" : (place.verification_status || "source_checked"),
            verified: isReviewedPin,
            isDraft: !isReviewedPin,
            entries: bucket?.entries || []
          };
          map.set(place.place_id, bucket);
        } else {
          if (Array.isArray(place.aliases)) {
            place.aliases.forEach(a => {
              if (a && !bucket.aliases.includes(a)) bucket.aliases.push(a);
            });
          }
        }
        if (!bucket.entries.some(x => x.entry_id === entry.entry_id)) {
          bucket.entries.push(entry);
        }
      });
      if (entryHasGeo) matchedEntriesSet.add(entry.entry_id);
    });

    mapState.aggregatedPlaces = map;

    return {
      totalPins: map.size,
      matchedEntries: matchedEntriesSet.size,
      verifiedCount: [...map.values()].filter(p => p.verified).length
    };
  }

  function renderGraticule() {
    const g = byId("layer-graticule");
    if (!g) return;
    g.innerHTML = "";
    const { minLon, maxLon, minLat, maxLat } = mapState.bounds;
    const step = 0.1;
    const startLon = Math.ceil(minLon / step) * step;
    const startLat = Math.ceil(minLat / step) * step;

    for (let lon = startLon; lon <= maxLon; lon += step) {
      const [x1, y1] = project(lon, minLat);
      const [x2, y2] = project(lon, maxLat);
      g.appendChild(svgEl("line", { x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1), class: "graticule-line" }));
      const lbl = svgEl("text", { x: (x1 + 3).toFixed(1), y: "18", class: "graticule-label" });
      lbl.textContent = `${lon.toFixed(1)}°E`;
      g.appendChild(lbl);
    }

    for (let lat = startLat; lat <= maxLat; lat += step) {
      const [x1, y1] = project(minLon, lat);
      const [x2, y2] = project(maxLon, lat);
      g.appendChild(svgEl("line", { x1: x1.toFixed(1), y1: y1.toFixed(1), x2: x2.toFixed(1), y2: y2.toFixed(1), class: "graticule-line" }));
      const lbl = svgEl("text", { x: 10, y: (y1 - 3).toFixed(1), class: "graticule-label" });
      lbl.textContent = `${lat.toFixed(1)}°N`;
      g.appendChild(lbl);
    }
  }

  function registerFeature(layer, info) {
    const key = `${layer}:${info.place_id}`;
    mapState.featureLookup.set(info.place_id, info);
    mapState.featureLookup.set(key, info);
    return key;
  }

  function renderBaseLayers() {
    mapState.featureLookup.clear();
    renderGraticule();

    // 1. Townships
    const tg = byId("layer-townships");
    if (tg) {
      tg.innerHTML = "";
      const fc = mapState.layers.townships;
      (fc?.features || []).forEach((f, idx) => {
        const props = f.properties || {};
        const d = geometryToPath(f.geometry);
        if (!d) return;
        const pid = props.place_id || `township-${idx}`;
        const center = geometryCenter(f.geometry, props.center);
        const [cx, cy] = project(center[0], center[1]);
        const name = props.name || props.short_name || `镇街 ${idx + 1}`;
        const shortName = props.short_name || name.replace(/(街道办事处|街道|镇)$/, "");

        const key = registerFeature("township", {
          place_id: pid,
          name,
          short_name: shortName,
          aliases: props.aliases || (shortName !== name ? [shortName] : []),
          category: "township",
          coordinates: center,
          crs: "WGS84",
          precision: "township_center",
          evidence: props.geometry_note || "章丘区 18 镇街公开矢量分区示意底图",
          location_note: props.summary || props.geometry_note || "",
          verified: false,
          isBaseFeature: true
        });

        const path = svgEl("path", {
          d,
          class: `township-poly${mapState.selectedKey === key ? " is-selected" : ""}`,
          "vector-effect": "non-scaling-stroke",
          "data-feature-key": key,
          "data-tip-title": name,
          "data-tip-sub": "章丘镇街分区 · 点击查看详情"
        });
        tg.appendChild(path);

        const label = svgEl("text", {
          x: cx.toFixed(1),
          y: cy.toFixed(1),
          class: `township-label${mapState.selectedKey === key ? " is-selected" : ""}`
        });
        label.textContent = shortName;
        tg.appendChild(label);
      });
    }

    // 2. Water & Springs
    const wg = byId("layer-water");
    if (wg) {
      wg.innerHTML = "";
      const fc = mapState.layers.water;
      (fc?.features || []).forEach((f, idx) => {
        const props = f.properties || {};
        const kind = props.feature_kind || (f.geometry?.type === "Point" ? "spring" : f.geometry?.type?.includes("Polygon") ? "lake" : "river");
        const name = props.name || props.label || "";
        const pid = props.place_id || `water-${kind}-${idx}`;
        const center = geometryCenter(f.geometry, props.center);

        const key = registerFeature("water", {
          place_id: pid,
          name: name || "章丘水系",
          aliases: props.aliases || [],
          category: kind,
          coordinates: center,
          crs: "WGS84",
          precision: kind === "spring" ? "exact_site" : "approximate_area",
          evidence: props.evidence || "章丘水系与泉群公开地理底图",
          location_note: props.summary || props.note || "",
          verified: false,
          isBaseFeature: true
        });

        if (kind === "lake") {
          const d = geometryToPath(f.geometry);
          if (d) {
            wg.appendChild(svgEl("path", {
              d,
              class: "water-lake",
              "vector-effect": "non-scaling-stroke",
              "data-feature-key": key,
              "data-tip-title": name || "湖泊湿地",
              "data-tip-sub": props.summary || "章丘湖泊水系"
            }));
            if (name) {
              const [cx, cy] = project(center[0], center[1]);
              const lbl = svgEl("text", { x: cx.toFixed(1), y: cy.toFixed(1), class: "water-label", "text-anchor": "middle", "data-place-id": pid });
              lbl.textContent = name;
              wg.appendChild(lbl);
            }
          }
        } else if (kind === "river") {
          const d = geometryToPath(f.geometry);
          if (d) {
            wg.appendChild(svgEl("path", {
              d,
              class: "water-river",
              "vector-effect": "non-scaling-stroke",
              "data-feature-key": key,
              "data-tip-title": name || "河流",
              "data-tip-sub": props.summary || "章丘水系"
            }));
            if (name) {
              const [cx, cy] = project(center[0], center[1]);
              const lbl = svgEl("text", { x: (cx + 4).toFixed(1), y: (cy - 4).toFixed(1), class: "water-label", "data-minor": "1", "data-place-id": pid });
              lbl.textContent = name;
              wg.appendChild(lbl);
            }
          }
        } else if (kind === "spring" && f.geometry?.type === "Point") {
          const [x, y] = project(f.geometry.coordinates[0], f.geometry.coordinates[1]);
          const grp = svgEl("g", {
            class: "water-spring map-point-group",
            "data-x": x.toFixed(1),
            "data-y": y.toFixed(1),
            "data-place-id": pid,
            "data-feature-key": key,
            "data-tip-title": name || "泉点",
            "data-tip-sub": props.summary || "百脉泉群 / 名泉"
          });
          grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: 6.5, class: "spring-ring" }));
          grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: 3.3, class: "spring-core" }));
          if (name) {
            const lbl = svgEl("text", { x: 8, y: 3, class: "water-label", "data-minor": "1" });
            lbl.textContent = name;
            grp.appendChild(lbl);
          }
          wg.appendChild(grp);
        }
      });
    }

    // 3. Qi Great Wall
    const gg = byId("layer-greatwall");
    if (gg) {
      gg.innerHTML = "";
      const fc = mapState.layers.greatwall;
      (fc?.features || []).forEach((f, idx) => {
        const props = f.properties || {};
        const kind = props.feature_kind || (f.geometry?.type === "Point" ? "pass" : "wall");
        const name = props.name || props.label || (kind === "wall" ? "古齐长城（章丘段）" : "齐长城关隘");
        const pid = props.place_id || `greatwall-${kind}-${idx}`;
        const center = geometryCenter(f.geometry, props.center);

        const key = registerFeature("wall", {
          place_id: pid,
          name,
          aliases: props.aliases || [],
          category: kind === "wall" ? "great_wall" : "pass",
          coordinates: center,
          crs: "WGS84",
          precision: kind === "pass" ? "exact_site" : "approximate_area",
          evidence: props.evidence || "古齐长城章丘段公开地理线位示意",
          location_note: props.summary || props.note || "",
          verified: false,
          isBaseFeature: true
        });

        if (kind === "wall") {
          const d = geometryToPath(f.geometry);
          if (d) {
            gg.appendChild(svgEl("path", {
              d,
              class: "wall-line",
              "vector-effect": "non-scaling-stroke",
              "data-feature-key": key,
              "data-tip-title": name,
              "data-tip-sub": props.summary || "春秋战国齐长城南线遗存"
            }));
            gg.appendChild(svgEl("path", { d, class: "wall-crest", "vector-effect": "non-scaling-stroke" }));
          }
        } else if (f.geometry?.type === "Point") {
          const [x, y] = project(f.geometry.coordinates[0], f.geometry.coordinates[1]);
          const grp = svgEl("g", {
            class: "wall-pass map-point-group",
            "data-x": x.toFixed(1),
            "data-y": y.toFixed(1),
            "data-place-id": pid,
            "data-feature-key": key,
            "data-tip-title": name,
            "data-tip-sub": props.summary || "齐长城关隘/隘口"
          });
          grp.appendChild(svgEl("polygon", { points: "0,-5.5 5.5,0 0,5.5 -5.5,0" }));
          const lbl = svgEl("text", { x: 8, y: 3, class: "pin-name-label", "data-minor": "1" });
          lbl.textContent = name;
          grp.appendChild(lbl);
          gg.appendChild(grp);
        }
      });
    }
  }

  function renderSeatsLayer() {
    const sg = byId("layer-seats");
    if (!sg) return;
    sg.innerHTML = "";
    const fc = mapState.layers.seats;
    if (!fc || !Array.isArray(fc.features)) return;

    const era = currentEraObj();
    const activeSeatIds = new Set(era?.active_seat_place_ids || []);
    const activeYear = mapState.eraMode === "year" ? mapState.activeYear : era ? era.end_year : 2026;

    // Draw migration arrows first (under seat symbols)
    fc.features.forEach(f => {
      const props = f.properties || {};
      if (props.feature_kind !== "migration" && f.geometry?.type !== "LineString") return;
      const d = geometryToPath(f.geometry);
      if (!d) return;
      const tYear = Number.isFinite(props.transition_year) ? props.transition_year : null;
      const isFuture = mapState.eraMode !== "all" && tYear !== null && tYear > activeYear;
      sg.appendChild(svgEl("path", {
        d,
        class: `seat-migration${isFuture ? " is-future" : ""}`,
        "vector-effect": "non-scaling-stroke",
        "marker-end": isFuture ? "url(#seat-arrow-muted)" : "url(#seat-arrow)"
      }));
    });

    // Draw ancient seat points
    fc.features.forEach((f, idx) => {
      const props = f.properties || {};
      if (props.feature_kind === "migration" || f.geometry?.type !== "Point") return;
      const pid = props.place_id || `seat-${idx}`;
      const name = props.name || "古治所";
      const [lon, lat] = f.geometry.coordinates;
      const [x, y] = project(lon, lat);

      const sYear = Number.isFinite(props.start_year) ? props.start_year : null;
      const eYear = Number.isFinite(props.end_year) ? props.end_year : null;
      const seatEraIds = Array.isArray(props.era_ids) ? props.era_ids : [];

      let isActive = false;
      if (mapState.eraMode === "all") {
        isActive = true;
      } else if (mapState.eraMode === "year") {
        isActive = sYear !== null && eYear !== null && sYear <= activeYear && activeYear <= eYear;
      } else if (era) {
        isActive = (activeSeatIds.has(pid) || seatEraIds.includes(era.era_id)) &&
          sYear !== null && eYear !== null && sYear <= era.end_year && eYear >= era.start_year;
      }

      const key = registerFeature("seat", {
        place_id: pid,
        name,
        aliases: props.aliases || [],
        category: "ancient_seat",
        coordinates: [lon, lat],
        crs: "WGS84",
        precision: "exact_site",
        period_label: props.period_label || formatYearRange(sYear, eYear),
        evidence: props.evidence || "章丘历代治所沿革底图",
        location_note: props.summary || "",
        summary: props.summary || "",
        verified: false,
        isBaseFeature: true
      });

      const grp = svgEl("g", {
        class: `seat-marker map-point-group${isActive ? " is-active" : ""}`,
        "data-x": x.toFixed(1),
        "data-y": y.toFixed(1),
        "data-place-id": pid,
        "data-feature-key": key,
        "data-tip-title": `${name}（古治所）`,
        "data-tip-sub": props.period_label || formatYearRange(sYear, eYear)
      });

      if (isActive && mapState.eraMode !== "all") {
        grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: 12.5, class: "seat-halo" }));
      }
      grp.appendChild(svgEl("rect", { x: -6.5, y: -6.5, width: 13, height: 13, rx: 1.5, class: "seat-box" }));
      grp.appendChild(svgEl("rect", { x: -2.6, y: -2.6, width: 5.2, height: 5.2, class: "seat-inner" }));

      const lbl = svgEl("text", { x: 10, y: 4, class: "seat-label" });
      lbl.textContent = name;
      grp.appendChild(lbl);

      sg.appendChild(grp);
    });
  }

  function renderPlacesLayer() {
    const pg = byId("layer-places");
    if (!pg) return;
    pg.innerHTML = "";

    const scale = mapState.viewport.scale || 1;
    mapState.lastClusterBucket = getClusterBucket(scale);

    const items = [...mapState.aggregatedPlaces.values()].map(place => {
      const [lon, lat] = place.coordinates;
      const [x, y] = project(lon, lat);
      return {
        place,
        x,
        y,
        dispX: x,
        dispY: y,
        isSelected: mapState.selectedKey === place.place_id,
        members: [place],
        totalEntries: place.entries.length,
        anyMemberDraft: Boolean(place.isDraft)
      };
    });

    let nodes = items;
    if (scale < 3.2) {
      const ordered = [...items].sort((a, b) => {
        const wa = a.isSelected ? 1e9 : a.totalEntries;
        const wb = b.isSelected ? 1e9 : b.totalEntries;
        if (wb !== wa) return wb - wa;
        return a.place.place_id.localeCompare(b.place.place_id);
      });
      const clusterDist = 14 / Math.max(0.9, scale);
      const clusters = [];
      ordered.forEach(item => {
        const pinned = item.isSelected || item.place.place_id === "sample-pin";
        if (!pinned) {
          const anchor = clusters.find(
            c => !c.isSelected && c.place.place_id !== "sample-pin" && Math.hypot(item.x - c.x, item.y - c.y) < clusterDist
          );
          if (anchor) {
            anchor.members.push(item.place);
            anchor.totalEntries += item.totalEntries;
            if (item.anyMemberDraft) anchor.anyMemberDraft = true;
            return;
          }
        }
        clusters.push(item);
      });
      nodes = clusters;
    } else {
      // Radial spiderfy for closely spaced pins at high zoom levels
      const spiderDist = 10 / scale;
      const visited = new Set();
      for (let i = 0; i < items.length; i += 1) {
        if (visited.has(i) || items[i].place.place_id === "sample-pin") continue;
        const comp = [i];
        visited.add(i);
        for (let q = 0; q < comp.length; q += 1) {
          const cur = items[comp[q]];
          for (let j = 0; j < items.length; j += 1) {
            if (visited.has(j) || items[j].place.place_id === "sample-pin") continue;
            if (Math.hypot(items[j].x - cur.x, items[j].y - cur.y) < spiderDist) {
              visited.add(j);
              comp.push(j);
            }
          }
        }
        if (comp.length >= 2 && comp.length <= 8) {
          const members = comp.map(idx => items[idx]).sort((a, b) => a.place.place_id.localeCompare(b.place.place_id));
          const cx = members.reduce((sum, m) => sum + m.x, 0) / members.length;
          const cy = members.reduce((sum, m) => sum + m.y, 0) / members.length;
          const spiderRad = 15 / Math.pow(scale, 0.82);
          members.forEach((m, k) => {
            const ang = -Math.PI / 2 + (2 * Math.PI * k) / members.length;
            m.dispX = cx + Math.cos(ang) * spiderRad;
            m.dispY = cy + Math.sin(ang) * spiderRad;
            pg.appendChild(svgEl("line", {
              x1: m.x.toFixed(1),
              y1: m.y.toFixed(1),
              x2: m.dispX.toFixed(1),
              y2: m.dispY.toFixed(1),
              class: "spiderfy-spoke",
              "vector-effect": "non-scaling-stroke"
            }));
          });
        }
      }
    }

    nodes.sort((a, b) => {
      const wa = a.isSelected ? 1e9 : a.totalEntries;
      const wb = b.isSelected ? 1e9 : b.totalEntries;
      return wa - wb;
    });

    let anyDraft = false;
    nodes.forEach((node, idx) => {
      const place = node.place;
      if (place.isDraft || node.anyMemberDraft) anyDraft = true;
      const count = node.totalEntries;
      const extraCount = node.members.length - 1;
      const radius = Math.max(5.2, Math.min(12.5, 4.6 + Math.sqrt(count) * 1.45));
      const isSelected = node.isSelected;
      const isMajor = isSelected || extraCount > 0 || count >= 6 || idx >= nodes.length - 8;

      const tipTitle = extraCount > 0 ? `${place.name} 等 ${node.members.length} 处地点` : place.name;
      const tipSub = extraCount > 0
        ? `聚合 ${node.members.length} 处相邻点位 · 共 ${count} 条文献（点击放大展开）`
        : `${count} 条文献${place.isDraft ? " · 草稿坐标待复核" : " · 已核验"}`;

      const attrs = {
        class: `pin-marker map-point-group ${place.verified ? "pin-verified" : "pin-draft"}${isSelected ? " pin-selected" : ""}`,
        "data-x": node.dispX.toFixed(1),
        "data-y": node.dispY.toFixed(1),
        "data-entry-count": String(count),
        "data-feature-key": place.place_id,
        "data-tip-title": tipTitle,
        "data-tip-sub": tipSub
      };
      if (extraCount > 0) attrs["data-cluster-expand"] = "1";

      const grp = svgEl("g", attrs);

      if (isSelected) {
        grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: radius + 6.5, class: "pin-selected-ring" }));
      }
      if (place.isDraft) {
        grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: radius + 3.2, class: "pin-halo-draft" }));
      }
      grp.appendChild(svgEl("circle", { cx: 0, cy: 0, r: radius.toFixed(1), class: "pin-dot" }));

      if (count >= 2) {
        const cntTxt = svgEl("text", { x: 0, y: 0.4, class: "pin-count-text" });
        cntTxt.textContent = count > 99 ? "99+" : String(count);
        grp.appendChild(cntTxt);
      }

      if (extraCount > 0) {
        const badgeText = `+${extraCount}`;
        const badgeW = badgeText.length >= 3 ? 22 : 17;
        const bx = radius - 3;
        const by = -radius - 7;
        const badgeG = svgEl("g", { class: "pin-cluster-badge" });
        badgeG.appendChild(svgEl("rect", { x: bx.toFixed(1), y: by.toFixed(1), width: badgeW, height: 12, rx: 6 }));
        const bTxt = svgEl("text", { x: (bx + badgeW / 2).toFixed(1), y: (by + 6.3).toFixed(1), class: "pin-cluster-text" });
        bTxt.textContent = badgeText;
        badgeG.appendChild(bTxt);
        grp.appendChild(badgeG);
      }

      const lbl = svgEl("text", {
        x: (radius + (extraCount > 0 ? 11 : 5)).toFixed(1),
        y: 3.5,
        class: "pin-name-label",
        "data-minor": isMajor ? "0" : "1"
      });
      lbl.textContent = place.name;
      grp.appendChild(lbl);

      pg.appendChild(grp);
    });

    const draftLegend = byId("legend-draft-item");
    if (draftLegend) draftLegend.hidden = !anyDraft;
  }

  function renderHillshadeLayer() {
    const hg = byId("layer-hillshade");
    if (!hg) return;
    hg.innerHTML = "";
    const meta = mapState.hillshadeMeta;
    const b = meta?.bounds;
    if (!b || ![b.minLon, b.maxLon, b.minLat, b.maxLat].every(Number.isFinite)) return;
    const [x0, y0] = project(b.minLon, b.maxLat);
    const [x1, y1] = project(b.maxLon, b.minLat);
    const width = x1 - x0;
    const height = y1 - y0;
    if (width <= 0 || height <= 0) return;
    hg.appendChild(svgEl("image", {
      href: "layers/hillshade.webp",
      x: x0.toFixed(2),
      y: y0.toFixed(2),
      width: width.toFixed(2),
      height: height.toFixed(2),
      preserveAspectRatio: "none",
      "pointer-events": "none"
    }));
  }

  function activeHistoricMap() {
    if (!mapState.historicMaps.length) return null;
    return mapState.historicMaps.find(m => m.map_id === mapState.activeHistoricMapId) || mapState.historicMaps[0];
  }

  function renderHistoricMapLayer() {
    const g = byId("layer-historic");
    if (!g) return;
    g.innerHTML = "";
    const active = activeHistoricMap();
    if (!active || !Array.isArray(active.affine) || active.affine.length !== 6) return;
    const [a, b, c, d, e, f] = active.affine;
    if (![a, b, c, d, e, f].every(Number.isFinite)) return;

    // Compose affine (pixel -> lon, lat) with linear project(lon, lat) -> (svgX, svgY)
    const p = mapState.proj;
    const sx = COS_LAT * p.scalePxPerDegLat;
    const tx = p.offsetX - p.minLon * sx;
    const sy = -p.scalePxPerDegLat;
    const ty = p.offsetY + p.maxLat * p.scalePxPerDegLat;

    const mA = sx * a;
    const mB = sy * b;
    const mC = sx * c;
    const mD = sy * d;
    const mE = sx * e + tx;
    const mF = sy * f + ty;

    const imgAttrs = {
      href: active.image,
      x: "0",
      y: "0",
      transform: `matrix(${mA.toFixed(6)} ${mB.toFixed(6)} ${mC.toFixed(6)} ${mD.toFixed(6)} ${mE.toFixed(3)} ${mF.toFixed(3)})`,
      opacity: String(mapState.historicOpacity.toFixed(2)),
      preserveAspectRatio: "none",
      "pointer-events": "none"
    };
    if (Number.isFinite(active.width) && active.width > 0) imgAttrs.width = String(active.width);
    if (Number.isFinite(active.height) && active.height > 0) imgAttrs.height = String(active.height);
    g.appendChild(svgEl("image", imgAttrs));

    const metaEl = byId("historic-map-meta");
    if (metaEl) {
      const parts = [
        "示意性对位，非测绘精度",
        `${active.source_id} p.${active.pdf_page}`,
        `${active.gcp_count} 控制点 · RMSE ${Number(active.rmse_km).toFixed(2)} km`,
        active.license_note
      ].filter(Boolean);
      metaEl.textContent = parts.join(" · ");
    }
    const jumpBtn = byId("historic-map-jump-era");
    if (jumpBtn && Number.isSafeInteger(active.era_year) && active.era_year !== 0) {
      jumpBtn.textContent = `跳至 ${formatHistYear(active.era_year)}`;
      jumpBtn.hidden = false;
    } else if (jumpBtn) {
      jumpBtn.hidden = true;
    }
  }

  function updateHeritageFilterUi(shownWithCoords, totalFeatures, matchedWithoutCoords) {
    const fc = mapState.heritage;
    const features = Array.isArray(fc?.features) ? fc.features : [];
    let districtCount = 0;
    let vanishedCount = 0;
    features.forEach(f => {
      const lvl = f?.properties?.level;
      if (lvl === "区级") districtCount += 1;
      else if (lvl === "已消失") vanishedCount += 1;
    });
    const distBtn = document.querySelector('#heritage-filter-bar [data-heritage-filter="district"]');
    if (distBtn) {
      const active = Boolean(mapState.heritageShow.district);
      distBtn.classList.toggle("active", active);
      distBtn.setAttribute("aria-pressed", String(active));
      const lbl = distBtn.querySelector(".hf-label");
      if (lbl) lbl.textContent = `区级（${districtCount}）`;
    }
    const vanBtn = document.querySelector('#heritage-filter-bar [data-heritage-filter="vanished"]');
    if (vanBtn) {
      const active = Boolean(mapState.heritageShow.vanished);
      vanBtn.classList.toggle("active", active);
      vanBtn.setAttribute("aria-pressed", String(active));
      const lbl = vanBtn.querySelector(".hf-label");
      if (lbl) lbl.textContent = `已消失（${vanishedCount}）`;
    }
    const countEl = byId("heritage-visible-count");
    if (countEl) {
      const suffix = matchedWithoutCoords > 0 ? `（另有 ${matchedWithoutCoords} 处无实测坐标）` : "";
      countEl.textContent = `显示 ${shownWithCoords} / ${totalFeatures} 处${suffix}`;
    }
  }

  function renderHeritageLayer() {
    const hg = byId("layer-heritage");
    if (!hg) return;
    hg.innerHTML = "";
    mapState.heritageGroups.clear();
    const fc = mapState.heritage;
    if (!fc || !Array.isArray(fc.features)) return;

    const era = currentEraObj();
    const refYear = mapState.eraMode === "all"
      ? null
      : (mapState.eraMode === "year" ? mapState.activeYear : (era?.end_year ?? 2026));

    const groupsMap = new Map();
    let shownWithCoords = 0;
    let matchedWithoutCoords = 0;
    fc.features.forEach(f => {
      const props = f?.properties;
      if (!props?.heritage_id) return;
      if (props.level === "区级" && !mapState.heritageShow.district) return;
      if (props.level === "已消失" && !mapState.heritageShow.vanished) return;
      const coords = f?.geometry?.type === "Point" ? f.geometry.coordinates : null;
      if (!Array.isArray(coords) || coords.length !== 2) {
        matchedWithoutCoords += 1;
        return;
      }
      const [lon, lat] = coords;
      if (!Number.isFinite(lon) || !Number.isFinite(lat)) {
        matchedWithoutCoords += 1;
        return;
      }
      shownWithCoords += 1;
      const key = `${lon.toFixed(5)},${lat.toFixed(5)}`;
      if (!groupsMap.has(key)) groupsMap.set(key, { lon, lat, items: [] });
      groupsMap.get(key).items.push({ props, coords: [lon, lat] });
    });

    updateHeritageFilterUi(shownWithCoords, fc.features.length, matchedWithoutCoords);

    const groups = [...groupsMap.values()].map(g => {
      g.items.sort((a, b) => {
        const ra = (HERITAGE_LEVEL_STYLES[a.props.level] || HERITAGE_LEVEL_STYLES["区级"]).rank;
        const rb = (HERITAGE_LEVEL_STYLES[b.props.level] || HERITAGE_LEVEL_STYLES["区级"]).rank;
        if (ra !== rb) return ra - rb;
        return String(a.props.heritage_id).localeCompare(String(b.props.heritage_id));
      });
      return g;
    });

    // Draw lower rank first so higher-level monuments (国家级/省级) render on top
    groups.sort((a, b) => {
      const ra = (HERITAGE_LEVEL_STYLES[a.items[0].props.level] || HERITAGE_LEVEL_STYLES["区级"]).rank;
      const rb = (HERITAGE_LEVEL_STYLES[b.items[0].props.level] || HERITAGE_LEVEL_STYLES["区级"]).rank;
      return rb - ra;
    });

    const precRank = { exact_site: 0, village_center: 1, township_center: 2, approximate_area: 3 };
    groups.forEach(group => {
      const primary = group.items[0];
      const hid = primary.props.heritage_id;
      const featureKey = `heritage:${hid}`;
      group.items.forEach(it => {
        mapState.heritageGroups.set(it.props.heritage_id, group);
      });
      const style = HERITAGE_LEVEL_STYLES[primary.props.level] || HERITAGE_LEVEL_STYLES["区级"];
      const bestPrec = [...group.items]
        .map(it => it.props.coord_precision)
        .filter(Boolean)
        .sort((a, b) => (precRank[a] ?? 9) - (precRank[b] ?? 9))[0] || "approximate_area";

      const isTownshipApprox = bestPrec === "township_center";
      const isVillage = bestPrec === "village_center";
      const isSelected = group.items.some(it => mapState.selectedKey === `heritage:${it.props.heritage_id}`);

      const starts = group.items.map(it => it.props.era_start).filter(Number.isFinite);
      const isFuture = refYear !== null && starts.length > 0 && Math.min(...starts) > refYear;

      const [x, y] = project(group.lon, group.lat);
      const tipTitle = group.items.length > 1
        ? `${primary.props.name} 等 ${group.items.length} 处文保单位`
        : `${primary.props.name}（${primary.props.level}）`;
      const tipParts = [primary.props.era_label || "时代待考"];
      if (isTownshipApprox) tipParts.push("镇街中心近似位置");
      else if (bestPrec && PRECISION_LABELS[bestPrec]) tipParts.push(PRECISION_LABELS[bestPrec]);

      const cls = [
        "heritage-marker",
        "map-point-group",
        style.vanished ? "is-vanished" : "",
        isTownshipApprox ? "is-township-approx" : "",
        isFuture ? "is-future-heritage" : "",
        isSelected ? "is-selected" : ""
      ].filter(Boolean).join(" ");

      const grp = svgEl("g", {
        class: cls,
        "data-x": x.toFixed(1),
        "data-y": y.toFixed(1),
        "data-feature-key": featureKey,
        "data-tip-title": tipTitle,
        "data-tip-sub": tipParts.join(" · ")
      });

      const s = style.size;
      if (isVillage) {
        grp.appendChild(svgEl("circle", {
          cx: 0, cy: 0, r: (s + 3.4).toFixed(1),
          class: "heritage-ring-village",
          stroke: style.color
        }));
      } else if (isTownshipApprox) {
        grp.appendChild(svgEl("circle", {
          cx: 0, cy: 0, r: (s + 3.6).toFixed(1),
          class: "heritage-ring-township",
          stroke: style.color
        }));
      }

      grp.appendChild(svgEl("polygon", {
        points: `0,${(-s).toFixed(1)} ${s.toFixed(1)},0 0,${s.toFixed(1)} ${(-s).toFixed(1)},0`,
        class: "heritage-diamond",
        fill: style.vanished ? "none" : style.color
      }));

      if (style.national) {
        const sr = (s + 2.2).toFixed(1);
        grp.appendChild(svgEl("path", {
          d: `M 0 ${-sr} L ${sr} 0 L 0 ${sr} L ${-sr} 0 Z`,
          class: "heritage-seal-ring",
          stroke: style.color
        }));
      }

      if (group.items.length > 1) {
        const cntStr = String(group.items.length);
        const bw = cntStr.length >= 2 ? 16 : 13;
        const bx = s - 2;
        const by = -s - 7;
        const bg = svgEl("g", { class: "heritage-count-badge" });
        bg.appendChild(svgEl("rect", { x: bx.toFixed(1), y: by.toFixed(1), width: bw, height: 11, rx: 5.5 }));
        const txt = svgEl("text", { x: (bx + bw / 2).toFixed(1), y: (by + 5.8).toFixed(1), class: "heritage-count-text" });
        txt.textContent = cntStr;
        bg.appendChild(txt);
        grp.appendChild(bg);
      }

      hg.appendChild(grp);
    });
  }

  function applyLayerVisibility() {
    const mapIds = {
      townships: "layer-townships",
      hillshade: "layer-hillshade",
      historic: "layer-historic",
      water: "layer-water",
      greatwall: "layer-greatwall",
      seats: "layer-seats",
      heritage: "layer-heritage",
      places: "layer-places"
    };
    Object.entries(mapIds).forEach(([key, domId]) => {
      const el = byId(domId);
      if (el) el.style.display = mapState.layerVisibility[key] ? "" : "none";
    });
    const heritageActive = Boolean(mapState.layerVisibility.heritage && Boolean(mapState.heritage));
    const heritageLegend = byId("heritage-legend-bar");
    if (heritageLegend) {
      heritageLegend.hidden = !heritageActive;
    }
    const historicBar = byId("historic-map-bar");
    const historicActive = Boolean(mapState.layerVisibility.historic && mapState.historicMaps.length > 0);
    if (historicBar) {
      historicBar.hidden = !historicActive;
    }
    const svgElNode = byId("spacetime-svg");
    svgElNode?.classList.toggle("has-historic-overlay", historicActive);
    svgElNode?.classList.toggle("heritage-focus", heritageActive);
    document.querySelectorAll("#map-layer-bar [data-layer]").forEach(btn => {
      const active = Boolean(mapState.layerVisibility[btn.dataset.layer]);
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  function renderTimelineControls(stats) {
    const eras = getEras();
    const pillsWrap = byId("map-era-pills");
    if (pillsWrap) {
      const allActive = mapState.eraMode === "all";
      const pills = [
        `<button type="button" class="era-pill${allActive ? " active" : ""}" data-era="all" aria-pressed="${allActive}">全时段</button>`
      ];
      eras.forEach(era => {
        const isActive = (mapState.eraMode === "era" && mapState.activeEraId === era.era_id) ||
          (mapState.eraMode === "year" && eraForYear(mapState.activeYear)?.era_id === era.era_id);
        pills.push(
          `<button type="button" class="era-pill${isActive ? " active" : ""}" data-era="${esc(era.era_id)}" title="${esc(era.label)}" aria-pressed="${isActive}">${esc(era.short_label || era.label)}</button>`
        );
      });
      const focusedEra = pillsWrap.contains(document.activeElement) ? document.activeElement.dataset.era : null;
      pillsWrap.innerHTML = pills.join("");
      if (focusedEra) [...pillsWrap.children].find(btn => btn.dataset.era === focusedEra)?.focus({ preventScroll: true });
    }

    const ticksWrap = byId("map-scrubber-ticks");
    const erasKey = eras.map(e => `${e.era_id}:${e.short_label || e.label}`).join(",");
    if (ticksWrap && eras.length && ticksWrap.dataset.renderedKey !== erasKey) {
      ticksWrap.dataset.renderedKey = erasKey;
      ticksWrap.innerHTML = eras.map(e => `<span>${esc(e.short_label || e.label)}</span>`).join("");
    }

    const era = currentEraObj();
    const titleEl = byId("map-era-title");
    const seatEl = byId("map-era-seat");
    const yearEl = byId("map-year-readout");
    const headEl = byId("map-era-headline");
    const statsEl = byId("map-era-stats");

    if (mapState.eraMode === "all") {
      if (titleEl) titleEl.textContent = "全时段 · 章丘通览";
      if (seatEl) seatEl.textContent = "治所脉络：东平陵 → 高唐（黄巾固）→ 绣惠（女郎山南）→ 明水 → 双山";
      if (yearEl) yearEl.textContent = "约公元前6500—2026年";
      if (headEl) headEl.textContent = "点击上方朝代标签或拖动年份标尺，切换章丘历史治所变迁与对应时期的文献记忆。";
    } else if (era) {
      if (titleEl) titleEl.textContent = era.label || era.short_label;
      if (seatEl) seatEl.textContent = `当期治所：${era.seat_label || "见地图高亮"}`;
      if (yearEl) {
        yearEl.textContent = mapState.eraMode === "year"
          ? `${formatHistYear(mapState.activeYear)} · ${era.short_label}`
          : formatYearRange(era.start_year, era.end_year);
      }
      if (headEl) headEl.textContent = era.headline || era.summary || "";
    }

    byId("map-year-scrubber")?.setAttribute("aria-valuetext", yearEl?.textContent || "全时段");
    const app = getApp();
    if (statsEl) {
      if (!app?.localMode && stats.verifiedCount === 0) {
        statsEl.textContent = "已核验文献地点 0（公开地理底图可自由探索）";
      } else if (app?.localMode) {
        statsEl.textContent = `匹配 ${stats.totalPins} 处地点 · ${stats.matchedEntries} 条文献（已核验 ${stats.verifiedCount}）`;
      } else {
        statsEl.textContent = `已核验文献地点 ${stats.verifiedCount} · ${stats.matchedEntries} 条故事`;
      }
    }

    document.querySelectorAll("#map-focus-toggle [data-focus]").forEach(btn => {
      const active = btn.dataset.focus === mapState.focusMode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  function renderSidebarIndex(stats) {
    const app = getApp();
    const query = (byId("place-search")?.value || "").trim().toLowerCase();
    const listEl = byId("place-list");
    const countEl = byId("place-count");
    const noteEl = byId("place-count-note");
    if (!listEl) return;

    const allPlaces = [...mapState.aggregatedPlaces.values()].sort((a, b) => {
      if (b.entries.length !== a.entries.length) return b.entries.length - a.entries.length;
      return a.name.localeCompare(b.name, "zh-CN");
    });

    if (countEl) {
      countEl.textContent = String(app?.localMode ? allPlaces.length : stats.verifiedCount);
    }
    if (noteEl) {
      if (!app?.localMode) {
        noteEl.textContent = `已核验文献地点 ${stats.verifiedCount} 个`;
      } else {
        noteEl.textContent = `当前筛选 ${allPlaces.length} 处（含待复核草稿坐标；已核验 ${stats.verifiedCount}）`;
      }
    }

    const filtered = allPlaces.filter(place => {
      if (!query) return true;
      const hay = [place.name, place.township, ...(place.aliases || [])].join(" ").toLowerCase();
      return hay.includes(query);
    });

    if (!filtered.length) {
      if (!allPlaces.length && !app?.localMode) {
        listEl.innerHTML = `<p class="place-empty">已核验文献地点 0 个。<br>你可以直接点击左侧公开地图上的 18 镇街、历代治所、百脉泉群与古齐长城进行探索。</p>`;
      } else if (!allPlaces.length) {
        listEl.innerHTML = `<p class="place-empty">当前时期或聚焦模式下暂无带坐标文献点位。<br>试试切换“含跨代长存遗址”或回到“全时段”。</p>`;
      } else {
        listEl.innerHTML = `<p class="place-empty">没有匹配“${esc(query)}”的地点。</p>`;
      }
      return;
    }

    listEl.innerHTML = filtered
      .map(place => {
        const aliases = (place.aliases || []).slice(0, 3).join(" / ");
        const sub = [place.township, aliases, place.isDraft ? "草稿坐标 · 待复核" : "已核验坐标"].filter(Boolean).join(" · ");
        const photoKeys = new Set();
        (place.entries || []).forEach(entry => {
          (app?.approvedAssets ? app.approvedAssets(entry) : []).forEach(photo => {
            const k = photo.asset_id || photo.path;
            if (k) photoKeys.add(k);
          });
        });
        const photoSuffix = photoKeys.size ? ` · ${photoKeys.size} 张图` : "";
        return `<button type="button" class="place-card-btn${mapState.selectedKey === place.place_id ? " is-active" : ""}" data-select-place="${esc(place.place_id)}"><div class="place-card-head"><strong>${esc(place.name)}</strong><span class="place-card-count">${place.entries.length} 条文献${photoSuffix}</span></div><p class="place-card-sub">${esc(sub || "点击查看定位与文献")}</p></button>`;
      })
      .join("");
  }

  function findEntriesForFeature(placeId, baseInfo) {
    const agg = mapState.aggregatedPlaces.get(placeId);
    if (agg) return agg.entries;
    const app = getApp();
    if (!app || !baseInfo) return [];
    const tokens = new Set([baseInfo.name, baseInfo.short_name, ...(baseInfo.aliases || [])].filter(Boolean));
    return app.visibleStoryEntries().filter(entry => {
      if (!entryMatchesTime(entry)) return false;
      const names = [...(entry.canonical_places || []), ...(entry.place_names || [])];
      if (names.some(n => tokens.has(n))) return true;
      return (entry.places || []).some(p => p.place_id === placeId || tokens.has(p.name) || tokens.has(p.township));
    });
  }

  function renderPlaceInspector() {
    const indexPanel = byId("place-index-panel");
    const inspector = byId("place-inspector");
    const body = byId("place-inspector-body");
    if (!indexPanel || !inspector || !body) return;

    if (!mapState.selectedKey) {
      mapState.selectedFeature = null;
      indexPanel.hidden = false;
      inspector.hidden = true;
      return;
    }

    if (mapState.selectedKey.startsWith("heritage:")) {
      const hid = mapState.selectedKey.slice("heritage:".length);
      const group = mapState.heritageGroups.get(hid);
      if (!group || !group.items.length) {
        mapState.selectedKey = null;
        mapState.selectedFeature = null;
        indexPanel.hidden = false;
        inspector.hidden = true;
        return;
      }
      const app = getApp();
      const visibleById = new Map((app ? app.visibleStoryEntries() : []).map(e => [e.entry_id, e]));
      const primary = group.items.find(it => it.props.heritage_id === hid) || group.items[0];
      mapState.selectedFeature = {
        info: {
          place_id: primary.props.place_id || primary.props.heritage_id,
          name: primary.props.name,
          category: "heritage_site",
          categoryLabel: "文物保护单位",
          coordinates: [group.lon, group.lat],
          crs: "WGS84",
          precision: primary.props.coord_precision || "approximate_area",
          precisionLabel: PRECISION_LABELS[primary.props.coord_precision] || primary.props.coord_precision || "待核",
          evidence: primary.props.coord_evidence || "",
          isDraft: true
        },
        matchedStories: [],
        approvedPhotos: []
      };

      const renderHeritageItem = item => {
        const p = item.props;
        const st = HERITAGE_LEVEL_STYLES[p.level] || HERITAGE_LEVEL_STYLES["区级"];
        const precLabel = PRECISION_LABELS[p.coord_precision] || p.coord_precision || "无坐标";
        const linkedEntries = (p.linked_entry_ids || []).map(id => visibleById.get(id)).filter(Boolean);
        const linkedHtml = linkedEntries.length
          ? `<h4 class="inspector-section-title">关联知识卡（${p.linked_entry_count || linkedEntries.length} 条）</h4>` +
            linkedEntries.map(entry => {
              const recBadge = app?.recordTypeBadge ? app.recordTypeBadge(entry.record_type) : "";
              return `<article class="inspector-story-card"><div class="badge-row">${recBadge}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h4>${esc(entry.title)}</h4><p>${esc(entry.summary || "")}</p><button type="button" data-open-story="${esc(entry.entry_id)}">阅读全文与出处 ↗</button></article>`;
            }).join("")
          : `<p class="place-empty" style="padding:12px 6px;">暂无直接关联的本地知识卡。</p>`;

        return `
          <section class="heritage-group-card">
            <div class="badge-row">
              <span class="heritage-level-pill" style="background:${st.color};">${esc(p.level)}</span>
              ${p.type ? `<span class="record-badge record-oral">${esc(p.type)}</span>` : ""}
              <span class="draft-badge">${esc(p.heritage_id)}</span>
            </div>
            <h4>${esc(p.name)}</h4>
            <dl class="inspector-meta">
              <div><dt>时代</dt><dd>${esc(p.era_label || "待考")}</dd></div>
              <div><dt>存续状态</dt><dd>${esc(p.status || "现存")}</dd></div>
              <div><dt>地址</dt><dd>${esc(p.address || "待补")}</dd></div>
              <div><dt>定位精度</dt><dd>${esc(precLabel)}${p.coord_precision === "township_center" ? "（镇街中心近似位置）" : ""}</dd></div>
              <div><dt>坐标依据</dt><dd>${esc(p.coord_evidence || "待核")}</dd></div>
              <div><dt>WGS84 坐标</dt><dd>${group.lon.toFixed(5)}°E, ${group.lat.toFixed(5)}°N</dd></div>
            </dl>
            ${linkedHtml}
          </section>
        `;
      };

      const headerTitle = group.items.length > 1
        ? `同坐标文保单位（共 ${group.items.length} 处）`
        : primary.props.name;
      body.innerHTML = `
        <div class="inspector-header">
          <div class="badge-row"><span class="draft-badge">本地文保图层</span></div>
          <h3>${esc(headerTitle)}</h3>
        </div>
        ${group.items.map(renderHeritageItem).join("")}
      `;
      indexPanel.hidden = true;
      inspector.hidden = false;
      return;
    }

    const agg = mapState.aggregatedPlaces.get(mapState.selectedKey);
    const base = mapState.featureLookup.get(mapState.selectedKey);
    if (!agg && !base) {
      mapState.selectedKey = null;
      mapState.selectedFeature = null;
      indexPanel.hidden = false;
      inspector.hidden = true;
      return;
    }

    const info = {
      place_id: agg?.place_id || base.place_id,
      name: agg?.name || base?.name || "章丘地点",
      short_name: base?.short_name || "",
      aliases: [...new Set([...(agg?.aliases || []), ...(base?.aliases || [])])].filter(a => a && a !== (agg?.name || base?.name)),
      category: agg?.category || base?.category || "landmark",
      township: agg?.township || "",
      coordinates: agg?.coordinates || base?.coordinates || null,
      crs: agg?.crs || base?.crs || "WGS84",
      precision: agg?.precision || base?.precision || "approximate_area",
      evidence: agg?.evidence || base?.evidence || "待补充定位依据",
      location_note: agg?.location_note || base?.location_note || "",
      summary: base?.summary || "",
      period_label: base?.period_label || "",
      verified: Boolean(agg?.verified),
      isDraft: Boolean(agg?.isDraft),
      isBaseFeature: Boolean(base?.isBaseFeature && !agg)
    };
    info.categoryLabel = CATEGORY_LABELS[info.category] || info.category;
    info.precisionLabel = PRECISION_LABELS[info.precision] || info.precision;

    const matchedStories = findEntriesForFeature(info.place_id, info);
    const app = getApp();
    const approvedPhotos = [];
    const seenPhotoKeys = new Set();
    matchedStories.forEach(entry => {
      (app?.approvedAssets ? app.approvedAssets(entry) : []).forEach(photo => {
        const key = photo.asset_id || photo.path;
        if (!key || seenPhotoKeys.has(key)) return;
        seenPhotoKeys.add(key);
        approvedPhotos.push({ ...photo, _sourceEntryId: entry.entry_id });
      });
    });
    mapState.selectedFeature = { info, matchedStories, approvedPhotos };

    const badgeHtml = info.verified
      ? `<span class="record-badge record-historical">已核验坐标</span>`
      : info.isDraft
        ? `<span class="draft-badge">草稿坐标 · 待复核</span>`
        : `<span class="record-badge record-oral">公开底图要素</span>`;

    const coordsText = Array.isArray(info.coordinates)
      ? `${info.coordinates[0].toFixed(4)}°E, ${info.coordinates[1].toFixed(4)}°N（${esc(info.crs)}）`
      : "待核验";

    const storiesHtml = matchedStories.length
      ? matchedStories
          .slice(0, 30)
          .map(entry => {
            const recBadge = app?.recordTypeBadge ? app.recordTypeBadge(entry.record_type) : "";
            const colBadge = app?.collationBadge ? app.collationBadge(entry) : "";
            return `<article class="inspector-story-card"><div class="badge-row">${recBadge}${colBadge}</div><p class="eyebrow">${esc(entry.type || "地方故事")} · ${esc(entry.time_label || "年代待考")}</p><h4>${esc(entry.title)}</h4><p>${esc(entry.summary || "")}</p><button type="button" data-open-story="${esc(entry.entry_id)}">阅读全文与出处 ↗</button></article>`;
          })
          .join("")
      : `<p class="place-empty">${app?.localMode ? "当前时期筛选下暂无直接关联条目，可切回“全时段”或“含跨代长存遗址”查看。" : "公开模板暂无已核验文献故事（0 条）。"}</p>`;

    const photosStripHtml = approvedPhotos.length
      ? `<h4 class="inspector-section-title">实景与老照片（${approvedPhotos.length} 张）</h4><div class="inspector-photo-strip">${approvedPhotos
          .slice(0, 12)
          .map((photo, idx) => {
            const yr = photo.time_label || (Number.isFinite(photo.captured_year) ? `${photo.captured_year}年` : "");
            return `<button type="button" class="inspector-photo-thumb" data-open-inspector-photo="${idx}" title="${esc(photo.title || photo.asset_id || "查看照片")}"><img src="${esc(photo.path)}" alt="${esc(photo.title || info.name)}" loading="lazy"><span>${esc(photo.title || info.name)}${yr ? ` · ${esc(yr)}` : ""}</span></button>`;
          })
          .join("")}</div>`
      : "";

    body.innerHTML = `
      <div class="inspector-header">
        <div class="badge-row">${badgeHtml}<span class="record-badge record-oral">${esc(info.categoryLabel)}</span></div>
        <h3>${esc(info.name)}</h3>
      </div>
      <dl class="inspector-meta">
        <div><dt>WGS84 坐标</dt><dd>${esc(coordsText)}</dd></div>
        <div><dt>定位精度</dt><dd>${esc(info.precisionLabel)}</dd></div>
        ${info.aliases.length ? `<div><dt>旧名 / 别名</dt><dd>${esc(info.aliases.join(" / "))}</dd></div>` : ""}
        ${info.period_label ? `<div><dt>沿革时期</dt><dd>${esc(info.period_label)}</dd></div>` : ""}
        ${info.township ? `<div><dt>所属镇街</dt><dd>${esc(info.township)}</dd></div>` : ""}
        <div><dt>定位依据</dt><dd>${esc(info.evidence)}</dd></div>
      </dl>
      ${info.summary || info.location_note ? `<p class="inspector-note">${esc(info.summary || info.location_note)}</p>` : ""}
      <div class="inspector-actions">
        <button type="button" class="secondary-button" id="inspector-copy-link">复制地点深链</button>
        <button type="button" class="secondary-button" id="inspector-share-card">生成地点卡片</button>
        <button type="button" class="primary-button" id="inspector-ask-rag">就此地循证提问 <span>↗</span></button>
      </div>
      ${photosStripHtml}
      <h4 class="inspector-section-title">当期关联文献条目（${matchedStories.length} 条）</h4>
      <div id="place-inspector-stories">${storiesHtml}</div>
    `;

    indexPanel.hidden = true;
    inspector.hidden = false;
  }

  function syncMapHash() {
    const app = getApp();
    if (!app || app.state.view !== "map") return;
    const params = {};
    if (mapState.eraMode === "era" && mapState.activeEraId && mapState.activeEraId !== "all") {
      params.era = mapState.activeEraId;
    } else if (mapState.eraMode === "year") {
      params.year = String(mapState.activeYear);
    }
    if (mapState.selectedKey) {
      params.place = mapState.selectedKey;
    }
    app.updateHash("map", params, true);
  }

  function refreshAll() {
    const stats = rebuildAggregatedPlaces();
    renderTimelineControls(stats);
    renderSeatsLayer();
    renderHeritageLayer();
    renderPlacesLayer();
    // Highlight selected township if applicable
    document.querySelectorAll("#layer-townships .township-poly").forEach(el => {
      el.classList.toggle("is-selected", el.dataset.featureKey === mapState.selectedKey);
    });
    applyLayerVisibility();
    applyViewportTransform();
    renderSidebarIndex(stats);
    renderPlaceInspector();
  }

  function selectFeature(key, opts = {}) {
    if (!key) {
      mapState.selectedKey = null;
      mapState.selectedFeature = null;
      refreshAll();
      if (!opts.silentHash) syncMapHash();
      return;
    }
    mapState.selectedKey = key;
    const agg = mapState.aggregatedPlaces.get(key);
    const base = mapState.featureLookup.get(key);
    const hGroup = key.startsWith("heritage:") ? mapState.heritageGroups.get(key.slice("heritage:".length)) : null;
    const coords = agg?.coordinates || base?.coordinates || (hGroup ? [hGroup.lon, hGroup.lat] : null);
    if (coords && opts.zoom !== false) {
      focusLonLat(coords[0], coords[1], base?.category === "township" ? 1.85 : 2.5);
    }
    refreshAll();
    if (!opts.silentHash) syncMapHash();
  }

  function stopPlayback() {
    if (mapState.playTimer) {
      clearInterval(mapState.playTimer);
      mapState.playTimer = null;
    }
    const btn = byId("map-play-btn");
    if (btn) {
      btn.classList.remove("is-playing");
      btn.setAttribute("aria-pressed", "false");
      btn.textContent = "▶ 演变巡礼";
    }
  }

  function togglePlayback() {
    if (mapState.playTimer) {
      stopPlayback();
      return;
    }
    const eras = getEras();
    if (!eras.length) return;
    let idx = mapState.eraMode === "era" ? eras.findIndex(e => e.era_id === mapState.activeEraId) : -1;
    const step = () => {
      idx += 1;
      if (idx >= eras.length) {
        stopPlayback();
        return;
      }
      setEra(eras[idx].era_id, { fromPlayback: true });
    };
    const btn = byId("map-play-btn");
    if (btn) {
      btn.classList.add("is-playing");
      btn.setAttribute("aria-pressed", "true");
      btn.textContent = "❚❚ 暂停巡礼";
    }
    if (idx === eras.length - 1) idx = -1;
    mapState.playTimer = setInterval(step, 2400);
    step();
  }

  function setEra(eraId, opts = {}) {
    if (!opts.fromPlayback) stopPlayback();
    const eras = getEras();
    if (!eraId || eraId === "all") {
      mapState.eraMode = "all";
      mapState.activeEraId = "all";
      const scrubber = byId("map-year-scrubber");
      if (scrubber) scrubber.value = "1000";
    } else {
      const target = eras.find(e => e.era_id === eraId);
      if (!target) return;
      mapState.eraMode = "era";
      mapState.activeEraId = target.era_id;
      const midYear = addYearsNoZero(target.start_year, Math.floor(yearCountNoZero(target.start_year, target.end_year) / 2));
      mapState.activeYear = midYear;
      const scrubber = byId("map-year-scrubber");
      if (scrubber) scrubber.value = String(yearToSlider(midYear));
    }
    refreshAll();
    if (!opts.silentHash) syncMapHash();
  }

  function setYear(year, opts = {}) {
    stopPlayback();
    const safeYear = Number(year);
    if (!Number.isSafeInteger(safeYear) || safeYear === 0) return;
    mapState.eraMode = "year";
    const eras = getEras();
    mapState.activeYear = Math.max(eras[0].start_year, Math.min(eras[eras.length - 1].end_year, safeYear));
    const era = eraForYear(mapState.activeYear);
    mapState.activeEraId = era ? era.era_id : "all";
    const scrubber = byId("map-year-scrubber");
    if (scrubber && !opts.fromScrubber) {
      scrubber.value = String(yearToSlider(mapState.activeYear));
    }
    refreshAll();
    if (!opts.silentHash) syncMapHash();
  }

  function validLayerFeature(feature) {
    const point = p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite) &&
      p[0] >= DEFAULT_BOUNDS.minLon && p[0] <= DEFAULT_BOUNDS.maxLon &&
      p[1] >= DEFAULT_BOUNDS.minLat && p[1] <= DEFAULT_BOUNDS.maxLat;
    const line = a => Array.isArray(a) && a.length >= 2 && a.every(point);
    const rings = a => Array.isArray(a) && a.length > 0 && a.every(r =>
      line(r) && r.length >= 4 && r[0][0] === r[r.length - 1][0] && r[0][1] === r[r.length - 1][1]);
    const props = feature?.properties;
    if (feature?.type !== "Feature" || !props || (props.center && !point(props.center)) ||
        (props.aliases && !Array.isArray(props.aliases))) return false;
    const geom = feature.geometry;
    const coords = geom?.coordinates;
    switch (geom?.type) {
      case "Point": return point(coords);
      case "LineString": return line(coords);
      case "Polygon": return rings(coords);
      case "MultiLineString": return Array.isArray(coords) && coords.length > 0 && coords.every(line);
      case "MultiPolygon": return Array.isArray(coords) && coords.length > 0 && coords.every(rings);
      default: return false;
    }
  }

  async function loadGeoLayers() {
    const specs = [
      ["townships", "layers/zhangqiu_townships.geojson"],
      ["seats", "layers/ancient_seats.geojson"],
      ["water", "layers/water_and_springs.geojson"],
      ["greatwall", "layers/qi_great_wall.geojson"]
    ];
    const results = await Promise.allSettled(
      specs.map(async ([key, url]) => {
        const resp = await fetch(url, { cache: "no-store", redirect: "error", mode: "same-origin" });
        if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
        const json = await resp.json();
        if (json?.type !== "FeatureCollection" || !Array.isArray(json.features) ||
            !json.features.every(validLayerFeature)) throw new Error("Invalid map layer");
        return [key, json];
      })
    );
    let loadedCount = 0;
    results.forEach(res => {
      if (res.status === "fulfilled") {
        const [key, data] = res.value;
        mapState.layers[key] = data;
        loadedCount += 1;
      }
    });
    mapState.layersLoaded = true;
    computeProjection();
    renderBaseLayers();
    renderHillshadeLayer();
    renderHistoricMapLayer();

    const statusLine = byId("map-status-line");
    if (statusLine) {
      statusLine.textContent = loadedCount > 0
        ? `WGS84 本地矢量投影（36.72°N 等距校准）· 已加载 ${loadedCount}/4 组公开底图，支持滚轮缩放、拖拽平移与键鼠交互。`
        : "WGS84 本地矢量投影 · 基础 GeoJSON 底图待生成，当前仅展示文献坐标点位。";
    }
    refreshAll();
    if (mapState.pendingRouteParams) {
      const pending = mapState.pendingRouteParams;
      mapState.pendingRouteParams = null;
      applyRouteParams(pending);
    }
  }

  async function loadHillshadeLayer() {
    try {
      const resp = await fetch("layers/hillshade.json", { cache: "no-store", redirect: "error", mode: "same-origin" });
      if (!resp.ok) return;
      const meta = await resp.json();
      const b = meta?.bounds;
      if (!b || ![b.minLon, b.maxLon, b.minLat, b.maxLat].every(Number.isFinite) ||
          !(b.minLon < b.maxLon && b.minLat < b.maxLat) ||
          typeof meta.attribution !== "string" || !meta.attribution.trim()) {
        return;
      }
      mapState.hillshadeMeta = meta;
      const btn = document.querySelector('#map-layer-bar [data-layer="hillshade"]');
      if (btn) btn.hidden = false;
      const attrEl = byId("map-attribution");
      if (attrEl) {
        attrEl.textContent = `地形晕渲数据署名：${meta.attribution}`;
        attrEl.hidden = false;
      }
      renderHillshadeLayer();
      applyLayerVisibility();
    } catch {
      // Optional hillshade basemap: fail silently if unavailable
    }
  }

  async function loadHeritageLayer() {
    if (!getApp()?.localMode) return;
    try {
      const resp = await fetch("data/heritage_sites.local.json", { cache: "no-store", redirect: "error", mode: "same-origin" });
      if (!resp.ok) return;
      const data = await resp.json();
      if (data?.type !== "FeatureCollection" || !Array.isArray(data.features)) return;
      mapState.heritage = data;
      const btn = document.querySelector('#map-layer-bar [data-layer="heritage"]');
      if (btn) btn.hidden = false;
      renderHeritageLayer();
      applyLayerVisibility();
      applyViewportTransform();
    } catch {
      // Optional local-only heritage layer: fail silently if unavailable
    }
  }

  async function loadHistoricMapsLayer() {
    if (!getApp()?.localMode) return;
    try {
      const resp = await fetch("data/historic_maps.local.json", { cache: "no-store", redirect: "error", mode: "same-origin" });
      if (!resp.ok) return;
      const data = await resp.json();
      const maps = Array.isArray(data?.maps)
        ? data.maps.filter(m =>
            m &&
            typeof m.map_id === "string" &&
            typeof m.image === "string" &&
            m.image.startsWith("local/historic_maps/") &&
            Array.isArray(m.affine) &&
            m.affine.length === 6 &&
            m.affine.every(Number.isFinite)
          )
        : [];
      if (!maps.length) return;
      mapState.historicMaps = maps;
      if (!mapState.activeHistoricMapId || !maps.some(m => m.map_id === mapState.activeHistoricMapId)) {
        const defaultMap = maps.find(m => m.map_id.includes("daoguang")) || maps[0];
        mapState.activeHistoricMapId = defaultMap.map_id;
      }
      const sel = byId("historic-map-select");
      if (sel) {
        sel.innerHTML = maps
          .map(m => `<option value="${esc(m.map_id)}">${esc(m.title)}</option>`)
          .join("");
        sel.value = mapState.activeHistoricMapId;
      }
      const btn = document.querySelector('#map-layer-bar [data-layer="historic"]');
      if (btn) btn.hidden = false;
      renderHistoricMapLayer();
      applyLayerVisibility();
    } catch {
      // Optional local-only historic map overlay: fail silently if unavailable
    }
  }

  function bindSvgInteractions() {
    const svg = byId("spacetime-svg");
    if (!svg) return;

    svg.addEventListener("wheel", event => {
      event.preventDefault();
      const [sx, sy] = clientToSvgPoint(event.clientX, event.clientY);
      const factor = event.deltaY < 0 ? 1.18 : 1 / 1.18;
      zoomAtSvgPoint(sx, sy, factor);
    }, { passive: false });

    svg.addEventListener("pointerdown", event => {
      if (event.button !== 0 && event.pointerType === "mouse") return;
      const featureEl = event.target.closest("[data-feature-key]");
      mapState.downFeatureKey = featureEl?.dataset.featureKey || null;
      mapState.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
      mapState.didDrag = false;
      try {
        (featureEl || svg).setPointerCapture?.(event.pointerId);
      } catch {
        // Ignore NotFoundError for synthetic or already-released pointers
      }
      if (mapState.pointers.size === 1) {
        mapState.dragOrigin = {
          clientX: event.clientX,
          clientY: event.clientY,
          tx: mapState.viewport.tx,
          ty: mapState.viewport.ty
        };
        mapState.pinchStart = null;
      } else if (mapState.pointers.size === 2) {
        const pts = [...mapState.pointers.values()];
        const dist = Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y);
        const midX = (pts[0].x + pts[1].x) / 2;
        const midY = (pts[0].y + pts[1].y) / 2;
        const [sx, sy] = clientToSvgPoint(midX, midY);
        mapState.pinchStart = {
          dist: Math.max(10, dist),
          scale: mapState.viewport.scale,
          wx: (sx - mapState.viewport.tx) / mapState.viewport.scale,
          wy: (sy - mapState.viewport.ty) / mapState.viewport.scale
        };
        mapState.dragOrigin = null;
      }
    });

    svg.addEventListener("pointermove", event => {
      const [sx, sy] = clientToSvgPoint(event.clientX, event.clientY);
      const wx = (sx - mapState.viewport.tx) / mapState.viewport.scale;
      const wy = (sy - mapState.viewport.ty) / mapState.viewport.scale;
      const [lon, lat] = unproject(wx, wy);
      const coordsEl = byId("map-coords-readout");
      if (coordsEl && Number.isFinite(lon) && Number.isFinite(lat)) {
        coordsEl.textContent = `WGS84 ${lon.toFixed(3)}°E, ${lat.toFixed(3)}°N`;
      }

      if (mapState.pointers.has(event.pointerId)) {
        mapState.pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
        if (mapState.pointers.size === 1 && mapState.dragOrigin) {
          const dxClient = event.clientX - mapState.dragOrigin.clientX;
          const dyClient = event.clientY - mapState.dragOrigin.clientY;
          if (!mapState.didDrag && Math.hypot(dxClient, dyClient) > 5) {
            mapState.didDrag = true;
            svg.classList.add("is-panning");
            document.body.classList.add("is-map-panning");
            window.getSelection?.()?.removeAllRanges?.();
            hideTooltip();
          }
          if (mapState.didDrag) {
            if (event.pointerType === "mouse") event.preventDefault();
            const [ox, oy] = clientToSvgPoint(mapState.dragOrigin.clientX, mapState.dragOrigin.clientY);
            mapState.viewport.tx = mapState.dragOrigin.tx + sx - ox;
            mapState.viewport.ty = mapState.dragOrigin.ty + sy - oy;
            applyViewportTransform();
          }
        } else if (mapState.pointers.size === 2 && mapState.pinchStart) {
          mapState.didDrag = true;
          hideTooltip();
          const pts = [...mapState.pointers.values()];
          const dist = Math.max(10, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
          const midX = (pts[0].x + pts[1].x) / 2;
          const midY = (pts[0].y + pts[1].y) / 2;
          const [msx, msy] = clientToSvgPoint(midX, midY);
          const nextScale = Math.max(0.85, Math.min(MAX_SCALE, mapState.pinchStart.scale * (dist / mapState.pinchStart.dist)));
          mapState.viewport.scale = nextScale;
          mapState.viewport.tx = msx - mapState.pinchStart.wx * nextScale;
          mapState.viewport.ty = msy - mapState.pinchStart.wy * nextScale;
          applyViewportTransform();
        }
        return;
      }

      // Hover tooltip when not dragging
      const target = event.target?.closest?.("[data-feature-key]");
      if (target) {
        showTooltip(event.clientX, event.clientY, target.dataset.tipTitle || "", target.dataset.tipSub || "");
      } else {
        hideTooltip();
      }
    });

    function endPointer(event) {
      if (!mapState.pointers.delete(event.pointerId)) return;
      if (mapState.pointers.size === 1) {
        const point = mapState.pointers.values().next().value;
        mapState.dragOrigin = { clientX: point.x, clientY: point.y, tx: mapState.viewport.tx, ty: mapState.viewport.ty };
        mapState.pinchStart = null;
      } else if (mapState.pointers.size === 0) {
        svg.classList.remove("is-panning");
        document.body.classList.remove("is-map-panning");
        mapState.dragOrigin = null;
        mapState.pinchStart = null;
      }
    }

    svg.addEventListener("pointerup", endPointer);
    svg.addEventListener("pointercancel", endPointer);
    svg.addEventListener("lostpointercapture", endPointer);
    svg.addEventListener("pointerleave", () => {
      if (!mapState.pointers.size) hideTooltip();
    });

    svg.addEventListener("click", event => {
      if (mapState.didDrag) {
        mapState.didDrag = false;
        mapState.downFeatureKey = null;
        return;
      }
      const target = event.target?.closest?.("[data-feature-key]");
      const featureKey = target?.dataset.featureKey || mapState.downFeatureKey;
      mapState.downFeatureKey = null;
      if (!featureKey) return;
      if (target?.dataset.clusterExpand === "1" && mapState.viewport.scale < 3.4) {
        const agg = mapState.aggregatedPlaces.get(featureKey);
        if (agg?.coordinates) {
          focusLonLat(agg.coordinates[0], agg.coordinates[1], Math.max(4.5, mapState.viewport.scale * 1.85));
        }
        selectFeature(featureKey, { zoom: false });
        return;
      }
      selectFeature(featureKey, { zoom: true });
    });

    svg.addEventListener("keydown", event => {
      const feature = event.target.closest("[data-feature-key]");
      if (feature && (event.key === "Enter" || event.key === " ")) {
        event.preventDefault();
        selectFeature(feature.dataset.featureKey, { zoom: true });
        byId("place-inspector-back")?.focus();
        return;
      }
      const step = 64;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        mapState.viewport.tx += step;
        applyViewportTransform();
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        mapState.viewport.tx -= step;
        applyViewportTransform();
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        mapState.viewport.ty += step;
        applyViewportTransform();
      } else if (event.key === "ArrowDown") {
        event.preventDefault();
        mapState.viewport.ty -= step;
        applyViewportTransform();
      } else if (event.key === "+" || event.key === "=") {
        event.preventDefault();
        zoomAtSvgPoint(VIEW_W / 2, VIEW_H / 2, 1.25);
      } else if (event.key === "-" || event.key === "_") {
        event.preventDefault();
        zoomAtSvgPoint(VIEW_W / 2, VIEW_H / 2, 1 / 1.25);
      } else if (event.key === "0" || event.key === "Home") {
        event.preventDefault();
        resetViewport();
      } else if (event.key === "Escape") {
        selectFeature(null);
      }
    });
  }

  function bindUiControls() {
    byId("map-zoom-in")?.addEventListener("click", () => zoomAtSvgPoint(VIEW_W / 2, VIEW_H / 2, 1.3));
    byId("map-zoom-out")?.addEventListener("click", () => zoomAtSvgPoint(VIEW_W / 2, VIEW_H / 2, 1 / 1.3));
    byId("map-zoom-reset")?.addEventListener("click", resetViewport);
    byId("map-play-btn")?.addEventListener("click", togglePlayback);
    byId("map-reset-era")?.addEventListener("click", () => setEra("all"));

    byId("map-era-pills")?.addEventListener("click", event => {
      const btn = event.target.closest("[data-era]");
      if (!btn) return;
      setEra(btn.dataset.era);
    });

    byId("map-year-scrubber")?.addEventListener("input", event => {
      const year = sliderToYear(Number(event.target.value));
      setYear(year, { fromScrubber: true });
    });

    byId("map-focus-toggle")?.addEventListener("click", event => {
      const btn = event.target.closest("[data-focus]");
      if (!btn) return;
      mapState.focusMode = btn.dataset.focus === "focal" ? "focal" : "all";
      refreshAll();
    });

    byId("map-layer-bar")?.addEventListener("click", event => {
      const btn = event.target.closest("[data-layer]");
      if (!btn) return;
      const key = btn.dataset.layer;
      if (Object.prototype.hasOwnProperty.call(mapState.layerVisibility, key)) {
        mapState.layerVisibility[key] = !mapState.layerVisibility[key];
        applyLayerVisibility();
        cullOverlappingLabels();
      }
    });

    byId("heritage-filter-bar")?.addEventListener("click", event => {
      const btn = event.target.closest("[data-heritage-filter]");
      if (!btn) return;
      const key = btn.dataset.heritageFilter;
      if (key === "district" || key === "vanished") {
        mapState.heritageShow[key] = !mapState.heritageShow[key];
        renderHeritageLayer();
        applyViewportTransform();
      }
    });

    byId("historic-map-select")?.addEventListener("change", event => {
      mapState.activeHistoricMapId = event.target.value;
      renderHistoricMapLayer();
    });

    byId("historic-map-opacity")?.addEventListener("input", event => {
      const pct = Math.max(10, Math.min(100, Number(event.target.value) || 60));
      mapState.historicOpacity = pct / 100;
      const valEl = byId("historic-map-opacity-val");
      if (valEl) valEl.textContent = `${pct}%`;
      const img = byId("layer-historic")?.querySelector("image");
      if (img) img.setAttribute("opacity", mapState.historicOpacity.toFixed(2));
    });

    byId("historic-map-jump-era")?.addEventListener("click", () => {
      const active = activeHistoricMap();
      if (active && Number.isSafeInteger(active.era_year) && active.era_year !== 0) {
        setYear(active.era_year);
      }
    });

    byId("place-search")?.addEventListener("input", () => {
      const stats = rebuildAggregatedPlaces();
      renderSidebarIndex(stats);
    });

    byId("place-list")?.addEventListener("click", event => {
      const btn = event.target.closest("[data-select-place]");
      if (btn) selectFeature(btn.dataset.selectPlace, { zoom: true });
    });

    byId("place-inspector-back")?.addEventListener("click", () => {
      selectFeature(null);
      byId("spacetime-svg")?.focus();
    });

    byId("place-inspector-body")?.addEventListener("click", event => {
      const photoBtn = event.target.closest("[data-open-inspector-photo]");
      if (photoBtn && mapState.selectedFeature?.approvedPhotos) {
        const idx = Number(photoBtn.dataset.openInspectorPhoto);
        const photos = mapState.selectedFeature.approvedPhotos;
        if (photos[idx]) getApp()?.openPhotoLightbox?.(photos[idx], { gallery: photos, index: idx });
        return;
      }
      const storyBtn = event.target.closest("[data-open-story]");
      if (storyBtn) {
        getApp()?.showStory(storyBtn.dataset.openStory);
        return;
      }
      if (event.target.closest("#inspector-copy-link") && mapState.selectedFeature) {
        const params = new URLSearchParams();
        if (mapState.eraMode === "era" && mapState.activeEraId !== "all") params.set("era", mapState.activeEraId);
        if (mapState.eraMode === "year") params.set("year", String(mapState.activeYear));
        params.set("place", mapState.selectedKey);
        const url = `${location.origin}${location.pathname}${location.search}#map?${params.toString()}`;
        getApp()?.copyText(url, "已复制地点深链");
        return;
      }
      if (event.target.closest("#inspector-share-card") && mapState.selectedFeature) {
        const era = currentEraObj();
        window.ZhangqiuShareCard?.openForPlace(
          mapState.selectedFeature.info,
          mapState.selectedFeature.matchedStories,
          mapState.eraMode === "all" ? "全时段" : (era?.short_label || "")
        );
        return;
      }
      if (event.target.closest("#inspector-ask-rag") && mapState.selectedFeature) {
        const rawName = mapState.selectedFeature.info.name || "";
        const name = rawName.replace(/（[^）]*）|\([^)]*\)/g, "").trim() || rawName;
        const eraId = mapState.eraMode !== "all" ? (currentEraObj()?.era_id || "") : "";
        window.ZhangqiuRagAssistant?.open({
          placeName: name,
          eraId,
          question: `${name}有哪些历史文献记载与沿革？`
        });
      }
    });

    window.addEventListener("resize", () => {
      if (getApp()?.state?.view === "map") {
        cullOverlappingLabels();
        updateScaleBar();
      }
    });
  }

  function applyRouteParams(params) {
    if (!params) return;
    if (!mapState.layersLoaded || !getApp()?.state.dataLoaded) {
      mapState.pendingRouteParams = new URLSearchParams(params);
      return;
    }
    const era = params.get("era");
    const year = params.get("year");
    const place = params.get("place");
    if (era) {
      setEra(era, { silentHash: true });
    } else if (year && /^-?[1-9]\d*$/.test(year) && Number.isSafeInteger(Number(year))) {
      setYear(Number(year), { silentHash: true });
    } else if (mapState.eraMode !== "all") {
      setEra("all", { silentHash: true });
    }
    if (place || mapState.selectedKey) selectFeature(place, { zoom: true, silentHash: true });
  }

  function init() {
    if (mapState.initialized) return;
    mapState.initialized = true;
    bindSvgInteractions();
    bindUiControls();
    loadGeoLayers();
    loadHillshadeLayer();
    loadHeritageLayer();
    loadHistoricMapsLayer();
  }

  function onDataLoaded() {
    if (!mapState.initialized) init();
    refreshAll();
    if (mapState.pendingRouteParams) {
      const pending = mapState.pendingRouteParams;
      mapState.pendingRouteParams = null;
      applyRouteParams(pending);
    }
  }

  function onViewChange(nextView) {
    if (nextView !== "map") {
      stopPlayback();
      mapState.pendingRouteParams = null;
      mapState.pointers.clear();
      mapState.dragOrigin = mapState.pinchStart = null;
      mapState.downFeatureKey = null;
      byId("spacetime-svg")?.classList.remove("is-panning");
      document.body.classList.remove("is-map-panning");
      hideTooltip();
    } else {
      cullOverlappingLabels();
      updateScaleBar();
    }
  }

  window.ZhangqiuSpacetimeMap = {
    init,
    onDataLoaded,
    onViewChange,
    applyRouteParams,
    selectFeature,
    setEra,
    setYear,
    getCurrentEraId: () => (mapState.eraMode === "all" ? "" : currentEraObj()?.era_id || ""),
    getSelectedPlace: () => mapState.selectedFeature?.info || null
  };
})();
