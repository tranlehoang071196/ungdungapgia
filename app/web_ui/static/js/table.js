/* Main pricing table rendering, inline editing, formula bar, Excel keyboard nav, column resize & multi-select */

const EXCEL_EDIT_FIELDS = ["name", "unit", "qty", "price", "he_so"];
const COL_WIDTHS_STORAGE_KEY = "apgia_col_widths_v1";
const MULTI_SELECTED_BLOCKS = new Set();
let MULTI_SELECT_ANCHOR = "";

function clearMultiSelection() {
  if (!MULTI_SELECTED_BLOCKS.size) return;
  MULTI_SELECTED_BLOCKS.clear();
  MULTI_SELECT_ANCHOR = "";
  renderMultiSelectBar();
  const tbody = document.getElementById("table-body");
  if (tbody) {
    tbody.querySelectorAll("tr.row-multi-selected").forEach((el) => el.classList.remove("row-multi-selected"));
    tbody.querySelectorAll("input.row-chk").forEach((chk) => { chk.checked = false; });
  }
  const chkAll = document.getElementById("chk-select-all");
  if (chkAll) chkAll.checked = false;
}

function toggleSingleRowCheckbox(blockId, checked) {
  if (!blockId) return;
  if (checked) {
    MULTI_SELECTED_BLOCKS.add(blockId);
    MULTI_SELECT_ANCHOR = blockId;
  } else {
    MULTI_SELECTED_BLOCKS.delete(blockId);
  }
  const tr = document.querySelector(`#table-body tr[data-row-type="MAIN"][data-block-id="${CSS.escape(blockId)}"]`);
  if (tr) tr.classList.toggle("row-multi-selected", !!checked);
  renderMultiSelectBar();
}

function toggleSelectAllMainRows(checked) {
  MULTI_SELECTED_BLOCKS.clear();
  if (checked && APP_STATE && Array.isArray(APP_STATE.rows)) {
    APP_STATE.rows.filter((r) => r.row_type === "MAIN").forEach((r) => MULTI_SELECTED_BLOCKS.add(r.block_id));
  }
  const tbody = document.getElementById("table-body");
  if (tbody) {
    tbody.querySelectorAll("tr[data-row-type='MAIN']").forEach((tr) => {
      const sel = MULTI_SELECTED_BLOCKS.has(tr.dataset.blockId);
      tr.classList.toggle("row-multi-selected", sel);
      const chk = tr.querySelector("input.row-chk");
      if (chk) chk.checked = sel;
    });
  }
  renderMultiSelectBar();
}

function startAssignCodeForBlock(blockId) {
  if (!blockId) return;
  setCatalogTarget(blockId);
  if (typeof focusCatalogSearch === "function") focusCatalogSearch();
  showToast("Chọn mã đơn giá trong Kho giá bên phải để gán cho dòng này (Esc để hủy)");
}

function renderMultiSelectBar() {
  const bar = document.getElementById("multi-select-bar");
  const cntEl = document.getElementById("multi-select-count");
  const selEl = document.getElementById("multi-select-sec");
  if (!bar) return;

  // Prune any deleted block IDs
  let totalMain = 0;
  if (APP_STATE && Array.isArray(APP_STATE.rows)) {
    const mainRows = APP_STATE.rows.filter((r) => r.row_type === "MAIN");
    totalMain = mainRows.length;
    const validIds = new Set(mainRows.map((r) => r.block_id));
    for (const id of Array.from(MULTI_SELECTED_BLOCKS)) {
      if (!validIds.has(id)) MULTI_SELECTED_BLOCKS.delete(id);
    }
  }

  const n = MULTI_SELECTED_BLOCKS.size;
  const chkAll = document.getElementById("chk-select-all");
  if (chkAll) {
    chkAll.checked = totalMain > 0 && n === totalMain;
    chkAll.indeterminate = n > 0 && n < totalMain;
  }
  bar.classList.toggle("hidden", n < 1);
  if (n < 1) return;
  if (cntEl) cntEl.textContent = `Đã chọn ${n} mục`;
  if (selEl) {
    const nmSecs = (APP_STATE && APP_STATE.active_household && APP_STATE.active_household.ngoai_moc_sections) || [];
    const opts = [
      `<option value="">Chuyển phân nhóm…</option>`,
      `<option value="I">→ Phần I — Đất đai</option>`,
      `<option value="II.a">→ Phần II — Trong mốc</option>`,
      `<option value="III.a">→ Phần III — Cây cối</option>`,
      ...nmSecs.map((s) => `<option value="${esc(s)}">→ Ngoài mốc (${esc(s)})</option>`),
    ];
    selEl.innerHTML = opts.join("");
    selEl.value = "";
  }
}

