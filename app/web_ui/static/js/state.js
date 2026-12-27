/* Shared frontend state, pywebview API bridge, toast & modal helpers */
let APP_STATE = null;
let SELECTED_ROW = null; // { row_type, block_id, adj_id, field }
let SELECTED_CAT_CODE = "";
let CATALOG_ITEMS = [];
let CURRENT_INSPECTOR = null;
let SCAN_ROWS = [];
let CAT_TIMER = null;
let TOAST_TIMER = null;
let PRICE_OVERRIDE_UNLOCKED = false;
let ASSIGN_CODE_TARGET_BLOCK = "";
let EDITING_NGOAI_MOC_CODE = "";

let ACTIVE_RIGHT_TAB = "catalog";
let LEFT_PANE_USER_COLLAPSED = false;

let WS_PDF_CUR_PAGE = 1;
let WS_PDF_TOTAL_PAGES = 0;
let WS_PDF_ZOOM = 1.0;
let WS_PDF_ACTIVE_Y = null;
let WS_PDF_ACTIVE_Y_TOP = null;
let WS_PDF_ACTIVE_Y_BOT = null;
let WS_PDF_LOADED_PATH = "";
let WS_PDF_RENDER_SEQ = 0;

let PDF_CUR_PAGE = 1;
let PDF_TOTAL_PAGES = 0;
let PDF_ZOOM = 1.0;
let PDF_ACTIVE_Y = null;
let PDF_ACTIVE_Y_TOP = null;
let PDF_ACTIVE_Y_BOT = null;

let SCAN_ACTIVE_IDX = -1;
let SCAN_FILTER = "all";
let SCAN_CAT_TIMER = null;
let SCAN_ROW_INSPECTOR = null;

const api = () => window.pywebview && window.pywebview.api;

function showToast(msg, ms = 2600) {
  const el = document.getElementById("toast");
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(TOAST_TIMER);
  TOAST_TIMER = setTimeout(() => el.classList.add("hidden"), ms);
}

function openModal(id) {
  const modal = document.getElementById(id);
  if (!modal) return;
  modal.classList.remove("hidden");
  const firstInput = modal.querySelector("input:not([disabled]):not([readonly]):not([type='hidden']), textarea:not([disabled]), select:not([disabled])");
  if (firstInput) {
    setTimeout(() => {
      firstInput.focus();
      if (typeof firstInput.select === "function" && firstInput.tagName === "INPUT") {
        firstInput.select();
      }
    }, 20);
  }
}

function closeModal(id) {
  document.getElementById(id).classList.add("hidden");
  if (id === "modal-scan" && api() && api().clear_scan_cache) {
    api().clear_scan_cache();
  }
}

function setCatalogTarget(blockId) {
  ASSIGN_CODE_TARGET_BLOCK = blockId || "";
}
