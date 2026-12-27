"""
Silent background auto-updater (Antigravity / VS Code style) using GitHub Releases.

Flow:
1. After app startup, checks `LATEST_MANIFEST_URL` (`latest.json` attached to the latest GitHub Release).
2. If offline or already up to date, stays silent.
3. If a newer SemVer release exists, downloads the matching package (Inno Setup `.exe` or Portable `.zip`)
   to `%LOCALAPPDATA%\\ApGia\\updates\\v<ver>\\` via a `.part` temp file, verifies SHA-256, and notifies the UI.
4. Only when the user clicks "Restart to update" does it flush state, record `pending_reopen_file`,
   launch the silent updater (Inno Setup `/VERYSILENT` or detached Portable swap script), and exit.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

import requests

from persistence.paths import get_application_dir, get_user_data_dir
from version import APP_VERSION, LATEST_MANIFEST_URL, RELEASES_PAGE_URL

logger = logging.getLogger(__name__)


def parse_semver(version_str: str) -> Tuple[int, ...]:
    """Parse version strings like 'v2.1.0', '2.0.26.0', or '1.0.0-beta' into numeric tuples."""
    cleaned = str(version_str or "").strip().lstrip("vV")
    nums = [int(p) for p in re.findall(r"\d+", cleaned.split("-")[0])]
    return tuple(nums) if nums else (0, 0, 0)


def is_newer_version(remote_version: str, local_version: str = APP_VERSION) -> bool:
    """Return True if remote_version is strictly greater than local_version."""
    r = list(parse_semver(remote_version))
    loc = list(parse_semver(local_version))
    max_len = max(len(r), len(loc))
    r.extend([0] * (max_len - len(r)))
    loc.extend([0] * (max_len - len(loc)))
    return tuple(r) > tuple(loc)


def detect_install_mode(app_dir: Optional[Path] = None, is_frozen: Optional[bool] = None) -> str:
    """Return 'source', 'installed' (Inno Setup), or 'portable'."""
    frozen = bool(getattr(sys, "frozen", False)) if is_frozen is None else is_frozen
    if not frozen:
        return "source"
    root = Path(app_dir) if app_dir is not None else get_application_dir()
    if (root / "unins000.exe").exists():
        return "installed"
    return "portable"


def compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with Path(file_path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


@dataclass
class UpdateState:
    status: str = "idle"  # idle | checking | downloading | ready | up_to_date | error
    current_version: str = APP_VERSION
    latest_version: str = ""
    release_notes: str = ""
    release_url: str = RELEASES_PAGE_URL
    install_mode: str = "source"
    downloaded_path: str = ""
    progress_pct: int = 0
    error: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "current_version": self.current_version,
            "latest_version": self.latest_version,
            "release_notes": self.release_notes,
            "release_url": self.release_url,
            "install_mode": self.install_mode,
            "downloaded_path": self.downloaded_path,
            "progress_pct": self.progress_pct,
            "error": self.error,
        }


class UpdateManager:
    """Thread-safe background update checker, downloader, and restarter."""

    def __init__(
        self,
        manifest_url: str = LATEST_MANIFEST_URL,
        current_version: str = APP_VERSION,
        updates_dir: Optional[Path] = None,
        app_dir: Optional[Path] = None,
        is_frozen: Optional[bool] = None,
        session: Optional[requests.Session] = None,
        on_status_change: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.manifest_url = manifest_url
        self.current_version = current_version
        self.updates_dir = Path(updates_dir) if updates_dir is not None else (get_user_data_dir() / "updates")
        self.app_dir = Path(app_dir) if app_dir is not None else get_application_dir()
        self.install_mode = detect_install_mode(self.app_dir, is_frozen=is_frozen)
        self._session = session
        self._on_status_change = on_status_change
        self._lock = threading.RLock()
        self._busy = False
        self._timer: Optional[threading.Timer] = None
        self._state = UpdateState(
            current_version=current_version,
            install_mode=self.install_mode,
        )

    def get_status(self) -> Dict[str, Any]:
        with self._lock:
            return self._state.to_dict()

    def _emit_status(self, **kwargs: Any) -> Dict[str, Any]:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._state, k, v)
            payload = self._state.to_dict()
        if self._on_status_change is not None:
            try:
                self._on_status_change(payload)
            except Exception:
                logger.debug("Update status callback failed", exc_info=True)
        return payload

    def schedule_background_check(self, delay_sec: float = 5.0) -> None:
        """Schedule a silent background check after startup."""
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
            timer = threading.Timer(delay_sec, self._run_silent_check)
            timer.daemon = True
            self._timer = timer
            timer.start()

    def stop(self) -> None:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None

    def _run_silent_check(self) -> None:
        self.check_and_download(silent=True)

    def _get_http(self) -> Tuple[requests.Session, bool]:
        if self._session is not None:
            return self._session, False
        sess = requests.Session()
        sess.headers.update({"User-Agent": f"ApGiaHaTinh/{self.current_version}"})
        return sess, True

    def check_and_download(self, silent: bool = True) -> Dict[str, Any]:
        """Check manifest and auto-download verified package in background."""
        with self._lock:
            if self._busy:
                return self._state.to_dict()
            self._busy = True

        sess, close_sess = self._get_http()
        try:
            self._emit_status(status="checking", error="", progress_pct=0)
            resp = sess.get(self.manifest_url, timeout=(5, 12), allow_redirects=True)
            if resp.status_code != 200:
                if silent:
                    return self._emit_status(status="idle", error="")
                return self._emit_status(
                    status="error",
                    error=f"Không kiểm tra được bản cập nhật (HTTP {resp.status_code}).",
                )
            manifest = resp.json()
            if not isinstance(manifest, dict):
                raise ValueError("Manifest cập nhật không hợp lệ.")

            remote_ver = str(manifest.get("version") or "").strip().lstrip("vV")
            notes = str(manifest.get("notes") or "").strip()
            rel_url = str(manifest.get("release_url") or RELEASES_PAGE_URL).strip()

            if not remote_ver or not is_newer_version(remote_ver, self.current_version):
                return self._emit_status(
                    status="up_to_date" if not silent else "idle",
                    latest_version=remote_ver or self.current_version,
                    release_notes=notes,
                    release_url=rel_url,
                    error="",
                )

            # Pick matching asset for installed vs portable
            want_portable = self.install_mode == "portable"
            if want_portable and manifest.get("portable_url"):
                asset_url = str(manifest["portable_url"]).strip()
                expected_sha = str(manifest.get("portable_sha256") or "").strip().lower()
                default_name = f"Ap_Gia_Portable_v{remote_ver}.zip"
            else:
                asset_url = str(manifest.get("setup_url") or manifest.get("portable_url") or "").strip()
                expected_sha = str(
                    manifest.get("setup_sha256") or manifest.get("portable_sha256") or ""
                ).strip().lower()
                default_name = f"Ap_Gia_Setup_v{remote_ver}.exe"

            if not asset_url:
                return self._emit_status(
                    status="error" if not silent else "idle",
                    latest_version=remote_ver,
                    release_notes=notes,
                    release_url=rel_url,
                    error="Thiếu liên kết tải bản cập nhật trong latest.json.",
                )

            if not re.fullmatch(r"[0-9a-f]{64}", expected_sha):
                return self._emit_status(
                    status="error" if not silent else "idle",
                    latest_version=remote_ver,
                    release_notes=notes,
                    release_url=rel_url,
                    error="Thiếu mã kiểm tra SHA-256 hợp lệ trong latest.json — hủy cập nhật để đảm bảo an toàn.",
                )

            ver_dir = self.updates_dir / f"v{remote_ver}"
            ver_dir.mkdir(parents=True, exist_ok=True)
            target_file = ver_dir / default_name

            # Reuse already-verified download if present
            if target_file.exists() and compute_file_sha256(target_file) == expected_sha:
                return self._emit_status(
                    status="ready",
                    latest_version=remote_ver,
                    release_notes=notes,
                    release_url=rel_url,
                    downloaded_path=str(target_file),
                    progress_pct=100,
                    error="",
                )

            self._emit_status(
                status="downloading",
                latest_version=remote_ver,
                release_notes=notes,
                release_url=rel_url,
                progress_pct=5,
                error="",
            )

            part_file = target_file.with_suffix(target_file.suffix + ".part")
            with sess.get(asset_url, stream=True, timeout=(8, 60), allow_redirects=True) as dl:
                if dl.status_code != 200:
                    raise RuntimeError(f"Tải bản cập nhật thất bại (HTTP {dl.status_code}).")
                total_bytes = int(dl.headers.get("content-length") or 0)
                downloaded = 0
                last_pct = 5
                hasher = hashlib.sha256()
                with part_file.open("wb") as out:
                    for chunk in dl.iter_content(chunk_size=256 * 1024):
                        if not chunk:
                            continue
                        out.write(chunk)
                        hasher.update(chunk)
                        downloaded += len(chunk)
                        if total_bytes > 0:
                            pct = min(99, max(5, int((downloaded / total_bytes) * 100)))
                            if pct >= last_pct + 10:
                                last_pct = pct
                                self._emit_status(progress_pct=pct)

            actual_sha = hasher.hexdigest().lower()
            if actual_sha != expected_sha:
                try:
                    part_file.unlink(missing_ok=True)
                except OSError:
                    pass
                raise ValueError("Mã kiểm tra SHA-256 không khớp — hủy bản cập nhật để đảm bảo an toàn.")

            os.replace(part_file, target_file)
            self._prune_old_updates(keep_version_dir=ver_dir)
            return self._emit_status(
                status="ready",
                latest_version=remote_ver,
                release_notes=notes,
                release_url=rel_url,
                downloaded_path=str(target_file),
                progress_pct=100,
                error="",
            )
        except Exception as exc:
            logger.info("Auto-update check/download skipped or failed: %s", exc)
            if silent:
                return self._emit_status(status="idle", error="", progress_pct=0)
            return self._emit_status(status="error", error=str(exc), progress_pct=0)
        finally:
            if close_sess:
                try:
                    sess.close()
                except Exception:
                    pass
            with self._lock:
                self._busy = False

    def _prune_old_updates(self, keep_version_dir: Path) -> None:
        try:
            if not self.updates_dir.exists():
                return
            for child in self.updates_dir.iterdir():
                if child.is_dir() and child.resolve() != keep_version_dir.resolve():
                    shutil.rmtree(child, ignore_errors=True)
        except OSError:
            pass

    def launch_downloaded_update(self, reopen_file: str = "") -> Dict[str, Any]:
        """Launch the verified installer/updater script so the caller can exit cleanly."""
        with self._lock:
            st = self._state
            pkg_path = Path(st.downloaded_path) if st.downloaded_path else None
            mode = st.install_mode

        if st.status != "ready" or pkg_path is None or not pkg_path.exists():
            return {"ok": False, "error": "Chưa có gói cập nhật sẵn sàng để cài đặt."}

        if mode == "source":
            return {
                "ok": False,
                "error": f"Đang chạy từ mã nguồn Python — gói v{st.latest_version} đã tải tại: {pkg_path}",
            }

        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "DETACHED_PROCESS", 0)

        if mode == "installed" or pkg_path.suffix.lower() == ".exe":
            cmd = [
                str(pkg_path),
                "/VERYSILENT",
                "/SUPPRESSMSGBOXES",
                "/NORESTART",
                "/SP-",
                "/CLOSEAPPLICATIONS",
                "/FORCECLOSEAPPLICATIONS",
            ]
            subprocess.Popen(cmd, creationflags=creationflags, close_fds=True)
            return {"ok": True, "mode": "installed", "version": st.latest_version}

        # Portable ZIP in-place swap via detached PowerShell script
        if pkg_path.suffix.lower() == ".zip":
            stage_dir = pkg_path.parent / "extracted"
            if stage_dir.exists():
                shutil.rmtree(stage_dir, ignore_errors=True)
            stage_root = stage_dir.resolve()
            with zipfile.ZipFile(pkg_path, "r") as zf:
                for member in zf.infolist():
                    dest_path = (stage_root / member.filename).resolve()
                    if not (dest_path == stage_root or stage_root in dest_path.parents):
                        raise ValueError(f"Gói cập nhật ZIP chứa đường dẫn không hợp lệ: {member.filename}")
                zf.extractall(stage_root)

            exe_name = "Ap_Gia_2026_HaTinh.exe"
            src_root = stage_dir
            if not (src_root / exe_name).exists():
                nested = next(stage_dir.rglob(exe_name), None)
                if nested is not None:
                    src_root = nested.parent

            script_path = pkg_path.parent / "apply_portable_update.ps1"
            def _ps_single_quote(s: str) -> str:
                return "'" + str(s).replace("'", "''") + "'"

            reopen_line = (
                f"$reopenFile = {_ps_single_quote(reopen_file)}\n"
                "if (Test-Path $exe) { Start-Process -FilePath $exe -ArgumentList @($reopenFile) }\n"
                if reopen_file
                else "if (Test-Path $exe) { Start-Process -FilePath $exe }\n"
            )
            backup_dir = pkg_path.parent / "rollback_backup"
            ps_script = (
                f"$pidToWait = {os.getpid()}\n"
                "try { Wait-Process -Id $pidToWait -Timeout 30 -ErrorAction SilentlyContinue } catch {}\n"
                "Start-Sleep -Milliseconds 600\n"
                f"$src = {_ps_single_quote(str(src_root))}\n"
                f"$dst = {_ps_single_quote(str(self.app_dir))}\n"
                f"$bak = {_ps_single_quote(str(backup_dir))}\n"
                "try {\n"
                "  if (Test-Path $bak) { Remove-Item -Path $bak -Recurse -Force -ErrorAction SilentlyContinue }\n"
                "  New-Item -ItemType Directory -Path $bak -Force | Out-Null\n"
                "  Copy-Item -Path (Join-Path $dst '*') -Destination $bak -Recurse -Force -ErrorAction SilentlyContinue\n"
                "  Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force -ErrorAction Stop\n"
                "} catch {\n"
                "  if (Test-Path $bak) { Copy-Item -Path (Join-Path $bak '*') -Destination $dst -Recurse -Force -ErrorAction SilentlyContinue }\n"
                "}\n"
                f"$exe = Join-Path $dst {_ps_single_quote(exe_name)}\n"
                f"{reopen_line}"
            )
            script_path.write_text(ps_script, encoding="utf-8-sig")
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-WindowStyle",
                    "Hidden",
                    "-File",
                    str(script_path),
                ],
                creationflags=creationflags,
                close_fds=True,
            )
            return {"ok": True, "mode": "portable", "version": st.latest_version}

        return {"ok": False, "error": f"Định dạng gói cập nhật không hỗ trợ: {pkg_path.name}"}
