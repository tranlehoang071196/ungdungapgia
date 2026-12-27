/* AI Scan BBKD modal: web paste, API scan, review table, direct pricing drawer & inspector */

function _updateScanSplitLayout(isPasteOrBatch) {
  const split = document.getElementById("scan-split");
  if (!split) return;
  const isBatch = document.getElementById("scan-tab-batch")?.classList.contains("active");
  const hidePdf = isBatch || (isPasteOrBatch && !(PDF_TOTAL_PAGES > 0));
  split.classList.toggle("no-pdf", hidePdf);
}

function openScanModal() {
  const isPaste = document.getElementById("scan-tab-paste")?.classList.contains("active");
  _updateScanSplitLayout(!!isPaste);
  openModal("modal-scan");
  if (typeof loadBatchQueueState === "function") loadBatchQueueState();
}

function switchScanTab(tab) {
  const isPaste = tab === "paste";
  const isApi = tab === "api";
  const isBatch = tab === "batch";
  document.getElementById("scan-tab-paste")?.classList.toggle("active", isPaste);
  document.getElementById("scan-tab-api")?.classList.toggle("active", isApi);
  document.getElementById("scan-tab-batch")?.classList.toggle("active", isBatch);
  document.getElementById("scan-pane-paste")?.classList.toggle("hidden", !isPaste);
  document.getElementById("scan-pane-api")?.classList.toggle("hidden", !isApi);
  document.getElementById("scan-pane-batch")?.classList.toggle("hidden", !isBatch);

  document.getElementById("scan-subbar")?.classList.toggle("hidden", isBatch);
  document.getElementById("scan-review-table-wrap")?.classList.toggle("hidden", isBatch);
  document.getElementById("scan-target-wrap")?.classList.toggle("hidden", isBatch);
  document.getElementById("btn-import-scan-results")?.classList.toggle("hidden", isBatch);
  if (isBatch) {
    document.getElementById("scan-direct-editor")?.classList.add("hidden");
    if (typeof loadBatchQueueState === "function") loadBatchQueueState();
  }
  _updateScanSplitLayout(isPaste || isBatch);
}

function toggleScanPasteBox(forceShow = null) {
  const ta = document.getElementById("scan-paste-text");
  const btn = document.getElementById("scan-paste-toggle");
  if (!ta || !btn) return;
  const willHide = forceShow === null ? !ta.classList.contains("hidden") : !forceShow;
  ta.classList.toggle("hidden", willHide);
  btn.classList.remove("hidden");
  btn.textContent = willHide ? "Hiện ô dán văn bản" : "Thu gọn ô dán";
}

async function copyWebPrompt() {
  try {
    const promptText = await api().get_web_prompt_template();
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(promptText);
    } else {
      const ta = document.createElement("textarea");
      ta.value = promptText;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
    }
    showToast("Đã sao chép Prompt mẫu — dán vào Gemini Web cùng file BBKĐ!");
  } catch (e) {
    showToast("Không sao chép được Prompt: " + e, 3500);
  }
}

async function runWebPasteMatch() {
  const txt = document.getElementById("scan-paste-text").value;
  if (!txt.trim()) { showToast("Hãy dán nội dung từ Gemini Web trước"); return; }
  document.getElementById("scan-status").textContent = "Đang phân tích & áp giá...";
  const res = await api().parse_web_paste(txt);
  SCAN_ROWS = res.rows || [];
  SCAN_ACTIVE_IDX = SCAN_ROWS.length ? 0 : -1;
  document.getElementById("scan-status").textContent = `Đã bóc tách ${SCAN_ROWS.length} hạng mục.`;
  if (SCAN_ROWS.length) {
    toggleScanPasteBox(false);
  }
  renderScanTable();
  if (SCAN_ACTIVE_IDX >= 0) {
    populateScanDirectEditor();
    await loadScanRowInspector(SCAN_ACTIVE_IDX);
  }
}

