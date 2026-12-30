/* Settings modal, Gemini keys, Ngoài mốc modal, Excel export, print preview & row context menu */

/* ==================== PROJECT SETTINGS & AI/SYSTEM SETTINGS ==================== */
function openProjectSettingsModal() {
  const p = (APP_STATE && APP_STATE.project) || {};
  document.getElementById("st-name").value = p.ten_du_an || "";
  document.getElementById("st-heso").value = p.he_so_nha_mac_dinh || 1.1;
  document.getElementById("st-mode").value = String(p.pricing_mode || 2);
  document.getElementById("st-cq").value = p.co_quan_cap_tren || "";
  document.getElementById("st-dv").value = p.don_vi_lap || "";
  document.getElementById("st-bbkd").value = p.so_bbkd_template || "";
  document.getElementById("st-bbag").value = p.so_bbag_template || "";
  document.getElementById("st-ldp").value = p.lanh_dao_phong || "";
  document.getElementById("st-gd").value = p.giam_doc || "";
  document.getElementById("st-cancu").value = (p.can_cu_phap_ly || []).join("\n");
  document.getElementById("st-members").value = (p.members || []).join("\n");
  openModal("modal-project-settings");
}

function openAiSettingsModal() {
  const g = (APP_STATE && APP_STATE.gemini_config) || {};
  const gemSel = document.getElementById("st-gem-model");
  gemSel.value = g.gemini_model || "gemini-3.5-flash-lite";
  if (!gemSel.value) gemSel.value = "gemini-3.5-flash-lite";
  renderGeminiKeysList(g.gemini_api_keys || []);
  const verEl = document.getElementById("st-app-version");
  if (verEl) verEl.textContent = `v${(APP_STATE && APP_STATE.app_version) || "1.0.0"}`;
  const autoUpd = document.getElementById("st-auto-update");
  if (autoUpd) autoUpd.checked = !APP_STATE || APP_STATE.auto_check_updates !== false;
  if (APP_STATE && APP_STATE.update_status) renderUpdateStatus(APP_STATE.update_status);
  openModal("modal-ai-settings");
}

// Backward-compatible alias
function openSettingsModal() {
  openAiSettingsModal();
}

function renderGeminiKeysList(keys) {
  const el = document.getElementById("st-keys-list");
  if (!keys.length) {
    el.innerHTML = `<div style="font-size:12px;color:var(--outline);padding:6px 8px;border:1px dashed var(--outline-variant);border-radius:6px">Chưa có API Key nào trên máy này. Hãy thêm ít nhất 1 Key bên dưới.</div>`;
    return;
  }
  el.innerHTML = keys.map((k) => `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 10px;border-radius:6px;border:1px solid ${k.is_active ? "var(--primary)" : "var(--outline-variant)"};background:${k.is_active ? "var(--secondary-container)" : "var(--surface)"}">
      <label style="display:flex;align-items:center;gap:8px;cursor:pointer;flex:1;min-width:0">
        <input type="radio" name="active-gem-key" ${k.is_active ? "checked" : ""} onchange="setActiveGeminiKey(${k.idx})">
        <strong style="font-size:12px">${esc(k.label)}</strong>
        <span class="mono" style="font-size:11.5px;color:var(--on-surface-variant)">${esc(k.masked)}</span>
        ${k.is_active ? `<span class="code-pill">Đang dùng</span>` : ""}
      </label>
      <button class="btn-danger-ghost" type="button" title="Xóa Key này" onclick="deleteGeminiKey(${k.idx})">✕</button>
    </div>
  `).join("");
}

async function addGeminiApiKey() {
  const lbl = document.getElementById("st-new-key-label").value;
  const val = document.getElementById("st-new-key-val").value;
  const res = await api().add_gemini_api_key(lbl, val);
  if (res.error) { showToast(res.error); return; }
  document.getElementById("st-new-key-label").value = "";
  document.getElementById("st-new-key-val").value = "";
  applyState(res.state);
  renderGeminiKeysList((res.state.gemini_config || {}).gemini_api_keys || []);
  showToast("Đã lưu API Key vào máy này");
}

async function setActiveGeminiKey(idx) {
  const st = await api().set_active_gemini_api_key(idx);
  applyState(st);
  renderGeminiKeysList((st.gemini_config || {}).gemini_api_keys || []);
}

