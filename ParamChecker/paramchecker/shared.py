"""13대 PC 가 공유하는 설정: 관리자 비밀번호(초기 7777), 창 크기, GV 항목 목록·목표 GV 등.

저장 위치는 GV 설정 파일(gv.core.config_path) 하나이고, 공유 폴더
(업데이트 폴더\\shared, 예: \\\\192.168.0.5\\Pixel\\konan\\ParamChecker\\shared) 와 키별 '최신 수정 우선' 으로 합친다
(gv.sync). 공유 폴더가 안 되면 이 PC 값으로 계속 동작하고, 연결되면 자동으로 합쳐진다.
"""
import hashlib
import hmac
import os
from datetime import datetime

from . import config
from .gv import core as gvcore
from .gv import sync as gvsync

INITIAL_PASSWORD = "7777"
MIGRATION_FLAG = "paramchecker_merged"     # 옛 LightGV(비밀번호 1234, 192.168.0.11 공유) 에서 넘어올 때 한 번만


class Shared:
    def __init__(self, pc_cfg):
        self.pc_cfg = pc_cfg
        self.cfg = gvcore.load_config()
        self.state = "off"
        self.synced_at = None
        if not self.cfg.get(MIGRATION_FLAG):
            # 옛 비밀번호(1234 등)와 옛 공유 폴더의 동기화 기록은 버린다: 새 공유 폴더 기준으로 처음부터 합친다
            self.cfg.pop("password", None)
            self.cfg.pop("sync", None)
            self.cfg[MIGRATION_FLAG] = True
            self.save()

    def shared_dir(self):
        root = config.share_root(self.pc_cfg)
        return os.path.join(root, "shared") if root else ""

    def save(self):
        gvcore.save_config(self.cfg)

    def sync(self):
        """공유 폴더와 합치기. 'ok' | 'offline' | 'busy' | 'off'"""
        d = self.shared_dir()
        try:
            if d and not os.path.isdir(d) and gvsync.reachable((self.pc_cfg.get("update_dir") or "").strip()):
                os.makedirs(d, exist_ok=True)      # 처음 쓰는 공유 폴더: shared 폴더를 만든다
                gvsync._reach_cache.pop(d, None)
        except OSError:
            pass
        try:
            st = gvsync.sync(self.cfg, d, log_file=gvcore.log_path())
        except Exception:     # noqa: BLE001 - 동기화 때문에 프로그램이 멈추면 안 된다
            st = "offline"
        if st != "off":
            self.save()
        self.state = st
        if st == "ok":
            self.synced_at = datetime.now()
        return st

    def save_and_sync(self):
        self.save()
        return self.sync()

    # ---------------------------------------------------------------- 비밀번호
    @staticmethod
    def _hash(pw, salt):
        return hashlib.pbkdf2_hmac("sha256", (pw or "").encode("utf-8"), salt, 100_000).hex()

    def verify_password(self, pw):
        rec = self.cfg.get("password")
        if not rec:
            return hmac.compare_digest((pw or "").encode("utf-8"), INITIAL_PASSWORD.encode("utf-8"))
        try:
            return hmac.compare_digest(self._hash(pw, bytes.fromhex(rec["salt"])), rec["hash"])
        except (KeyError, ValueError, TypeError):
            return False

    def set_password(self, pw):
        salt = os.urandom(16)
        self.cfg["password"] = {"salt": salt.hex(), "hash": self._hash(pw, salt)}
        return self.save_and_sync()

    def reset_password(self):
        """비밀번호를 잊었을 때: 13대 모두 초기 비밀번호(7777)로 (다음 동기화 때 반영)."""
        self.cfg.pop("password", None)
        return self.save_and_sync()

    # ---------------------------------------------------------------- 창 크기 (13대 공통)
    def window(self):
        w = self.cfg.get("window") or {}
        return {"w": int(w.get("w", 0) or 0), "h": int(w.get("h", 0) or 0), "locked": bool(w.get("locked", False))}

    def set_window(self, w, h, locked):
        self.cfg["window"] = {"w": int(w), "h": int(h), "locked": bool(locked)}
        return self.save_and_sync()


_current = None


def set_current(s):
    global _current
    _current = s


def current():
    """실행 중인 프로그램의 공유 설정 (없으면 None: 테스트 등)."""
    return _current


def verify_password(pc_cfg, pw):
    """화면 어디서든 쓰는 관리자 비밀번호 확인: 공유(13대 공통) 비밀번호, 없으면 PC 설정."""
    s = current()
    return s.verify_password(pw) if s is not None else config.verify_password(pc_cfg, pw)
