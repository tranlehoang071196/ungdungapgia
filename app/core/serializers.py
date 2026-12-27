"""
Serializers for .apgia project files with 100% backward compatibility.
"""
import gzip
import json
import os
import tempfile
import time
import uuid
import zlib
from typing import Dict, Any, Union
from pathlib import Path
from core.models import ProjectData, Household
from core.calculator import finite_number


def atomic_replace_with_retry(src: Union[str, Path], dst: Union[str, Path], attempts: int = 5) -> None:
    """Replace dst with src, retrying briefly on transient Windows file locks (Defender/Indexer/OneDrive)."""
    delay = 0.03
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt + 1 >= attempts:
                raise
            time.sleep(delay)
            delay = min(0.2, delay * 2)


def _text_field(data: Dict[str, Any], key: str, default: str) -> str:
    value = data.get(key, default)
    if value is None:
        return default
    if isinstance(value, (dict, list, tuple, set)):
        raise ValueError(f"Trường {key} phải là văn bản")
    return str(value)


def _text_list(data: Dict[str, Any], key: str) -> list:
    value = data.get(key, [])
    if value is None:
        return []
    if not isinstance(value, list):
        raise ValueError(f"Trường {key} phải là danh sách")
    if any(isinstance(item, (dict, list, tuple, set)) for item in value):
        raise ValueError(f"Danh sách {key} chứa phần tử không hợp lệ")
    return ["" if item is None else str(item) for item in value]

def project_to_dict(proj: ProjectData) -> Dict[str, Any]:
    return {
        "ten_du_an": proj.ten_du_an,
        "co_quan_cap_tren": proj.co_quan_cap_tren,
        "don_vi_lap": proj.don_vi_lap,
        "so_bbag_template": proj.so_bbag_template,
        "so_bbkd_template": proj.so_bbkd_template,
        "council_name": proj.council_name,
        "he_so_nha_mac_dinh": proj.he_so_nha_mac_dinh,
        "footer_mode": proj.footer_mode,
        "pricing_mode": proj.pricing_mode,
        "can_cu_phap_ly": proj.can_cu_phap_ly,
        "members": proj.members,
        "lanh_dao_phong": proj.lanh_dao_phong,
        "giam_doc": proj.giam_doc,
        "active_household_id": proj.active_household_id,
        "households": [hh.to_dict() for hh in proj.households],
        "qc_dismissed_keys": list(proj.qc_dismissed_keys),
    }

def project_from_dict(data: Dict[str, Any]) -> ProjectData:
    if not isinstance(data, dict):
        raise ValueError("Tệp hồ sơ phải chứa một object JSON")
    default_house_coefficient = finite_number(data.get("he_so_nha_mac_dinh", 1.1), "Hệ số mặc định nhà")
    if default_house_coefficient <= 0:
        raise ValueError("Hệ số mặc định nhà phải lớn hơn 0")
    raw_households = data.get("households", [])
    if not isinstance(raw_households, list):
        raise ValueError("Danh sách hộ trong hồ sơ không hợp lệ")
    hhs = [Household.from_dict(h, default_house_coefficient) for h in raw_households]
    seen_ids = set()
    for hh in hhs:
        hh.renumber_section_iii()
        if not hh.id or hh.id in seen_ids:
            hh.id = f"hh_{uuid.uuid4().hex}"
        seen_ids.add(hh.id)
    active_id = _text_field(data, "active_household_id", "")
    if active_id not in seen_ids and hhs:
        active_id = hhs[0].id
    mode = data.get("pricing_mode", 1)
    if mode is None:
        mode = 1
    if mode not in (1, 2):
        raise ValueError("Chế độ áp giá không hợp lệ")
    project = ProjectData(
        ten_du_an=_text_field(data, "ten_du_an", "Dự án Bồi thường, hỗ trợ & TĐC trên địa bàn tỉnh Hà Tĩnh"),
        co_quan_cap_tren=_text_field(data, "co_quan_cap_tren", "UBND TỈNH HÀ TĨNH"),
        don_vi_lap=_text_field(data, "don_vi_lap", "TRUNG TÂM PHÁT TRIỂN QUỸ ĐẤT TỈNH"),
        so_bbag_template=_text_field(data, "so_bbag_template", ".../BBAG-HHT"),
        so_bbkd_template=_text_field(data, "so_bbkd_template", ".../BBKĐ-HHT ngày .../..."),
        council_name=_text_field(data, "council_name", "Trung tâm Phát triển quỹ đất tỉnh"),
        he_so_nha_mac_dinh=default_house_coefficient,
        footer_mode=_text_field(data, "footer_mode", "signatures"),
        pricing_mode=mode,
        can_cu_phap_ly=_text_list(data, "can_cu_phap_ly"),
        members=_text_list(data, "members"),
        lanh_dao_phong=_text_field(data, "lanh_dao_phong", "Nguyễn Chí Công"),
        giam_doc=_text_field(data, "giam_doc", "Thân Viết Văn"),
        active_household_id=active_id,
        households=hhs,
        qc_dismissed_keys=_text_list(data, "qc_dismissed_keys"),
    )
    project.sync_pricing_mode()
    return project

def load_project_from_file(file_path: Union[str, Path]) -> ProjectData:
    """Load a .gpmb (gzip) or legacy .apgia/.json project file and validate numeric values."""
    def reject_constant(value):
        raise ValueError(f"Hồ sơ chứa giá trị số không hợp lệ: {value}")

    raw_bytes = Path(file_path).read_bytes()
    try:
        if raw_bytes[:2] == b"\x1f\x8b":
            text = gzip.decompress(raw_bytes).decode("utf-8-sig")
        else:
            text = raw_bytes.decode("utf-8-sig")
    except (gzip.BadGzipFile, zlib.error, UnicodeDecodeError, EOFError) as exc:
        raise ValueError(f"Tệp hồ sơ bị hỏng hoặc không đúng định dạng UTF-8/Gzip: {exc}") from exc
    data = json.loads(
        text,
        parse_constant=reject_constant,
        parse_float=lambda value: finite_number(value, "Số trong hồ sơ"),
    )
    return project_from_dict(data)

def save_project_dict_to_file(
    data: Dict[str, Any],
    file_path: Union[str, Path],
    atomic: bool = True,
    compress: bool = True,
) -> None:
    """Serialize an already-built project dict as gzip-compressed compact JSON (.gpmb)."""
    p = Path(file_path)
    use_gzip = compress and p.suffix.lower() != ".json"
    if use_gzip:
        payload = gzip.compress(
            json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8"),
            compresslevel=6,
        )
    else:
        payload = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8")

    if atomic:
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(dir=p.parent, prefix=f".{p.name}-", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(payload)
                f.flush()
                os.fsync(f.fileno())
            atomic_replace_with_retry(temp_name, p)
        finally:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
    else:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(payload)


def save_project_to_file(
    proj: ProjectData,
    file_path: Union[str, Path],
    atomic: bool = True,
    compress: bool = True,
) -> None:
    """Serialize a project as gzip-compressed compact JSON (.gpmb) using atomic writes."""
    save_project_dict_to_file(project_to_dict(proj), file_path, atomic=atomic, compress=compress)
