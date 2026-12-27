/* Batch Scan Queue tab inside #modal-scan: multi-file queue, live progress, review handoff & conflict dialog */

let BATCH_QUEUE_STATE = null;
let ACTIVE_BATCH_ITEM_ID = "";
let ACTIVE_BATCH_OWNER_NAME = "";
let PENDING_CONFLICT_INDICES = [];
let PENDING_CONFLICT_HH_ID = "";

window.onBatchQueueUpdate = function (snapshot) {
  BATCH_QUEUE_STATE = snapshot;
  renderBatchQueue();
};

async function loadBatchQueueState() {
  try {
    BATCH_QUEUE_STATE = await api().get_batch_queue_state();
    renderBatchQueue();
  } catch (e) {
    showToast("Không tải được hàng đợi quét hàng loạt: " + e, 3500);
  }
}

function updateBatchTabBadge(snap) {
  const badge = document.getElementById("scan-tab-batch-badge");
  if (!badge) return;
  const s = snap || BATCH_QUEUE_STATE;
  if (!s || !s.total) {
    badge.classList.add("hidden");
    return;
  }
  const c = s.counts || {};
  const activeCount = (c.pending || 0) + (c.scanning || 0) + (c.ready || 0);
  if (activeCount > 0) {
    badge.textContent = String(activeCount);
    badge.classList.remove("hidden");
  } else {
    badge.classList.add("hidden");
  }
}

function renderBatchQueue() {
  const s = BATCH_QUEUE_STATE || { running: false, total: 0, counts: {}, items: [], total_usage_vnd: 0 };
  updateBatchTabBadge(s);

  const c = s.counts || {};
  const summaryEl = document.getElementById("batch-summary-text");
  if (summaryEl) {
    const parts = [
      `${s.total || 0} file`,
      `${c.ready || 0} chờ duyệt`,
      `${c.applied || 0} đã áp`,
    ];
    if (c.pending) parts.push(`${c.pending} chờ quét`);
    if (c.error || c.cancelled) parts.push(`${(c.error || 0) + (c.cancelled || 0)} lỗi/dừng`);
    if (s.total_usage_vnd) parts.push(`~${Number(s.total_usage_vnd).toLocaleString("vi-VN")} đ`);
    summaryEl.textContent = parts.join(" • ");
  }

  const startBtn = document.getElementById("btn-batch-start");
  const stopBtn = document.getElementById("btn-batch-stop");
  const retryBtn = document.getElementById("btn-batch-retry");
  const clearDoneBtn = document.getElementById("btn-batch-clear-done");
  if (startBtn) {
    startBtn.classList.toggle("hidden", !!s.running);
    startBtn.disabled = !(c.pending > 0);
    startBtn.textContent = (c.ready || c.applied) && c.pending ? "▶ Tiếp tục quét" : "▶ Bắt đầu quét";
  }
  if (stopBtn) stopBtn.classList.toggle("hidden", !s.running);
  if (retryBtn) retryBtn.classList.toggle("hidden", !!s.running || !((c.error || 0) + (c.cancelled || 0)));
  if (clearDoneBtn) clearDoneBtn.classList.toggle("hidden", !(c.applied > 0));

  const tbody = document.getElementById("batch-queue-body");
  if (!tbody) return;
  const items = s.items || [];
  if (!items.length) {
    tbody.innerHTML = `<tr><td colspan="5" class="c-center" style="padding:28px;color:var(--outline)">Chưa có file nào trong hàng đợi. Bấm <b>+ Chọn nhiều file PDF/Ảnh…</b> (mỗi file = 1 hộ dân) để bắt đầu.</td></tr>`;
    return;
  }

  const statusMeta = {
    pending: { label: "Chờ quét", cls: "bq-st-pending" },
    scanning: { label: "Đang quét…", cls: "bq-st-scanning" },
    ready: { label: "Chờ duyệt", cls: "bq-st-ready" },
    applied: { label: "Đã áp", cls: "bq-st-applied" },
    error: { label: "Lỗi", cls: "bq-st-error" },
    cancelled: { label: "Tạm dừng", cls: "bq-st-warn" },
  };

  tbody.innerHTML = items.map((it, idx) => {
    const st = statusMeta[it.status] || { label: it.status, cls: "bq-st-pending" };
    const canReview = it.status === "ready" || it.status === "applied";
    const canRemove = it.status !== "scanning";
    const statsText = canReview
      ? `${it.item_count} mục${it.needs_review_count ? ` (${it.needs_review_count} soát)` : ""}`
      : "—";
    return `
      <tr class="${it.status === "scanning" ? "bq-row-scanning" : ""}">
        <td class="c-center tabular">${idx + 1}</td>
        <td>
          <div style="font-weight:600;color:var(--on-surface)">${esc(it.owner_name || it.file_name)}</div>
          <div style="font-size:11px;color:var(--on-surface-variant)" class="truncate" title="${esc(it.file_path)}">${esc(it.file_name)}</div>
        </td>
        <td>
          <span class="bq-status-pill ${st.cls}">${esc(st.label)}</span>
          <div style="font-size:11px;color:var(--on-surface-variant);margin-top:2px" class="truncate" title="${esc(it.status_message)}">${esc(it.status_message)}</div>
        </td>
        <td class="c-center tabular" style="font-size:12px">${esc(statsText)}</td>
        <td class="c-right" style="white-space:nowrap">
          ${canReview ? `<button class="btn ${it.status === "ready" ? "btn-primary" : "btn-secondary"} btn-sm" type="button" onclick="openBatchItemForReview(${esc(JSON.stringify(it.item_id))})">${it.status === "ready" ? "Duyệt & Áp" : "Xem lại"}</button>` : ""}
          ${canRemove ? `<button class="btn-danger-ghost" type="button" title="Xóa khỏi hàng đợi" onclick="removeBatchScanItem(${esc(JSON.stringify(it.item_id))})">✕</button>` : ""}
        </td>
      </tr>
    `;
  }).join("");
}