function setScanFilter(mode) {
  SCAN_FILTER = mode === "warn" ? "warn" : "all";
  document.getElementById("scan-filter-all").classList.toggle("active", SCAN_FILTER === "all");
  document.getElementById("scan-filter-warn").classList.toggle("active", SCAN_FILTER === "warn");
  renderScanTable();
}

function updateScanFilterCounts() {
  const total = SCAN_ROWS.length;
  const warn = SCAN_ROWS.filter((r) => r.needs_review).length;
  const btnAll = document.getElementById("scan-filter-all");
  const btnWarn = document.getElementById("scan-filter-warn");
  if (btnAll) btnAll.textContent = total ? `Tất cả (${total})` : "Tất cả";
  if (btnWarn) btnWarn.textContent = warn ? `Cần soát (${warn})` : "Cần soát";
}

function mergeScanRowsPreservingChecks(newRows, prevRows) {
  const prevChecked = new Map((prevRows || []).map((r) => [r.idx, r.checked]));
  return (newRows || []).map((r) => ({
    ...r,
    checked: prevChecked.has(r.idx) ? prevChecked.get(r.idx) : r.checked,
  }));
}

async function pickScanFile() {
  const res = await api().pick_scan_file();
  if (!res.cancelled && res.path) {
    document.getElementById("scan-api-file").value = res.path;
    PDF_TOTAL_PAGES = res.total_pages || 1;
    await showPdfPage(1, null, null, null);
  }
}

async function selectScanRow(i) {
  SCAN_ACTIVE_IDX = i;
  renderScanTable();
  populateScanDirectEditor();
  hideScanCatDropdown();
  const r = SCAN_ROWS[i];
  if (r && r.source_page && PDF_TOTAL_PAGES > 0) {
    await showPdfPage(r.source_page, r.source_y, r.source_y_top, r.source_y_bottom);
  }
  await loadScanRowInspector(i);
}

function populateScanDirectEditor() {
  const box = document.getElementById("scan-direct-editor");
  if (!box) return;
  const r = SCAN_ROWS[SCAN_ACTIVE_IDX];
  if (!r) {
    box.classList.add("hidden");
    return;
  }
  box.classList.remove("hidden");
  const sttLbl = r.stt ? `TT ${r.stt}` : `#${SCAN_ACTIVE_IDX + 1}`;
  const pageLbl = r.source_page ? ` • Tr.${r.source_page}` : "";
  document.getElementById("scan-ed-badge").textContent = `${sttLbl}${pageLbl}${r.code ? " • " + r.code : " • Ngoài DM"}`;
  const rawEl = document.getElementById("scan-ed-raw");
  rawEl.textContent = r.raw_text ? `BBKĐ: ${r.raw_text}` : (r.review_reason || "");
  rawEl.title = r.raw_text || r.review_reason || "";
  document.getElementById("scan-ed-name").value = r.name || "";
  autoResizeScanName();
  document.getElementById("scan-ed-unit").value = r.unit || "";
  document.getElementById("scan-ed-qty").value = r.qty_expr || r.qty_display || "";
  document.getElementById("scan-ed-price").value = r.price_expr || (r.base_price ? String(Math.round(r.base_price)) : "");
  document.getElementById("scan-ed-heso").value = r.he_so_expr || String(r.he_so || 1);
  document.getElementById("scan-cat-search").value = "";
}

function autoResizeScanName() {
  const el = document.getElementById("scan-ed-name");
  if (!el) return;
  el.style.height = "auto";
  el.style.height = Math.min(96, Math.max(40, el.scrollHeight + 2)) + "px";
}

function hideScanCatDropdown() {
  const dd = document.getElementById("scan-cat-dropdown");
  if (dd) dd.classList.add("hidden");
}

function debouncedScanCatSearch() {
  clearTimeout(SCAN_CAT_TIMER);
  SCAN_CAT_TIMER = setTimeout(runScanCatSearch, 120);
}

