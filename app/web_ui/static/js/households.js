/* Project lifecycle, recent files, household CRUD, metadata, undo/redo & mode controls */

function renderRecentFiles(list) {
  const container = document.getElementById("recent-list");
  const titleEl = document.getElementById("home-recent-title");
  const q = ((document.getElementById("home-recent-search") || {}).value || "").toLowerCase().trim();
  const filtered = q
    ? list.filter((it) => `${it.project_name || ""} ${it.name || ""} ${it.path || ""}`.toLowerCase().includes(q))
    : list;

  if (titleEl) titleEl.textContent = `Hồ sơ gần đây (${filtered.length})`;
  if (!filtered.length) {
    container.innerHTML = `<tr><td colspan="5" style="padding:36px;text-align:center;color:var(--outline);font-size:13px">${q ? "Không tìm thấy hồ sơ phù hợp." : "Chưa có hồ sơ nào được mở gần đây. Bấm <b>Tạo dự án mới</b> hoặc <b>Mở hồ sơ dự án (.gpmb)</b> ở trên để bắt đầu."}</td></tr>`;
    return;
  }
  container.innerHTML = filtered.map((it) => `
    <tr onclick="openProjectPath(${esc(JSON.stringify(it.path))})">
      <td><strong style="color:var(--on-surface)">${esc(it.project_name || it.name)}</strong></td>
      <td class="truncate" style="max-width:420px;color:var(--on-surface-variant)" title="${esc(it.path)}">${esc(it.path)}</td>
      <td class="tabular" style="color:var(--on-surface-variant)">${esc(it.mtime || "")}</td>
      <td class="tabular" style="text-align:right;color:var(--on-surface-variant)">${esc(it.size || "")}</td>
      <td style="text-align:center;white-space:nowrap" onclick="event.stopPropagation()">
        <button class="btn btn-tonal-primary btn-sm" onclick="openProjectPath(${esc(JSON.stringify(it.path))})">Mở</button>
        <button class="btn-danger-ghost" title="Xóa khỏi danh sách" onclick="removeRecent(${esc(JSON.stringify(it.path))})">✕</button>
      </td>
    </tr>
  `).join("");
}

function _normSearchVi(str) {
  return String(str || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[đĐ]/g, "d")
    .toLowerCase()
    .trim();
}

function filterHouseholdsList() {
  if (APP_STATE && Array.isArray(APP_STATE.households)) {
    renderHouseholds(APP_STATE.households);
  }
}

async function returnToWorkspace() {
  const st = await api().return_to_workspace();
  applyState(st);
  await refreshCatalog();
}

function renderHouseholds(list) {
  const qRaw = (document.getElementById("hh-search")?.value || "").trim();
  const qNorm = _normSearchVi(qRaw);
  const filtered = qNorm
    ? list.filter((h) => _normSearchVi(`${h.index} ${h.owner_name || ""}`).includes(qNorm))
    : list;

  document.getElementById("hh-count-title").textContent = qNorm
    ? `Các hộ (${filtered.length}/${list.length})`
    : `Các hộ (${list.length})`;
  const el = document.getElementById("hh-list");
  if (!filtered.length) {
    el.innerHTML = `<div style="padding:18px 10px;text-align:center;font-size:12px;color:var(--outline)">Không tìm thấy hộ phù hợp.</div>`;
    return;
  }
  const byHh = (APP_STATE && APP_STATE.qc_summary && APP_STATE.qc_summary.by_household) || {};
  el.innerHTML = filtered.map((h) => {
    const qc = byHh[h.id] || { errors: 0, warnings: 0 };
    const qcTag = qc.errors > 0
      ? `<span class="hh-qc-dot err" title="${qc.errors} lỗi đỏ, ${qc.warnings} cảnh báo">${qc.errors} lỗi</span>`
      : (qc.warnings > 0
        ? `<span class="hh-qc-dot warn" title="${qc.warnings} cảnh báo">${qc.warnings} CB</span>`
        : `<span class="hh-qc-dot ok" title="Không có lỗi">✓</span>`);
    return `
    <div class="hh-card ${h.is_active ? "active" : ""}" onclick="selectHousehold('${esc(h.id)}')">
      <div class="hh-card-info">
        <div class="hh-card-name truncate">${h.index}. ${esc(h.owner_name)}</div>
        <div class="hh-card-sub-row">
          <span class="hh-card-total tabular">${esc(h.total_display)}</span>
          ${qcTag}
        </div>
      </div>
      <div class="hh-card-actions">
        <button class="btn-danger-ghost" title="Nhân bản hộ" onclick="event.stopPropagation();duplicateHousehold('${esc(h.id)}')">⧉</button>
        ${list.length > 1 ? `<button class="btn-danger-ghost" title="Xóa hộ" onclick="event.stopPropagation();deleteHousehold('${esc(h.id)}')">✕</button>` : ""}
      </div>
    </div>
  `;
  }).join("");
}