async function pickBatchScanFiles() {
  const res = await api().pick_batch_scan_files();
  if (res && res.queue) {
    BATCH_QUEUE_STATE = res.queue;
    renderBatchQueue();
    if (!res.cancelled && res.queue.added) {
      showToast(`Đã thêm ${res.queue.added} file vào hàng đợi`);
    }
  }
}

async function startBatchScan() {
  const res = await api().start_batch_scan();
  if (res && res.error) {
    showToast(res.error, 4500);
    return;
  }
  if (res && res.queue) {
    BATCH_QUEUE_STATE = res.queue;
    renderBatchQueue();
  }
}

async function stopBatchScan() {
  const res = await api().stop_batch_scan();
  if (res && res.queue) {
    BATCH_QUEUE_STATE = res.queue;
    renderBatchQueue();
  }
  showToast("Đang tạm dừng hàng đợi sau bước hiện tại…");
}

async function retryBatchScanFailed() {
  const res = await api().retry_batch_scan_failed();
  if (res && res.error) {
    showToast(res.error, 4500);
    return;
  }
  if (res && res.queue) {
    BATCH_QUEUE_STATE = res.queue;
    renderBatchQueue();
  }
}

async function removeBatchScanItem(itemId) {
  BATCH_QUEUE_STATE = await api().remove_batch_scan_item(itemId);
  renderBatchQueue();
}

async function clearBatchCompleted() {
  BATCH_QUEUE_STATE = await api().clear_batch_scan_completed();
  renderBatchQueue();
}

function clearBatchReviewBanner() {
  ACTIVE_BATCH_ITEM_ID = "";
  ACTIVE_BATCH_OWNER_NAME = "";
  const banner = document.getElementById("batch-review-banner");
  if (banner) banner.classList.add("hidden");
}

function returnToBatchQueueTab() {
  clearBatchReviewBanner();
  switchScanTab("batch");
}

