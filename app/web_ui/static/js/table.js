/* Main pricing table rendering, inline editing, formula bar & row operations */

function renderTable(rows) {
  const tbody = document.getElementById("table-body");
  tbody.innerHTML = rows.map((r) => {
    if (r.row_type === "SECTION") {
      const cls = r.is_ngoai_moc ? "row-section ngoai-moc" : (r.is_major ? "row-section" : "row-section sub-sec");
      return `
        <tr class="${cls}">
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

    const codeHtml = r.code ? `<span class="code-pill">${esc(r.code)}</span>` : "";
    const priceCls = r.price < 0 ? "price-neg" : (isMain ? "price-pos" : "");
    const amtCls = r.is_merged ? "amt-merged" : (isMain ? "amt-main" : (r.amount < 0 ? "price-neg" : ""));

    const rowKey = `'${esc(r.row_type)}','${esc(r.block_id)}','${esc(r.adj_id || "")}'`;
    const editablePriceVal = (isMain && r.has_merged_adjs)
      ? (r.price_expr || String(r.base_price ?? r.price ?? ""))
      : (r.price_expr || String(r.price ?? ""));
    return `
      <tr class="${isMain ? "row-main" : "row-adj"} ${isSel ? "selected" : ""}"
          data-row-type="${esc(r.row_type)}" data-block-id="${esc(r.block_id)}" data-adj-id="${esc(r.adj_id || "")}"
          onclick="selectTableRow(${rowKey}, 'qty')"
          oncontextmenu="openRowContextMenu(event, ${rowKey})">
        <td class="c-center tabular" style="color:var(--on-surface-variant)">${esc(r.tt)}</td>
        <td class="cell-editable ${isMain ? "" : "adj-indent"}" ondblclick="startEditCell(this, ${rowKey}, 'name', ${esc(JSON.stringify(r.name))})">
          ${isMain ? "" : "↳ "}${codeHtml}${esc(r.name)}
        </td>
        <td class="c-center cell-editable" ondblclick="startEditCell(this, ${rowKey}, 'unit', ${esc(JSON.stringify(r.unit))})">${esc(r.unit)}</td>
        <td class="c-right tabular cell-editable" style="color:var(--primary)"
            onclick="event.stopPropagation();selectTableRow(${rowKey}, 'qty')"
            ondblclick="startEditCell(this, ${rowKey}, 'qty', ${esc(JSON.stringify(r.qty_expr || r.qty_display))})">
          ${esc(r.qty_display)}
        </td>
        <td class="c-right tabular cell-editable ${priceCls}"
            onclick="event.stopPropagation();selectTableRow(${rowKey}, 'price')"
            ondblclick="startEditCell(this, ${rowKey}, 'price', ${esc(JSON.stringify(editablePriceVal))})">
          ${esc(r.price_display)}
        </td>
        <td class="c-right tabular cell-editable"
            onclick="event.stopPropagation();selectTableRow(${rowKey}, 'he_so')"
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
}

/* ==================== ROW SELECTION, INLINE EDIT & FX BAR ==================== */
async function selectTableRow(row_type, block_id, adj_id, field = "qty") {
  SELECTED_ROW = { row_type, block_id, adj_id, field };
  const tbody = document.getElementById("table-body");
  if (tbody) {
    tbody.querySelectorAll("tr.selected").forEach((el) => el.classList.remove("selected"));
    const targetTr = Array.from(tbody.querySelectorAll("tr[data-block-id]")).find(
      (tr) => tr.dataset.rowType === row_type
        && tr.dataset.blockId === block_id
        && (tr.dataset.adjId || "") === (adj_id || "")
    );
    if (targetTr) targetTr.classList.add("selected");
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
  const colMap = { name: 1, unit: 2, qty: 3, price: 4, he_so: 5 };
  const td = tr.children[colMap[field] ?? 1];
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