async function deleteGeminiKey(idx) {
  const st = await api().delete_gemini_api_key(idx);
  applyState(st);
  renderGeminiKeysList((st.gemini_config || {}).gemini_api_keys || []);
  showToast("Đã xóa API Key khỏi máy này");
}

async function submitProjectSettings() {
  const payload = {
    ten_du_an: document.getElementById("st-name").value,
    he_so_nha_mac_dinh: document.getElementById("st-heso").value,
    pricing_mode: parseInt(document.getElementById("st-mode").value, 10) || 2,
    co_quan_cap_tren: document.getElementById("st-cq").value,
    don_vi_lap: document.getElementById("st-dv").value,
    so_bbkd_template: document.getElementById("st-bbkd").value,
    so_bbag_template: document.getElementById("st-bbag").value,
    lanh_dao_phong: document.getElementById("st-ldp").value,
    giam_doc: document.getElementById("st-gd").value,
    can_cu_phap_ly: document.getElementById("st-cancu").value.split("\n").map((s) => s.trim()).filter(Boolean),
    members: document.getElementById("st-members").value.split("\n").map((s) => s.trim()).filter(Boolean),
  };
  const st = await api().update_project_settings(payload);
  closeModal("modal-project-settings");
  applyState(st);
  showToast("Đã lưu thông tin dự án");
}

async function submitAiSettings() {
  const payload = {
    gemini_model: document.getElementById("st-gem-model").value,
  };
  const st = await api().update_ai_settings(payload);
  closeModal("modal-ai-settings");
  applyState(st);
  showToast("Đã lưu cấu hình AI trên máy này");
}

/* ==================== AUTO-UPDATE UI ==================== */
let LAST_UPDATE_STATUS = null;
let UPDATE_BANNER_DISMISSED = false;

function renderUpdateStatus(st) {
  if (!st) return;
  LAST_UPDATE_STATUS = st;
  const banner = document.getElementById("update-banner");
  const titleEl = document.getElementById("update-banner-title");
  const subEl = document.getElementById("update-banner-sub");
  const stText = document.getElementById("st-update-status");

  if (st.status === "ready" && st.latest_version) {
    if (titleEl) titleEl.textContent = `Đã tải xong phiên bản v${st.latest_version}`;
    if (subEl) subEl.textContent = "Nhấn để khởi động lại và cập nhật ngay";
    if (banner && !UPDATE_BANNER_DISMISSED) banner.classList.remove("hidden");
    if (stText) stText.textContent = `Bản mới v${st.latest_version} đã tải xong và xác thực SHA-256 — sẵn sàng khởi động lại để cập nhật.`;
  } else {
    if (banner) banner.classList.add("hidden");
    if (stText) {
      if (st.status === "checking") stText.textContent = "Đang kiểm tra bản cập nhật mới…";
      else if (st.status === "downloading") stText.textContent = `Đang tải ngầm bản v${st.latest_version || ""} (${st.progress_pct || 0}%)…`;
      else if (st.status === "up_to_date") stText.textContent = `Bạn đang dùng phiên bản mới nhất (v${st.current_version || "1.0.0"}).`;
      else if (st.status === "error") stText.textContent = st.error || "Không kiểm tra được cập nhật.";
      else stText.textContent = "";
    }
  }
}

window.onUpdateStatus = function (payload) {
  renderUpdateStatus(payload);
};

function dismissUpdateBanner() {
  UPDATE_BANNER_DISMISSED = true;
  const banner = document.getElementById("update-banner");
  if (banner) banner.classList.add("hidden");
}

function openUpdateNotesModal() {
  const st = LAST_UPDATE_STATUS || (APP_STATE && APP_STATE.update_status) || {};
  const titleEl = document.getElementById("upd-notes-title");
  const bodyEl = document.getElementById("upd-notes-body");
  if (titleEl) titleEl.textContent = `Có gì mới trong v${st.latest_version || ""}`;
  if (bodyEl) bodyEl.textContent = st.release_notes || "Bản cập nhật cải thiện độ ổn định và độ chính xác áp giá.";
  openModal("modal-update-notes");
}

