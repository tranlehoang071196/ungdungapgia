/* Workspace & Scan Modal side-by-side PDF viewer and highlight box logic */

function applyPdfHighlightBox(hl, vp, img, yCenter, yTop, yBot) {
  const hasRange = yTop !== null && yTop !== undefined && yBot !== null && yBot !== undefined && yBot > yTop;
  const hasCenter = yCenter !== null && yCenter !== undefined;
  if (!hasRange && !hasCenter) {
    hl.classList.add("hidden");
    return;
  }
  let topPct;
  let heightPct;
  let scrollCenterY;
  if (hasRange) {
    const rawH = (yBot - yTop) / 10.0;
    heightPct = Math.max(2.6, Math.min(7.5, rawH));
    topPct = Math.max(0, Math.min(100 - heightPct, yTop / 10.0));
    scrollCenterY = (yTop + yBot) / 2.0;
  } else {
    heightPct = 3.6;
    topPct = Math.max(0, Math.min(100 - heightPct, (yCenter / 10.0) - (heightPct / 2.0)));
    scrollCenterY = yCenter;
  }
  hl.style.top = topPct + "%";
  hl.style.height = heightPct + "%";
  hl.classList.remove("hidden");
  const targetScroll = (img.offsetHeight * (scrollCenterY / 1000.0)) - (vp.clientHeight / 2);
  vp.scrollTo({ top: Math.max(0, targetScroll), behavior: "smooth" });
}

/* ==================== WORKSPACE PDF VIEWER ==================== */
async function syncWorkspacePdfFromState() {
  const hh = APP_STATE && APP_STATE.active_household;
  const fnameEl = document.getElementById("ws-pdf-filename");
  const empty = document.getElementById("ws-pdf-empty");
  const stage = document.getElementById("ws-pdf-stage");
  if (!hh || !hh.source_pdf_path) {
    WS_PDF_TOTAL_PAGES = 0;
    WS_PDF_LOADED_PATH = "";
    if (fnameEl) fnameEl.textContent = "";
    document.getElementById("ws-pdf-page-ind").textContent = "- / -";
    if (empty) empty.classList.remove("hidden");
    if (stage) stage.classList.add("hidden");
    return;
  }
  WS_PDF_TOTAL_PAGES = hh.source_pdf_pages || 1;
  if (fnameEl) fnameEl.textContent = hh.source_pdf_name || hh.source_pdf_path;

  let targetPage = WS_PDF_CUR_PAGE || 1;
  let targetY = WS_PDF_ACTIVE_Y;
  let targetYTop = WS_PDF_ACTIVE_Y_TOP;
  let targetYBot = WS_PDF_ACTIVE_Y_BOT;
  if (SELECTED_ROW && APP_STATE && APP_STATE.rows) {
    const selRow = APP_STATE.rows.find(
      (r) => r.row_type === SELECTED_ROW.row_type && r.block_id === SELECTED_ROW.block_id && (r.adj_id || "") === (SELECTED_ROW.adj_id || "")
    );
    if (selRow && selRow.source_page) {
      targetPage = selRow.source_page;
      targetY = selRow.source_y;
      targetYTop = selRow.source_y_top;
      targetYBot = selRow.source_y_bottom;
    }
  }
  if (WS_PDF_LOADED_PATH !== hh.source_pdf_path) {
    WS_PDF_LOADED_PATH = hh.source_pdf_path;
    targetPage = Math.max(1, Math.min(WS_PDF_TOTAL_PAGES, targetPage || 1));
  }
  await showWsPdfPage(targetPage, targetY, targetYTop, targetYBot);
}

async function pickWorkspacePdf() {
  const res = await api().pick_household_pdf(null);
  if (res && res.error) { showToast(res.error, 3500); return; }
  if (res && !res.cancelled) {
    applyState(res.state);
    WS_PDF_LOADED_PATH = "";
    WS_PDF_CUR_PAGE = 1;
    WS_PDF_ACTIVE_Y = null;
    await syncWorkspacePdfFromState();
    showToast(`Đã gắn PDF: ${res.name}`);
  }
}

function applyWsPdfZoomWidth() {
  const vp = document.getElementById("ws-pdf-viewport");
  const img = document.getElementById("ws-pdf-img");
  if (!vp || !img) return;
  const baseW = Math.max(280, vp.clientWidth - 20);
  img.style.width = Math.round(baseW * WS_PDF_ZOOM) + "px";
  document.getElementById("ws-pdf-zoom-ind").textContent = Math.round(WS_PDF_ZOOM * 100) + "%";
}