async function bulkSwitchSelectedSection(sec) {
  const selEl = document.getElementById("multi-select-sec");
  if (selEl) selEl.value = "";
  if (!sec || !MULTI_SELECTED_BLOCKS.size) return;
  const ids = Array.from(MULTI_SELECTED_BLOCKS);
  const st = await api().bulk_switch_block_section(ids, sec);
  clearMultiSelection();
  applyState(st);
  await refreshInspectorIfOpen();
  showToast(`Đã chuyển ${ids.length} mục sang phân nhóm ${sec} (Ctrl+Z để hoàn tác)`);
}

async function bulkDeleteSelectedRows() {
  const ids = Array.from(MULTI_SELECTED_BLOCKS);
  if (!ids.length) return;
  if (!confirm(`Bạn có chắc muốn xóa ${ids.length} mục đã chọn? (Có thể bấm Ctrl+Z để hoàn tác)`)) return;
  const st = await api().bulk_delete_blocks(ids);
  if (SELECTED_ROW && MULTI_SELECTED_BLOCKS.has(SELECTED_ROW.block_id)) {
    SELECTED_ROW = null;
  }
  clearMultiSelection();
  applyState(st);
  await refreshInspectorIfOpen();
  showToast(`Đã xóa ${ids.length} mục — nhấn Ctrl+Z để hoàn tác`);
}

function handleTableRowClick(e, row_type, block_id, adj_id, field = "qty") {
  if (row_type === "MAIN" && (e.ctrlKey || e.metaKey || e.shiftKey)) {
    e.preventDefault();
    if (e.shiftKey && MULTI_SELECT_ANCHOR && APP_STATE && Array.isArray(APP_STATE.rows)) {
      const mainIds = APP_STATE.rows.filter((r) => r.row_type === "MAIN").map((r) => r.block_id);
      const a = mainIds.indexOf(MULTI_SELECT_ANCHOR);
      const b = mainIds.indexOf(block_id);
      if (a >= 0 && b >= 0) {
        const [lo, hi] = a < b ? [a, b] : [b, a];
        if (!(e.ctrlKey || e.metaKey)) MULTI_SELECTED_BLOCKS.clear();
        for (let i = lo; i <= hi; i++) MULTI_SELECTED_BLOCKS.add(mainIds[i]);
      }
    } else {
      if (MULTI_SELECTED_BLOCKS.has(block_id)) {
        MULTI_SELECTED_BLOCKS.delete(block_id);
      } else {
        MULTI_SELECTED_BLOCKS.add(block_id);
      }
      MULTI_SELECT_ANCHOR = block_id;
    }
    const tbody = document.getElementById("table-body");
    if (tbody) {
      tbody.querySelectorAll("tr[data-row-type='MAIN']").forEach((tr) => {
        const sel = MULTI_SELECTED_BLOCKS.has(tr.dataset.blockId);
        tr.classList.toggle("row-multi-selected", sel);
        const chk = tr.querySelector("input.row-chk");
        if (chk) chk.checked = sel;
      });
    }
    renderMultiSelectBar();
    selectTableRow(row_type, block_id, adj_id, field);
    return;
  }

  clearMultiSelection();
  if (row_type === "MAIN") MULTI_SELECT_ANCHOR = block_id;
  selectTableRow(row_type, block_id, adj_id, field);
}

function formatPriceExprDisplay(expr) {
  const raw = String(expr || "").trim().replace(/^=\s*/, "");
  if (!raw || !/[+\-*/xX×÷%]/.test(raw)) return "";
  const formatted = raw
    .replace(/\b\d{4,}\b/g, (num) => Number(num).toLocaleString("vi-VN"))
    .replace(/\s*-\s*/g, " - ")
    .replace(/\s*\+\s*/g, " + ")
    .replace(/\s*[*xX×]\s*/g, " × ")
    .replace(/\s*[/÷]\s*/g, " / ");
  return `= ${formatted}`;
}