async function runScanCatSearch() {
  const inp = document.getElementById("scan-cat-search");
  const dd = document.getElementById("scan-cat-dropdown");
  if (!inp || !dd) return;
  const q = (inp.value || "").trim();
  const items = await api().search_catalog(q, "all", 25);
  if (!items || !items.length) {
    dd.innerHTML = `<div style="padding:8px;font-size:11.5px;color:var(--outline);text-align:center">Không tìm thấy mã đơn giá phù hợp.</div>`;
    dd.classList.remove("hidden");
    return;
  }
  dd.innerHTML = items.map((it) => `
    <button type="button" class="scan-cat-opt" onclick="applyScanCatCode('${esc(it.code)}')">
      <div class="scan-cat-opt-top">
        <span class="cat-code">${esc(it.code)}</span>
        <span class="cat-price tabular">${esc(it.price_display)}</span>
      </div>
      <div class="scan-cat-opt-name">${esc(it.short_name)}</div>
    </button>
  `).join("");
  dd.classList.remove("hidden");
}

async function applyScanCatCode(code) {
  hideScanCatDropdown();
  if (SCAN_ACTIVE_IDX < 0 || SCAN_ACTIVE_IDX >= SCAN_ROWS.length) return;
  await updateScanRowCode(SCAN_ACTIVE_IDX, code);
}

