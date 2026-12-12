"use strict";

window.ZhangqiuCollection = (() => {
  const request = { cache: "no-store", redirect: "error", mode: "same-origin" };
  const partName = /^(places|entries)-[a-f0-9]{20}\.json$/;

  async function loadPart(base, part) {
    const response = await fetch(base + part.file, request);
    if (!response.ok) throw new Error("资料分片缺失");
    const data = await response.arrayBuffer();
    if (data.byteLength > 512 * 1024) throw new Error("资料分片过大");
    if (globalThis.crypto?.subtle) {
      const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", data));
      const hash = Array.from(digest, v => v.toString(16).padStart(2, "0")).join("");
      if (hash !== part.sha256) throw new Error("资料分片校验失败");
    }
    const rows = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(data));
    if (!Array.isArray(rows) || rows.length !== part.count || !rows.length) throw new Error("分片条数不符");
    return rows;
  }

  async function loadNotes(essays) {
    const notes = new Map();
    if (!window.ZhangqiuApp?.localMode) return notes;
    const parts = essays[0]?.local_review?.checklist;
    if (!parts) return notes;
    if (!Array.isArray(parts) || parts.some(part => typeof part?.file !== "string" ||
        !/^notes-[a-f0-9]{20}\.json$/.test(part.file) || !/^[a-f0-9]{64}$/.test(part.sha256) ||
        part.file !== `notes-${part.sha256.slice(0, 20)}.json`)) throw new Error("校勘分片目录无效");
    const files = await Promise.all(parts.map(part => loadPart("local/reading/", part)));
    for (const note of files.flat()) {
      if (!/^ZQ-CL-\d{3,4}$/.test(note.id) || !Array.isArray(note.variants) || notes.has(note.id)) {
        throw new Error("校勘分片含无效记录");
      }
      notes.set(note.id, note);
    }
    return notes;
  }

  async function load(path, optional = false) {
    const response = await fetch(path, request);
    if (response.status === 404 && optional) return [];
    if (!response.ok) throw new Error("未找到资料");
    const data = await response.json();
    if ((data?.schema_version ?? 1) === 1 && Array.isArray(data.entries) && !data.parts) return data.entries;
    if (data?.schema_version !== 2 || !Array.isArray(data.parts) || !Number.isSafeInteger(data.count)) {
      throw new Error("条目目录格式错误");
    }
    const names = new Set();
    for (const part of data.parts) {
      if (typeof part?.file !== "string" || !partName.test(part.file) || names.has(part.file) ||
          typeof part.sha256 !== "string" || !/^[a-f0-9]{64}$/.test(part.sha256) ||
          !part.file.endsWith(`-${part.sha256.slice(0, 20)}.json`) ||
          !Number.isSafeInteger(part.count) || part.count < 1) throw new Error("分片目录无效");
      names.add(part.file);
    }
    const base = path.slice(0, path.lastIndexOf("/") + 1);
    const parts = await Promise.all(data.parts.map(part => loadPart(base, part)));
    const places = new Map(), entries = [];
    parts.forEach((rows, index) => {
      if (data.parts[index].file.startsWith("entries-")) entries.push(...rows);
      else for (const place of rows) {
        if (!place?.place_id || typeof place.place_id !== "string" || places.has(place.place_id)) {
          throw new Error("地点目录重复或缺少编号");
        }
        places.set(place.place_id, place);
      }
    });
    if (entries.length !== data.count) throw new Error("总条数不符");
    const used = new Set();
    for (const entry of entries) {
      if (entry.places || !Array.isArray(entry.place_ids) || new Set(entry.place_ids).size !== entry.place_ids.length) {
        throw new Error("地点引用格式错误");
      }
      entry.places = entry.place_ids.map(id => {
        if (!places.has(id)) throw new Error("未找到引用地点");
        used.add(id);
        return places.get(id);
      });
      delete entry.place_ids;
    }
    if (used.size !== places.size) throw new Error("地点引用数不符");
    return entries;
  }

  function validEntries(rows, sources, local) {
    const seen = new Set();
    return rows.filter(entry => {
      if (!entry || typeof entry.entry_id !== "string" || !entry.entry_id || !entry.title) return false;
      if (seen.has(entry.entry_id)) throw new Error("条目编号重复");
      seen.add(entry.entry_id);
      const published = entry.status === "published" && entry.verification_status === "reviewed";
      if (!published && !(local && entry.status === "draft" &&
          ["source_checked", "pending_review"].includes(entry.verification_status))) return false;
      const { start_year: a, end_year: b } = entry;
      if ([a, b].some(y => y != null && (!Number.isSafeInteger(y) || y === 0)) ||
          (a != null && b != null && a > b)) return false;
      if (entry.places && (!Array.isArray(entry.places) || entry.places.some(p =>
        !p || /^zq-place-\d+$/.test(p.place_id) || (published && p.coordinates && p.verification_status !== "reviewed")))) return false;
      return Array.isArray(entry.citations) && entry.citations.length && entry.citations.every(c => {
        const source = sources.get(c?.source_id);
        const page = c?.physical_page ?? c?.pdf_page;
        return source && Number.isSafeInteger(page) && page > 0 && (source.page_count == null || page <= source.page_count) &&
          !(source.excluded_from_knowledge_pages || []).includes(page);
      });
    });
  }

  function pageLabel(source, page) {
    const logical = source?.page_kind === "logical" || source?.parser_engine?.startsWith("markdown-");
    return (logical ? "汇编逻辑" : "PDF 物理") + (page ? `第 ${page} 页` : "页");
  }

  return { load, loadNotes, validEntries, pageLabel };
})();
