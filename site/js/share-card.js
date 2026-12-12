"use strict";

(function () {
  const SERIF_FONT = '"Noto Serif CJK SC", "Source Han Serif SC", "Songti SC", "STSong", SimSun, "Microsoft YaHei", Georgia, serif';
  const SANS_FONT = '"Noto Sans CJK SC", "PingFang SC", "Microsoft YaHei", sans-serif';

  const RECORD_STYLES = {
    historical_record: { label: "史料记载", bg: "#e6efe8", border: "#b8c9bc", color: "#3f5c47" },
    oral_history: { label: "口述回忆", bg: "#e8edf3", border: "#bfc8d4", color: "#465a73" },
    folklore: { label: "民间传说 · 非信史", bg: "#f6e6e0", border: "#dfb8ab", color: "#9a4329" }
  };

  let currentTextSummary = "";
  let currentFilename = "zhangqiu-card.png";
  let bound = false;

  function getApp() {
    return window.ZhangqiuApp || null;
  }

  function formatCitationLine(cit, concise = false) {
    const page = cit.physical_page ?? cit.pdf_page;
    const source = getApp().state.sources.get(cit.source_id);
    const parts = [source?.short_title || source?.title || cit.source_id || "地方文献"];
    if (page) parts.push(getApp().pageLabel(source, page));
    if (cit.printed_page) parts.push(`印刷页 ${cit.printed_page}`);
    if (!concise && cit.section) parts.push(cit.section);
    if (cit.basis === "collation") parts.push("校勘旁证");
    if (cit.anchor_kind === "image") parts.push("图版待核");
    return parts.join(" · ");
  }

  function storyEvidence(entry) {
    const citations = entry.citations || [];
    const index = new Map(citations.map(c => [`${c.source_id}/${c.physical_page ?? c.pdf_page}`, c]));
    const numbered = [];
    let missing = false;
    const summary = (entry.summary || entry.body || "").trim()
      .replace(/(ZQ-S\d{3})\s*p\.\s*(\d{1,4})(?!\d)/gi, (_, id, page) => {
        const c = index.get(`${id.toUpperCase()}/${Number(page)}`);
        if (!c) { missing = true; return "〔出处待核〕"; }
        if (!numbered.includes(c)) numbered.push(c);
        return `[${numbered.indexOf(c) + 1}]`;
      })
      .replace(/[（(]\s*(\[\d+\](?:\s*[、，,;；]\s*\[\d+\])*)\s*[）)]/g, "$1")
      .replace(/[*\x60]/g, "");
    const warnings = [];
    if (missing || entry.local_review?.unlinked?.length) warnings.push("原稿中有出处待核。");
    if (entry.collation_notes?.some(n => n.principle === "P1")) warnings.push("文献有异文或订正，须对照原书。");
    const inline = numbered.length > 0;
    const refs = inline ? numbered : citations.slice(0, 4);
    return {
      summary,
      heading: inline ? "摘要所引文献" : citations.length > refs.length ? "部分文献出处" : "文献出处",
      items: refs.map((c, i) => (inline ? `[${i + 1}] ` : "") + formatCitationLine(c, inline)),
      caution: warnings.join("")
    };
  }

  function buildStoryPlainText(entry, evidence = storyEvidence(entry)) {
    const rec = RECORD_STYLES[entry.record_type] || RECORD_STYLES.historical_record;
    const isDraft = entry.status !== "published" || entry.verification_status !== "reviewed";
    const places = (entry.place_names || []).slice(0, 6).join("、") || "章丘";
    const lines = [
      `【AI 章丘 · ${rec.label}】${entry.title || ""}`,
      `${entry.time_label || "年代待考"} ｜ ${places}`,
      "", evidence.summary, "", evidence.heading,
      ...(evidence.items.length ? evidence.items : ["待补出处"])
    ];
    if (evidence.caution) lines.push("", evidence.caution);
    if (isDraft) lines.push("", "本地整理草稿 · 尚待核对，请勿转发。");
    return lines.join("\n");
  }

  function buildPlacePlainText(placeInfo, matchedStories, eraLabel) {
    const isDraft = Boolean(placeInfo.isDraft || matchedStories?.some(entry => entry.status !== "published" || entry.verification_status !== "reviewed"));
    const coords = Array.isArray(placeInfo.coordinates)
      ? `WGS84 ${Number(placeInfo.coordinates[0]).toFixed(4)}°E, ${Number(placeInfo.coordinates[1]).toFixed(4)}°N`
      : "坐标待核验";
    const aliases = (placeInfo.aliases || []).filter(Boolean).join(" / ");
    const lines = [
      `【AI 章丘 · 地点卡】${placeInfo.name || ""}${eraLabel ? `（${eraLabel}）` : ""}`,
      `坐标：${coords}${placeInfo.precisionLabel ? ` · ${placeInfo.precisionLabel}` : ""}`
    ];
    if (aliases) lines.push(`旧名/别名：${aliases}`);
    if (placeInfo.summary || placeInfo.location_note) {
      lines.push("", (placeInfo.summary || placeInfo.location_note).trim());
    }
    if (matchedStories && matchedStories.length) {
      lines.push("", `关联文献条目（共 ${matchedStories.length} 条，摘录前 ${Math.min(4, matchedStories.length)} 条）：`);
      matchedStories.slice(0, 4).forEach(entry => {
        const firstCit = (entry.citations || [])[0];
        const citStr = firstCit ? `〔${formatCitationLine(firstCit)}〕` : "";
        lines.push(`  - ${entry.title}（${entry.time_label || "年代待考"}）${citStr}`);
      });
    }
    if (isDraft) {
      lines.push("", "本地整理草稿 · 尚待核对，请勿转发。");
    }
    return lines.join("\n");
  }

  function wrapCjkLines(ctx, text, maxWidth, maxLines) {
    const raw = String(text || "").replace(/\r\n/g, "\n").trim();
    if (!raw) return [];
    const paragraphs = raw.split(/\n+/);
    const lines = [];
    for (const [index, para] of paragraphs.entries()) {
      const tokens = para.match(/[A-Za-z0-9._-]+[页年km米%]*|./gu) || [];
      let current = "";
      for (const tok of tokens) {
        const next = current + tok;
        if (ctx.measureText(next).width > maxWidth && current) {
          lines.push(current);
          current = tok.trimStart();
          if (maxLines && lines.length >= maxLines) {
            lines[maxLines - 1] = truncateWithEllipsis(ctx, lines[maxLines - 1], maxWidth);
            return lines.slice(0, maxLines);
          }
        } else {
          current = next;
        }
      }
      if (current) {
        lines.push(current);
        if (maxLines && lines.length >= maxLines) {
          if (index < paragraphs.length - 1) {
            lines[maxLines - 1] = truncateWithEllipsis(ctx, lines[maxLines - 1], maxWidth);
          }
          return lines.slice(0, maxLines);
        }
      }
    }
    return lines;
  }

  function truncateWithEllipsis(ctx, line, maxWidth) {
    const chars = Array.from(line.replace(/[，。；、：！？\s]+$/, ""));
    while (chars.length && ctx.measureText(chars.join("") + "……").width > maxWidth) chars.pop();
    return chars.join("") + "……";
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    const radius = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + radius, y);
    ctx.lineTo(x + w - radius, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + radius);
    ctx.lineTo(x + w, y + h - radius);
    ctx.quadraticCurveTo(x + w, y + h, x + w - radius, y + h);
    ctx.lineTo(x + radius, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - radius);
    ctx.lineTo(x, y + radius);
    ctx.quadraticCurveTo(x, y, x + radius, y);
    ctx.closePath();
  }

  function drawArchivalSeal(ctx, x, y, size) {
    ctx.save();
    ctx.translate(x + size / 2, y + size / 2);
    ctx.rotate(-0.045);
    const half = size / 2;
    ctx.fillStyle = "#faf3e8";
    ctx.strokeStyle = "#a54c31";
    ctx.lineWidth = 2.2;
    ctx.fillRect(-half, -half, size, size);
    ctx.strokeRect(-half, -half, size, size);
    ctx.lineWidth = 0.9;
    ctx.strokeRect(-half + 4, -half + 4, size - 8, size - 8);

    ctx.fillStyle = "#a54c31";
    ctx.font = `600 ${Math.round(size * 0.34)}px ${SERIF_FONT}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const colOffset = size * 0.21;
    const rowOffset = size * 0.21;
    // Traditional vertical right-to-left seal: right column 章/丘, left column 记/忆
    ctx.fillText("章", colOffset, -rowOffset);
    ctx.fillText("丘", colOffset, rowOffset);
    ctx.fillText("记", -colOffset, -rowOffset);
    ctx.fillText("忆", -colOffset, rowOffset);
    ctx.restore();
  }

  function renderArchivalCard(payload) {
    const canvas = document.getElementById("share-card-canvas");
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const dpr = 2;
    const width = 750;
    const padX = 56;
    const contentW = width - padX * 2;

    // Measure text blocks first to compute exact dynamic height (no clipping!)
    ctx.font = `600 32px ${SERIF_FONT}`;
    const titleLines = wrapCjkLines(ctx, payload.title, contentW, 3);

    ctx.font = `500 15px ${SANS_FONT}`;
    const metaLines = wrapCjkLines(ctx, payload.metaLine, contentW, 2);

    ctx.font = `400 20px ${SANS_FONT}`;
    const bodyLines = wrapCjkLines(ctx, payload.summaryText, contentW, 9);

    ctx.font = `400 15px ${SANS_FONT}`;
    const citationLines = [];
    (payload.citationItems || []).forEach(item => {
      const wrapped = wrapCjkLines(ctx, item.startsWith("[") ? item : "• " + item, contentW - 36, 2);
      citationLines.push(...wrapped);
    });

    const cautionLines = [];
    if (payload.caution) {
      ctx.font = `400 15px ${SANS_FONT}`;
      cautionLines.push(...wrapCjkLines(ctx, payload.caution, contentW - 36, 3));
    }

    // Calculate vertical flow
    let y = 52;
    const headerH = 68;
    y += headerH + 24; // header + rule
    const metaY = y;
    y += metaLines.length * 25 + 14;
    const titleY = y;
    y += titleLines.length * 44 + 20;
    const bodyY = y;
    y += bodyLines.length * 34 + 26;

    const citeBoxY = y;
    const citeBoxH = citationLines.length ? 48 + citationLines.length * 25 + 14 : 0;
    if (citeBoxH) y += citeBoxH + 18;

    const cautionBoxY = y;
    const cautionBoxH = cautionLines.length ? 44 + cautionLines.length * 24 + 14 : 0;
    if (cautionBoxH) y += cautionBoxH + 18;

    const footerH = payload.isDraft ? 64 : 44;
    const totalHeight = Math.max(600, Math.ceil(y + footerH + 46));

    canvas.width = width * dpr;
    canvas.height = totalHeight * dpr;
    canvas.style.aspectRatio = `${width} / ${totalHeight}`;

    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // 1. Warm xuan paper background + double woodblock frame
    ctx.fillStyle = "#f4f0e7";
    ctx.fillRect(0, 0, width, totalHeight);

    ctx.strokeStyle = "#d5d1c2";
    ctx.lineWidth = 1.5;
    ctx.strokeRect(20, 20, width - 40, totalHeight - 40);
    ctx.strokeStyle = "#e3dfd1";
    ctx.lineWidth = 1;
    ctx.strokeRect(27, 27, width - 54, totalHeight - 54);

    // 2. Top archival header + Vermilion square seal "章丘记忆"
    drawArchivalSeal(ctx, padX, 48, 58);

    ctx.fillStyle = "#262e29";
    ctx.font = `600 22px ${SERIF_FONT}`;
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillText("AI 章丘", padX + 74, 52);

    ctx.fillStyle = "#69735f";
    ctx.font = `400 13px ${SANS_FONT}`;
    ctx.fillText("从地方文献读家乡", padX + 74, 83);

    // Record type badge on top-right
    const badge = payload.badge || RECORD_STYLES.historical_record;
    ctx.font = `500 13px ${SANS_FONT}`;
    const badgeW = Math.ceil(ctx.measureText(badge.label).width) + 24;
    const badgeX = width - padX - badgeW;
    const badgeY = 56;
    drawRoundedRect(ctx, badgeX, badgeY, badgeW, 30, 3);
    ctx.fillStyle = badge.bg;
    ctx.fill();
    ctx.strokeStyle = badge.border;
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = badge.color;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(badge.label, badgeX + badgeW / 2, badgeY + 15.5);

    // Divider line
    ctx.strokeStyle = "#dedfd2";
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(padX, 126);
    ctx.lineTo(width - padX, 126);
    ctx.stroke();

    // 3. Meta eyebrow (type · era · place)
    ctx.textAlign = "left";
    ctx.textBaseline = "top";
    ctx.fillStyle = "#7a6850";
    ctx.font = `500 15px ${SANS_FONT}`;
    metaLines.forEach((line, i) => {
      ctx.fillText(line, padX, metaY + i * 25);
    });

    // 4. Title
    ctx.fillStyle = "#262e29";
    ctx.font = `600 32px ${SERIF_FONT}`;
    titleLines.forEach((line, i) => {
      ctx.fillText(line, padX, titleY + i * 44);
    });

    // Subtle vermilion accent rule under title
    ctx.fillStyle = "#a54c31";
    ctx.fillRect(padX, bodyY - 12, 34, 2);

    // 5. Body / summary
    ctx.fillStyle = "#485445";
    ctx.font = `400 20px ${SANS_FONT}`;
    bodyLines.forEach((line, i) => {
      ctx.fillText(line, padX, bodyY + i * 34);
    });

    // 6. Citation provenance box
    if (citeBoxH) {
      drawRoundedRect(ctx, padX, citeBoxY, contentW, citeBoxH, 4);
      ctx.fillStyle = "#fbf9f4";
      ctx.fill();
      ctx.strokeStyle = "#dbd8ca";
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = "#566e5c";
      ctx.font = `600 13px ${SANS_FONT}`;
      ctx.fillText(payload.citationHeading || "文献出处 · 页码按来源类型标注", padX + 18, citeBoxY + 14);

      ctx.fillStyle = "#576250";
      ctx.font = `400 15px ${SANS_FONT}`;
      citationLines.forEach((line, i) => {
        ctx.fillText(line, padX + 18, citeBoxY + 42 + i * 25);
      });
    }

    // Only the presence of a caveat can leave the reading room.
    if (cautionBoxH) {
      drawRoundedRect(ctx, padX, cautionBoxY, contentW, cautionBoxH, 4);
      ctx.fillStyle = "#f9ece8";
      ctx.fill();
      ctx.strokeStyle = "#dfa89c";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = "#a54c31";
      ctx.fillRect(padX, cautionBoxY, 4, cautionBoxH);

      ctx.fillStyle = "#983722";
      ctx.font = `600 13px ${SANS_FONT}`;
      ctx.fillText("阅读提示", padX + 18, cautionBoxY + 13);

      ctx.fillStyle = "#703c2f";
      ctx.font = `400 15px ${SANS_FONT}`;
      cautionLines.forEach((line, i) => {
        ctx.fillText(line, padX + 18, cautionBoxY + 38 + i * 24);
      });
    }

    // 8. Footer (prominent draft notice when local draft!)
    const footerY = totalHeight - 36 - footerH;
    if (payload.isDraft) {
      drawRoundedRect(ctx, padX, footerY, contentW, footerH, 4);
      ctx.fillStyle = "#f2e5d2";
      ctx.fill();
      ctx.strokeStyle = "#d4b082";
      ctx.lineWidth = 1.2;
      ctx.stroke();

      ctx.fillStyle = "#8a5a26";
      ctx.font = `600 15px ${SANS_FONT}`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("本地整理草稿 · 尚待核对，请勿转发", width / 2, footerY + footerH / 2);
    } else {
      ctx.strokeStyle = "#dedfd2";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(padX, footerY);
      ctx.lineTo(width - padX, footerY);
      ctx.stroke();

      ctx.fillStyle = "#7d8672";
      ctx.font = `400 13px ${SANS_FONT}`;
      ctx.textAlign = "left";
      ctx.textBaseline = "middle";
      ctx.fillText("AI 章丘 · 地方文献时空图谱", padX, footerY + 24);
      ctx.textAlign = "right";
      ctx.fillText("逐页可溯 · 史实与传说分轨", width - padX, footerY + 24);
    }
  }

  function safeFilenameId(id, fallback) {
    return String(id || "").replace(/[^a-zA-Z0-9_-]/g, "").slice(0, 96) || fallback;
  }

  function ensureBindings() {
    if (bound) return;
    bound = true;
    const dialog = document.getElementById("share-dialog");
    const closeBtn = document.getElementById("close-share-dialog");
    const dlBtn = document.getElementById("share-download-btn");
    const copyBtn = document.getElementById("share-copy-text-btn");

    closeBtn?.addEventListener("click", () => dialog?.close());
    dialog?.addEventListener("click", event => {
      if (event.target === dialog) {
        const rect = dialog.getBoundingClientRect();
        if (event.clientX < rect.left || event.clientX > rect.right || event.clientY < rect.top || event.clientY > rect.bottom) {
          dialog.close();
        }
      }
    });

    dlBtn?.addEventListener("click", () => {
      const canvas = document.getElementById("share-card-canvas");
      if (!canvas) return;
      try {
        const url = canvas.toDataURL("image/png");
        const link = document.createElement("a");
        link.href = url;
        link.download = currentFilename;
        document.body.appendChild(link);
        link.click();
        link.remove();
        getApp()?.showToast("已开始下载高清 PNG 分享卡片");
      } catch {
        getApp()?.showToast("导出图片失败，请尝试复制带出处摘要");
      }
    });

    copyBtn?.addEventListener("click", () => {
      getApp()?.copyText(currentTextSummary, "已复制带出处摘要");
    });
  }

  function openForStory(entry) {
    if (!entry) return;
    ensureBindings();
    const rec = RECORD_STYLES[entry.record_type] || RECORD_STYLES.historical_record;
    const isDraft = entry.status !== "published" || entry.verification_status !== "reviewed";
    const places = (entry.place_names || []).slice(0, 5).join(" / ") || "章丘";
    const evidence = storyEvidence(entry);
    currentTextSummary = buildStoryPlainText(entry, evidence);
    currentFilename = `zhangqiu-${safeFilenameId(entry.entry_id, "story")}.png`;

    renderArchivalCard({
      badge: rec,
      metaLine: `${entry.type || "地方故事"} · ${entry.time_label || "年代待考"} · ${places}`,
      title: entry.title || "章丘文献条目",
      summaryText: evidence.summary,
      citationHeading: evidence.heading,
      citationItems: evidence.items,
      caution: evidence.caution,
      isDraft
    });

    const noteEl = document.getElementById("share-status-note");
    if (noteEl) {
      noteEl.textContent = isDraft
        ? "这是带出处的本机试读卡，卡片已注明待核，请勿转发。"
        : "分享卡附书名和页码，方便回查。";
    }

    const dialog = document.getElementById("share-dialog");
    if (dialog && !dialog.open) dialog.showModal();
  }

  function openForPlace(placeInfo, matchedStories, eraLabel) {
    if (!placeInfo) return;
    ensureBindings();
    const isDraft = Boolean(placeInfo.isDraft || matchedStories?.some(entry => entry.status !== "published" || entry.verification_status !== "reviewed"));
    const badge = placeInfo.isDraft
      ? { label: "草稿坐标 · 待复核", bg: "#f2e7d6", border: "#d8bea0", color: "#987043" }
      : placeInfo.verified
        ? { label: "已核验坐标", bg: "#e6efe8", border: "#b8c9bc", color: "#3f5c47" }
        : { label: "章丘地理底图", bg: "#eef0e6", border: "#c7cebc", color: "#4d5f4a" };

    const coordsText = Array.isArray(placeInfo.coordinates)
      ? `WGS84 ${Number(placeInfo.coordinates[0]).toFixed(4)}°E, ${Number(placeInfo.coordinates[1]).toFixed(4)}°N`
      : "坐标待核验";
    const aliases = (placeInfo.aliases || []).filter(Boolean).slice(0, 5).join(" / ");
    const summaryParts = [];
    if (aliases) summaryParts.push(`旧名/别名：${aliases}`);
    if (placeInfo.summary || placeInfo.location_note) summaryParts.push(placeInfo.summary || placeInfo.location_note);
    if (!summaryParts.length) summaryParts.push("点击地图探索该地点在不同历史时期的文献脉络与地理定位。");

    const citeItems = [];
    if (placeInfo.evidence) citeItems.push(`定位依据：${placeInfo.evidence}`);
    (matchedStories || []).slice(0, 3).forEach(entry => {
      const firstCit = (entry.citations || [])[0];
      const suffix = firstCit ? `（${formatCitationLine(firstCit)}）` : "";
      citeItems.push(`关联条目：${entry.title}${suffix}`);
    });

    currentTextSummary = buildPlacePlainText(placeInfo, matchedStories, eraLabel);
    currentFilename = `zhangqiu-place-${safeFilenameId(placeInfo.place_id, "map")}.png`;

    renderArchivalCard({
      badge,
      metaLine: `${placeInfo.categoryLabel || "章丘地点"}${eraLabel ? ` · ${eraLabel}` : ""} · ${coordsText}`,
      title: placeInfo.name || "章丘地点",
      summaryText: summaryParts.join("\n"),
      citationHeading: "定位依据与关联文献摘录",
      citationItems: citeItems.length ? citeItems : ["公开基础地理图层，暂无已核验文献故事"],
      caution: "",
      isDraft
    });

    const noteEl = document.getElementById("share-status-note");
    if (noteEl) {
      noteEl.textContent = isDraft
        ? "地点或书证仍待核对，试读卡请勿转发。"
        : "已生成 2× 高清地点卡片，保留 WGS84 坐标与文献依据。";
    }

    const dialog = document.getElementById("share-dialog");
    if (dialog && !dialog.open) dialog.showModal();
  }

  function copyStorySummary(entry) {
    if (!entry) return;
    getApp()?.copyText(buildStoryPlainText(entry), "已复制带出处摘要");
  }

  function copyPlaceSummary(placeInfo, matchedStories, eraLabel) {
    if (!placeInfo) return;
    getApp()?.copyText(buildPlacePlainText(placeInfo, matchedStories, eraLabel), "已复制地点出处摘要");
  }

  window.ZhangqiuShareCard = {
    openForStory,
    openForPlace,
    copyStorySummary,
    copyPlaceSummary,
    buildStoryPlainText
  };
})();
