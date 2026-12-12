"""여러 PC 설정 동기화 + 자체 업데이트 (GUI 비의존, 표준 라이브러리만 사용).

site.json (프로그램 폴더, 13대가 같은 파일):
    {"shared_dir":  "\\\\192.168.0.11\\PxInventory\\LightGV_shared",    # 설정 동기화/로그 모음 폴더 (모든 PC 쓰기 가능)
     "release_dir": "\\\\192.168.0.11\\PxInventory\\LightGV_release"}   # 배포본(업데이트) 폴더 (모든 PC 읽기 가능)

1) 설정 동기화
   공유 폴더의 shared_config.json 에 '키 -> {n: 순번, v: 값(None=삭제), by: PC}' 지도를 둔다.
   PC 는 자기 설정에서 바뀐 키만 올리고(올리는 순간 공유본의 가장 큰 순번 + 1), 공유본 전체를 받아 적용한다.
   순번은 공유본 하나에서 매기므로 PC 시계가 서로 달라도 '나중에 올린 것' 이 정확히 이긴다.
   그래서 공유 폴더가 꺼져 있을 때 고친 내용도 다음 연결 때 합쳐지고, 두 PC 가 다른 항목을 동시에 고쳐도 서로 지우지 않는다.
   동기화 대상: 항목 목록(+ 창에서 만든 규격 포함), 목표 GV 수정값, 비밀번호, 기본 목표 GV, 반응 지수 덮어쓰기.
   PC 별로 다른 것(언어, 글자 크기, 파일 경로 기억, 시도 횟수, 마지막 모델명)은 동기화하지 않는다.

2) 자체 업데이트
   release_dir/version.json = {"version": "...", "files": {파일명: sha256}, "notes": "..."} (publish_update.py 가 만든다).
   더 새 버전이면 파일을 임시 폴더로 받아 해시를 확인한 뒤에만 교체하고(중간 실패 시 이전 파일로 복구), 이전 파일은 _backup_<버전> 에 남긴다.
   .bat 파일은 실행 중 교체하면 cmd 가 깨지므로 업데이트 대상에서 뺀다.
"""
import hashlib
import json
import os
import re
import shutil
import socket
import time
from datetime import datetime
from pathlib import Path

VERSION = "2026.12.8-13"
APP_DIR = Path(__file__).resolve().parent
SHARED_FILE = "shared_config.json"
LOCK_FILE = "shared_config.lock"
LOCK_STALE_S = 15
UPDATE_EXIT_CODE = 3        # LightGV.bat 이 이 종료 코드를 받으면 프로그램을 다시 실행한다
# 13대가 같이 쓰는 단일 값: 관리자 비밀번호(GV·파라미터 체크 공통), 기본 목표 GV, 반응 지수, 창 크기
SHARED_KEYS = ("password", "default_target", "exponents", "window")
SAFE_NAME = re.compile(r"^[\w가-힣.\-]+\.(py|json|md|txt)$")


