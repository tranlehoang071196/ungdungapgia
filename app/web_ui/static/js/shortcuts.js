/* Global keyboard shortcuts and unsaved-changes guard */

window.addEventListener("beforeunload", (e) => {
  if (APP_STATE && APP_STATE.is_dirty) {
    e.preventDefault();
    e.returnValue = "";
  }
});

function _getOpenModalElement() {
  return document.querySelector(".modal-backdrop:not(.hidden)");
}

document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    const fileMenu = document.getElementById("file-dropdown-menu");
    if (fileMenu && !fileMenu.classList.contains("hidden")) {
      closeFileMenu();
      return;
    }
    const ctx = document.getElementById("row-context-menu");
    if (ctx && !ctx.classList.contains("hidden")) {
      hideContextMenu();
      return;
    }
    const openModalEl = _getOpenModalElement();
    if (openModalEl) {
      closeModal(openModalEl.id);
      return;
    }
    if (ASSIGN_CODE_TARGET_BLOCK) {
      setCatalogTarget("");
      showToast("Đã hủy chế độ đổi mã đơn giá");
      return;
    }
    if (typeof MULTI_SELECTED_BLOCKS !== "undefined" && MULTI_SELECTED_BLOCKS.size > 0) {
      clearMultiSelection();
      return;
    }
  }
  if (e.key === "F1") { e.preventDefault(); openUserGuide(); return; }
  if (_getOpenModalElement()) return;
  if (!APP_STATE) return;
  if (APP_STATE.view === "start") {
    if (e.ctrlKey && e.key.toLowerCase() === "n") {
      e.preventDefault();
      openNewProjectModal();
    } else if (e.ctrlKey && e.key.toLowerCase() === "o") {
      e.preventDefault();
      openProjectDialog();
    }
    return;
  }
  if (APP_STATE.view !== "workspace") return;
  const tag = (e.target && e.target.tagName) || "";
  const inInput = tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT";

  if (e.ctrlKey && e.key.toLowerCase() === "s") {
    e.preventDefault();
    saveProject(e.shiftKey);
  } else if (e.ctrlKey && e.key.toLowerCase() === "o") {
    e.preventDefault();
    openProjectDialog();
  } else if (e.ctrlKey && e.key.toLowerCase() === "n") {
    e.preventDefault();
    openNewProjectModal();
  } else if (e.ctrlKey && e.key.toLowerCase() === "w") {
    e.preventDefault();
    closeProject();
  } else if (e.ctrlKey && e.key.toLowerCase() === "k") {
    e.preventDefault();
    focusCatalogSearch();
  } else if (e.ctrlKey && !inInput && e.key.toLowerCase() === "c" && SELECTED_ROW) {
    if (window.getSelection && window.getSelection().toString()) return;
    e.preventDefault();
    ctxCopy(SELECTED_ROW.block_id);
  } else if (e.ctrlKey && !inInput && e.key.toLowerCase() === "v") {
    e.preventDefault();
    ctxPaste(SELECTED_ROW ? SELECTED_ROW.block_id : null);
  } else if (e.ctrlKey && e.shiftKey && !inInput && e.key.toLowerCase() === "z") {
    e.preventDefault();
    doRedo();
  } else if (e.ctrlKey && !inInput && e.key.toLowerCase() === "z") {
    e.preventDefault();
    doUndo();
  } else if (e.ctrlKey && !inInput && e.key.toLowerCase() === "y") {
    e.preventDefault();
    doRedo();
  } else if (e.key === "Delete" && !inInput && SELECTED_ROW) {
    e.preventDefault();
    deleteRow(SELECTED_ROW.row_type, SELECTED_ROW.block_id, SELECTED_ROW.adj_id || "");
  } else if (e.key === "F2" && !inInput && SELECTED_ROW) {
    e.preventDefault();
    if (typeof editSelectedCellWithF2 === "function") editSelectedCellWithF2();
  } else if (e.key === "Enter" && !inInput && !e.ctrlKey && !e.altKey && SELECTED_ROW) {
    e.preventDefault();
    if (typeof editSelectedCellWithF2 === "function") editSelectedCellWithF2();
  } else if (e.key === "Tab" && !inInput && SELECTED_ROW) {
    e.preventDefault();
    if (typeof navigateTableCell === "function") navigateTableCell(0, e.shiftKey ? -1 : 1, true);
  } else if (!e.altKey && !e.ctrlKey && !inInput && e.key === "ArrowUp") {
    e.preventDefault();
    if (typeof navigateTableCell === "function") navigateTableCell(-1, 0, false);
  } else if (!e.altKey && !e.ctrlKey && !inInput && e.key === "ArrowDown") {
    e.preventDefault();
    if (typeof navigateTableCell === "function") navigateTableCell(1, 0, false);
  } else if (!e.altKey && !e.ctrlKey && !inInput && e.key === "ArrowLeft" && SELECTED_ROW) {
    e.preventDefault();
    if (typeof navigateTableCell === "function") navigateTableCell(0, -1, false);
  } else if (!e.altKey && !e.ctrlKey && !inInput && e.key === "ArrowRight" && SELECTED_ROW) {
    e.preventDefault();
    if (typeof navigateTableCell === "function") navigateTableCell(0, 1, false);
  } else if (e.key === "F4") {
    e.preventDefault();
    toggleRightPane();
  } else if (e.altKey && e.key === "ArrowUp") {
    e.preventDefault();
    moveSelectedRow("up");
  } else if (e.altKey && e.key === "ArrowDown") {
    e.preventDefault();
    moveSelectedRow("down");
  }
});
