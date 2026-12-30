/* Project-wide Quality Control (QC) Checker modal, badge, jump-to-row & pre-export gate */

let QC_REPORT = null;
let QC_FILTER_SEVERITY = "active"; // "active" | "error" | "warning" | "dismissed"
let QC_FILTER_CATEGORY = "all";    // "all" | "admin" | "pricing" | "rules"
let QC_FILTER_HH = "all";          // "all" | household_id
let QC_PENDING_EXPORT_FN = null;   // callback when opened from pre-export warning
const QC_COLLAPSED_GROUPS = new Set();

function toggleQcGroupCollapse(hhId) {
  if (!hhId) return;
  if (QC_COLLAPSED_GROUPS.has(hhId)) {
    QC_COLLAPSED_GROUPS.delete(hhId);
  } else {
    QC_COLLAPSED_GROUPS.add(hhId);
  }
  const el = document.querySelector(`.qc-group[data-hh-id="${CSS.escape(hhId)}"]`);
  if (el) el.classList.toggle("collapsed", QC_COLLAPSED_GROUPS.has(hhId));
  _syncQcToggleAllBtn();
}

function _syncQcToggleAllBtn() {
  const btn = document.getElementById("btn-qc-toggle-all");
  if (!btn) return;
  const groups = Array.from(document.querySelectorAll("#qc-issue-list .qc-group"));
  if (!groups.length) {
    btn.classList.add("hidden");
    return;
  }
  btn.classList.remove("hidden");
  const allCollapsed = groups.every((g) => g.classList.contains("collapsed"));
  btn.textContent = allCollapsed ? "Mở rộng tất cả" : "Thu gọn tất cả";
}

function toggleAllQcGroups() {
  const groups = Array.from(document.querySelectorAll("#qc-issue-list .qc-group"));
  if (!groups.length) return;
  const allCollapsed = groups.every((g) => g.classList.contains("collapsed"));
  groups.forEach((g) => {
    const id = g.dataset.hhId;
    if (allCollapsed) {
      QC_COLLAPSED_GROUPS.delete(id);
      g.classList.remove("collapsed");
    } else {
      QC_COLLAPSED_GROUPS.add(id);
      g.classList.add("collapsed");
    }
  });
  _syncQcToggleAllBtn();
}

function renderQcBadge(summary) {
  const btn = document.getElementById("btn-qc-checker");
  const badge = document.getElementById("qc-badge");
  if (!btn || !badge) return;
  const s = summary || { active_error_count: 0, active_warning_count: 0, total_active: 0 };
  const errs = Number(s.active_error_count || 0);
  const warns = Number(s.active_warning_count || 0);
  const total = Number(s.total_active || 0);

  badge.classList.remove("hidden", "err", "warn", "ok");
  if (errs > 0) {
    badge.textContent = String(total);
    badge.classList.add("err");
    btn.title = `Soát lỗi toàn dự án: ${errs} lỗi đỏ, ${warns} cảnh báo vàng`;
  } else if (warns > 0) {
    badge.textContent = String(warns);
    badge.classList.add("warn");
    btn.title = `Soát lỗi toàn dự án: 0 lỗi đỏ, ${warns} cảnh báo vàng`;
  } else {
    badge.textContent = "✓";
    badge.classList.add("ok");
    btn.title = "Soát lỗi toàn dự án: Không phát hiện sai sót";
  }
}

async function openQcModal(options = {}) {
  await flushHouseholdMetaIfNeeded();
  QC_PENDING_EXPORT_FN = typeof options.onProceedExport === "function" ? options.onProceedExport : null;
  QC_FILTER_SEVERITY = options.severity || "active";
  QC_FILTER_CATEGORY = "all";
  QC_FILTER_HH = options.householdId || "all";

  const banner = document.getElementById("qc-pre-export-banner");
  const proceedBtn = document.getElementById("btn-qc-proceed-export");
  if (banner) {
    if (QC_PENDING_EXPORT_FN) {
      banner.classList.remove("hidden");
      const msgEl = document.getElementById("qc-pre-export-msg");
      if (msgEl) {
        msgEl.textContent = options.bannerText || "Phát hiện lỗi đỏ cần kiểm tra trước khi xuất Excel.";
      }
    } else {
      banner.classList.add("hidden");
    }
  }
  if (proceedBtn) {
    proceedBtn.classList.toggle("hidden", !QC_PENDING_EXPORT_FN);
  }

  openModal("modal-qc");
  await refreshQcReport();
}