# ---------------------------------------------------------------- site.json / 연결 확인
def load_site(app_dir=APP_DIR):
    try:
        return json.loads((Path(app_dir) / "site.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_reach_cache = {}


def reachable(path, timeout=1.5, cache_s=60):
    """폴더에 접근 가능한지. 꺼진 PC 의 UNC 경로를 그냥 열면 윈도우가 20초 이상 멈추므로 먼저 445 포트를 짧게 확인한다."""
    if not path:
        return False
    now = time.time()
    hit = _reach_cache.get(path)
    if hit and now - hit[1] < cache_s:
        return hit[0]
    ok = True
    m = re.match(r"^[\\/]{2}([^\\/]+)", path)
    if m:
        try:
            socket.create_connection((m.group(1), 445), timeout=timeout).close()
        except OSError:
            ok = False
    ok = ok and os.path.isdir(path)
    _reach_cache[path] = (ok, now)
    return ok


def _now():
    return datetime.now().isoformat(timespec="seconds")


# ---------------------------------------------------------------- 1) 설정 동기화
def flatten(cfg):
    """동기화 대상 설정을 '키 -> 값' 으로 편다. 항목은 목록 순서(order)를 값에 같이 넣는다."""
    flat = {}
    for kind, items in cfg.get("item_list", {}).items():
        for i, it in enumerate(items):
            flat[f"item|{kind}|{it['name']}"] = dict(it, order=i)
    for k, v in cfg.get("targets", {}).items():
        flat[f"target|{k}"] = v
    for k in SHARED_KEYS:
        if cfg.get(k) not in (None, {}):
            flat[k] = cfg[k]
    return flat


def unflatten(flat, cfg):
    """합쳐진 '키 -> 값'(삭제된 키 없음)을 설정에 되돌려 넣는다."""
    items = {}
    for k, v in flat.items():
        if k.startswith("item|"):
            _, kind, _name = k.split("|", 2)
            items.setdefault(kind, []).append(v)
    for kind in set(items) | set(cfg.get("item_list", {})):
        lst = sorted(items.get(kind, []), key=lambda it: (it.get("order", 0), it["name"]))
        cfg.setdefault("item_list", {})[kind] = [{k: v for k, v in it.items() if k != "order"} for it in lst]
    cfg["targets"] = {k[len("target|"):]: v for k, v in flat.items() if k.startswith("target|")}
    for k in SHARED_KEYS:
        if k in flat:
            cfg[k] = flat[k]
        else:
            cfg.pop(k, None)


def _seq(rec):
    """기록의 순번. 예전 형식(시각만 있는 기록)은 0 으로 본다."""
    try:
        return int(rec.get("n", 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def record_changes(cfg, host=None, now=None):
    """마지막 동기화 이후 이 PC 에서 바뀐 키를 '올릴 것(pending)' 에 적어 둔다. 바뀐 키 수를 반환.

    시각은 적지 않는다: PC 마다 시계가 달라서, 시계가 늦은 PC 에서 바꾼 값이 '옛날 것' 으로 판정돼 지고
    되돌아가는 문제가 있었다. 순서는 공유 폴더에 올리는 순간 공유본의 순번(n)으로 정한다 (sync 참고).
    """
    st = cfg.setdefault("sync", {})
    pending, base = st.setdefault("pending", {}), st.get("base", {})
    flat, n = flatten(cfg), 0
    for k in set(flat) | set(base) | set(pending):
        if flat.get(k) != base.get(k):
            pending[k] = flat.get(k)        # None = 이 PC 에서 지움
            n += 1
        elif k in pending:
            pending.pop(k)                  # 바꿨다가 원래대로 되돌림
    return n


def _apply(cfg, mp):
    unflatten({k: r["v"] for k, r in mp.items() if r.get("v") is not None}, cfg)
    st = cfg.setdefault("sync", {})
    st.pop("map", None)                     # 예전 형식의 자리 (이제 공유본이 기준)
    st["pending"] = {}
    st["seen"] = max((_seq(r) for r in mp.values()), default=0)
    st["base"] = flatten(cfg)


def _read_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write_json_atomic(path, data):
    tmp = Path(f"{path}.tmp-{socket.gethostname()}")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def _lock(d, tries=15, name=LOCK_FILE, stale_s=LOCK_STALE_S):
    """공유 폴더에 잠금 파일을 만든다 (한 번에 한 PC 만 공유 파일을 고치게). 실패하면 None."""
    p = Path(d) / name
    for _ in range(tries):
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, socket.gethostname().encode())
            os.close(fd)
            return p
        except FileExistsError:
            try:
                if time.time() - p.stat().st_mtime > stale_s:      # 쓰다 꺼진 PC 가 남긴 잠금
                    p.unlink()
                    continue
            except OSError:
                pass
            time.sleep(0.2)
    return None


def sync(cfg, shared_dir, host=None, log_file=None, now=None):
    """설정을 공유 폴더와 합친다. 반환: 'ok' | 'offline'(이 PC 설정으로 계속) | 'busy'(다음에 다시) | 'off'(공유 폴더 없음).

    공유 폴더의 shared_config.json = {"map": {키: {"n": 순번, "v": 값(None=삭제), "by": PC, "t": 기록 시각(참고용)}}}
      1) 이 PC 에서 바뀐 키를 pending 에 적는다 (record_changes)
      2) 잠금 -> 공유본 읽기 -> 공유본의 가장 큰 순번 + 1 을 이 PC 의 바뀐 키들에 붙여 공유본에 쓴다
         => 나중에 '올린' 것이 이긴다. PC 시계와 상관없이 모든 PC 가 같은 순서를 본다.
      3) 공유본 전체를 이 PC 설정에 적용 (다른 PC 가 바꾼 것 받기)
    처음 동기화하는 PC 는 공유본을 먼저 받아들이고(다른 PC 에서 지운 항목을 되살리지 않도록), 공유본에 없는 키만 올린다.
    공유 폴더가 안 되면 pending 이 남아 있다가 다음 연결 때 올라간다.
    """
    if not shared_dir:
        return "off"
    host = host or socket.gethostname()
    st = cfg.setdefault("sync", {})
    first = "base" not in st
    if not first:
        record_changes(cfg, host, now)
    if not reachable(shared_dir):
        return "offline"
    lock = _lock(shared_dir)
    if not lock:
        return "busy"
    try:
        path = Path(shared_dir) / SHARED_FILE
        remote = _read_json(path).get("map", {})
        merged = dict(remote)
        if first:
            pending = {k: v for k, v in flatten(cfg).items() if k not in remote}
        else:
            pending = dict(st.get("pending", {}))
        top = max((_seq(r) for r in remote.values()), default=0)
        stamp = now or _now()
        for k, v in pending.items():
            merged[k] = {"n": top + 1, "v": v, "by": host, "t": stamp}
        if merged != remote:
            _write_json_atomic(path, {"map": merged, "updated": _now(), "by": host})
    except (OSError, ValueError):
        return "offline"
    finally:
        try:
            lock.unlink()
        except OSError:
            pass
    _apply(cfg, merged)
    if log_file:
        mirror_log(log_file, shared_dir, host)
    return "ok"


def reset_key(shared_dir, key, host=None):
    """(관리자) 공유 설정의 키 하나를 '지금 삭제됨'으로 기록 -> 13대가 다음 동기화 때 지운다."""
    lock = _lock(shared_dir)
    if not lock:
        raise OSError("공유 설정이 사용 중입니다. 잠시 후 다시 실행하세요.")
    try:
        path = Path(shared_dir) / SHARED_FILE
        data = _read_json(path)
        mp = data.setdefault("map", {})
        top = max((_seq(r) for r in mp.values()), default=0)
        mp[key] = {"n": top + 1, "v": None, "by": host or socket.gethostname(), "t": _now()}
        _write_json_atomic(path, data)
    finally:
        lock.unlink()


def mirror_log(log_file, shared_dir, host):
    """이 PC 의 튜닝 로그를 공유 폴더 logs/tuning_log_<PC>.csv 로 복사 (analyze_log.py 로 13대 로그를 한 번에 분석)."""
    try:
        src = Path(log_file)
        if not src.is_file():
            return
        dst = Path(shared_dir) / "logs" / f"tuning_log_{host}.csv"
        dst.parent.mkdir(exist_ok=True)
        if not dst.exists() or dst.stat().st_size != src.stat().st_size:
            shutil.copy2(src, dst)
    except OSError:
        pass


# ---------------------------------------------------------------- 2) 자체 업데이트
def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v)))


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def check_update(release_dir, local_version):
    """배포 폴더에 더 새 버전이 있으면 version.json 내용(dict), 없거나 연결 안 되면 None."""
    if not release_dir or not reachable(release_dir):
        return None
    try:
        info = json.loads((Path(release_dir) / "version.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if version_tuple(info.get("version", "")) > version_tuple(local_version) and info.get("files"):
        return info
    return None


def apply_update(release_dir, info, app_dir=APP_DIR, old_version="old"):
    """파일을 받아 해시 확인 후 교체. 성공하면 바뀐 파일 수, 실패하면 예외(이전 파일 그대로 / 복구됨)."""
    app_dir, rel = Path(app_dir), Path(release_dir)
    names = [n for n in info["files"] if SAFE_NAME.match(n) and not n.lower().endswith(".bat")]
    stage = app_dir / "_update_tmp"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir()
    try:
        for n in names:                                  # 1) 전부 받아서 확인 (배포 중 덮어쓰기와 겹치면 해시가 달라 중단)
            shutil.copy2(rel / n, stage / n)
            if sha256(stage / n) != info["files"][n]:
                raise ValueError(f"hash mismatch: {n}")
        backup = app_dir / f"_backup_{old_version}"
        backup.mkdir(exist_ok=True)
        done = []
        try:
            for n in names:                              # 2) 교체 (이전 파일은 백업)
                if (app_dir / n).exists():
                    shutil.copy2(app_dir / n, backup / n)
                os.replace(stage / n, app_dir / n)
                done.append(n)
        except OSError:
            for n in done:                               # 중간 실패: 이미 바꾼 파일을 되돌린다
                if (backup / n).exists():
                    shutil.copy2(backup / n, app_dir / n)
                else:
                    (app_dir / n).unlink(missing_ok=True)
            raise
        return len(names)
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def publish(release_dir, version, files, app_dir=APP_DIR, notes=""):
    """(관리자) 프로그램 파일을 배포 폴더로 올린다. 파일을 먼저 복사하고 version.json 을 마지막에 써서,
    다른 PC 가 반쯤 올라간 배포본을 받지 않게 한다. 같은/낮은 버전은 거부."""
    rel = Path(release_dir)
    rel.mkdir(parents=True, exist_ok=True)
    cur = _read_json(rel / "version.json").get("version", "")
    if cur and version_tuple(version) <= version_tuple(cur):
        raise ValueError(f"배포 폴더 버전({cur})보다 높아야 합니다: {version}")
    hashes = {}
    for n in files:
        shutil.copy2(Path(app_dir) / n, rel / n)
        hashes[n] = sha256(rel / n)
    _write_json_atomic(rel / "version.json", {"version": version, "files": hashes, "notes": notes, "published": _now()})
    return hashes


# 배포/업데이트 대상 프로그램 파일 (새 모듈을 추가하면 여기에도 넣는다)
# site.json 은 잘못 배포되면 13대가 배포 폴더를 잃어 다시는 업데이트를 못 받으므로 자동 업데이트에서 뺀다 (설치 때만 복사)
PROGRAM_FILES = ["light_gv_tool.py", "light_spec_core.py", "i18n.py", "lgv_sync.py", "presets.json",
                 "analyze_log.py", "publish_update.py", "reset_password.py", "사용설명서.md"]
INSTALL_FILES = ["site.json", "LightGV.bat", "실행.bat", "설치.bat", "업데이트배포.bat"]        # 처음 설치 때만 복사 (업데이트 대상 아님)

