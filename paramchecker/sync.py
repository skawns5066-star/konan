"""공유 폴더(\\\\192.168.0.5\\Pixel\\konan\\ParamChecker) 기반 업데이트 / 견본·매핑·언어 동기화.

공유 폴더 구성:
  app\\      ParamChecker.exe, Updater.exe, version.txt, CHANGELOG.md
  specs\\    정확한파라미터\\<견본>\\..., 과검완화\\<견본>\\...
  mapping\\  SpecTreeNode.xml, SpecParameter.xml
  lang\\     ko.json, zh-TW.json, vi.json

접속이 안 되면 조용히 넘어간다 (원인은 로그에 남김). 검사가 업데이트 때문에 막히면 안 된다.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime

from . import paths, samples
from .version import __version__, parse_version

STATE_FILE = "sync_state.json"
SYNC_FILES = (("mapping", "SpecTreeNode.xml"), ("mapping", "SpecParameter.xml"),
              ("mapping", "SpecTreeNodeList.xml"),
              ("lang", "ko.json"), ("lang", "zh-TW.json"), ("lang", "vi.json"))


class ShareError(Exception):
    pass


def describe_os_error(e):
    win = getattr(e, "winerror", None)
    reason = {5: "접근 거부(권한 없음)", 53: "네트워크 경로를 찾을 수 없음", 67: "네트워크 이름을 찾을 수 없음",
              64: "네트워크 이름을 더 이상 사용할 수 없음", 86: "네트워크 암호가 틀림",
              1326: "로그온 실패(사용자 이름/암호)", 1231: "네트워크에 연결할 수 없음",
              1219: "같은 서버에 다른 계정으로 이미 연결됨", 2: "파일 없음", 3: "경로 없음"}.get(win)
    return "%s [WinError %s] %s" % (reason or "접속 실패", win, e) if win else "접속 실패: %s" % e


def probe(share):
    """공유 폴더 접속 확인. 실패하면 ShareError(원인)."""
    if not share:
        raise ShareError("업데이트 폴더가 설정되지 않음")
    try:
        os.listdir(share)
    except OSError as e:
        raise ShareError(describe_os_error(e))
    return True


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 프로그램 업데이트
def read_version_file(path):
    with open(path, "r", encoding="utf-8-sig") as f:
        return f.read().strip().splitlines()[0].strip()


def app_update_available(share_app_dir, current=__version__):
    """새 버전이면 (버전 문자열, 변경 내용) 아니면 None."""
    vf = os.path.join(share_app_dir, "version.txt")
    exe = os.path.join(share_app_dir, "ParamChecker.exe")
    if not os.path.isfile(vf) or not os.path.isfile(exe):
        return None
    new = read_version_file(vf)
    if parse_version(new) <= parse_version(current):
        return None
    notes = ""
    cl = os.path.join(share_app_dir, "CHANGELOG.md")
    if os.path.isfile(cl):
        with open(cl, "r", encoding="utf-8-sig") as f:
            notes = changelog_since(f.read(), current)
    return new, notes


def changelog_since(text, current):
    """CHANGELOG.md 에서 current 보다 새 버전 단락만 ('## 1.2.0 ...' 형식의 제목 기준)."""
    out, keep = [], False
    for line in text.splitlines():
        m = re.match(r"^##\s*\[?v?(\d+(?:\.\d+)*)", line)
        if m:
            keep = parse_version(m.group(1)) > parse_version(current)
        if keep:
            out.append(line)
    return "\n".join(out).strip()


def stage_update(share_app_dir, app_dir):
    """새 exe 를 로컬(app_dir\\update_tmp)로 복사 (공유 폴더에서 바로 실행하지 않음). Updater.exe 도 갱신."""
    stage = os.path.join(app_dir, "update_tmp")
    if os.path.isdir(stage):
        shutil.rmtree(stage, ignore_errors=True)
    os.makedirs(stage, exist_ok=True)
    for fn in ("ParamChecker.exe", "version.txt", "CHANGELOG.md", "Updater.exe"):
        src = os.path.join(share_app_dir, fn)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(stage, fn))
            if fn.endswith(".exe") and _sha(src) != _sha(os.path.join(stage, fn)):
                raise ShareError("복사한 파일이 원본과 다릅니다: %s" % fn)
    new_updater = os.path.join(stage, "Updater.exe")
    if os.path.isfile(new_updater):
        try:     # 지금 실행 중이 아니므로 바로 바꿔도 된다
            shutil.copy2(new_updater, os.path.join(app_dir, "Updater.exe"))
        except OSError:
            pass
    return os.path.join(stage, "ParamChecker.exe")


def launch_updater(app_dir, new_exe, new_version):
    """Updater.exe 를 띄운다. 호출한 쪽은 바로 프로그램을 끝내야 한다."""
    updater = os.path.join(app_dir, "Updater.exe")
    target = os.path.join(app_dir, "ParamChecker.exe")
    if getattr(sys, "frozen", False):
        target = sys.executable
    if not os.path.isfile(updater):
        raise ShareError("Updater.exe 가 없습니다: %s" % updater)
    args = [updater, "--pid", str(os.getpid()), "--target", target, "--new", new_exe,
            "--backup", os.path.join(paths.backup_root(), "exe"), "--logs", paths.logs_dir(),
            "--old-version", __version__, "--new-version", new_version]
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(args, close_fds=True, creationflags=flags, cwd=app_dir)


# ---------------------------------------------------------------- 상태 파일
def load_state():
    p = os.path.join(paths.data_dir(), STATE_FILE)
    try:
        with open(p, "r", encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        st = {}
    st.setdefault("specs", {})
    st.setdefault("files", {})
    return st


def save_state(st):
    p = os.path.join(paths.data_dir(), STATE_FILE)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=2)


# ---------------------------------------------------------------- 견본/파일 동기화 계획
NEW, UPDATE, CONFLICT = "new", "update", "conflict"


class Change:
    def __init__(self, kind, what, rel, share_path, local_path, share_hash):
        self.kind = kind        # NEW | UPDATE | CONFLICT
        self.what = what        # "spec" | "file"
        self.rel = rel          # "정확한파라미터/기본 견본" 또는 "mapping/SpecParameter.xml"
        self.share_path = share_path
        self.local_path = local_path
        self.share_hash = share_hash
        self.use_share = kind != CONFLICT    # 충돌이면 사용자가 고른다


def _classify(local_hash, share_hash, last):
    if local_hash is None:
        return NEW
    if local_hash == share_hash:
        return None
    if last == local_hash:
        return UPDATE              # 이 PC 는 마지막 동기화 뒤 안 고쳤음 -> 공유본으로
    if last == share_hash:
        return None                # 이 PC 에서 고친 것이 더 새로움 -> 그대로
    return CONFLICT


def plan_sync(share, state=None):
    """공유 폴더와 이 PC 를 비교해 받아올 것 목록. 같은 것은 상태만 갱신."""
    state = state if state is not None else load_state()
    changes = []
    sdir = os.path.join(share, "specs")
    for cat in samples.CATEGORIES:
        for name in samples.list_samples(cat, sdir):
            sp = samples.sample_dir(cat, name, sdir)
            sh = samples.fingerprint(sp)
            if sh is None:
                continue
            lp = samples.sample_dir(cat, name)
            lh = samples.fingerprint(lp) if os.path.isdir(lp) else None
            rel = "%s/%s" % (cat, name)
            kind = _classify(lh, sh, state["specs"].get(rel))
            if lh == sh:
                state["specs"][rel] = sh
            if kind:
                changes.append(Change(kind, "spec", rel, sp, lp, sh))
    for sub, fn in SYNC_FILES:
        sp = os.path.join(share, sub, fn)
        if not os.path.isfile(sp):
            continue
        sh = _sha(sp)
        lp = os.path.join(paths.data_dir(), sub, fn)
        lh = _sha(lp) if os.path.isfile(lp) else None
        rel = "%s/%s" % (sub, fn)
        kind = _classify(lh, sh, state["files"].get(rel))
        if lh == sh:
            state["files"][rel] = sh
        if kind:
            changes.append(Change(kind, "file", rel, sp, lp, sh))
    return changes


def apply_sync(changes, backup_root, state=None):
    """use_share 인 항목을 받아온다. 받기 전 기존 것은 backup\\_sync\\날짜시간 에 보관."""
    state = state if state is not None else load_state()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(backup_root, "_sync", stamp)
    done, failed = [], []
    for ch in changes:
        if not ch.use_share:
            # 이 PC 것을 쓰기로 함: 다음에 다시 묻지 않도록 공유본 지문을 기억
            if ch.kind == CONFLICT:
                (state["specs"] if ch.what == "spec" else state["files"])[ch.rel] = ch.share_hash
            continue
        try:
            if ch.what == "spec":
                if os.path.isdir(ch.local_path):
                    shutil.copytree(ch.local_path, os.path.join(bdir, *ch.rel.split("/")))
                tmp = ch.local_path + "~sync"
                if os.path.isdir(tmp):
                    shutil.rmtree(tmp)
                shutil.copytree(ch.share_path, tmp)
                if os.path.isdir(ch.local_path):
                    shutil.rmtree(ch.local_path)
                os.rename(tmp, ch.local_path)
                cat, name = ch.rel.split("/", 1)
                samples.write_meta(cat, name, origin="shared",
                                   synced=datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
                state["specs"][ch.rel] = samples.fingerprint(ch.local_path)
            else:
                if os.path.isfile(ch.local_path):
                    b = os.path.join(bdir, *ch.rel.split("/"))
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.copy2(ch.local_path, b)
                os.makedirs(os.path.dirname(ch.local_path), exist_ok=True)
                shutil.copy2(ch.share_path, ch.local_path)
                state["files"][ch.rel] = _sha(ch.local_path)
            done.append(ch)
        except OSError as e:
            failed.append((ch, str(e)))
    save_state(state)
    return done, failed, (bdir if os.path.isdir(bdir) else None)


def upload_sample(share, cat, name):
    """이 PC 의 견본을 공유 폴더에 올린다 (공유 폴더의 기존 것은 share\\specs\\_old 에 보관)."""
    src = samples.sample_dir(cat, name)
    dst = os.path.join(share, "specs", cat, name)
    if os.path.isdir(dst):
        old = os.path.join(share, "specs", "_old", cat,
                           "%s_%s" % (name, datetime.now().strftime("%Y%m%d_%H%M%S")))
        os.makedirs(os.path.dirname(old), exist_ok=True)
        shutil.move(dst, old)
    shutil.copytree(src, dst)
    st = load_state()
    st["specs"]["%s/%s" % (cat, name)] = samples.fingerprint(src)
    save_state(st)
    return dst


def resolve_update_root(folder):
    """USB 등에서 고른 폴더 -> 업데이트 폴더 루트 (app\\, specs\\ 가 있는 곳)."""
    for cand in (folder, os.path.join(folder, "ParamChecker")):
        if os.path.isdir(os.path.join(cand, "app")) or os.path.isdir(os.path.join(cand, "specs")):
            return cand
    if os.path.isfile(os.path.join(folder, "ParamChecker.exe")):
        return folder           # exe 만 있는 폴더 (app 하위 없이)
    return None


def app_dir_of(root):
    a = os.path.join(root, "app")
    return a if os.path.isdir(a) else root
