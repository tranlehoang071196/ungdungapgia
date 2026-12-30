/* Right pane tabs, pane toggles, resizer, catalog search & live adjustment inspector */

function _syncLeftToggleBtn(collapsed) {
  const btn = document.getElementById("btn-toggle-left");
  if (!btn) return;
  btn.classList.toggle("btn-tonal-primary", !collapsed);
  btn.classList.toggle("btn-ghost", collapsed);
}

function toggleLeftPane(forceState = null) {
  const grid = document.getElementById("workspace-grid");
  if (!grid) return;
  const collapsed = forceState === null ? !grid.classList.contains("left-collapsed") : !!forceState;
  grid.classList.toggle("left-collapsed", collapsed);
  if (forceState === null) LEFT_PANE_USER_COLLAPSED = collapsed;
  _syncLeftToggleBtn(collapsed);
}

function switchRightTab(tab) {
  ACTIVE_RIGHT_TAB = tab;
  const isAdj = tab === "adjust";
  const isCat = tab === "catalog";
  const isPdf = tab === "pdf";
  document.getElementById("tab-adjust").classList.toggle("active", isAdj);
  document.getElementById("tab-catalog").classList.toggle("active", isCat);
  document.getElementById("tab-pdf").classList.toggle("active", isPdf);
  document.getElementById("panel-adjust").classList.toggle("hidden", !isAdj);
  document.getElementById("panel-catalog").classList.toggle("hidden", !isCat);
  document.getElementById("panel-pdf").classList.toggle("hidden", !isPdf);

  const grid = document.getElementById("workspace-grid");
  if (grid) {
    const rightOpen = !grid.classList.contains("right-collapsed");
    grid.classList.toggle("right-pdf-wide", isPdf && rightOpen);
    // Automatically collapse left household sidebar during Soi PDF so table + PDF have full width
    if (isPdf && rightOpen) {
      grid.classList.add("left-collapsed");
      _syncLeftToggleBtn(true);
      // Also collapse metadata card to give maximum vertical space to table + PDF
      const metaBody = document.getElementById("meta-body");
      const metaToggleText = document.getElementById("meta-toggle-text");
      if (metaBody && !metaBody.classList.contains("hidden")) {
        metaBody.classList.add("hidden");
        if (metaToggleText) metaToggleText.textContent = "Mở rộng ▼";
      }
    } else if (!LEFT_PANE_USER_COLLAPSED) {
      grid.classList.remove("left-collapsed");
      _syncLeftToggleBtn(false);
    }
  }

  if (isPdf) {
    syncWorkspacePdfFromState();
  }
}

function toggleRightPane() {
  const grid = document.getElementById("workspace-grid");
  const pane = document.getElementById("right-pane");
  const hidden = pane.classList.toggle("hidden");
  grid.classList.toggle("right-collapsed", hidden);
  grid.classList.toggle("right-pdf-wide", !hidden && ACTIVE_RIGHT_TAB === "pdf");
  const btn = document.getElementById("btn-toggle-right");
  if (btn) {
    btn.classList.toggle("btn-tonal-primary", !hidden);
    btn.classList.toggle("btn-ghost", hidden);
  }
  if (ACTIVE_RIGHT_TAB === "pdf") {
    const leftCollapsed = !hidden || LEFT_PANE_USER_COLLAPSED;
    grid.classList.toggle("left-collapsed", leftCollapsed);
    _syncLeftToggleBtn(leftCollapsed);
  }
}

function focusCatalogSearch() {
  const pane = document.getElementById("right-pane");
  if (pane.classList.contains("hidden")) toggleRightPane();
  switchRightTab("catalog");
  const el = document.getElementById("cat-search");
  el.focus();
  el.select();
}

function debouncedCatalogSearch() {
  clearTimeout(CAT_TIMER);
  CAT_TIMER = setTimeout(refreshCatalog, 110);
}

async function refreshCatalog() {
  if (!api()) return;
  const q = document.getElementById("cat-search").value;
  const pl = document.getElementById("cat-pl-filter").value;
  CATALOG_ITEMS = await api().search_catalog(q, pl, 60);
  if (!CATALOG_ITEMS.some((i) => i.code === SELECTED_CAT_CODE)) {
    SELECTED_CAT_CODE = CATALOG_ITEMS.length ? CATALOG_ITEMS[0].code : "";
  }
  renderCatalogList();
}

