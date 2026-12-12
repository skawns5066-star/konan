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


# ---------------------------------------------------------------- 견본/파일 자동 동기화
class SyncReport:
    def __init__(self):
        self.downloaded = []      # 공유 -> 이 PC (새 견본 / 다른 PC 에서 고친 견본)
        self.uploaded = []        # 이 PC -> 공유 (이 PC 에서 추가/고친 견본)
        self.deleted_local = []   # 다른 PC 에서 지운 견본을 이 PC 에서도 지움 (백업 후)
        self.deleted_share = []   # 이 PC 에서 지운 견본을 공유에서도 지움 (공유 specs\\_old 에 보관)
        self.files = []           # 받은 매핑/언어 파일
        self.failed = []          # (항목, 오류)
        self.busy = False         # 다른 PC 가 동기화 중이라 이번엔 못 함 (잠시 후 다시)

    @property
    def changed_local(self):
        return bool(self.downloaded or self.deleted_local or self.files)

    def lines(self):
        out = ["받음: %s" % r for r in self.downloaded] + ["올림: %s" % r for r in self.uploaded]
        out += ["삭제(다른 PC 에서 지움): %s" % r for r in self.deleted_local]
        out += ["공유에서 삭제(이 PC 에서 지움): %s" % r for r in self.deleted_share]
        out += ["파일 받음: %s" % r for r in self.files] + ["실패: %s %s" % f for f in self.failed]
        return out

    def __bool__(self):
        return bool(self.downloaded or self.uploaded or self.deleted_local or self.deleted_share
                    or self.files or self.failed)


def _copy_dir_replace(src, dst, old_dir=None):
    """src 폴더로 dst 를 통째로 바꾼다. 임시 폴더에 먼저 복사한 뒤 바꿔서, 중간에 끊겨도 반쪽 견본이 남지 않게 한다.
    old_dir 를 주면 기존 dst 를 지우지 않고 그곳으로 옮겨 둔다(백업)."""
    tmp = dst + "~sync"
    if os.path.isdir(tmp):
        shutil.rmtree(tmp)
    shutil.copytree(src, tmp)
    if os.path.isdir(dst):
        if old_dir:
            os.makedirs(os.path.dirname(old_dir), exist_ok=True)
            shutil.move(dst, old_dir)
        else:
            shutil.rmtree(dst)
    os.rename(tmp, dst)


INDEX_FILE = "_index.json"      # 공유 specs 폴더의 견본 목록 (13대가 같이 보는 '정답')
INDEX_LOCK = "_index.lock"


def _seq(e):
    try:
        return int(e.get("n", 0))
    except (TypeError, ValueError, AttributeError):
        return 0


def _local_fps():
    out = {}
    for cat in samples.CATEGORIES:
        for name in samples.list_samples(cat):
            h = samples.fingerprint(samples.sample_dir(cat, name))
            if h:
                out["%s/%s" % (cat, name)] = h
    return out