async function refreshQcReport() {
  const listEl = document.getElementById("qc-issue-list");
  if (listEl) {
    listEl.innerHTML = `<div class="qc-empty">Đang rà soát toàn bộ dự án…</div>`;
  }
  try {
    QC_REPORT = await api().run_project_qc();
    renderQcModalBody();
  } catch (e) {
    if (listEl) {
      listEl.innerHTML = `<div class="qc-empty" style="color:var(--error)">Không thể chạy soát lỗi: ${esc(e)}</div>`;
    }
  }
}

function setQcSeverityFilter(val) {
  QC_FILTER_SEVERITY = val || "active";
  renderQcModalBody();
}

function setQcCategoryFilter(val) {
  QC_FILTER_CATEGORY = val || "all";
  renderQcModalBody();
}

function setQcHouseholdFilter(val) {
  QC_FILTER_HH = val || "all";
  renderQcModalBody();
}

function renderQcModalBody() {
  if (!QC_REPORT) return;
  const r = QC_REPORT;

  const errEl = document.getElementById("qc-cnt-err");
  const warnEl = document.getElementById("qc-cnt-warn");
  const disEl = document.getElementById("qc-cnt-dis");
  const hhEl = document.getElementById("qc-cnt-hh");
  if (errEl) errEl.textContent = `${r.active_error_count} lỗi đỏ`;
  if (warnEl) warnEl.textContent = `${r.active_warning_count} cảnh báo`;
  if (disEl) disEl.textContent = `${r.dismissed_count} đã bỏ qua`;
  if (hhEl) hhEl.textContent = `${r.households_checked} hộ đã rà soát`;

  const restoreAllBtn = document.getElementById("btn-qc-restore-all");
  if (restoreAllBtn) restoreAllBtn.classList.toggle("hidden", !r.dismissed_count);

  // Sync filter controls
  const sevSel = document.getElementById("qc-filter-sev");
  const catSel = document.getElementById("qc-filter-cat");
  const hhSel = document.getElementById("qc-filter-hh");
  if (sevSel) sevSel.value = QC_FILTER_SEVERITY;
  if (catSel) catSel.value = QC_FILTER_CATEGORY;
  if (hhSel) {
    const hhs = (APP_STATE && APP_STATE.households) || [];
    const opts = [`<option value="all">Tất cả hộ (${hhs.length})</option>`];
    hhs.forEach((h) => {
      const counts = (r.by_household && r.by_household[h.id]) || { errors: 0, warnings: 0 };
      const tag = counts.errors > 0
        ? ` — ${counts.errors} lỗi`
        : (counts.warnings > 0 ? ` — ${counts.warnings} cảnh báo` : "");
      opts.push(`<option value="${esc(h.id)}">#${h.index} ${esc(h.owner_name)}${esc(tag)}</option>`);
    });
    hhSel.innerHTML = opts.join("");
    hhSel.value = QC_FILTER_HH;
  }

  // Filter issues
  const allIssues = r.issues || [];
  const filtered = allIssues.filter((it) => {
    if (QC_FILTER_SEVERITY === "dismissed") {
      if (!it.dismissed) return false;
    } else if (QC_FILTER_SEVERITY === "error") {
      if (it.dismissed || it.severity !== "error") return false;
    } else if (QC_FILTER_SEVERITY === "warning") {
      if (it.dismissed || it.severity !== "warning") return false;
    } else {
      if (it.dismissed) return false;
    }
    if (QC_FILTER_CATEGORY !== "all" && it.category !== QC_FILTER_CATEGORY) return false;
    if (QC_FILTER_HH !== "all" && it.household_id !== QC_FILTER_HH) return false;
    return true;
  });

  const listEl = document.getElementById("qc-issue-list");
  if (!listEl) return;

  if (!filtered.length) {
    const emptyMsg = QC_FILTER_SEVERITY === "dismissed"
      ? "Chưa có cảnh báo nào được đánh dấu bỏ qua."
      : (r.total_active === 0
        ? "Tuyệt vời! Toàn bộ dự án không có lỗi hay cảnh báo nào."
        : "Không có mục nào khớp bộ lọc hiện tại.");
    listEl.innerHTML = `<div class="qc-empty">${esc(emptyMsg)}</div>`;
    return;
  }

  // Group by household preserving order
  const groups = new Map();
  for (const it of filtered) {
    if (!groups.has(it.household_id)) {
      groups.set(it.household_id, {
        household_id: it.household_id,
        household_index: it.household_index,
        household_name: it.household_name,
        items: [],
      });
    }
    groups.get(it.household_id).items.push(it);
  }

  const html = [];
  for (const g of groups.values()) {
    const errCnt = g.items.filter((x) => x.severity === "error").length;
    const warnCnt = g.items.filter((x) => x.severity === "warning").length;
    const pills = [];
    if (errCnt) pills.push(`<span class="qc-pill err">${errCnt} lỗi</span>`);
    if (warnCnt) pills.push(`<span class="qc-pill warn">${warnCnt} cảnh báo</span>`);

    const isCollapsed = QC_COLLAPSED_GROUPS.has(g.household_id);
    html.push(`
      <div class="qc-group ${isCollapsed ? "collapsed" : ""}" data-hh-id="${esc(g.household_id)}">
        <div class="qc-group-header" onclick="toggleQcGroupCollapse(${esc(JSON.stringify(g.household_id))})" title="Bấm để thu gọn / mở rộng">
          <div class="qc-group-title">
            <span class="qc-group-chevron">▾</span>
            <span class="qc-hh-num">#${g.household_index}</span>
            <strong>${esc(g.household_name)}</strong>
          </div>
          <div class="qc-group-pills">${pills.join("")}</div>
        </div>
        <div class="qc-group-items">
          ${g.items.map((it) => `
            <div class="qc-item ${it.severity} ${it.dismissed ? "dismissed" : ""}">
              <div class="qc-item-main">
                <div class="qc-item-top">
                  <span class="qc-sev-tag ${it.severity}">${it.severity === "error" ? "LỖI" : "CẢNH BÁO"}</span>
                  <span class="qc-cat-tag">${esc(it.category_label)}</span>
                  <strong class="qc-item-title">${esc(it.title)}</strong>
                </div>
                <div class="qc-item-detail">${esc(it.detail)}</div>
              </div>
              <div class="qc-item-actions">
                <button class="btn btn-tonal-primary btn-sm" type="button"
                  onclick="jumpToQcIssue(${esc(JSON.stringify(it.household_id))}, ${esc(JSON.stringify(it.row_type))}, ${esc(JSON.stringify(it.block_id || ""))}, ${esc(JSON.stringify(it.adj_id || ""))}, ${esc(JSON.stringify(it.rule_id || ""))})">
                  Đi tới
                </button>
                <button class="btn btn-ghost btn-sm" type="button"
                  title="${it.dismissed ? "Khôi phục cảnh báo này" : "Đánh dấu đã kiểm tra / bỏ qua"}"
                  onclick="toggleQcDismiss(${esc(JSON.stringify(it.issue_key))}, ${it.dismissed ? "false" : "true"})">
                  ${it.dismissed ? "Khôi phục" : "Bỏ qua"}
                </button>
              </div>
            </div>
          `).join("")}
        </div>
      </div>
    `);
  }
  listEl.innerHTML = html.join("");
  _syncQcToggleAllBtn();
}