async function toggleAutoCheckUpdates(enabled) {
  await api().set_auto_check_updates(!!enabled);
  if (APP_STATE) APP_STATE.auto_check_updates = !!enabled;
}

async function checkForUpdatesManual() {
  UPDATE_BANNER_DISMISSED = false;
  const stText = document.getElementById("st-update-status");
  if (stText) stText.textContent = "Đang kiểm tra bản cập nhật mới…";
  await api().check_for_updates_now();
}

async function restartToUpdate() {
  try {
    if (typeof flushHouseholdMetaIfNeeded === "function") {
      await flushHouseholdMetaIfNeeded();
    }
    if (APP_STATE && APP_STATE.view === "workspace" && APP_STATE.is_dirty && !APP_STATE.file_path) {
      if (confirm("Hồ sơ mới hiện chưa được lưu thành file. Bạn có muốn LƯU trước khi khởi động lại để cập nhật không?")) {
        await saveProject(true);
      }
    }
    const res = await api().restart_to_update();
    if (res && !res.ok) {
      showToast(res.error || "Không thể khởi chạy trình cập nhật", 5000);
      return;
    }
    showToast("Đang khởi động lại để cập nhật…", 4000);
  } catch (e) {
    showToast("Lỗi khi cập nhật: " + e, 4500);
  }
}

/* ==================== NGOAI MOC MODAL ==================== */
function openNgoaiMocModal() {
  EDITING_NGOAI_MOC_CODE = "";
  const titleEl = document.getElementById("nm-modal-title");
  const btnEl = document.getElementById("nm-submit-btn");
  if (titleEl) titleEl.textContent = "Thêm phân nhóm Ngoài mốc";
  if (btnEl) btnEl.textContent = "Thêm phân nhóm";
  document.getElementById("nm-prefix").disabled = false;
  document.getElementById("nm-rate").value = "70";
  document.getElementById("nm-name").value = "";
  openModal("modal-ngoai-moc");
}

function openEditNgoaiMoc(secCode, secName) {
  EDITING_NGOAI_MOC_CODE = secCode;
  const titleEl = document.getElementById("nm-modal-title");
  const btnEl = document.getElementById("nm-submit-btn");
  if (titleEl) titleEl.textContent = `Sửa phân nhóm Ngoài mốc (${secCode})`;
  if (btnEl) btnEl.textContent = "Lưu thay đổi";
  document.getElementById("nm-prefix").value = secCode.startsWith("III") ? "III" : "II";
  document.getElementById("nm-prefix").disabled = true;
  const coeffs = (APP_STATE && APP_STATE.active_household && APP_STATE.active_household.section_coefficients) || {};
  const existingRate = coeffs[secCode];
  document.getElementById("nm-rate").value = existingRate != null ? String(Math.round(existingRate * 10000) / 100) : "70";
  document.getElementById("nm-name").value = secName || "";
  openModal("modal-ngoai-moc");
}

async function submitNgoaiMoc() {
  const prefix = document.getElementById("nm-prefix").value;
  const rate = parseFloat(document.getElementById("nm-rate").value) || 70;
  const name = document.getElementById("nm-name").value;
  const st = EDITING_NGOAI_MOC_CODE
    ? await api().edit_ngoai_moc_section(EDITING_NGOAI_MOC_CODE, rate, name)
    : await api().add_ngoai_moc_section(prefix, rate, name);
  EDITING_NGOAI_MOC_CODE = "";
  closeModal("modal-ngoai-moc");
  applyState(st);
  showToast("Đã cập nhật phân nhóm Ngoài mốc");
}

async function removeNgoaiMoc(secCode) {
  if (!confirm(`Xóa phân nhóm ngoài mốc ${secCode}?`)) return;
  applyState(await api().remove_ngoai_moc_section(secCode));
}

/* ==================== EXPORT & PREVIEW ==================== */
async function _doExportSingleExcel() {
  try {
    await flushHouseholdMetaIfNeeded();
    const res = await api().export_excel_single(null);
    if (res && res.error) {
      showToast(res.error, 4500);
      return;
    }
    if (res && !res.cancelled && res.path) {
      showToast("Đã xuất Excel thành công!");
      await api().open_file_in_os(res.path);
    }
  } catch (e) {
    showToast("Lỗi xuất Excel: " + e, 4500);
  }
}

