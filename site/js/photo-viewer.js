"use strict";

function createImageViewer(stage, img, fit) {
  const zoomed = () => stage.classList.contains("is-zoomed");

  function reset() {
    stage.classList.remove("is-zoomed");
    img.style.removeProperty("width");
    img.style.removeProperty("height");
    fit.textContent = "放大细看";
    fit.setAttribute("aria-pressed", "false");
    stage.scrollTo(0, 0);
  }

  function toggle(event) {
    if (zoomed()) return reset();
    if (!img.complete || !img.naturalWidth) return;
    const r = img.getBoundingClientRect();
    const x = event?.target === img ? event.clientX - r.left : r.width / 2;
    const y = event?.target === img ? event.clientY - r.top : r.height / 2;
    const factor = Math.min(4, Math.max(2, img.naturalWidth / r.width));
    img.style.width = r.width * factor + "px";
    img.style.height = r.height * factor + "px";
    stage.classList.add("is-zoomed");
    stage.scrollTo(x * factor - stage.clientWidth / 2, y * factor - stage.clientHeight / 2);
    fit.textContent = "还原整图";
    fit.setAttribute("aria-pressed", "true");
    stage.focus({ preventScroll: true });
  }

  function init(step) {
    let drag = null, moved = false;
    fit.onclick = toggle;
    stage.addEventListener("pointerdown", e => {
      if (!e.isPrimary || e.button) return;
      drag = { x: e.clientX, y: e.clientY, left: stage.scrollLeft, top: stage.scrollTop, id: e.pointerId };
      moved = false;
      if (zoomed() && e.pointerType === "mouse") stage.setPointerCapture(e.pointerId);
    });
    stage.addEventListener("pointermove", e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = drag.x - e.clientX, dy = drag.y - e.clientY;
      if (Math.hypot(dx, dy) > 5) moved = true;
      if (zoomed() && e.pointerType === "mouse") stage.scrollTo(drag.left + dx, drag.top + dy);
    });
    stage.addEventListener("pointerup", e => {
      if (!drag || drag.id !== e.pointerId) return;
      const dx = drag.x - e.clientX, dy = drag.y - e.clientY;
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
    stage.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); }
    });
    window.addEventListener("resize", () => { if (zoomed()) reset(); });
  }

  return { init, reset, zoomed };
}

window.ZhangqiuPhotoViewer = createImageViewer(
  document.getElementById("photo-stage"), document.getElementById("photo-lightbox-img"), document.getElementById("photo-fit")
);