async function toggleQcDismiss(issueKey, dismissed) {
  const res = await api().set_qc_issue_dismissed(issueKey, !!dismissed);
  if (res && res.ok) {
    QC_REPORT = res.qc;
    if (res.state) applyState(res.state);
    renderQcModalBody();
  }
}

async function clearAllQcDismissed() {
  const res = await api().clear_qc_dismissed();
  if (res && res.ok) {
    QC_REPORT = res.qc;
    if (res.state) applyState(res.state);
    renderQcModalBody();
    showToast("Đã khôi phục toàn bộ cảnh báo đã bỏ qua");
  }
}

async function jumpToQcIssue(householdId, rowType, blockId, adjId, ruleId) {
  QC_PENDING_EXPORT_FN = null;
  closeModal("modal-qc");

  const activeId = APP_STATE && APP_STATE.active_household && APP_STATE.active_household.id;
  if (householdId && householdId !== activeId) {
    await selectHousehold(householdId);
  }

  if (rowType === "HH" || !blockId) {
    // Expand household meta card if collapsed and focus relevant input
    const metaBody = document.getElementById("meta-body");
    if (metaBody && metaBody.classList.contains("hidden")) {
      toggleMetaCard();
    }
    const targetInputId = ruleId === "MISSING_ADDRESS"
      ? "inp-address"
      : (ruleId === "DUPLICATE_CCCD" ? "inp-cccd" : "inp-owner");
    const inp = document.getElementById(targetInputId);
    if (inp) {
      inp.focus();
      inp.select();
    }
    return;
  }

  const targetField = (ruleId === "PRICE_ZERO" || ruleId === "EXPR_INVALID_PRICE" || ruleId === "ADJ_SIGN_MISMATCH")
    ? "price"
    : ((ruleId === "COEFF_MISMATCH_PROJECT" || ruleId === "EXPR_INVALID_HS") ? "he_so" : "qty");

  await selectTableRow(rowType, blockId, adjId || "", targetField);
  const tbody = document.getElementById("table-body");
  if (tbody) {
    const tr = Array.from(tbody.querySelectorAll("tr[data-block-id]")).find(
      (el) => el.dataset.rowType === rowType
        && el.dataset.blockId === blockId
        && (el.dataset.adjId || "") === (adjId || "")
    );
    if (tr) {
      tr.scrollIntoView({ behavior: "smooth", block: "center" });
    }
  }
}