function renderTable(rows) {
  const tbody = document.getElementById("table-body");
  tbody.innerHTML = rows.map((r) => {
    if (r.row_type === "SECTION") {
      const cls = r.is_ngoai_moc ? "row-section ngoai-moc" : (r.is_major ? "row-section" : "row-section sub-sec");
      return `
        <tr class="${cls}">
          <td class="c-center"></td>
          <td class="c-center">${esc(r.tt)}</td>
          <td colspan="5">${esc(r.name)}</td>
          <td class="c-right tabular">${esc(r.amount_display)}</td>
          <td class="c-center">
            ${r.is_ngoai_moc ? `
              <button class="btn-danger-ghost" title="Sửa tỷ lệ / tên ngoài mốc" onclick="openEditNgoaiMoc('${esc(r.sec_code)}', ${esc(JSON.stringify(r.name))})">✎</button>
              <button class="btn-danger-ghost" title="Xóa phân nhóm ngoài mốc" onclick="removeNgoaiMoc('${esc(r.sec_code)}')">✕</button>
            ` : ""}
          </td>
        </tr>
      `;
    }

    const isMain = r.row_type === "MAIN";
    const isSel = SELECTED_ROW && SELECTED_ROW.row_type === r.row_type &&
      SELECTED_ROW.block_id === r.block_id && (SELECTED_ROW.adj_id || "") === (r.adj_id || "");
    const activeField = isSel ? (SELECTED_ROW.field || "qty") : "";
    const isMulti = isMain && MULTI_SELECTED_BLOCKS.has(r.block_id);
    const isComp = !!r.is_composite_parent;
    const noteText = String(r.notes || "").trim();
    const isDiffRow = /ch[eê]nh\s*l[eệ]ch/i.test(`${r.name || ""} ${noteText}`);

    // Visual status highlights (matching Excel & QC)
    const isZeroQty = isMain && !isComp && Number(r.qty || 0) <= 0;
    const isUncatalogued = isMain && !isComp && !r.code && r.sec_code !== "I";
    const isZeroPrice = isMain && !isComp && Number(r.price || 0) === 0 && r.sec_code !== "I" && !isDiffRow;
    const warnRowCls = isZeroQty ? "row-warn-qty" : ((isUncatalogued || isZeroPrice) ? "row-warn-unpriced" : "");

    // Adjustment / spec / diff / status labels for readability
    let labelBadges = "";
    if (!isMain) {
      if ((r.item_type || "") === "Quy cách") {
        labelBadges += `<span class="adj-tag spec">Quy cách</span>`;
      } else if ((r.item_type || "") === "Hỗ trợ di dời") {
        labelBadges += `<span class="adj-tag spec">Di dời</span>`;
      } else if (Number(r.price || 0) > 0) {
        labelBadges += `<span class="adj-tag inc">ĐC tăng</span>`;
      } else if (Number(r.price || 0) < 0) {
        labelBadges += `<span class="adj-tag dec">ĐC giảm</span>`;
      } else {
        labelBadges += `<span class="adj-tag neutral">Điều chỉnh</span>`;
      }
    } else {
      if (r.adj_count > 0 && !isComp) {
        labelBadges += `<span class="adj-count-pill" title="Có ${r.adj_count} dòng điều chỉnh">${r.adj_count} ĐC</span>`;
      }
      if (isDiffRow) {
        labelBadges += `<span class="adj-tag diff">Chênh lệch</span>`;
      }
      if (isZeroQty) {
        labelBadges += `<span class="adj-tag err-pill">Thiếu KL</span>`;
      }
      if (isUncatalogued) {
        labelBadges += `<button type="button" class="adj-tag warn-btn" title="Bấm để chọn mã đơn giá từ Kho giá" onclick="event.stopPropagation();startAssignCodeForBlock('${esc(r.block_id)}')">Chưa có mã</button>`;
      }
    }

    const noteHtml = noteText
      ? `<div class="row-note-sub" title="${esc(noteText)}">${esc(noteText)}</div>`
      : "";

    const codeHtml = r.code ? `<span class="code-pill">${esc(r.code)}</span>` : "";
    const priceCls = r.price < 0 ? "price-neg" : (isMain ? "price-pos" : "");
    const amtCls = r.is_merged ? "amt-merged" : (isMain ? "amt-main" : (r.amount < 0 ? "price-neg" : ""));

    const rowKey = `'${esc(r.row_type)}','${esc(r.block_id)}','${esc(r.adj_id || "")}'`;
    const editablePriceVal = (isMain && r.has_merged_adjs)
      ? (r.price_expr || String(r.base_price ?? r.price ?? ""))
      : (r.price_expr || String(r.price ?? ""));
    const priceFormulaText = formatPriceExprDisplay(r.price_expr);
    const priceFormulaHtml = priceFormulaText
      ? `<div class="cell-formula-sub" title="Công thức đơn giá: ${esc(r.price_expr)}">${esc(priceFormulaText)}</div>`
      : "";
    return `
      <tr class="${isMain ? "row-main" : "row-adj"} ${warnRowCls} ${isSel ? "selected" : ""} ${isMulti ? "row-multi-selected" : ""}"
          data-row-type="${esc(r.row_type)}" data-block-id="${esc(r.block_id)}" data-adj-id="${esc(r.adj_id || "")}"
          onclick="handleTableRowClick(event, ${rowKey}, 'name')"
          oncontextmenu="openRowContextMenu(event, ${rowKey})">
        <td class="c-center" onclick="event.stopPropagation()">
          ${isMain ? `<input type="checkbox" class="row-chk" ${isMulti ? "checked" : ""} onchange="toggleSingleRowCheckbox('${esc(r.block_id)}', this.checked)">` : ""}
        </td>
        <td class="c-center tabular" style="color:var(--on-surface-variant)">${esc(r.tt)}</td>
        <td class="cell-editable ${isMain ? "" : "adj-indent"} ${activeField === "name" ? "cell-active" : ""}"
            onclick="event.stopPropagation();handleTableRowClick(event, ${rowKey}, 'name')"
            ondblclick="startEditCell(this, ${rowKey}, 'name', ${esc(JSON.stringify(r.name))})">
          <div>${isMain ? "" : "↳ "}${labelBadges}${codeHtml}${esc(r.name)}</div>${noteHtml}
        </td>
        <td class="c-center cell-editable ${activeField === "unit" ? "cell-active" : ""}"
            onclick="event.stopPropagation();handleTableRowClick(event, ${rowKey}, 'unit')"
            ondblclick="startEditCell(this, ${rowKey}, 'unit', ${esc(JSON.stringify(r.unit))})">${esc(r.unit)}</td>
        <td class="c-right tabular cell-editable ${isZeroQty ? "cell-warn-qty" : ""} ${activeField === "qty" ? "cell-active" : ""}" style="color:var(--primary)"
            onclick="event.stopPropagation();handleTableRowClick(event, ${rowKey}, 'qty')"
            ondblclick="startEditCell(this, ${rowKey}, 'qty', ${esc(JSON.stringify(r.qty_expr || r.qty_display))})">
          ${esc(r.qty_display)}
        </td>
        <td class="c-right tabular cell-editable ${priceCls} ${activeField === "price" ? "cell-active" : ""}"
            onclick="event.stopPropagation();handleTableRowClick(event, ${rowKey}, 'price')"
            ondblclick="startEditCell(this, ${rowKey}, 'price', ${esc(JSON.stringify(editablePriceVal))})">
          <div>${esc(r.price_display)}</div>${priceFormulaHtml}
        </td>
        <td class="c-right tabular cell-editable ${activeField === "he_so" ? "cell-active" : ""}"
            onclick="event.stopPropagation();handleTableRowClick(event, ${rowKey}, 'he_so')"
            ondblclick="startEditCell(this, ${rowKey}, 'he_so', ${esc(JSON.stringify(r.he_so_expr || r.he_so_display))})">
          ${esc(r.he_so_display)}
        </td>
        <td class="c-right tabular ${amtCls}">${esc(r.amount_display)}</td>
        <td class="c-center">
          <button class="btn-danger-ghost" title="Xóa dòng" onclick="event.stopPropagation();deleteRow(${rowKey})">✕</button>
        </td>
      </tr>
    `;
  }).join("");
  renderMultiSelectBar();
}

