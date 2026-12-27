/* Interactive Frontend Bootstrap & State Orchestrator for Áp Giá QĐ46 Hà Tĩnh (pywebview) */

function esc(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

window.updateScanStatus = function(msg) {
  const el = document.getElementById("scan-status");
  if (el && msg) el.textContent = String(msg);
};

window.onAutosaveCompleted = function(payload) {
  if (!payload || !APP_STATE) return;
  APP_STATE.is_dirty = false;
  if (payload.file_name) APP_STATE.file_name = payload.file_name;
  if (payload.last_saved_time) APP_STATE.last_saved_time = payload.last_saved_time;
  const badge = document.getElementById("file-badge");
  if (badge && APP_STATE.file_name) {
    badge.textContent = APP_STATE.file_name;
    badge.classList.add("saved");
  }
  const saveEl = document.getElementById("footer-save-status");
  const saveWrap = document.getElementById("footer-save-wrap");
  if (saveEl && payload.last_saved_time) {
    saveEl.textContent = `Đã lưu lúc ${payload.last_saved_time}`;
  }
  if (saveWrap) saveWrap.classList.remove("dirty");
};

function syncSelectionAndPanels(st) {
  const fx = document.getElementById("fx-input");
  const rows = (st && st.rows) || [];
  if (SELECTED_ROW) {
    const match = rows.find(
      (r) => r.row_type === SELECTED_ROW.row_type
        && r.block_id === SELECTED_ROW.block_id
        && (r.adj_id || "") === (SELECTED_ROW.adj_id || "")
    );
    if (!match) {
      SELECTED_ROW = null;
      if (fx) fx.value = "";
      CURRENT_INSPECTOR = null;
      renderInspector();
    } else if (fx && document.activeElement !== fx) {
      const field = SELECTED_ROW.field || "qty";
      if (field === "price") {
        fx.value = (match.row_type === "MAIN" && match.has_merged_adjs)
          ? (match.price_expr || String(match.base_price ?? match.price ?? ""))
          : (match.price_expr || String(match.price ?? ""));
      } else if (field === "he_so") {
        fx.value = match.he_so_expr || match.he_so_display || "";
      } else {
        fx.value = match.qty_expr || match.qty_display || "";
      }
    }
  } else if (fx && document.activeElement !== fx) {
    fx.value = "";
  }
}

/* ==================== STATE RENDERING ==================== */
function applyState(st) {
  if (!st) return;
  APP_STATE = st;

  if (st.update_status && typeof renderUpdateStatus === "function") {
    renderUpdateStatus(st.update_status);
  }

  const isStart = st.view === "start";
  document.getElementById("view-start").classList.toggle("hidden", !isStart);
  document.getElementById("view-workspace").classList.toggle("hidden", isStart);

  if (isStart) {
    renderRecentFiles(st.recent_files || []);
    const apiPill = document.getElementById("home-api-pill");
    if (apiPill) {
      const keys = (st.gemini_config && st.gemini_config.gemini_api_keys) || [];
      if (keys.length) {
        apiPill.textContent = `Gemini API: Đã lưu ${keys.length} Key`;
        apiPill.className = "home-pill clickable ok";
      } else {
        apiPill.textContent = "Gemini API: Chưa cấu hình";
        apiPill.className = "home-pill clickable warn";
      }
    }
    return;
  }

  // Top bar badge & mode buttons
  const badge = document.getElementById("file-badge");
  if (st.file_name) {
    badge.textContent = st.is_dirty ? `${st.file_name} • Chưa lưu` : st.file_name;
    badge.classList.toggle("saved", !st.is_dirty);
  } else {
    badge.textContent = "Chưa lưu";
    badge.classList.remove("saved");
  }

  const mode = st.project.pricing_mode || 2;
  document.getElementById("btn-mode-1").classList.toggle("active", mode === 1);
  document.getElementById("btn-mode-2").classList.toggle("active", mode === 2);

  document.getElementById("btn-undo").disabled = !st.can_undo;
  document.getElementById("btn-redo").disabled = !st.can_redo;

  renderHouseholds(st.households || []);
  renderActiveHousehold(st.active_household, st.project);
  const tableWrap = document.querySelector(".table-wrap");
  const prevScroll = tableWrap ? tableWrap.scrollTop : 0;
  renderTable(st.rows || []);
  if (tableWrap) tableWrap.scrollTop = prevScroll;
  renderValidation(st.validation_issues || []);
  if (typeof renderQcBadge === "function") renderQcBadge(st.qc_summary);
  syncSelectionAndPanels(st);

  // Footer
  const saveEl = document.getElementById("footer-save-status");
  const saveWrap = document.getElementById("footer-save-wrap");
  if (st.is_dirty) {
    saveEl.textContent = "Có thay đổi chưa lưu";
    if (saveWrap) saveWrap.classList.add("dirty");
  } else if (st.last_saved_time) {
    saveEl.textContent = `Đã lưu lúc ${st.last_saved_time}`;
    if (saveWrap) saveWrap.classList.remove("dirty");
  } else {
    saveEl.textContent = "Sẵn sàng";
    if (saveWrap) saveWrap.classList.remove("dirty");
  }
  document.getElementById("footer-hh-total").textContent = st.active_household.total_display;
  document.getElementById("footer-hh-words").textContent = `Bằng chữ: ${st.active_household.total_words}`;
}

/* ==================== BACKGROUND EVENT POLLER (ZERO WINFORMS INVOKE DEADLOCK) ==================== */
let BG_EVENT_SEQ = 0;
let BG_POLL_IN_FLIGHT = false;

async function pollBackgroundEvents() {
  if (BG_POLL_IN_FLIGHT || document.hidden || !api()) return;
  BG_POLL_IN_FLIGHT = true;
  try {
    const res = await api().poll_background_events(BG_EVENT_SEQ);
    if (!res || !res.changed) return;
    BG_EVENT_SEQ = res.seq || BG_EVENT_SEQ;
    if (res.autosave && typeof window.onAutosaveCompleted === "function") {
      window.onAutosaveCompleted(res.autosave);
    }
    if (res.update_status && typeof window.onUpdateStatus === "function") {
      window.onUpdateStatus(res.update_status);
    }
    if (res.batch_queue && typeof window.onBatchQueueUpdate === "function") {
      window.onBatchQueueUpdate(res.batch_queue);
    }
    if (res.scan_status && typeof window.updateScanStatus === "function") {
      window.updateScanStatus(res.scan_status);
    }
  } catch (_) {
    // ignore transient poll errors during shutdown
  } finally {
    BG_POLL_IN_FLIGHT = false;
  }
}

/* ==================== BOOTSTRAP ==================== */
let APP_INITIALIZED = false;
async function initApp() {
  if (APP_INITIALIZED || !api()) return;
  APP_INITIALIZED = true;
  const st = await api().get_initial_state();
  applyState(st);
  await refreshCatalog();
  setInterval(pollBackgroundEvents, 1200);
}

window.addEventListener("pywebviewready", initApp);
window.addEventListener("DOMContentLoaded", () => {
  if (api()) initApp();
});