async function proceedQcPendingExport() {
  const fn = QC_PENDING_EXPORT_FN;
  QC_PENDING_EXPORT_FN = null;
  closeModal("modal-qc");
  if (typeof fn === "function") {
    await fn();
  }
}

async function gateExportWithQc(scope, exportCallback) {
  const summary = (APP_STATE && APP_STATE.qc_summary) || {};
  if (scope === "single") {
    const hhId = APP_STATE && APP_STATE.active_household && APP_STATE.active_household.id;
    const hhCounts = (summary.by_household && hhId && summary.by_household[hhId]) || { errors: 0, warnings: 0 };
    if (hhCounts.errors > 0) {
      await openQcModal({
        severity: "error",
        householdId: hhId,
        bannerText: `Hộ hiện tại đang có ${hhCounts.errors} lỗi đỏ (thiếu khối lượng / đơn giá / thông tin bắt buộc). Bạn nên sửa trước khi xuất Excel.`,
        onProceedExport: exportCallback,
      });
      return;
    }
  } else {
    const totalErrs = Number(summary.active_error_count || 0);
    if (totalErrs > 0) {
      await openQcModal({
        severity: "error",
        householdId: "all",
        bannerText: `Toàn dự án đang có ${totalErrs} lỗi đỏ cần kiểm tra trước khi xuất Excel tổng hợp.`,
        onProceedExport: exportCallback,
      });
      return;
    }
  }
  await exportCallback();
}