/* ==================== ROW SELECTION, INLINE EDIT & FX BAR ==================== */
async function selectTableRow(row_type, block_id, adj_id, field = "qty") {
  SELECTED_ROW = { row_type, block_id, adj_id, field };
  const tbody = document.getElementById("table-body");
  if (tbody) {
    tbody.querySelectorAll("tr.selected").forEach((el) => el.classList.remove("selected"));
    tbody.querySelectorAll("td.cell-active").forEach((el) => el.classList.remove("cell-active"));
    const targetTr = Array.from(tbody.querySelectorAll("tr[data-block-id]")).find(
      (tr) => tr.dataset.rowType === row_type
        && tr.dataset.blockId === block_id
        && (tr.dataset.adjId || "") === (adj_id || "")
    );
    if (targetTr) {
      targetTr.classList.add("selected");
      const colMap = { name: 2, unit: 3, qty: 4, price: 5, he_so: 6 };
      const cell = targetTr.children[colMap[field] ?? 4];
      if (cell) cell.classList.add("cell-active");
    }
  }

  const row = (APP_STATE.rows || []).find(
    (r) => r.row_type === row_type && r.block_id === block_id && (r.adj_id || "") === (adj_id || "")
  );
  const fx = document.getElementById("fx-input");
  if (row) {
    if (field === "price") {
      const pVal = (row.row_type === "MAIN" && row.has_merged_adjs)
        ? (row.price_expr || String(row.base_price ?? row.price ?? ""))
        : (row.price_expr || String(row.price ?? ""));
      fx.value = pVal;
    } else if (field === "he_so") {
      fx.value = row.he_so_expr || row.he_so_display || "";
    } else {
      fx.value = row.qty_expr || row.qty_display || "";
    }
  }
  await loadBlockInspector(block_id);
  if (ACTIVE_RIGHT_TAB === "pdf" && row && row.source_page) {
    await showWsPdfPage(row.source_page, row.source_y, row.source_y_top, row.source_y_bottom);
  }
}