def auto_sync(share, backup_root, state=None, host=None):
    """공유 폴더와 이 PC 의 견본을 자동으로 맞춘다 (묻는 창 없음). 매핑/언어 파일은 공유본을 받는다.

    공유 폴더 specs\\_index.json = {"map": {"분류/견본이름": {"n": 순번, "h": 지문 또는 null(삭제됨), "by": PC, "t": 시각}}}
    이 목록이 13대 공통의 정답이다. 견본 폴더가 아니라 이 목록으로 '있다/지워졌다' 를 판단하므로
    지운 견본은 '삭제됨' 기록이 남아, 꺼져 있던 PC 나 옛 패키지 복사로 되살아나지 않는다.

      1) 잠금 (한 번에 한 PC)
      2) 이 PC 에서 마지막 동기화 이후 바뀐 견본 = 지금 지문 != 마지막으로 맞춘 지문(state["specs"])
         (추가, 수정, 삭제. 이름변경 = 옛 이름 삭제 + 새 이름 추가)
         -> 목록에 '가장 큰 순번 + 1' 로 기록하고 내용을 공유 폴더에 올림 / 공유에서 치움(specs\\_old 보관)
         순번은 공유 목록 하나에서 매기므로 PC 시계와 상관없이 '나중에 올린 것' 이 이긴다.
      3) 목록 전체를 이 PC 에 적용: 있어야 할 견본은 받고(지문이 다르면), 삭제된 견본은 지운다(백업)
      4) 이 PC 의 지금 지문을 '마지막으로 맞춘 지문' 으로 저장
    처음 맞추는 PC(기록 없음)는 공유 목록을 먼저 따르고, 목록에 없는 자기 견본만 올린다.
    """
    import socket
    from .gv import sync as gvsync
    host = host or socket.gethostname()
    state = state if state is not None else load_state()
    rep = SyncReport()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    bdir = os.path.join(backup_root, "_sync", stamp)
    sroot = os.path.join(share, "specs")
    os.makedirs(sroot, exist_ok=True)
    lock = gvsync._lock(sroot, tries=25, name=INDEX_LOCK, stale_s=180)
    if not lock:
        rep.busy = True
        return rep
    try:
        ipath = os.path.join(sroot, INDEX_FILE)
        try:
            with open(ipath, "r", encoding="utf-8") as f:
                index = json.load(f).get("map", {})
        except FileNotFoundError:
            index = None
        dirty = index is None
        if index is None:                    # 처음: 공유 폴더에 있는 견본들로 목록을 만든다
            index = {}
            for cat in samples.CATEGORIES:
                for name in samples.list_samples(cat, sroot):
                    h = samples.fingerprint(samples.sample_dir(cat, name, sroot))
                    if h:
                        index["%s/%s" % (cat, name)] = {"n": 0, "h": h, "by": "init", "t": _now()}
        top = max((_seq(e) for e in index.values()), default=0)
        base = state.get("specs") or {}
        first = not state.get("specs_synced") and not base     # 1.1.1 에서 맞춘 기록이 있으면 이어서 쓴다
        cur = _local_fps()
        if first:
            # 처음 맞추는 PC: 목록에 없는 자기 견본만 올린다 (목록에 있는 것은 공유본을 따른다)
            changes = {rel: h for rel, h in cur.items() if rel not in index}
        else:
            changes = {rel: cur.get(rel) for rel in set(cur) | set(base) if cur.get(rel) != base.get(rel)}

        def put(rel, h):
            index[rel] = {"n": top + 1, "h": h, "by": host, "t": _now()}

        # 2) 이 PC 의 변경을 올린다
        for rel in sorted(changes):
            cat, name = rel.split("/", 1)
            sp = samples.sample_dir(cat, name, sroot)
            old_share = os.path.join(sroot, "_old", cat, "%s_%s" % (name, stamp))
            h = changes[rel]
            try:
                if h is None:
                    if rel not in index:
                        continue                        # 공유에 원래 없던 것 (올리기 전에 지움)
                    if os.path.isdir(sp):
                        os.makedirs(os.path.dirname(old_share), exist_ok=True)
                        shutil.move(sp, old_share)
                    put(rel, None)
                    rep.deleted_share.append(rel)
                else:
                    if samples.fingerprint(sp) != h:
                        _copy_dir_replace(samples.sample_dir(cat, name), sp,
                                          old_share if os.path.isdir(sp) else None)
                    put(rel, h)
                    rep.uploaded.append(rel)
                dirty = True
            except (OSError, samples.SampleError) as e:
                rep.failed.append((rel, str(e)))

        # 목록에 없는데 공유 폴더에만 있는 견본 (관리자가 직접 넣은 것) -> 새 견본으로 목록에 올림
        for cat in samples.CATEGORIES:
            for name in samples.list_samples(cat, sroot):
                rel = "%s/%s" % (cat, name)
                if rel not in index:
                    h = samples.fingerprint(samples.sample_dir(cat, name, sroot))
                    if h:
                        put(rel, h)
                        dirty = True

        # 3) 목록을 이 PC 와 공유 폴더에 적용
        for rel, e in sorted(index.items()):
            cat, name = rel.split("/", 1)
            lp, sp = samples.sample_dir(cat, name), samples.sample_dir(cat, name, sroot)
            try:
                if e.get("h") is None:          # 삭제됨
                    if os.path.isdir(sp):       # 옛 패키지 복사 등으로 되살아난 폴더는 치운다
                        old_share = os.path.join(sroot, "_old", cat, "%s_%s" % (name, stamp))
                        os.makedirs(os.path.dirname(old_share), exist_ok=True)
                        shutil.move(sp, old_share)
                    if os.path.isdir(lp):
                        samples.delete_sample(cat, name, backup_root)
                        rep.deleted_local.append(rel)
                    continue
                sh = samples.fingerprint(sp) if os.path.isdir(sp) else None
                if sh != e["h"]:
                    lh = samples.fingerprint(lp) if os.path.isdir(lp) else None
                    if lh == e["h"]:            # 공유 폴더 내용이 목록과 다름 -> 이 PC 것으로 복구
                        _copy_dir_replace(lp, sp, None)
                        continue
                    if sh is None:
                        rep.failed.append((rel, "공유 폴더에 견본 내용이 없습니다"))
                        continue
                    e.update(h=sh)              # 누가 공유 폴더 내용을 직접 바꿈 -> 그 내용을 따른다
                    dirty = True
                if (samples.fingerprint(lp) if os.path.isdir(lp) else None) != e["h"]:
                    _copy_dir_replace(sp, lp, os.path.join(bdir, cat, name) if os.path.isdir(lp) else None)
                    rep.downloaded.append(rel)
            except (OSError, samples.SampleError) as ex:
                rep.failed.append((rel, str(ex)))

        if dirty:
            tmp = ipath + ".tmp-" + host
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"map": index, "updated": _now(), "by": host}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, ipath)
    finally:
        try:
            lock.unlink()
        except OSError:
            pass

    # 4) 실패한 견본은 '맞춘 지문' 을 갱신하지 않아 다음에 다시 시도한다
    failed = {r for r, _e in rep.failed}
    new_base = {rel: h for rel, h in _local_fps().items() if rel not in failed}
    for rel in failed:
        if rel in base:
            new_base[rel] = base[rel]
    state["specs"] = new_base
    state["specs_synced"] = True
    _sync_files(share, state, bdir, rep)
    save_state(state)
    return rep


