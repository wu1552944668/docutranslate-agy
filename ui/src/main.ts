import {
  App,
  applyDocumentTheme,
  applyHostStyleVariables,
} from "@modelcontextprotocol/ext-apps";
import "./style.css";

interface DocSummary {
  doc_id: string;
  title: string;
  source_path: string;
  file_format: string;
  target_lang: string;
  style_prompt: string;
  total_segments: number;
  done_segments: number;
  edited_segments: number;
  pending_segments: number;
  progress_pct: number;
}

interface SegmentItem {
  seg_index: number;
  source_text: string;
  translated_text: string;
  status: "pending" | "done" | "edited";
  context_key: string;
}

interface GlossaryItem {
  src: string;
  dst: string;
  note: string;
}

interface StudioState {
  documents: DocSummary[];
  active_doc: DocSummary | null;
  segments_page: {
    page: number;
    page_size: number;
    total_filtered: number;
    total_pages: number;
    items: SegmentItem[];
  };
  glossary: GlossaryItem[];
  supported_formats?: string[];
}

const app = new App({ name: "DocuTranslate-AGY", version: "0.1.0" }, {});

let state: StudioState = {
  documents: [],
  active_doc: null,
  segments_page: { page: 1, page_size: 40, total_filtered: 0, total_pages: 1, items: [] },
  glossary: [],
};

let activeTab: "proofread" | "glossary" | "projects" = "proofread";
let filterStatus: "all" | "pending" | "done" | "edited" = "all";
let currentPage = 1;
let searchQuery = "";
let showImport = false;
let canSendMessage = false;
let toastTimer: number | null = null;
let toastText = "";

function showToast(msg: string) {
  toastText = msg;
  renderToast();
  if (toastTimer !== null) window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => {
    toastText = "";
    renderToast();
  }, 4000);
}

function renderToast() {
  let el = document.getElementById("toast-box");
  if (!toastText) {
    el?.remove();
    return;
  }
  if (!el) {
    el = document.createElement("div");
    el.id = "toast-box";
    el.className = "toast";
    document.body.appendChild(el);
  }
  el.textContent = toastText;
}