function startEditCell(td, row_type, block_id, adj_id, field, currentVal) {
  if (td.querySelector("input, textarea")) return;
  if (field === "price" && !PRICE_OVERRIDE_UNLOCKED) {
    const row = (APP_STATE.rows || []).find(
      (r) => r.row_type === row_type && r.block_id === block_id && (r.adj_id || "") === (adj_id || "")
    );
    if (row && row.code) {
      showToast("Đơn giá chuẩn đang khóa — bấm '🔒 Đơn giá chuẩn' trên thanh fx để mở khóa sửa tay.");
      return;
    }
  }
  const origHtml = td.innerHTML;
  const origHeight = td.clientHeight;
  const isMultiline = field === "name" || field === "notes";
  const inp = document.createElement(isMultiline ? "textarea" : "input");
  inp.className = isMultiline ? "cell-inline-textarea" : "cell-inline-input";
  inp.value = currentVal || "";
  if (isMultiline) {
    inp.rows = 1;
    inp.spellcheck = false;
  }
  td.innerHTML = "";
  td.appendChild(inp);

  const autoResize = () => {
    if (!isMultiline) return;
    inp.style.height = "auto";
    const targetH = Math.max(origHeight - 6, inp.scrollHeight + 2, 32);
    inp.style.height = Math.min(220, targetH) + "px";
  };
  if (isMultiline) {
    autoResize();
    inp.addEventListener("input", autoResize);
  }

  inp.focus();
  if (isMultiline) {
    // Keep cursor at end so user sees full multiline text without visual jump
    inp.setSelectionRange(inp.value.length, inp.value.length);
  } else {
    inp.select();
  }

  let done = false;
  const commit = async (save) => {
    if (done) return;
    done = true;
    if (!save) {
      td.innerHTML = origHtml;
      return;
    }
    const st = await api().update_cell(row_type, block_id, adj_id, field, inp.value);
    if (st && st.error) showToast(st.error, 3500);
    applyState(st);
    await loadBlockInspector(block_id);
  };

  inp.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !(isMultiline && e.shiftKey)) {
      e.preventDefault();
      commit(true);
    } else if (e.key === "Escape") {
      e.preventDefault();
      commit(false);
    }
  });
  inp.addEventListener("blur", () => commit(true));
}