def _now():
    return datetime.now().isoformat(timespec="seconds")


def _sync_files(share, state, bdir, rep):
    """매핑/언어 파일: 공유본이 바뀌었으면 받는다 (관리자가 공유 폴더에 올리는 파일)."""
    for sub, fn in SYNC_FILES:
        sp = os.path.join(share, sub, fn)
        if not os.path.isfile(sp):
            continue
        rel = "%s/%s" % (sub, fn)
        lp = os.path.join(paths.data_dir(), sub, fn)
        try:
            sh = _sha(sp)
            if sh != state["files"].get(rel) and (not os.path.isfile(lp) or _sha(lp) != sh):
                if os.path.isfile(lp):
                    b = os.path.join(bdir, sub, fn)
                    os.makedirs(os.path.dirname(b), exist_ok=True)
                    shutil.copy2(lp, b)
                os.makedirs(os.path.dirname(lp), exist_ok=True)
                shutil.copy2(sp, lp)
                rep.files.append(rel)
            state["files"][rel] = sh
        except OSError as e:
            rep.failed.append((rel, str(e)))


def receive_from_folder(root, backup_root):
    """USB 업데이트 폴더에서 받기만 한다 (올리거나 지우지 않음, 공유 폴더 동기화 기록도 건드리지 않음).
    USB 의 견본 중 이 PC 와 다른 것은 받고(기존 것은 백업), 매핑/언어 파일도 다르면 받는다."""
    rep = SyncReport()
    bdir = os.path.join(backup_root, "_sync", datetime.now().strftime("%Y%m%d_%H%M%S") + "_usb")
    sroot = os.path.join(root, "specs")
    for cat in samples.CATEGORIES:
        for name in samples.list_samples(cat, sroot):
            rel = "%s/%s" % (cat, name)
            lp, sp = samples.sample_dir(cat, name), samples.sample_dir(cat, name, sroot)
            sh = samples.fingerprint(sp)
            if sh is None or (os.path.isdir(lp) and samples.fingerprint(lp) == sh):
                continue
            try:
                _copy_dir_replace(sp, lp, os.path.join(bdir, cat, name) if os.path.isdir(lp) else None)
                rep.downloaded.append(rel)
            except OSError as e:
                rep.failed.append((rel, str(e)))
    for sub, fn in SYNC_FILES:
        sp, lp = os.path.join(root, sub, fn), os.path.join(paths.data_dir(), sub, fn)
        try:
            if os.path.isfile(sp) and (not os.path.isfile(lp) or _sha(lp) != _sha(sp)):
                if os.path.isfile(lp):
                    os.makedirs(os.path.join(bdir, sub), exist_ok=True)
                    shutil.copy2(lp, os.path.join(bdir, sub, fn))
                os.makedirs(os.path.dirname(lp), exist_ok=True)
                shutil.copy2(sp, lp)
                rep.files.append("%s/%s" % (sub, fn))
        except OSError as e:
            rep.failed.append(("%s/%s" % (sub, fn), str(e)))
    return rep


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