async function openBatchItemForReview(itemId) {
  const res = await api().open_batch_item_for_review(itemId);
  if (res && res.error) {
    showToast(res.error, 4500);
    return;
  }
  ACTIVE_BATCH_ITEM_ID = res.batch_item_id || itemId;
  ACTIVE_BATCH_OWNER_NAME = res.owner_name || "";

  // Switch to review mode (API tab) with PDF viewer & target = new household
  switchScanTab("api");
  const fileInp = document.getElementById("scan-api-file");
  if (fileInp) fileInp.value = res.file_path || "";
  const targetSel = document.getElementById("scan-target-mode");
  if (targetSel) targetSel.value = "new";

  const banner = document.getElementById("batch-review-banner");
  const bannerTitle = document.getElementById("batch-review-banner-title");
  if (banner && bannerTitle) {
    bannerTitle.textContent = `Đang duyệt hộ từ hàng đợi: ${ACTIVE_BATCH_OWNER_NAME || res.file_name || ""}`;
    banner.classList.remove("hidden");
  }

  SCAN_ROWS = res.rows || [];
  SCAN_ACTIVE_IDX = SCAN_ROWS.length ? 0 : -1;
  PDF_TOTAL_PAGES = res.total_pages || 0;
  _updateScanSplitLayout(false);

  const statusEl = document.getElementById("scan-status");
  if (statusEl) {
    statusEl.textContent = `Hộ '${ACTIVE_BATCH_OWNER_NAME}': ${SCAN_ROWS.length} hạng mục — kiểm tra rồi bấm 'Áp dụng vào bảng tính'.`;
  }
  renderScanTable();
  if (SCAN_ACTIVE_IDX >= 0) {
    populateScanDirectEditor();
    await loadScanRowInspector(SCAN_ACTIVE_IDX);
  }
  if (PDF_TOTAL_PAGES > 0) {
    const firstRow = SCAN_ROWS[0];
    await showPdfPage(
      (firstRow && firstRow.source_page) || 1,
      firstRow ? firstRow.source_y : null,
      firstRow ? firstRow.source_y_top : null,
      firstRow ? firstRow.source_y_bottom : null
    );
  }
}

async function executeScanImport(indices, mode, targetHouseholdId = "") {
  const wasBatchId = ACTIVE_BATCH_ITEM_ID || "";
  const st = await api().import_scan_results(indices, mode, targetHouseholdId, wasBatchId);
  applyState(st);

  if (wasBatchId) {
    clearBatchReviewBanner();
    BATCH_QUEUE_STATE = await api().get_batch_queue_state();
    renderBatchQueue();
    const remainingReady = (BATCH_QUEUE_STATE && BATCH_QUEUE_STATE.counts && BATCH_QUEUE_STATE.counts.ready) || 0;
    if (remainingReady > 0) {
      switchScanTab("batch");
      showToast(`Đã áp ${indices.length} hạng mục — còn ${remainingReady} hộ chờ duyệt!`);
      return;
    }
  }

  closeModal("modal-scan");
  if (st && st.active_household && st.active_household.source_pdf_path) {
    const pane = document.getElementById("right-pane");
    if (pane && pane.classList.contains("hidden")) toggleRightPane();
    switchRightTab("pdf");
    showToast(`Đã nhập ${indices.length} hạng mục — bấm từng dòng trên bảng để soi PDF song song!`);
  } else {
    showToast(`Đã nhập ${indices.length} hạng mục vào bảng tính`);
  }
}

async function resolveBatchConflictChoice(strategy) {
  closeModal("modal-batch-conflict");
  const indices = PENDING_CONFLICT_INDICES.slice();
  const targetHhId = PENDING_CONFLICT_HH_ID;
  PENDING_CONFLICT_INDICES = [];
  PENDING_CONFLICT_HH_ID = "";
  if (!indices.length) return;
  await executeScanImport(indices, strategy, strategy === "new" ? "" : targetHhId);
}