async function saveActiveScanRowFields() {
  if (SCAN_ACTIVE_IDX < 0 || SCAN_ACTIVE_IDX >= SCAN_ROWS.length) return;
  const payload = {
    name: document.getElementById("scan-ed-name").value,
    unit: document.getElementById("scan-ed-unit").value,
    qty_expr: document.getElementById("scan-ed-qty").value,
    price_expr: document.getElementById("scan-ed-price").value,
    he_so_expr: document.getElementById("scan-ed-heso").value,
  };
  const res = await api().update_scan_row_fields(SCAN_ACTIVE_IDX, payload);
  if (res.error) {
    showToast(res.error, 3500);
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  renderScanTable();
  populateScanDirectEditor();
  showToast(`Đã áp giá trực tiếp dòng #${SCAN_ACTIVE_IDX + 1}`);
}

async function loadScanRowInspector(idx) {
  const el = document.getElementById("scan-ed-inspector");
  if (!el) return;
  if (idx < 0 || idx >= SCAN_ROWS.length) {
    el.classList.add("hidden");
    return;
  }
  SCAN_ROW_INSPECTOR = await api().get_scan_row_inspector(idx);
  renderScanRowInspector();
}

function renderScanRowInspector() {
  const el = document.getElementById("scan-ed-inspector");
  if (!el || !SCAN_ROW_INSPECTOR) return;
  const sizes = SCAN_ROW_INSPECTOR.sizes || [];
  const adjs = SCAN_ROW_INSPECTOR.adjustments || [];
  if (!sizes.length && !adjs.length) {
    el.classList.add("hidden");
    el.innerHTML = "";
    return;
  }
  el.classList.remove("hidden");
  if (sizes.length) {
    el.innerHTML = `<span style="font-size:11px;font-weight:700;color:var(--primary)">Quy cách:</span>` + sizes.map((s) => `
      <button type="button" class="scan-adj-chip ${s.is_active ? "checked" : ""}" onclick="selectScanRowSize(${SCAN_ACTIVE_IDX}, ${s.idx})">
        <span>${esc(s.name)}</span>
        <strong class="tabular" style="color:var(--primary)">${esc(s.price_display)}</strong>
      </button>
    `).join("");
    return;
  }
  el.innerHTML = `<span style="font-size:11px;font-weight:700;color:var(--primary)">Điều chỉnh (${adjs.length}):</span>` + adjs.map((a) => `
    <label class="scan-adj-chip ${a.is_checked ? "checked" : ""}" title="${esc(a.code + " — " + a.name)}">
      <input type="checkbox" ${a.is_checked ? "checked" : ""}
             onchange="toggleScanRowAdj(${SCAN_ACTIVE_IDX}, '${esc(a.code)}', this.checked)">
      <span><strong>${esc(a.badge)}</strong> ${esc(a.name.length > 52 ? a.name.slice(0, 50) + "…" : a.name)}</span>
    </label>
  `).join("");
}

async function toggleScanRowAdj(idx, adjCode, checked) {
  const res = await api().toggle_scan_row_adjustment(idx, adjCode, checked, 1.0);
  if (res.error) {
    showToast(res.error, 3500);
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  SCAN_ROW_INSPECTOR = res.inspector;
  renderScanTable();
  populateScanDirectEditor();
  renderScanRowInspector();
}

async function selectScanRowSize(idx, sizeIdx) {
  const res = await api().set_scan_row_size(idx, sizeIdx);
  if (res.error) {
    showToast(res.error, 3500);
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  SCAN_ROW_INSPECTOR = res.inspector;
  renderScanTable();
  populateScanDirectEditor();
  renderScanRowInspector();
}

async function addManualScanRow() {
  const res = await api().add_scan_row(PDF_TOTAL_PAGES > 0 ? PDF_CUR_PAGE : null);
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  SCAN_FILTER = "all";
  setScanFilter("all");
  if (res.new_idx !== undefined) {
    await selectScanRow(res.new_idx);
    const catInp = document.getElementById("scan-cat-search");
    if (catInp) catInp.focus();
  }
  showToast("Đã thêm 1 dòng mới — tra mã đơn giá hoặc nhập đơn giá trực tiếp bên dưới");
}

async function deleteActiveScanRow() {
  if (SCAN_ACTIVE_IDX < 0 || SCAN_ACTIVE_IDX >= SCAN_ROWS.length) return;
  const delIdx = SCAN_ACTIVE_IDX;
  const prevChecks = SCAN_ROWS.filter((_, i) => i !== delIdx).map((r) => !!r.checked);
  const res = await api().delete_scan_row(delIdx);
  if (res.error) { showToast(res.error, 3000); return; }
  SCAN_ROWS = (res.rows || []).map((r, i) => ({
    ...r,
    checked: i < prevChecks.length ? prevChecks[i] : r.checked,
  }));
  if (SCAN_ACTIVE_IDX >= SCAN_ROWS.length) SCAN_ACTIVE_IDX = SCAN_ROWS.length - 1;
  renderScanTable();
  populateScanDirectEditor();
  await loadScanRowInspector(SCAN_ACTIVE_IDX);
  showToast("Đã xóa dòng khỏi danh sách quét");
}

document.addEventListener("click", (e) => {
  const wrap = document.querySelector(".scan-ed-cat-wrap");
  if (wrap && !wrap.contains(e.target)) {
    hideScanCatDropdown();
  }
});

async function cancelApiScan() {
  const el = document.getElementById("scan-status");
  if (el) el.textContent = "Đang dừng quét theo yêu cầu...";
  await api().cancel_api_scan();
}

async function updateScanRowCode(idx, newCode) {
  if (!newCode || !newCode.trim()) return;
  const res = await api().update_scan_row_code(idx, newCode.trim());
  if (res.error) {
    showToast(res.error, 3200);
    renderScanTable();
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  SCAN_ACTIVE_IDX = idx;
  renderScanTable();
  populateScanDirectEditor();
  await loadScanRowInspector(idx);
  showToast(`Đã đổi mã dòng #${idx + 1} sang ${newCode.trim().toUpperCase()}`);
}

async function updateScanRowPrice(idx, priceStr) {
  const row = SCAN_ROWS[idx];
  const val = String(priceStr || "").trim();
  if (!row || !val) {
    renderScanTable();
    return;
  }
  const curBase = row.price_expr || (row.base_price ? String(Math.round(row.base_price)) : "");
  if (val === curBase || val === (row.price_display || "")) {
    renderScanTable();
    return;
  }
  const res = await api().update_scan_row_price(idx, val);
  if (res.error) {
    showToast(res.error, 3500);
    renderScanTable();
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows, SCAN_ROWS);
  renderScanTable();
  if (idx === SCAN_ACTIVE_IDX) populateScanDirectEditor();
  const updated = SCAN_ROWS[idx];
  showToast(`Đã áp đơn giá dòng #${idx + 1}: ${updated ? updated.price_display : val}`);
}

async function runApiScan() {
  const path = document.getElementById("scan-api-file").value;
  if (!path) { showToast("Hãy chọn file PDF hoặc ảnh trước"); return; }
  const btn = document.getElementById("btn-run-api-scan");
  const btnCancel = document.getElementById("btn-cancel-api-scan");
  btn.disabled = true;
  btnCancel.classList.remove("hidden");
  document.getElementById("scan-status").textContent = "Đang gửi file cho Gemini API đọc & áp giá (vui lòng chờ)...";
  try {
    const res = await api().scan_bbkd_api(path);
    if (res.error) {
      document.getElementById("scan-status").textContent = "Lỗi: " + res.error;
      showToast(res.error, 4000);
      return;
    }
    SCAN_ROWS = res.rows || [];
    SCAN_ACTIVE_IDX = SCAN_ROWS.length ? 0 : -1;
    setScanFilter("all");
    if (res.total_pages) PDF_TOTAL_PAGES = res.total_pages;
    document.getElementById("scan-status").textContent =
      `Hoàn tất! Đọc được ${SCAN_ROWS.length} hạng mục${res.usage_vnd ? ` (chi phí ước tính ~${res.usage_vnd} đ)` : ""}. Nhấp dòng để soi PDF & áp giá trực tiếp.`;
    renderScanTable();
    if (SCAN_ROWS.length) {
      populateScanDirectEditor();
      await loadScanRowInspector(0);
      if (SCAN_ROWS[0].source_page) {
        await showPdfPage(SCAN_ROWS[0].source_page, SCAN_ROWS[0].source_y, SCAN_ROWS[0].source_y_top, SCAN_ROWS[0].source_y_bottom);
      }
    }
  } finally {
    btn.disabled = false;
    btnCancel.classList.add("hidden");
  }
}

function renderScanTable() {
  updateScanFilterCounts();
  const tbody = document.getElementById("scan-results-body");
  const visible = SCAN_ROWS.map((r, i) => ({ r, i })).filter(({ r }) => SCAN_FILTER === "all" || r.needs_review);
  if (!visible.length) {
    const emptyMsg = SCAN_ROWS.length ? "Không có dòng nào cần soát thêm." : "Không bóc tách được hạng mục nào.";
    tbody.innerHTML = `<tr><td colspan="9" class="c-center" style="padding:20px;color:var(--outline)">${emptyMsg}</td></tr>`;
    if (!SCAN_ROWS.length) populateScanDirectEditor();
    return;
  }
  tbody.innerHTML = visible.map(({ r, i }) => {
    const isActive = i === SCAN_ACTIVE_IDX;
    const subRows = (r.is_composite_priced && Array.isArray(r.adjustments) && r.adjustments.length)
      ? r.adjustments.map((adj) => `
        <tr class="${isActive ? "scan-row-active" : ""}" style="cursor:pointer;background:rgba(15,23,42,0.03);font-size:12px" onclick="selectScanRow(${i})">
          <td></td>
          <td class="c-center" style="color:var(--outline)">↳</td>
          <td class="mono" style="font-size:11px;color:var(--on-surface-variant)">${esc(adj.code || "")}</td>
          <td style="padding-left:14px;color:var(--on-surface)">${esc(adj.name)}</td>
          <td class="c-center" style="color:var(--on-surface-variant)">${esc(adj.unit || r.unit)}</td>
          <td class="c-right tabular" onclick="event.stopPropagation()">
            <input class="scan-price-inp" style="width:68px;color:var(--primary);font-weight:600"
                   value="${esc(adj.qty_display)}"
                   title="${esc(adj.qty_expr ? `Phép tính: ${adj.qty_expr}\n(Nhấp để sửa KL quy chuẩn này)` : "Nhấp để sửa khối lượng quy chuẩn này")}"
                   onfocus="this.value=${esc(JSON.stringify(adj.qty_expr || adj.qty_display))};this.select();"
                   onkeydown="if(event.key==='Enter'){this.blur();}else if(event.key==='Escape'){this.value=${esc(JSON.stringify(adj.qty_display))};this.blur();}"
                   onblur="updateScanRowAdjQty(${i}, ${adj.adj_idx}, this.value)">
          </td>
          <td class="c-right tabular" style="color:var(--on-surface-variant)">${esc(adj.price_display)}</td>
          <td class="c-right tabular">${esc(adj.amount_display)}</td>
          <td></td>
        </tr>
      `).join("")
      : "";
    const rawStt = String(r.stt || String(i + 1)).trim();
    const shortStt = rawStt.length > 10 ? (rawStt.match(/^([IVX]+|\d+(?:\.\d+)*[a-zA-Z]?)(?:[.):\s]|$)/)?.[1] || rawStt.slice(0, 8) + "…") : rawStt;
    return `
    <tr class="${isActive ? "scan-row-active" : (r.needs_review ? "review-row-warn" : "")}"
        style="cursor:pointer" title="${esc(r.review_reason)}" onclick="selectScanRow(${i})">
      <td class="c-center" onclick="event.stopPropagation()"><input type="checkbox" ${r.checked ? "checked" : ""} onchange="SCAN_ROWS[${i}].checked=this.checked"></td>
      <td class="c-center tabular scan-stt-cell" style="color:var(--on-surface-variant);font-weight:600" title="${esc((r.source_page ? `Trang ${r.source_page} • ` : "") + rawStt)}">${esc(shortStt)}</td>
      <td onclick="event.stopPropagation()">
        <input class="scan-code-inp" value="${esc(r.code || "")}" placeholder="Mã PL..."
               title="Nhập mã đơn giá rồi nhấn Enter, hoặc nhấp dòng để tra tên ở khung Áp giá trực tiếp bên dưới"
               onkeydown="if(event.key==='Enter'){this.blur();}"
               onchange="updateScanRowCode(${i}, this.value)">
      </td>
      <td>${esc(r.name)}${r.adj_count && !r.is_composite_priced ? ` <span class="code-pill" style="font-size:10px">+${r.adj_count} ĐC</span>` : ""}</td>
      <td class="c-center">${esc(r.unit)}</td>
      <td class="c-right tabular" style="color:var(--primary);font-weight:600" title="${esc(r.is_composite_priced ? "Khối lượng hiển thị theo từng mục quy chuẩn bên dưới" : (r.qty_expr ? `Phép tính: ${r.qty_expr} (chọn dòng để sửa ở khung dưới)` : "Chọn dòng để sửa KL/phép tính ở khung dưới"))}">${esc(r.qty_display)}</td>
      <td class="c-right tabular" onclick="event.stopPropagation()">
        ${r.is_composite_priced ? `<span style="font-size:11.5px;color:var(--outline);font-style:italic">${esc(r.price_display)}</span>` : `
        <input class="scan-price-inp ${r.price === 0 ? "unpriced" : ""}"
               value="${esc(r.price_display)}"
               placeholder="Nhập đơn giá..."
               title="${esc(r.price_expr ? `Công thức đơn giá: ${r.price_expr}\n(Nhấp để nhập/sửa đơn giá ngay)` : "Nhấp để nhập/sửa đơn giá ngay (vd: 45000 hoặc 45.000) rồi Enter")}"
               onfocus="this.value=${esc(JSON.stringify(r.price_expr || (r.base_price ? String(Math.round(r.base_price)) : "")))};this.select();"
               onkeydown="if(event.key==='Enter'){this.blur();}else if(event.key==='Escape'){this.value=${esc(JSON.stringify(r.price_display))};this.blur();}"
               onblur="updateScanRowPrice(${i}, this.value)">`}
      </td>
      <td class="c-right tabular"><strong>${esc(r.amount_display)}</strong></td>
      <td style="font-size:11.5px;color:${r.needs_review ? "var(--on-warning-container)" : "var(--on-surface-variant)"}">${esc(r.review_reason || "")}</td>
    </tr>
    ${subRows}
  `;
  }).join("");
}

async function applyScanArticle1Factor(val) {
  const sel = document.getElementById("scan-ed-art1");
  if (sel) sel.value = "";
  if (!val || SCAN_ACTIVE_IDX < 0) return;
  const factor = parseFloat(val);
  if (!factor || factor <= 0) return;
  const res = await api().apply_scan_row_article1_factor(SCAN_ACTIVE_IDX, factor);
  if (res && res.error) { showToast(res.error, 4000); return; }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows || [], SCAN_ROWS);
  renderScanTable();
  populateScanDirectEditor();
  showToast(factor === 1.0 ? "Đã khôi phục đơn giá gốc (100%)" : `Đã áp hệ số Điều 1 (×${factor}) vào đơn giá`);
}

async function updateScanRowAdjQty(idx, adjIdx, rawVal) {
  const row = SCAN_ROWS[idx];
  const adj = row && Array.isArray(row.adjustments) ? row.adjustments.find((a) => a.adj_idx === adjIdx) : null;
  const trimmed = String(rawVal || "").trim();
  if (!trimmed || (adj && (trimmed === adj.qty_display || trimmed === adj.qty_expr))) {
    renderScanTable();
    return;
  }
  const res = await api().update_scan_row_adj_qty(idx, adjIdx, trimmed);
  if (res && res.error) {
    showToast(res.error, 4000);
    renderScanTable();
    return;
  }
  SCAN_ROWS = mergeScanRowsPreservingChecks(res.rows || [], SCAN_ROWS);
  renderScanTable();
  if (SCAN_ACTIVE_IDX === idx) populateScanDirectEditor();
  showToast("Đã cập nhật khối lượng quy chuẩn");
}

function toggleAllScanRows(checked) {
  SCAN_ROWS.forEach((r) => {
    if (SCAN_FILTER === "all" || r.needs_review) {
      r.checked = checked;
    }
  });
  renderScanTable();
}

async function importScanResults() {
  const indices = SCAN_ROWS.filter((r) => r.checked).map((r) => r.idx);
  if (!indices.length) { showToast("Chưa chọn hạng mục nào để đưa vào bảng"); return; }
  const mode = document.getElementById("scan-target-mode").value;

  // Check duplicate owner conflict when creating a new household or applying a batch item
  if (mode === "new" || (typeof ACTIVE_BATCH_ITEM_ID === "string" && ACTIVE_BATCH_ITEM_ID)) {
    const chk = await api().check_scan_owner_conflict(null);
    if (chk && chk.conflict && chk.existing_household) {
      const ex = chk.existing_household;
      PENDING_CONFLICT_INDICES = indices;
      PENDING_CONFLICT_HH_ID = ex.id;
      const msgEl = document.getElementById("batch-conflict-msg");
      if (msgEl) {
        msgEl.innerHTML = `Trong dự án đã có hộ <strong>#${ex.index} — ${esc(ex.owner_name)}</strong> (${ex.block_count} hạng mục). Bạn muốn xử lý hộ vừa quét như thế nào?`;
      }
      openModal("modal-batch-conflict");
      return;
    }
  }

  if (typeof executeScanImport === "function") {
    await executeScanImport(indices, mode, "");
  } else {
    const st = await api().import_scan_results(indices, mode);
    closeModal("modal-scan");
    applyState(st);
    showToast(`Đã nhập ${indices.length} hạng mục vào bảng tính`);
  }
}