function renderActiveHousehold(hh, proj) {
  document.getElementById("hh-summary-counts").textContent = `${hh.main_count} mục chính • ${hh.adj_count} điều chỉnh`;
  document.getElementById("hh-summary-val").textContent = hh.total_display;
  document.getElementById("proj-grand-total").textContent = proj.grand_total_display;

  document.getElementById("meta-summary-line").innerHTML =
    `Thông tin hộ: <strong>${esc(hh.owner_name || "(Chưa nhập tên)")}</strong>${hh.owner_address ? " — " + esc(hh.owner_address) : ""}`;

  const setIfNotFocused = (id, val) => {
    const inp = document.getElementById(id);
    if (document.activeElement !== inp) inp.value = val || "";
  };
  setIfNotFocused("inp-owner", hh.owner_name);
  setIfNotFocused("inp-cccd", hh.owner_cccd);
  setIfNotFocused("inp-cccd-date", hh.owner_cccd_issue_date);
  setIfNotFocused("inp-address", hh.owner_address);
  setIfNotFocused("inp-phone", hh.owner_phone);
}

function renderValidation(issues) {
  const bar = document.getElementById("validation-bar");
  if (!issues.length) {
    bar.classList.add("hidden");
    return;
  }
  bar.classList.remove("hidden");
  document.getElementById("validation-text").textContent =
    `⚠ Có ${issues.length} mục cần kiểm tra (${issues[0].msg})`;
}

function openNewProjectModal() {
  openModal("modal-new-proj");
}

async function submitNewProject() {
  const heSoEl = document.getElementById("np-heso");
  const heSoVal = heSoEl ? (parseFloat(heSoEl.value) || 1.1) : 1.1;
  const payload = {
    ten_du_an: document.getElementById("np-name").value,
    he_so_nha_mac_dinh: heSoVal,
    pricing_mode: parseInt(document.getElementById("np-mode").value, 10) || 2,
  };
  const st = await api().new_project(payload);
  closeModal("modal-new-proj");
  applyState(st);
  await refreshCatalog();
  showToast("Đã khởi tạo dự án mới");
}

async function openProjectDialog() {
  try {
    const res = await api().open_project(null);
    if (res && res.error) {
      if (res.state) applyState(res.state);
      showToast(res.error, 4000);
      return;
    }
    if (res && !res.cancelled) {
      applyState(res.state);
      await refreshCatalog();
      showToast("Đã mở hồ sơ dự án");
    }
  } catch (e) {
    showToast("Không mở được hồ sơ: " + e, 4000);
  }
}

async function openProjectPath(path) {
  try {
    const res = await api().open_project(path);
    if (res.error) {
      applyState(res.state);
      showToast(res.error, 4000);
      return;
    }
    if (!res.cancelled) {
      applyState(res.state);
      await refreshCatalog();
    }
  } catch (e) {
    showToast("Không mở được file: " + e, 4000);
  }
}

async function removeRecent(path) {
  const st = await api().remove_recent(path);
  applyState(st);
}

async function flushHouseholdMetaIfNeeded() {
  if (!APP_STATE || APP_STATE.view !== "workspace" || !APP_STATE.active_household) return;
  const hh = APP_STATE.active_household;
  const cur = {
    owner_name: (document.getElementById("inp-owner")?.value || "").trim(),
    owner_cccd: (document.getElementById("inp-cccd")?.value || "").trim(),
    owner_cccd_issue_date: (document.getElementById("inp-cccd-date")?.value || "").trim(),
    owner_address: (document.getElementById("inp-address")?.value || "").trim(),
    owner_phone: (document.getElementById("inp-phone")?.value || "").trim(),
  };
  if (
    cur.owner_name !== (hh.owner_name || "").trim()
    || cur.owner_cccd !== (hh.owner_cccd || "").trim()
    || cur.owner_cccd_issue_date !== (hh.owner_cccd_issue_date || "").trim()
    || cur.owner_address !== (hh.owner_address || "").trim()
    || cur.owner_phone !== (hh.owner_phone || "").trim()
  ) {
    const st = await api().update_household_meta(cur);
    applyState(st);
  }
}

