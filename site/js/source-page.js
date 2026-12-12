"use strict";

window.ZhangqiuSourcePage = (() => {
  const byId = id => document.getElementById(id);
  const dialog = byId("scan-dialog"), image = byId("scan-image");
  const progress = byId("scan-progress"), fit = byId("scan-fit");
  const viewer = createImageViewer(byId("scan-stage"), image, fit);
  let request, objectUrl;
  viewer.init();

  function release() {
    request?.abort();
    viewer.reset();
    image.removeAttribute("src");
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    fit.hidden = image.hidden = true;
  }
  dialog.addEventListener("close", () => { if (!dialog.open) release(); });

  async function show(source, page) {
    const app = window.ZhangqiuApp;
    if (!app?.localMode || !Number.isSafeInteger(page) || page < 1 || source?.page_kind !== "pdf") return;
    release();
    const label = app.pageLabel(source, page);
    byId("scan-title").textContent = source.short_title || source.title;
    byId("scan-meta").textContent = `${label} · 仅供本机核对`;
    progress.hidden = false;
    progress.textContent = "正在核对原件并读取书影，首次打开可能稍慢…";
    if (!dialog.open) dialog.showModal();
    const controller = new AbortController();
    request = controller;
    try {
      const response = await fetch("/api/page", {
        method: "POST", mode: "same-origin", redirect: "error", cache: "no-store", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ source_id: source.source_id, physical_page: page })
      });
      if (!response.ok || response.headers.get("Content-Type") !== "image/jpeg") throw new Error("missing page");
      const blob = await response.blob();
      if (controller.signal.aborted) return;
      if (Number(response.headers.get("X-Volume-Count")) > 1) {
        const volume = response.headers.get("X-Volume-Number"), n = response.headers.get("X-Volume-Page");
        byId("scan-meta").textContent = `合订第 ${page} 页 · 第 ${volume} 册第 ${n} 页 · 按分册页段映射`;
      }
      image.alt = `${source.title} · ${label}`;
      objectUrl = URL.createObjectURL(blob);
      image.src = objectUrl;
      await image.decode();
      if (controller.signal.aborted) return;
      progress.hidden = true;
      fit.hidden = image.hidden = false;
      byId("scan-stage").focus({ preventScroll: true });
    } catch {
      if (controller.signal.aborted) return;
      progress.textContent = "暂时无法核对这一页。请确认原件所在盘可用，文件与登记版本一致。";
    }
  }

  return { show };
})();