function renderCatalogList() {
  const el = document.getElementById("catalog-list");
  if (!CATALOG_ITEMS.length) {
    el.innerHTML = `<div style="padding:18px;text-align:center;color:var(--outline);font-size:12px">Không tìm thấy mã đơn giá phù hợp.</div>`;
    return;
  }
  el.innerHTML = CATALOG_ITEMS.map((it) => `
    <div class="cat-card ${it.code === SELECTED_CAT_CODE ? "selected" : ""}"
         title="${esc(it.code + " — " + it.name)}"
         onclick="selectCatalogCard('${esc(it.code)}')"
         ondblclick="addCatalogCode('${esc(it.code)}')">
      <div class="cat-card-top">
        <span class="cat-code">${esc(it.code)}</span>
        <span class="cat-price tabular">${esc(it.price_display)}</span>
      </div>
      <div class="cat-name">${esc(it.short_name)}</div>
    </div>
  `).join("");
}

function selectCatalogCard(code) {
  SELECTED_CAT_CODE = code;
  renderCatalogList();
}

async function addSelectedCatalogItem() {
  if (!SELECTED_CAT_CODE) return;
  await addCatalogCode(SELECTED_CAT_CODE);
}

async function addCatalogCode(code) {
  if (ASSIGN_CODE_TARGET_BLOCK) {
    const targetId = ASSIGN_CODE_TARGET_BLOCK;
    setCatalogTarget("");
    const st = await api().apply_catalog_to_block(targetId, code);
    applyState(st);
    await selectTableRow("MAIN", targetId, "", "qty");
    showToast(`Đã gán mã [${code}] cho dòng đang chọn`);
    return;
  }
  const qty = document.getElementById("cat-qty").value || "1";
  const res = await api().add_catalog_item(code, qty, null);
  applyState(res.state);
  if (res.block_id) {
    await selectTableRow("MAIN", res.block_id, "", "qty");
  }
  showToast(`Đã thêm [${code}] vào bảng tính`);
}

async function loadBlockInspector(block_id) {
  if (!block_id || !api()) return;
  CURRENT_INSPECTOR = await api().get_block_inspector(block_id);
  renderInspector();
}

async function refreshInspectorIfOpen(block_id = "") {
  const targetBid = block_id
    || (SELECTED_ROW && SELECTED_ROW.block_id)
    || (CURRENT_INSPECTOR && CURRENT_INSPECTOR.block && CURRENT_INSPECTOR.block.id)
    || "";
  if (!targetBid) {
    CURRENT_INSPECTOR = null;
    renderInspector();
    return;
  }
  const stillExists = APP_STATE && Array.isArray(APP_STATE.rows)
    && APP_STATE.rows.some((r) => r.row_type === "MAIN" && r.block_id === targetBid);
  if (!stillExists) {
    CURRENT_INSPECTOR = null;
    renderInspector();
    return;
  }
  await loadBlockInspector(targetBid);
}