function editSelectedCellWithF2() {
  if (!SELECTED_ROW || !APP_STATE || !APP_STATE.rows) return;
  const tbody = document.getElementById("table-body");
  if (!tbody) return;
  const tr = Array.from(tbody.querySelectorAll("tr[data-block-id]")).find(
    (el) => el.dataset.rowType === SELECTED_ROW.row_type
      && el.dataset.blockId === SELECTED_ROW.block_id
      && (el.dataset.adjId || "") === (SELECTED_ROW.adj_id || "")
  );
  if (!tr) return;
  const row = APP_STATE.rows.find(
    (r) => r.row_type === SELECTED_ROW.row_type
      && r.block_id === SELECTED_ROW.block_id
      && (r.adj_id || "") === (SELECTED_ROW.adj_id || "")
  );
  if (!row) return;
  const field = SELECTED_ROW.field || "name";
  const colMap = { name: 2, unit: 3, qty: 4, price: 5, he_so: 6 };
  const td = tr.children[colMap[field] ?? 2];
  if (!td) return;
  let val = row.name || "";
  if (field === "unit") val = row.unit || "";
  else if (field === "qty") val = row.qty_expr || row.qty_display || "";
  else if (field === "price") {
    val = (row.row_type === "MAIN" && row.has_merged_adjs)
      ? (row.price_expr || String(row.base_price ?? row.price ?? ""))
      : (row.price_expr || String(row.price ?? ""));
  } else if (field === "he_so") val = row.he_so_expr || row.he_so_display || "";
  startEditCell(td, row.row_type, row.block_id, row.adj_id || "", field, val);
}

async function onFxKeyDown(e) {
  if (e.key !== "Enter" || !SELECTED_ROW) return;
  e.preventDefault();
  const field = SELECTED_ROW.field || "qty";
  if (field === "price" && !PRICE_OVERRIDE_UNLOCKED) {
    const row = (APP_STATE.rows || []).find(
      (r) => r.row_type === SELECTED_ROW.row_type && r.block_id === SELECTED_ROW.block_id && (r.adj_id || "") === (SELECTED_ROW.adj_id || "")
    );
    if (row && row.code) {
      showToast("Đơn giá chuẩn đang khóa — bấm '🔒 Đơn giá chuẩn' trên thanh fx để mở khóa sửa tay.");
      return;
    }
  }
  const val = document.getElementById("fx-input").value;
  const st = await api().update_cell(
    SELECTED_ROW.row_type,
    SELECTED_ROW.block_id,
    SELECTED_ROW.adj_id || "",
    field,
    val
  );
  if (st && st.error) showToast(st.error, 3500);
  applyState(st);
  await refreshInspectorIfOpen(SELECTED_ROW.block_id);
}

async function deleteRow(row_type, block_id, adj_id) {
  if (row_type === "MAIN" && APP_STATE && APP_STATE.rows) {
    const row = APP_STATE.rows.find((r) => r.row_type === "MAIN" && r.block_id === block_id);
    if (row && row.adj_count >= 2) {
      if (!confirm(`Dòng "${row.name.slice(0, 60)}" đang có ${row.adj_count} điều chỉnh đi kèm. Bạn có chắc muốn xóa?`)) {
        return;
      }
    }
  }
  if (ASSIGN_CODE_TARGET_BLOCK === block_id) setCatalogTarget("");
  const st = await api().delete_row(row_type, block_id, adj_id || "");
  if (row_type === "ADJ") {
    if (SELECTED_ROW && SELECTED_ROW.block_id === block_id && (SELECTED_ROW.adj_id || "") === (adj_id || "")) {
      SELECTED_ROW = { row_type: "MAIN", block_id, adj_id: "", field: "qty" };
    }
    applyState(st);
    const inspBid = (SELECTED_ROW && SELECTED_ROW.block_id) || (CURRENT_INSPECTOR && CURRENT_INSPECTOR.block_id) || "";
    if (inspBid === block_id) {
      await loadBlockInspector(block_id);
    }
  } else {
    if (SELECTED_ROW && SELECTED_ROW.block_id === block_id) {
      SELECTED_ROW = null;
    }
    if (CURRENT_INSPECTOR && CURRENT_INSPECTOR.block_id === block_id) {
      CURRENT_INSPECTOR = null;
    }
    applyState(st);
    renderInspector();
  }
  showToast("Đã xóa dòng — nhấn Ctrl+Z để hoàn tác");
}