async function showWsPdfPage(pageNum, highlightY = null, highlightYTop = null, highlightYBot = null) {
  const hh = APP_STATE && APP_STATE.active_household;
  if (!hh || !hh.source_pdf_path) return;
  const reqId = ++WS_PDF_RENDER_SEQ;
  const res = await api().render_household_pdf_page(pageNum, 135);
  if (reqId !== WS_PDF_RENDER_SEQ) return;
  if (!res || res.error) {
    if (res && res.error) showToast(res.error, 3500);
    return;
  }
  WS_PDF_CUR_PAGE = res.page;
  WS_PDF_TOTAL_PAGES = res.total_pages;
  WS_PDF_ACTIVE_Y = highlightY;
  WS_PDF_ACTIVE_Y_TOP = highlightYTop;
  WS_PDF_ACTIVE_Y_BOT = highlightYBot;
  document.getElementById("ws-pdf-page-ind").textContent = `${WS_PDF_CUR_PAGE} / ${WS_PDF_TOTAL_PAGES}`;

  const empty = document.getElementById("ws-pdf-empty");
  const stage = document.getElementById("ws-pdf-stage");
  const img = document.getElementById("ws-pdf-img");
  empty.classList.add("hidden");
  stage.classList.remove("hidden");

  const applyHl = () => {
    applyWsPdfZoomWidth();
    applyPdfHighlightBox(
      document.getElementById("ws-pdf-highlight"),
      document.getElementById("ws-pdf-viewport"),
      img,
      WS_PDF_ACTIVE_Y,
      WS_PDF_ACTIVE_Y_TOP,
      WS_PDF_ACTIVE_Y_BOT
    );
  };

  if (img.src !== res.data_url) {
    img.onload = applyHl;
    img.src = res.data_url;
  } else {
    applyHl();
  }
}

function adjustWsPdfZoom(delta) {
  WS_PDF_ZOOM = Math.max(0.6, Math.min(2.6, Math.round((WS_PDF_ZOOM + delta) * 10) / 10));
  applyWsPdfZoomWidth();
  if (WS_PDF_ACTIVE_Y !== null) {
    const vp = document.getElementById("ws-pdf-viewport");
    const img = document.getElementById("ws-pdf-img");
    vp.scrollTo({ top: Math.max(0, (img.offsetHeight * (WS_PDF_ACTIVE_Y / 1000.0)) - (vp.clientHeight / 2)), behavior: "smooth" });
  }
}

async function stepWsPdfPage(delta) {
  if (!WS_PDF_TOTAL_PAGES) return;
  const next = Math.max(1, Math.min(WS_PDF_TOTAL_PAGES, WS_PDF_CUR_PAGE + delta));
  if (next !== WS_PDF_CUR_PAGE) await showWsPdfPage(next, null);
}

/* ==================== SCAN MODAL PDF VIEWER ==================== */
async function showPdfPage(pageNum, highlightY = null, highlightYTop = null, highlightYBot = null) {
  const res = await api().render_scan_page(pageNum, 150);
  if (res.error) return;
  PDF_CUR_PAGE = res.page || pageNum;
  PDF_TOTAL_PAGES = res.total_pages || PDF_TOTAL_PAGES;
  PDF_ACTIVE_Y = highlightY;
  PDF_ACTIVE_Y_TOP = highlightYTop;
  PDF_ACTIVE_Y_BOT = highlightYBot;

  document.getElementById("pdf-page-indicator").textContent = `Trang ${PDF_CUR_PAGE} / ${PDF_TOTAL_PAGES}`;
  document.getElementById("scan-pdf-empty").classList.add("hidden");
  const stage = document.getElementById("scan-pdf-stage");
  const img = document.getElementById("scan-pdf-img");
  stage.classList.remove("hidden");

  const applyHighlightAndScroll = () => {
    applyPdfZoomWidth();
    applyPdfHighlightBox(
      document.getElementById("scan-pdf-highlight"),
      document.getElementById("scan-pdf-viewport"),
      img,
      PDF_ACTIVE_Y,
      PDF_ACTIVE_Y_TOP,
      PDF_ACTIVE_Y_BOT
    );
  };

  if (img.src !== res.data_url) {
    img.onload = applyHighlightAndScroll;
    img.src = res.data_url;
  } else {
    applyHighlightAndScroll();
  }
}

function applyPdfZoomWidth() {
  const vp = document.getElementById("scan-pdf-viewport");
  const img = document.getElementById("scan-pdf-img");
  const baseW = Math.max(320, vp.clientWidth - 24);
  img.style.width = Math.round(baseW * PDF_ZOOM) + "px";
  document.getElementById("pdf-zoom-indicator").textContent = Math.round(PDF_ZOOM * 100) + "%";
}

function adjustPdfZoom(delta) {
  PDF_ZOOM = Math.max(0.6, Math.min(2.6, Math.round((PDF_ZOOM + delta) * 10) / 10));
  applyPdfZoomWidth();
  if (PDF_ACTIVE_Y !== null) {
    const vp = document.getElementById("scan-pdf-viewport");
    const img = document.getElementById("scan-pdf-img");
    vp.scrollTo({ top: Math.max(0, (img.offsetHeight * (PDF_ACTIVE_Y / 1000.0)) - (vp.clientHeight / 2)), behavior: "smooth" });
  }
}

function resetPdfZoom() {
  PDF_ZOOM = 1.0;
  applyPdfZoomWidth();
}

async function stepPdfPage(delta) {
  if (!PDF_TOTAL_PAGES) return;
  const next = Math.max(1, Math.min(PDF_TOTAL_PAGES, PDF_CUR_PAGE + delta));
  if (next !== PDF_CUR_PAGE) await showPdfPage(next, null, null, null);
}