function renderInspector() {
  const sumEl = document.getElementById("adj-summary");
  const listEl = document.getElementById("adj-list");
  if (!CURRENT_INSPECTOR || !CURRENT_INSPECTOR.block) {
    sumEl.innerHTML = `
      <div style="font-size:12px;font-weight:700;color:var(--primary)">Chưa chọn hạng mục</div>
      <div style="font-size:12px;color:var(--on-surface-variant)">Nhấp vào một dòng trên bảng để bật/tắt điều chỉnh hoặc chọn quy cách cây cối.</div>
    `;
    listEl.innerHTML = "";
    return;
  }

  const b = CURRENT_INSPECTOR.block;
  const priceLine = b.pricing_mode === 1 && b.has_merged
    ? `Giá gốc: <strong>${esc(b.base_price_display)}</strong> → Sau ĐC: <strong style="color:var(--primary)">${esc(b.net_price_display)}</strong>`
    : `Đơn giá gốc: <strong>${esc(b.base_price_display)}</strong>`;

  sumEl.innerHTML = `
    <div style="font-size:11.5px;font-weight:700;color:var(--primary)">[${esc(b.code)}] • ${b.pricing_mode === 2 ? "Chế độ 1 (Tách dòng)" : "Chế độ 2 (Gộp ĐC)"}</div>
    <div style="font-size:12px;color:var(--on-surface)">${esc(b.name)}</div>
    <div style="font-size:11.5px;color:var(--on-surface-variant)">${priceLine}</div>
  `;

  const sizes = CURRENT_INSPECTOR.sizes || [];
  const adjs = CURRENT_INSPECTOR.adjustments || [];
  const q = (document.getElementById("adj-filter").value || "").toLowerCase().trim();

  if (sizes.length) {
    listEl.innerHTML = sizes
      .filter((s) => !q || s.name.toLowerCase().includes(q))
      .map((s) => `
        <div class="adj-check-card">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:6px">
            <span style="font-size:12px;font-weight:600">${esc(s.name)}</span>
            <span class="tabular" style="font-size:11.5px;color:var(--primary);font-weight:700">${esc(s.price_display)}</span>
          </div>
          <div style="display:flex;justify-content:flex-end;align-items:center;gap:6px">
            <label style="font-size:11.5px;color:var(--on-surface-variant)">SL:</label>
            <input class="input tabular size-qty-inp" style="width:56px;height:24px;text-align:right" type="text" value="1">
            <button class="btn btn-tonal-primary btn-sm" onclick="addBlockSize('${esc(b.id)}', ${s.idx}, this.closest('.adj-check-card').querySelector('.size-qty-inp')?.value || '1')">+ Thêm quy cách</button>
          </div>
        </div>
      `).join("");
    return;
  }

  if (!adjs.length) {
    listEl.innerHTML = `<div style="padding:14px;text-align:center;color:var(--outline);font-size:12px">Hạng mục này không có điều chỉnh định mức đi kèm.</div>`;
    return;
  }

  listEl.innerHTML = adjs
    .filter((a) => !q || `${a.code} ${a.name} ${a.badge}`.toLowerCase().includes(q))
    .map((a) => `
      <div class="adj-check-card ${a.is_checked ? "checked" : ""}">
        <label class="adj-check-label">
          <input type="checkbox" ${a.is_checked ? "checked" : ""}
                 onchange="toggleAdj('${esc(b.id)}', '${esc(a.code)}', this.checked, this.closest('.adj-check-card').querySelector('.step-inp')?.value || 1)">
          <span>
            <span class="code-pill">${esc(a.code)}</span>
            <strong style="color:var(--primary)">(${esc(a.badge)})</strong>
            ${esc(a.name)}
          </span>
        </label>
        ${a.has_step ? `
          <div style="display:flex;align-items:center;gap:6px;padding-left:20px;font-size:11.5px;color:var(--on-surface-variant)">
            <span>${esc(a.step_label)}:</span>
            <input class="input tabular step-inp" style="width:56px;height:24px;text-align:center" type="number" step="any" value="${esc(a.step_count ?? 1)}"
                   onchange="if(this.closest('.adj-check-card').querySelector('input[type=checkbox]')?.checked){toggleAdj('${esc(b.id)}', '${esc(a.code)}', true, this.value)}">
          </div>
        ` : ""}
      </div>
    `).join("");
}

function filterAdjList() {
  renderInspector();
}

async function toggleAdj(block_id, adj_code, checked, stepCount) {
  const res = await api().toggle_block_adjustment(block_id, adj_code, checked, parseFloat(stepCount) || 1.0);
  applyState(res.state);
  CURRENT_INSPECTOR = res.inspector;
  renderInspector();
}

async function addBlockSize(block_id, size_idx, qtyOverride = null) {
  const qty = qtyOverride || (document.getElementById("cat-qty") && document.getElementById("cat-qty").value) || "1";
  const res = await api().add_block_size(block_id, size_idx, qty);
  applyState(res.state);
  CURRENT_INSPECTOR = res.inspector;
  renderInspector();
}

// Draggable resizer for Right Pane (PDF / Catalog)
(function initRightPaneResizer() {
  const resizer = document.getElementById("right-resizer");
  const grid = document.getElementById("workspace-grid");
  if (!resizer || !grid) return;
  let dragging = false;

  resizer.addEventListener("mousedown", (e) => {
    e.preventDefault();
    dragging = true;
    resizer.classList.add("dragging");
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  });

  window.addEventListener("mousemove", (e) => {
    if (!dragging) return;
    const rect = grid.getBoundingClientRect();
    const minRight = 260;
    const maxRight = Math.max(360, rect.width - 420);
    const newW = Math.min(maxRight, Math.max(minRight, rect.right - e.clientX));
    const varName = grid.classList.contains("right-pdf-wide") ? "--right-pdf-w" : "--right-pane-w";
    grid.style.setProperty(varName, `${Math.round(newW)}px`);
  });

  window.addEventListener("mouseup", () => {
    if (!dragging) return;
    dragging = false;
    resizer.classList.remove("dragging");
    document.body.style.cursor = "";
    document.body.style.userSelect = "";
  });
})();