function escapeHtml(s: string): string {
  return s
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function callTool<T = any>(name: string, args: Record<string, unknown> = {}): Promise<T> {
  const res = await app.callServerTool({ name, arguments: args });
  if (res.isError) {
    const errText =
      res.content?.map((c: any) => (c.type === "text" ? c.text : "")).join(" ") || "Tool error";
    throw new Error(errText);
  }
  return (res.structuredContent ?? {}) as T;
}

async function refreshState(docId?: string) {
  const targetDocId = docId ?? state.active_doc?.doc_id ?? "";
  try {
    state = await callTool<StudioState>("app_get_state", {
      doc_id: targetDocId,
      filter_status: filterStatus,
      page: currentPage,
      page_size: 40,
      search: searchQuery,
    });
    render();
  } catch (e: any) {
    showToast(`刷新失败: ${e?.message || e}`);
  }
}

async function sendToConversation(text: string) {
  if (!canSendMessage) {
    showToast("当前视图不支持直接发消息到对话（请在对话右侧边栏使用）");
    return;
  }
  try {
    await app.sendMessage({
      role: "user",
      content: [{ type: "text", text }],
    });
    showToast("已发送指令给 Antigravity");
  } catch (e: any) {
    showToast(`发送失败: ${e?.message || e}`);
  }
}

function render() {
  const root = document.getElementById("app")!;
  const doc = state.active_doc;

  const docOptions = state.documents
    .map(
      (d) =>
        `<option value="${escapeHtml(d.doc_id)}" ${
          doc && d.doc_id === doc.doc_id ? "selected" : ""
        }>${escapeHtml(d.title)} (${d.done_segments}/${d.total_segments})</option>`
    )
    .join("");

  root.innerHTML = `
    <div class="topbar">
      <span class="brand">DocuTranslate</span>
      <select class="doc-select" id="doc-select">
        ${docOptions || `<option value="">暂无文档</option>`}
      </select>
      <button class="btn" id="btn-toggle-import">${showImport ? "收起" : "+ 导入"}</button>
      <button class="btn" id="btn-refresh" title="刷新">↻</button>
    </div>

    ${
      showImport
        ? `
      <div class="import-panel">
        <input class="input" id="imp-path" placeholder="本地文件绝对路径（支持 txt/md/srt/ass/json/docx/epub/xlsx/pptx）" />
        <div class="import-row">
          <input class="input" id="imp-lang" value="中文" placeholder="目标语言" style="max-width:110px" />
          <input class="input" id="imp-style" placeholder="可选风格提示（如：轻小说自然口语 / 学术论文严谨）" />
          <button class="btn primary" id="btn-do-import">导入</button>
        </div>
      </div>
    `
        : ""
    }

    ${
      doc
        ? `
      <div class="status-bar">
        <div class="progress-head">
          <span><strong>${escapeHtml(doc.file_format.toUpperCase())}</strong> → ${escapeHtml(doc.target_lang)}</span>
          <span>${doc.done_segments} / ${doc.total_segments} (${doc.progress_pct}%)</span>
        </div>
        <div class="progress-track">
          <div class="progress-fill" style="width:${doc.progress_pct}%"></div>
        </div>
        <div class="actions-row">
          ${
            canSendMessage && doc.pending_segments > 0
              ? `<button class="btn primary sm" id="btn-continue">▶ 继续翻译（剩 ${doc.pending_segments} 段）</button>`
              : ""
          }
          <button class="btn sm" id="btn-exp-replace">导出译文</button>
          <button class="btn sm" id="btn-exp-bi">导出双语原格式</button>
          <button class="btn sm" id="btn-exp-html">导出双语 HTML</button>
        </div>
      </div>
    `
        : ""
    }

    <div class="tabs">
      <button class="tab ${activeTab === "proofread" ? "active" : ""}" data-tab="proofread">双语校对</button>
      <button class="tab ${activeTab === "glossary" ? "active" : ""}" data-tab="glossary">术语表 (${state.glossary.length})</button>
      <button class="tab ${activeTab === "projects" ? "active" : ""}" data-tab="projects">项目 (${state.documents.length})</button>
    </div>

    ${renderTabBody()}
  `;

  bindEvents();
  renderToast();
}

function renderTabBody(): string {
  const doc = state.active_doc;
  if (activeTab === "projects") {
    if (!state.documents.length) {
      return `<div class="content"><div class="empty">还没有导入任何文档。点右上角「+ 导入」或在对话里直接把文件路径发给我。</div></div>`;
    }
    return `
      <div class="content">
        ${state.documents
          .map(
            (d) => `
          <div class="project-card">
            <div style="min-width:0;flex:1">
              <div style="font-weight:600;word-break:break-all">${escapeHtml(d.title)}</div>
              <div style="font-size:11px;color:var(--txt-2)">
                ${escapeHtml(d.file_format.toUpperCase())} → ${escapeHtml(d.target_lang)} · ${d.done_segments}/${d.total_segments} (${d.progress_pct}%)
              </div>
            </div>
            <div style="display:flex;gap:6px">
              <button class="btn sm" data-open-doc="${escapeHtml(d.doc_id)}">打开</button>
              <button class="btn sm danger" data-del-doc="${escapeHtml(d.doc_id)}">删除</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>
    `;
  }

  if (!doc) {
    return `<div class="content"><div class="empty">暂无活动文档。请点右上角「+ 导入」或在聊天框发送文件路径。</div></div>`;
  }

  if (activeTab === "glossary") {
    return `
      <div class="toolbar">
        <input class="input" id="g-src" placeholder="原文术语" style="flex:1" />
        <input class="input" id="g-dst" placeholder="目标译文" style="flex:1" />
        <button class="btn primary sm" id="btn-add-glossary">添加</button>
      </div>
      <div class="content">
        ${
          state.glossary.length
            ? `
          <table class="glossary-table">
            <thead><tr><th>原文</th><th>译文</th><th style="width:52px">操作</th></tr></thead>
            <tbody>
              ${state.glossary
                .map(
                  (g) => `
                <tr>
                  <td>${escapeHtml(g.src)}</td>
                  <td>${escapeHtml(g.dst)}</td>
                  <td><button class="btn sm danger" data-del-term="${escapeHtml(g.src)}">删</button></td>
                </tr>
              `
                )
                .join("")}
            </tbody>
          </table>
        `
            : `<div class="empty">暂无术语表条目。可在此手动添加，或在翻译前让我自动提取术语表。</div>`
        }
      </div>
    `;
  }

  // Proofread tab
  const page = state.segments_page;
  return `
    <div class="toolbar">
      ${(["all", "pending", "done", "edited"] as const)
        .map(
          (st) =>
            `<button class="pill ${filterStatus === st ? "active" : ""}" data-filter="${st}">${
              st === "all" ? "全部" : st === "pending" ? "未翻" : st === "done" ? "已翻" : "已校对"
            }</button>`
        )
        .join("")}
      <input class="input" id="seg-search" value="${escapeHtml(searchQuery)}" placeholder="搜索原文或译文..." style="flex:1;min-width:120px" />
    </div>
    <div class="content">
      ${
        page.items.length
          ? page.items
              .map(
                (seg) => `
            <div class="seg-card" data-seg="${seg.seg_index}">
              <div class="seg-head">
                <span>#${seg.seg_index + 1} ${seg.context_key ? `· ${escapeHtml(seg.context_key)}` : ""}</span>
                <span class="badge ${seg.status}">${
                  seg.status === "pending" ? "待翻译" : seg.status === "edited" ? "已校对" : "已翻译"
                }</span>
              </div>
              <div class="seg-source">${escapeHtml(seg.source_text)}</div>
              <textarea class="seg-textarea" data-edit-seg="${seg.seg_index}" placeholder="译文...">${escapeHtml(
                seg.translated_text
              )}</textarea>
              <div class="seg-actions">
                ${
                  canSendMessage
                    ? `<button class="btn sm" data-ai-refine="${seg.seg_index}">✨ AI 重写</button>`
                    : ""
                }
                <button class="btn sm" data-reset-seg="${seg.seg_index}">重置</button>
                <button class="btn sm primary" data-save-seg="${seg.seg_index}">保存</button>
              </div>
            </div>
          `
              )
              .join("")
          : `<div class="empty">当前筛选条件下没有分片。</div>`
      }
    </div>
    <div class="pagination">
      <span>共 ${page.total_filtered} 段 · 第 ${page.page} / ${page.total_pages} 页</span>
      <div style="display:flex;gap:6px">
        <button class="btn sm" id="btn-prev" ${page.page <= 1 ? "disabled" : ""}>上一页</button>
        <button class="btn sm" id="btn-next" ${page.page >= page.total_pages ? "disabled" : ""}>下一页</button>
      </div>
    </div>
  `;
}

function bindEvents() {
  document.getElementById("doc-select")?.addEventListener("change", (e) => {
    const val = (e.target as HTMLSelectElement).value;
    currentPage = 1;
    refreshState(val);
  });

  document.getElementById("btn-toggle-import")?.addEventListener("click", () => {
    showImport = !showImport;
    render();
  });

  document.getElementById("btn-refresh")?.addEventListener("click", () => refreshState());

  document.getElementById("btn-do-import")?.addEventListener("click", async () => {
    const pathEl = document.getElementById("imp-path") as HTMLInputElement | null;
    const langEl = document.getElementById("imp-lang") as HTMLInputElement | null;
    const styleEl = document.getElementById("imp-style") as HTMLInputElement | null;
    const filePath = pathEl?.value.trim() || "";
    if (!filePath) {
      showToast("请输入本地文件路径");
      return;
    }
    try {
      state = await callTool<StudioState>("app_import_document", {
        file_path: filePath,
        target_lang: langEl?.value.trim() || "中文",
        style_prompt: styleEl?.value.trim() || "",
      });
      showImport = false;
      currentPage = 1;
      activeTab = "proofread";
      render();
      showToast("导入成功");
    } catch (e: any) {
      showToast(`导入失败: ${e?.message || e}`);
    }
  });

  document.getElementById("btn-continue")?.addEventListener("click", () => {
    const doc = state.active_doc;
    if (!doc) return;
    sendToConversation(
      `请继续使用 docutranslate-agy 翻译文档 doc_id="${doc.doc_id}"（${doc.title}，目标语言：${doc.target_lang}），按批调用 get_pending_batch 和 save_translations 完成剩余待翻译分片，完成后刷新侧边栏。`
    );
  });

  const bindExport = (id: string, mode: string) => {
    document.getElementById(id)?.addEventListener("click", async () => {
      const doc = state.active_doc;
      if (!doc) return;
      try {
        const res = await callTool<{ output_path: string }>("app_export_document", {
          doc_id: doc.doc_id,
          mode,
        });
        showToast(`已导出: ${res.output_path}`);
      } catch (e: any) {
        showToast(`导出失败: ${e?.message || e}`);
      }
    });
  };
  bindExport("btn-exp-replace", "replace");
  bindExport("btn-exp-bi", "bilingual");
  bindExport("btn-exp-html", "bilingual_html");

  document.querySelectorAll<HTMLButtonElement>("[data-tab]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab as typeof activeTab;
      render();
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-filter]").forEach((btn) => {
    btn.addEventListener("click", () => {
      filterStatus = btn.dataset.filter as typeof filterStatus;
      currentPage = 1;
      refreshState();
    });
  });

  const searchInput = document.getElementById("seg-search") as HTMLInputElement | null;
  searchInput?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      searchQuery = searchInput.value;
      currentPage = 1;
      refreshState();
    }
  });

  document.getElementById("btn-prev")?.addEventListener("click", () => {
    if (currentPage > 1) {
      currentPage -= 1;
      refreshState();
    }
  });
  document.getElementById("btn-next")?.addEventListener("click", () => {
    if (currentPage < state.segments_page.total_pages) {
      currentPage += 1;
      refreshState();
    }
  });

  document.querySelectorAll<HTMLButtonElement>("[data-save-seg]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const doc = state.active_doc;
      if (!doc) return;
      const idx = Number(btn.dataset.saveSeg);
      const ta = document.querySelector<HTMLTextAreaElement>(`[data-edit-seg="${idx}"]`);
      if (!ta) return;
      try {
        await callTool("app_update_segment", {
          doc_id: doc.doc_id,
          seg_index: idx,
          translated_text: ta.value,
        });
        showToast(`已保存第 #${idx + 1} 段`);
        refreshState();
      } catch (e: any) {
        showToast(`保存失败: ${e?.message || e}`);
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-reset-seg]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const doc = state.active_doc;
      if (!doc) return;
      const idx = Number(btn.dataset.resetSeg);
      try {
        await callTool("app_reset_segment", { doc_id: doc.doc_id, seg_index: idx });
        showToast(`已重置第 #${idx + 1} 段为待翻译`);
        refreshState();
      } catch (e: any) {
        showToast(`重置失败: ${e?.message || e}`);
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-ai-refine]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const doc = state.active_doc;
      if (!doc) return;
      const idx = Number(btn.dataset.aiRefine);
      const seg = state.segments_page.items.find((s) => s.seg_index === idx);
      if (!seg) return;
      sendToConversation(
        `请帮我重新润色翻译文档 doc_id="${doc.doc_id}" 的第 #${idx + 1} 段（seg_index=${idx}，目标语言：${doc.target_lang}），润色后调用 save_translations 保存并刷新侧边栏。\n原文：${seg.source_text}\n当前译文：${seg.translated_text || "（空）"}`
      );
    });
  });

  document.getElementById("btn-add-glossary")?.addEventListener("click", async () => {
    const doc = state.active_doc;
    if (!doc) return;
    const src = (document.getElementById("g-src") as HTMLInputElement | null)?.value.trim() || "";
    const dst = (document.getElementById("g-dst") as HTMLInputElement | null)?.value.trim() || "";
    if (!src || !dst) {
      showToast("请填写原文术语和目标译文");
      return;
    }
    try {
      await callTool("app_upsert_glossary", { doc_id: doc.doc_id, src, dst });
      showToast(`已添加术语: ${src} → ${dst}`);
      refreshState();
    } catch (e: any) {
      showToast(`添加失败: ${e?.message || e}`);
    }
  });

  document.querySelectorAll<HTMLButtonElement>("[data-del-term]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const doc = state.active_doc;
      if (!doc) return;
      const src = btn.dataset.delTerm || "";
      try {
        await callTool("app_delete_glossary", { doc_id: doc.doc_id, src });
        refreshState();
      } catch (e: any) {
        showToast(`删除失败: ${e?.message || e}`);
      }
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-open-doc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = "proofread";
      currentPage = 1;
      refreshState(btn.dataset.openDoc || "");
    });
  });

  document.querySelectorAll<HTMLButtonElement>("[data-del-doc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = btn.dataset.delDoc || "";
      try {
        state = await callTool<StudioState>("app_delete_document", { doc_id: id });
        render();
        showToast("已删除项目");
      } catch (e: any) {
        showToast(`删除失败: ${e?.message || e}`);
      }
    });
  });
}

// Register MCP App handlers BEFORE connect()
app.ontoolresult = (result) => {
  if (result?.structuredContent && "documents" in (result.structuredContent as any)) {
    state = result.structuredContent as unknown as StudioState;
    render();
  }
};

app.onhostcontextchanged = (ctx) => {
  if (ctx.theme) applyDocumentTheme(ctx.theme);
  if (ctx.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
};

async function init() {
  render();
  try {
    await app.connect();
    const ctx = app.getHostContext();
    if (ctx?.theme) applyDocumentTheme(ctx.theme);
    if (ctx?.styles?.variables) applyHostStyleVariables(ctx.styles.variables);
    const caps = app.getHostCapabilities();
    canSendMessage = Boolean(caps?.message);
    await refreshState();
  } catch (e: any) {
    showToast(`连接宿主失败: ${e?.message || e}`);
  }
}

init();