async function exportSingleExcel() {
  await flushHouseholdMetaIfNeeded();
  if (typeof gateExportWithQc === "function") {
    await gateExportWithQc("single", _doExportSingleExcel);
  } else {
    await _doExportSingleExcel();
  }
}

async function _doExportProjectExcel() {
  try {
    await flushHouseholdMetaIfNeeded();
    const res = await api().export_excel_project(null);
    if (res && res.error) {
      showToast(res.error, 4500);
      return;
    }
    if (res && !res.cancelled && res.path) {
      showToast("Đã xuất Excel toàn dự án thành công!");
      await api().open_file_in_os(res.path);
    }
  } catch (e) {
    showToast("Lỗi xuất Excel toàn dự án: " + e, 4500);
  }
}

async function exportProjectExcel() {
  await flushHouseholdMetaIfNeeded();
  if (typeof gateExportWithQc === "function") {
    await gateExportWithQc("project", _doExportProjectExcel);
  } else {
    await _doExportProjectExcel();
  }
}

function openPreviewModal() {
  const hh = APP_STATE.active_household;
  const rows = APP_STATE.rows || [];
  const body = document.getElementById("preview-body");
  body.innerHTML = `
    <div style="text-align:center;margin-bottom:12px">
      <div style="font-size:15px;font-weight:700">BẢNG ÁP GIÁ BỒI THƯỜNG, HỖ TRỢ — HÀ TĨNH (QĐ 99/2026)</div>
      <div style="font-size:13px;margin-top:4px">Chủ hộ: <strong>${esc(hh.owner_name)}</strong> • Địa chỉ: ${esc(hh.owner_address)}</div>
    </div>
    <table class="grid-table preview-table" style="border:1px solid var(--outline-variant)">
      <thead>
        <tr>
          <th class="c-center" style="width:45px">TT</th>
          <th>Nội dung tài sản / công trình</th>
          <th class="c-center" style="width:65px">ĐVT</th>
          <th class="c-right" style="width:80px">KL</th>
          <th class="c-right" style="width:105px">Đơn giá</th>
          <th class="c-right" style="width:55px">HS</th>
          <th class="c-right" style="width:120px">Thành tiền</th>
        </tr>
      </thead>
      <tbody>
        ${rows.map((r) => r.row_type === "SECTION"
          ? `<tr class="row-section"><td class="c-center">${esc(r.tt)}</td><td colspan="5">${esc(r.name)}</td><td class="c-right tabular">${esc(r.amount_display)}</td></tr>`
          : `<tr><td class="c-center">${esc(r.tt)}</td><td class="${r.row_type === "ADJ" ? "adj-indent" : ""}">${esc(r.name)}</td><td class="c-center">${esc(r.unit)}</td><td class="c-right tabular">${esc(r.qty_display)}</td><td class="c-right tabular">${esc(r.price_display)}</td><td class="c-right tabular">${esc(r.he_so_display)}</td><td class="c-right tabular">${esc(r.amount_display)}</td></tr>`
        ).join("")}
      </tbody>
    </table>
    <div style="text-align:right;margin-top:12px">
      <div style="font-size:15px;font-weight:700;color:var(--tertiary)">TỔNG CỘNG: ${esc(hh.total_display)}</div>
      <div style="font-size:12.5px;font-style:italic;color:var(--on-surface-variant)">Bằng chữ: ${esc(hh.total_words)}</div>
    </div>
  `;
  openModal("modal-preview");
}

/* ==================== ROW CONTEXT MENU ==================== */
function hideContextMenu() {
  const menu = document.getElementById("row-context-menu");
  if (menu) menu.classList.add("hidden");
}
document.addEventListener("click", hideContextMenu);
document.addEventListener("mousedown", (e) => {
  const menu = document.getElementById("row-context-menu");
  if (menu && !menu.classList.contains("hidden") && !menu.contains(e.target)) {
    hideContextMenu();
  }
}, true);