async function moveSelectedRow(dir) {
  if (!SELECTED_ROW) { showToast("Chọn một dòng trên bảng trước khi di chuyển"); return; }
  const st = await api().move_row(SELECTED_ROW.row_type, SELECTED_ROW.block_id, SELECTED_ROW.adj_id || "", dir);
  applyState(st);
}

let LAST_ISSUE_JUMP_BID = "";

function jumpToFirstIssue() {
  const issues = (APP_STATE && APP_STATE.validation_issues) || [];
  if (!issues.length) return;
  const uniqueIds = [];
  for (const it of issues) {
    if (it && it.block_id && !uniqueIds.includes(it.block_id)) {
      uniqueIds.push(it.block_id);
    }
  }
  if (!uniqueIds.length) return;

  const curBid = (SELECTED_ROW && SELECTED_ROW.block_id) || LAST_ISSUE_JUMP_BID;
  const curIdx = uniqueIds.indexOf(curBid);
  const nextIdx = curIdx >= 0 ? (curIdx + 1) % uniqueIds.length : 0;
  const bid = uniqueIds[nextIdx];
  LAST_ISSUE_JUMP_BID = bid;

  selectTableRow("MAIN", bid, "", "qty");
  const tr = document.querySelector(`tr[data-row-type="MAIN"][data-block-id="${bid}"]`)
    || document.querySelector(`tr[data-block-id="${bid}"]`);
  if (tr) tr.scrollIntoView({ behavior: "smooth", block: "center" });
}

async function addBlankRow() {
  let targetSec = "II.a";
  if (SELECTED_ROW && APP_STATE && APP_STATE.rows) {
    const row = APP_STATE.rows.find(
      (r) => r.row_type === SELECTED_ROW.row_type && r.block_id === SELECTED_ROW.block_id
    );
    if (row && row.sec_code) {
      targetSec = row.sec_code === "II" ? "II.a" : (row.sec_code === "III" ? "III.a" : row.sec_code);
    }
  }
  const res = await api().add_blank_row(targetSec);
  applyState(res.state);
  if (res.block_id) await selectTableRow("MAIN", res.block_id, "", "name");
}

async function applyMainArticle1Factor(val) {
  const sel = document.getElementById("fx-art1-select");
  if (sel) sel.value = "";
  if (!val) return;
  if (!SELECTED_ROW || SELECTED_ROW.adj_id) {
    showToast("Hãy chọn một dòng hạng mục chính (nhà/công trình) trên bảng trước.");
    return;
  }
  const factor = parseFloat(val);
  if (!factor || factor <= 0) return;
  const st = await api().apply_block_article1_factor(SELECTED_ROW.block_id, factor);
  if (st && st.error) { showToast(st.error, 4000); return; }
  applyState(st);
  await refreshInspectorIfOpen(SELECTED_ROW.block_id);
  showToast(factor === 1.0 ? "Đã khôi phục đơn giá gốc (100%)" : `Đã áp hệ số Điều 1 (×${factor}) vào đơn giá`);
}

