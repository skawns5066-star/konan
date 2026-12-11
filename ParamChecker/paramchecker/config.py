"""data\\config.json 읽기/쓰기, 기본값, 형식 변환(마이그레이션), 관리자 비밀번호."""
import copy
import hashlib
import hmac
import json
import os
import secrets

from . import paths

DATA_VERSION = 2
INITIAL_PASSWORD = "7777"

DEFAULT_RESTART_KEYS = [103, 104, 105, 106, 107, 108, 500, 501, 502, 503, 504, 505, 506, 507, 508,
                        600, 601, 602, 603, 604, 605, 606, 607, 608, 609, 610, 701, 702, 703, 900, 901, 902]


def _ip_map():
    out = []
    for line, (a, b, c) in ((1, (11, 12, 13)), (2, (16, 17, 18)), (3, (21, 22, 23))):
        out.append({"ip": "192.168.0.%d" % a, "line": line, "side": "TOP", "index": 1})
        out.append({"ip": "192.168.0.%d" % b, "line": line, "side": "TOP", "index": 2})
        out.append({"ip": "192.168.0.%d" % c, "line": line, "side": "BOTTOM", "index": 0})
    return out


DEFAULTS = {
    "data_version": DATA_VERSION,
    "_comment": "inspect_root: 검사 파라미터 루트, update_dir: 업데이트 공유 폴더(그 안의 update_subdir 사용), "
                "ip_map: IP별 호기/TOP·BOTTOM, restart_param_keys: 바뀌면 검사 프로그램 재시작이 필요한 ParamKey",
    "inspect_root": r"D:\PxInventory\INSPECT_SPEC",
    "update_dir": r"\\192.168.0.5\Pixel\konan",
    "update_subdir": "ParamChecker",
    "backup_dir": "",
    "ip_map": _ip_map(),
    "restart_param_keys": DEFAULT_RESTART_KEYS,
    "language": "ko",
    "font_size": 14,
    "result_font_size": 15,
    "last_model": "",
    "selected_sample": "",
    "manual_side": "",
    "password": None,
}


def _pw_hash(pw, salt):
    return hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), salt, 100_000).hex()


def set_password(cfg, pw):
    salt = secrets.token_bytes(16)
    cfg["password"] = {"salt": salt.hex(), "hash": _pw_hash(pw, salt)}


def verify_password(cfg, pw):
    rec = cfg.get("password")
    if not rec:
        return hmac.compare_digest(pw or "", INITIAL_PASSWORD)
    try:
        return hmac.compare_digest(_pw_hash(pw or "", bytes.fromhex(rec["salt"])), rec["hash"])
    except (KeyError, ValueError, TypeError):
        return False


def migrate(cfg):
    """옛 형식의 config 를 현재 형식으로. 새 버전에서 형식이 바뀌면 여기에 단계를 추가한다."""
    v = int(cfg.get("data_version", 1) or 1)
    if v < 2:
        # v1: ip_map 이 {"192.168.0.11": "TOP"} 형태였다고 가정 -> 목록 형태로
        im = cfg.get("ip_map")
        if isinstance(im, dict):
            cfg["ip_map"] = [{"ip": ip, "line": 0, "side": str(side).upper(), "index": 0}
                             for ip, side in im.items()]
        v = 2
    cfg["data_version"] = v
    return cfg


def load():
    p = paths.config_path()
    cfg = copy.deepcopy(DEFAULTS)
    loaded = {}
    if os.path.isfile(p):
        try:
            with open(p, "r", encoding="utf-8-sig") as f:
                loaded = json.load(f)
        except (OSError, ValueError):
            loaded = {}
    if loaded:
        loaded = migrate(loaded)
        cfg.update(loaded)
    cfg["data_version"] = DATA_VERSION
    if not loaded:
        save(cfg)
    return cfg


def save(cfg):
    p = paths.config_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, p)


def backup_root(cfg):
    return cfg.get("backup_dir") or paths.backup_root()


def share_root(cfg):
    """업데이트 공유 폴더 안의 프로그램 전용 폴더 (예: \\\\192.168.0.5\\Pixel\\konan\\ParamChecker)."""
    base = (cfg.get("update_dir") or "").strip()
    if not base:
        return ""
    sub = (cfg.get("update_subdir") or "").strip()
    return os.path.join(base, sub) if sub else base