function openRowContextMenu(e, row_type, block_id, adj_id) {
  e.preventDefault();
  selectTableRow(row_type, block_id, adj_id, "qty");
  const menu = document.getElementById("row-context-menu");
  const nmSecs = (APP_STATE && APP_STATE.active_household && APP_STATE.active_household.ngoai_moc_sections) || [];
  const secButtons = [
    ["I", "Phần I — Đất đai"],
    ["II.a", "Phần II — Trong mốc"],
    ["III.a", "Phần III — Cây cối"],
    ...nmSecs.map((s) => [s, `Ngoài mốc (${s})`]),
  ];

  const eBlk = esc(block_id);
  const eRowType = esc(row_type);
  const eAdjId = esc(adj_id || "");
  menu.innerHTML = `
    <button class="ctx-item" onclick="ctxDuplicate('${eBlk}')"><span>Nhân bản dòng</span></button>
    <button class="ctx-item" onclick="ctxCopy('${eBlk}')"><span>Sao chép dòng</span><span style="color:var(--outline);font-size:11px">Ctrl+C</span></button>
    <button class="ctx-item" onclick="ctxPaste('${eBlk}')"><span>Dán dòng vào dưới</span><span style="color:var(--outline);font-size:11px">Ctrl+V</span></button>
    <button class="ctx-item" onclick="ctxPasteAdjs('${eBlk}')"><span>Dán bộ điều chỉnh vào mục này</span></button>
    <div class="ctx-sep"></div>
    <button class="ctx-item" onclick="ctxStartAssignCode('${eBlk}')"><span>Đổi / Gán mã đơn giá từ Kho giá…</span></button>
    <button class="ctx-item" onclick="ctxResynth('${eBlk}')"><span>Tổng hợp lại tên (Chế độ 2: Gộp ĐC)</span></button>
    <div class="ctx-sep"></div>
    <div class="ctx-sub-label">Chuyển phân nhóm</div>
    ${secButtons.map(([code, lbl]) => `<button class="ctx-item" onclick="ctxSwitchSec('${eBlk}','${esc(code)}')"><span>→ ${esc(lbl)}</span></button>`).join("")}
    <div class="ctx-sep"></div>
    <button class="ctx-item danger" onclick="deleteRow('${eRowType}','${eBlk}','${eAdjId}')"><span>Xóa dòng này</span></button>
    <button class="ctx-item danger" onclick="ctxClearAll()"><span>Xóa hết bảng hộ này…</span></button>
  `;

  menu.classList.remove("hidden");
  const x = Math.min(e.clientX, window.innerWidth - 245);
  const y = Math.min(e.clientY, window.innerHeight - menu.offsetHeight - 12);
  menu.style.left = Math.max(8, x) + "px";
  menu.style.top = Math.max(8, y) + "px";
}

async function ctxDuplicate(block_id) {
  applyState(await api().duplicate_row(block_id));
  showToast("Đã nhân bản dòng");
}

async function ctxCopy(block_id) {
  const r = await api().copy_row(block_id);
  if (r.ok) showToast(`Đã sao chép dòng (${r.adj_count} ĐC)`);
}

async function ctxPaste(after_id) {
  applyState(await api().paste_row(after_id));
  showToast("Đã dán dòng");
}

async function ctxPasteAdjs(block_id) {
  applyState(await api().paste_adjustments(block_id));
  await refreshInspectorIfOpen(block_id);
  showToast("Đã dán bộ điều chỉnh");
}

function ctxStartAssignCode(block_id) {
  setCatalogTarget(block_id);
  focusCatalogSearch();
  showToast("Nhấp đúp 1 mã trong Kho đơn giá bên phải để gán cho dòng đang chọn", 4000);
}

async function ctxResynth(block_id) {
  applyState(await api().resynthesize_block_name(block_id));
  await refreshInspectorIfOpen(block_id);
  showToast("Đã tổng hợp lại tên mục chính");
}

async function ctxSwitchSec(block_id, sec) {
  applyState(await api().switch_block_section(block_id, sec));
  await refreshInspectorIfOpen(block_id);
  showToast(`Đã chuyển sang phân nhóm ${sec}`);
}

async function ctxClearAll() {
  if (!confirm("Xóa toàn bộ các hạng mục trong bảng của hộ này?")) return;
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  applyState(await api().clear_all_rows());
  renderInspector();
  showToast("Đã xóa sạch bảng hộ hiện tại");
}