/* ==================== EXCEL KEYBOARD CELL NAVIGATION ==================== */
async function navigateTableCell(dRow, dCol, wrapHoriz = false) {
  const dataRows = (APP_STATE && APP_STATE.rows || []).filter((r) => r.row_type === "MAIN" || r.row_type === "ADJ");
  if (!dataRows.length) return;

  let rowIdx = 0;
  let colIdx = EXCEL_EDIT_FIELDS.indexOf("qty");
  if (SELECTED_ROW) {
    const found = dataRows.findIndex(
      (r) => r.row_type === SELECTED_ROW.row_type
        && r.block_id === SELECTED_ROW.block_id
        && (r.adj_id || "") === (SELECTED_ROW.adj_id || "")
    );
    if (found >= 0) rowIdx = found;
    const fIdx = EXCEL_EDIT_FIELDS.indexOf(SELECTED_ROW.field || "qty");
    if (fIdx >= 0) colIdx = fIdx;
  }

  if (dCol !== 0) {
    colIdx += dCol;
    if (wrapHoriz) {
      if (colIdx >= EXCEL_EDIT_FIELDS.length) {
        colIdx = 0;
        rowIdx = Math.min(dataRows.length - 1, rowIdx + 1);
      } else if (colIdx < 0) {
        colIdx = EXCEL_EDIT_FIELDS.length - 1;
        rowIdx = Math.max(0, rowIdx - 1);
      }
    } else {
      colIdx = Math.max(0, Math.min(EXCEL_EDIT_FIELDS.length - 1, colIdx));
    }
  }
  if (dRow !== 0) {
    rowIdx = Math.max(0, Math.min(dataRows.length - 1, rowIdx + dRow));
  }

  const target = dataRows[rowIdx];
  const field = EXCEL_EDIT_FIELDS[colIdx];
  clearMultiSelection();
  await selectTableRow(target.row_type, target.block_id, target.adj_id || "", field);

  const tbody = document.getElementById("table-body");
  if (tbody) {
    const tr = Array.from(tbody.querySelectorAll("tr[data-block-id]")).find(
      (el) => el.dataset.rowType === target.row_type
        && el.dataset.blockId === target.block_id
        && (el.dataset.adjId || "") === (target.adj_id || "")
    );
    if (tr) tr.scrollIntoView({ block: "nearest" });
  }
}

/* ==================== PERSISTENT COLUMN RESIZING ==================== */
(function initTableColumnResizers() {
  const table = document.getElementById("main-grid-table");
  if (!table) return;
  const ths = Array.from(table.querySelectorAll("thead th"));
  if (!ths.length) return;

  // Restore saved widths
  try {
    const saved = JSON.parse(localStorage.getItem(COL_WIDTHS_STORAGE_KEY) || "null");
    if (Array.isArray(saved) && saved.length === ths.length) {
      saved.forEach((w, i) => {
        if (typeof w === "number" && w >= 32) {
          ths[i].style.width = `${w}px`;
        }
      });
    }
  } catch (_) {
    // ignore storage errors
  }

  const saveWidths = () => {
    try {
      const widths = ths.map((th) => Math.round(th.getBoundingClientRect().width));
      localStorage.setItem(COL_WIDTHS_STORAGE_KEY, JSON.stringify(widths));
    } catch (_) {
      // ignore storage errors
    }
  };

  // Add drag handle to columns 0..len-2 (skip delete icon column)
  for (let i = 1; i < ths.length - 1; i++) {
    const th = ths[i];
    // Keep CSS `position: sticky` on <th> (sticky already establishes a containing block for .col-resizer)
    const handle = document.createElement("span");
    handle.className = "col-resizer";
    handle.title = "Kéo để đổi độ rộng cột (Nhấp đúp để đặt lại mặc định)";
    th.appendChild(handle);

    handle.addEventListener("dblclick", (e) => {
      e.stopPropagation();
      try { localStorage.removeItem(COL_WIDTHS_STORAGE_KEY); } catch (_) {}
      const defaults = ["28px", "40px", "", "52px", "74px", "94px", "50px", "106px", "34px"];
      ths.forEach((h, idx) => { h.style.width = defaults[idx] || ""; });
      showToast("Đã đặt lại độ rộng cột mặc định");
    });

    handle.addEventListener("mousedown", (e) => {
      e.preventDefault();
      e.stopPropagation();
      const startX = e.clientX;
      const startW = th.getBoundingClientRect().width;
      const minW = i === 2 ? 160 : 38;
      handle.classList.add("dragging");
      document.body.style.cursor = "col-resize";
      document.body.style.userSelect = "none";

      const onMove = (ev) => {
        const nextW = Math.max(minW, Math.round(startW + (ev.clientX - startX)));
        th.style.width = `${nextW}px`;
      };
      const onUp = () => {
        handle.classList.remove("dragging");
        document.body.style.cursor = "";
        document.body.style.userSelect = "";
        window.removeEventListener("mousemove", onMove);
        window.removeEventListener("mouseup", onUp);
        saveWidths();
      };
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    });
  }
})();