async function saveProject(saveAs = false) {
  try {
    await flushHouseholdMetaIfNeeded();
    const res = await api().save_project(saveAs, null);
    if (res && res.error) {
      showToast(res.error, 4500);
      return false;
    }
    if (res && !res.cancelled) {
      applyState(res.state);
      showToast("Đã lưu hồ sơ thành công");
      return true;
    }
    return false;
  } catch (e) {
    showToast("Không lưu được hồ sơ: " + e, 4500);
    return false;
  }
}

async function _finalizeCloseProject() {
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  setCatalogTarget("");
  WS_PDF_LOADED_PATH = "";
  PRICE_OVERRIDE_UNLOCKED = false;
  const st = await api().close_project();
  applyState(st);
}

async function closeProject() {
  await flushHouseholdMetaIfNeeded();
  if (APP_STATE && APP_STATE.is_dirty) {
    openModal("modal-confirm-close");
    return;
  }
  await _finalizeCloseProject();
}

async function confirmCloseSave() {
  closeModal("modal-confirm-close");
  const saved = await saveProject(false);
  if (!saved) return;
  await _finalizeCloseProject();
}

async function confirmCloseDiscard() {
  closeModal("modal-confirm-close");
  await _finalizeCloseProject();
}

function togglePriceOverride() {
  PRICE_OVERRIDE_UNLOCKED = !PRICE_OVERRIDE_UNLOCKED;
  const btn = document.getElementById("btn-price-lock");
  if (PRICE_OVERRIDE_UNLOCKED) {
    btn.textContent = "🔓 Đang mở sửa giá";
    btn.className = "btn btn-tonal-warning btn-sm";
  } else {
    btn.textContent = "🔒 Đơn giá chuẩn";
    btn.className = "btn btn-secondary btn-sm";
  }
}

async function openUserGuide() {
  const res = await api().open_user_guide();
  if (!res.ok) showToast(res.error || "Không mở được hướng dẫn sử dụng");
}

async function setPricingMode(mode) {
  const st = await api().set_pricing_mode(mode);
  applyState(st);
  if (SELECTED_ROW) await loadBlockInspector(SELECTED_ROW.block_id);
  showToast(mode === 2 ? "Đã chuyển sang Chế độ 1: Tách dòng điều chỉnh" : "Đã chuyển sang Chế độ 2: Gộp ĐC cùng khối lượng");
}

async function selectHousehold(id) {
  await flushHouseholdMetaIfNeeded();
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  if (typeof clearMultiSelection === "function") clearMultiSelection();
  if (typeof LAST_ISSUE_JUMP_BID !== "undefined") LAST_ISSUE_JUMP_BID = "";
  setCatalogTarget("");
  const st = await api().select_household(id);
  applyState(st);
  renderInspector();
  if (ACTIVE_RIGHT_TAB === "pdf") {
    await syncWorkspacePdfFromState();
  }
}

async function addHousehold() {
  await flushHouseholdMetaIfNeeded();
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  const st = await api().add_household();
  applyState(st);
  renderInspector();
}

async function duplicateHousehold(id) {
  await flushHouseholdMetaIfNeeded();
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  setCatalogTarget("");
  const st = await api().duplicate_household(id);
  applyState(st);
  renderInspector();
}

async function deleteHousehold(id) {
  if (!confirm("Bạn có chắc muốn xóa hộ dân này?")) return;
  SELECTED_ROW = null;
  CURRENT_INSPECTOR = null;
  setCatalogTarget("");
  const st = await api().delete_household(id);
  applyState(st);
  renderInspector();
}

async function saveHouseholdMeta() {
  const st = await api().update_household_meta({
    owner_name: document.getElementById("inp-owner").value,
    owner_cccd: document.getElementById("inp-cccd").value,
    owner_cccd_issue_date: document.getElementById("inp-cccd-date").value,
    owner_address: document.getElementById("inp-address").value,
    owner_phone: document.getElementById("inp-phone").value,
  });
  applyState(st);
}

function toggleMetaCard() {
  const body = document.getElementById("meta-body");
  const hidden = body.classList.toggle("hidden");
  document.getElementById("meta-toggle-text").textContent = hidden ? "Mở rộng ▼" : "Thu gọn ▲";
}

async function doUndo() {
  applyState(await api().undo());
  await refreshInspectorIfOpen();
}

async function doRedo() {
  applyState(await api().redo());
  await refreshInspectorIfOpen();
}
