"use strict";

function createImageViewer(stage, img, fit, controls = {}) {
  const MIN_SCALE = 1;
  const MAX_SCALE = 8;
  const ZOOM_STEP = 1.5;
  const PAN_STEP = 84;
  const { zoomInBtn = null, zoomOutBtn = null, levelEl = null } = controls || {};
  let scale = 1;
  let baseWidth = 0;
  let baseHeight = 0;

  const zoomed = () => scale > 1.01 || stage.classList.contains("is-zoomed");

  function maxScale() {
    if (!img.naturalWidth || !baseWidth) return 4;
    return Math.min(MAX_SCALE, Math.max(4, (img.naturalWidth / baseWidth) * 1.5));
  }

  function syncControls() {
    const active = zoomed();
    if (fit) {
      fit.textContent = active ? "还原整图" : "放大细看";
      fit.setAttribute("aria-pressed", String(active));
    }
    if (levelEl) levelEl.textContent = `${Math.round(scale * 100)}%`;
    if (zoomOutBtn) zoomOutBtn.disabled = !active;
    if (zoomInBtn) zoomInBtn.disabled = active && scale >= maxScale() - 0.02;
  }

  function reset() {
    scale = 1;
    baseWidth = 0;
    baseHeight = 0;
    stage.classList.remove("is-zoomed");
    img.style.removeProperty("width");
    img.style.removeProperty("height");
    stage.scrollTo(0, 0);
    syncControls();
  }

  function measureBase() {
    const r = img.getBoundingClientRect();
    if (r.width > 0 && r.height > 0) {
      baseWidth = r.width;
      baseHeight = r.height;
      return true;
    }
    if (stage.clientWidth > 0 && stage.clientHeight > 0 && img.naturalWidth > 0 && img.naturalHeight > 0) {
      const ratio = Math.min(stage.clientWidth / img.naturalWidth, stage.clientHeight / img.naturalHeight, 1);
      baseWidth = Math.max(1, img.naturalWidth * ratio);
      baseHeight = Math.max(1, img.naturalHeight * ratio);
      return true;
    }
    return false;
  }

  function applyScale(nextScale, event) {
    if (!img.complete || !img.naturalWidth) return false;
    const wasZoomed = zoomed();
    if (!wasZoomed && !measureBase()) return false;
    if (!baseWidth || !baseHeight) return false;

    const limit = maxScale();
    const clamped = Math.min(limit, Math.max(MIN_SCALE, nextScale));
    if (clamped <= 1.02) {
      reset();
      return true;
    }

    let fx = 0.5;
    let fy = 0.5;
    const rect = img.getBoundingClientRect();
    if (event && typeof event.clientX === "number" && rect.width > 0 && rect.height > 0) {
      if (event.target === img) {
        fx = Math.min(1, Math.max(0, (event.clientX - rect.left) / rect.width));
        fy = Math.min(1, Math.max(0, (event.clientY - rect.top) / rect.height));
      } else if (wasZoomed) {
        const sRect = stage.getBoundingClientRect();
        const cx = event.clientX - sRect.left + stage.scrollLeft;
        const cy = event.clientY - sRect.top + stage.scrollTop;
        fx = Math.min(1, Math.max(0, cx / (baseWidth * scale)));
        fy = Math.min(1, Math.max(0, cy / (baseHeight * scale)));
      }
    } else if (wasZoomed) {
      fx = Math.min(1, Math.max(0, (stage.scrollLeft + stage.clientWidth / 2) / (baseWidth * scale)));
      fy = Math.min(1, Math.max(0, (stage.scrollTop + stage.clientHeight / 2) / (baseHeight * scale)));
    }

    scale = clamped;
    const nextW = Math.round(baseWidth * scale);
    const nextH = Math.round(baseHeight * scale);
    img.style.width = `${nextW}px`;
    img.style.height = `${nextH}px`;
    stage.classList.add("is-zoomed");
    stage.scrollTo(
      Math.max(0, fx * nextW - stage.clientWidth / 2),
      Math.max(0, fy * nextH - stage.clientHeight / 2)
    );
    syncControls();
    stage.focus({ preventScroll: true });
    return true;
  }

  function zoomIn(event) {
    if (!img.complete || !img.naturalWidth) return false;
    if (!zoomed()) {
      if (!measureBase()) return false;
      const initial = Math.min(3, Math.max(2, Math.min(2.5, img.naturalWidth / baseWidth)));
      return applyScale(initial, event);
    }
    return applyScale(scale * ZOOM_STEP, event);
  }

  function zoomOut(event) {
    if (!zoomed()) return false;
    const target = scale / ZOOM_STEP;
    if (target <= 1.12) {
      reset();
      return true;
    }
    return applyScale(target, event);
  }

  function toggle(event) {
    if (zoomed()) {
      reset();
      return true;
    }
    return zoomIn(event);
  }

  function panBy(dx, dy) {
    if (!zoomed()) return false;
    stage.scrollTo(
      Math.max(0, stage.scrollLeft + dx),
      Math.max(0, stage.scrollTop + dy)
    );
    return true;
  }

  function init(step) {
    let drag = null;
    let moved = false;
    if (fit) fit.onclick = e => toggle(e);
    if (zoomInBtn) zoomInBtn.addEventListener("click", () => zoomIn());
    if (zoomOutBtn) zoomOutBtn.addEventListener("click", () => zoomOut());
    img.addEventListener("load", syncControls);

    stage.addEventListener("pointerdown", e => {
      if (!e.isPrimary || e.button) return;
      drag = { x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop, id: e.pointerId };
      moved = false;
      if (zoomed() && e.pointerType === "mouse") stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener("pointermove", e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = drag.x - e.clientX;
      const dy = drag.y - e.clientY;
      if (Math.hypot(dx, dy) > 5) moved = true;
      if (zoomed() && e.pointerType === "mouse") stage.scrollTo(drag.left + dx, drag.top + dy);
    });
    stage.addEventListener("pointerup", e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = drag.x - e.clientX;
      const dy = drag.y - e.clientY;
      drag = null;
      if (step && Math.abs(dx) > 48 && Math.abs(dx) > Math.abs(dy) * 1.3 && !zoomed()) {
        moved = true;
        step(dx > 0 ? 1 : -1);
      }
    });
    stage.addEventListener("pointercancel", () => { drag = null; });
    stage.addEventListener("lostpointercapture", () => { drag = null; });
    stage.addEventListener("click", e => {
      if (!moved && (e.target === img || zoomed())) toggle(e);
    });
    stage.addEventListener("wheel", e => {
      if (!img.complete || !img.naturalWidth) return;
      if (e.ctrlKey || e.metaKey || Math.abs(e.deltaY) >= Math.abs(e.deltaX)) {
        e.preventDefault();
        if (e.deltaY < 0) zoomIn(e);
        else if (e.deltaY > 0) zoomOut(e);
      }
    }, { passive: false });
    stage.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        toggle();
        return;
      }
      if (e.key === "+" || e.key === "=") {
        e.preventDefault();
        zoomIn();
        return;
      }
      if (e.key === "-" || e.key === "_") {
        e.preventDefault();
        zoomOut();
        return;
      }
      if (e.key === "0") {
        e.preventDefault();
        reset();
        return;
      }
      if (zoomed() && !e.shiftKey) {
        if (e.key === "ArrowLeft") { e.preventDefault(); panBy(-PAN_STEP, 0); }
        else if (e.key === "ArrowRight") { e.preventDefault(); panBy(PAN_STEP, 0); }
        else if (e.key === "ArrowUp") { e.preventDefault(); panBy(0, -PAN_STEP); }
        else if (e.key === "ArrowDown") { e.preventDefault(); panBy(0, PAN_STEP); }
      }
    });
    window.addEventListener("resize", () => { if (zoomed()) reset(); });
    syncControls();
  }

  return { init, reset, zoomIn, zoomOut, toggle, panBy, zoomed, getScale: () => scale };
}

window.ZhangqiuPhotoViewer = createImageViewer(
  document.getElementById("photo-stage"),
  document.getElementById("photo-lightbox-img"),
  document.getElementById("photo-fit"),
  {
    zoomInBtn: document.getElementById("photo-zoom-in"),
    zoomOutBtn: document.getElementById("photo-zoom-out"),
    levelEl: document.getElementById("photo-zoom-level")
  }
);
