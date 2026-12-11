"""대상 InspectionSpec.xml 수정 (견본 값으로).

- 파일의 차이를 모두 선택하면 견본 파일로 통째로 덮어쓰고, 일부만 선택하면 그 값만 바꿔 저장한다.
- 쓰기 전에 원본을 백업 폴더에 복사한다: 백업\\모델명-번호\\날짜시간\\TOP\\LIGHT0\\InspectionSpec.xml
- 쓴 다음 다시 읽어서 정말 바뀌었는지 확인한다.
"""
import errno
import os
import shutil
import stat
from datetime import datetime

from . import compare as C
from .xmlspec import (SpecDoc, SpecFormatError, apply_edits, encode_text, insert_element_edit,
                      remove_element_edit, set_attr_edit)


# ---------------------------------------------------------------- 오류 분류
ERR_LOCKED = "err_locked"
ERR_PERMISSION = "err_permission"
ERR_READONLY = "err_readonly"
ERR_NOT_FOUND = "err_not_found"
ERR_VERIFY = "err_verify"
ERR_FORMAT = "err_format"
ERR_OTHER = "err_other"


class FixError(Exception):
    def __init__(self, code, detail=""):
        super().__init__(detail)
        self.code = code
        self.detail = detail


def classify_os_error(e):
    win = getattr(e, "winerror", None)
    if win in (32, 33):
        return ERR_LOCKED
    if win in (2, 3, 53, 67, 161) or e.errno == errno.ENOENT:
        return ERR_NOT_FOUND
    if win == 5 or e.errno in (errno.EACCES, errno.EPERM):
        return ERR_PERMISSION
    if e.errno == errno.EROFS:
        return ERR_READONLY
    return ERR_OTHER


def is_readonly(path):
    try:
        return not (os.stat(path).st_mode & stat.S_IWRITE)
    except OSError:
        return False


def write_bytes_safely(path, data):
    """같은 폴더에 임시 파일로 쓴 뒤 교체. 잠김/권한/읽기전용/경로없음이면 FixError."""
    folder = os.path.dirname(path)
    if not os.path.isdir(folder):
        raise FixError(ERR_NOT_FOUND, folder)
    if os.path.exists(path) and is_readonly(path):
        raise FixError(ERR_READONLY, path)
    tmp = os.path.join(folder, "~" + os.path.basename(path) + ".pc_tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except OSError as e:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise FixError(classify_os_error(e), "%s (%s)" % (path, e))


# ---------------------------------------------------------------- 부분 수정
def build_partial(target, sample, items):
    """선택된 차이만 견본 값으로 바꾼 새 텍스트."""
    edits = []
    for it in items:
        if it.kind in (C.VALUE, C.NODECHECK):
            te = target.entries[it.key]
            edits.append(set_attr_edit(te.el, it.attr, sample.entries[it.key].el.get(it.attr)))
        elif it.kind == C.EXTRA:
            edits.append(remove_element_edit(target.text, target.entries[it.key].el))
        elif it.kind == C.MISSING:
            se = sample.entries[it.key]
            pk = sample.parent_key(it.key)
            t_parent = target.entries[pk].el if pk else target.root
            # 견본에서 바로 앞에 있는 형제 중 대상에도 있는 것 뒤에 넣는다
            s_parent = se.el.parent
            after = None
            sibs = s_parent.children
            idx = sibs.index(se.el)
            key_of = {sample.entries[k].el: k for k in sample.order}
            for prev in reversed(sibs[:idx]):
                k = key_of.get(prev)
                if k is not None and k in target.entries:
                    after = target.entries[k].el
                    break
            edits.append(insert_element_edit(target.text, t_parent, after, sample.text, se.el, seq=se.order))
        else:
            raise SpecFormatError("부분 수정할 수 없는 항목: %s" % it.kind)
    return encode_text(apply_edits(target.text, edits), target.encinfo)


class FileFix:
    def __init__(self, light, path):
        self.light = light
        self.path = path
        self.items = []         # 반영하려던 항목
        self.mode = ""          # "overwrite" | "partial"
        self.ok = False
        self.error_code = None
        self.error_detail = ""
        self.backup_path = None


class FixReport:
    def __init__(self):
        self.files = []
        self.backup_dir = None

    @property
    def ok_files(self):
        return [f for f in self.files if f.ok]

    @property
    def failed_files(self):
        return [f for f in self.files if not f.ok]

    @property
    def all_ok(self):
        return bool(self.files) and not self.failed_files

    @property
    def changed_items(self):
        return [i for f in self.ok_files for i in f.items]

    def changed_param_keys(self):
        return {str(k) for i in self.changed_items for k in i.param_keys}


def needs_restart(report, restart_keys):
    keys = {str(k).strip() for k in restart_keys}
    return bool(report.changed_param_keys() & keys)


def make_backup_dir(backup_root, model_folder_name, when=None):
    ts = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    base = os.path.join(backup_root, model_folder_name, ts)
    d, n = base, 2
    while os.path.exists(d):
        d = "%s_%d" % (base, n)
        n += 1
    return d


def apply_fix(check, selected, backup_root, model_folder_name):
    """check: compare.CheckResult, selected: 반영할 DiffItem 목록."""
    report = FixReport()
    sel_uids = {i.uid() for i in selected}
    plan = []
    for fr in check.files:
        items = [i for i in fr.items if i.uid() in sel_uids]
        if not items:
            continue
        ff = FileFix(fr.light, fr.target_path)
        ff.items = items
        whole = {i.uid() for i in fr.items} == {i.uid() for i in items}
        if whole or any(i.kind in (C.FILE_MISSING, C.FILE_ERROR) for i in items):
            ff.mode = "overwrite"
        else:
            ff.mode = "partial"
        plan.append((fr, ff))
        report.files.append(ff)
    if not plan:
        return report

    report.backup_dir = make_backup_dir(backup_root, model_folder_name)
    for fr, ff in plan:
        try:
            with open(fr.sample_path, "rb") as f:
                sample_bytes = f.read()
            # 1) 백업
            if os.path.isfile(ff.path):
                bp = os.path.join(report.backup_dir, check.side, ff.light, C.SPEC_FILE)
                os.makedirs(os.path.dirname(bp), exist_ok=True)
                shutil.copy2(ff.path, bp)
                ff.backup_path = bp
            # 2) 새 내용 만들기
            if ff.mode == "overwrite":
                new_bytes = sample_bytes
            else:
                target = SpecDoc.from_file(ff.path)
                sample = SpecDoc(sample_bytes, fr.sample_path)
                new_bytes = build_partial(target, sample, ff.items)
                SpecDoc(new_bytes)            # 만든 결과가 올바른 XML 인지 먼저 확인
            # 3) 쓰기
            write_bytes_safely(ff.path, new_bytes)
            # 4) 다시 읽어서 확인
            with open(ff.path, "rb") as f:
                written = f.read()
            if written != new_bytes:
                raise FixError(ERR_VERIFY, "저장된 내용이 다릅니다")
            if ff.mode == "partial":
                from .mapping import NameMapper
                after = C.diff_docs(SpecDoc(written), SpecDoc(sample_bytes), NameMapper(), ff.light)
                left = {(i.kind, i.key, i.attr) for i in after}
                still = [i for i in ff.items if (i.kind, i.key, i.attr) in left]
                if still:
                    raise FixError(ERR_VERIFY, "반영되지 않은 항목 %d개" % len(still))
            ff.ok = True
        except FixError as e:
            ff.error_code, ff.error_detail = e.code, e.detail
        except SpecFormatError as e:
            ff.error_code, ff.error_detail = ERR_FORMAT, str(e)
        except OSError as e:
            ff.error_code, ff.error_detail = classify_os_error(e), str(e)
    return report


# ---------------------------------------------------------------- 백업 목록 / 복원
def list_backups(backup_root, model_folder_name):
    d = os.path.join(backup_root, model_folder_name)
    out = []
    if not os.path.isdir(d):
        return out
    for name in sorted(os.listdir(d), reverse=True):
        p = os.path.join(d, name)
        if not os.path.isdir(p):
            continue
        files = []
        for side in ("TOP", "BOTTOM"):
            for light in C.LIGHTS:
                f = os.path.join(p, side, light, C.SPEC_FILE)
                if os.path.isfile(f):
                    files.append((side, light, f))
        if files:
            out.append((name, p, files))
    return out


def restore_backup(backup_path, model_dir, backup_root, model_folder_name):
    """백업 폴더 내용을 모델 폴더로 되돌린다. 되돌리기 전 현재 파일도 백업한다."""
    report = FixReport()
    report.backup_dir = make_backup_dir(backup_root, model_folder_name)
    for side in ("TOP", "BOTTOM"):
        for light in C.LIGHTS:
            src = os.path.join(backup_path, side, light, C.SPEC_FILE)
            if not os.path.isfile(src):
                continue
            dst = os.path.join(model_dir, side, light, C.SPEC_FILE)
            ff = FileFix(light, dst)
            ff.mode = "restore"
            report.files.append(ff)
            try:
                if os.path.isfile(dst):
                    bp = os.path.join(report.backup_dir, side, light, C.SPEC_FILE)
                    os.makedirs(os.path.dirname(bp), exist_ok=True)
                    shutil.copy2(dst, bp)
                    ff.backup_path = bp
                with open(src, "rb") as f:
                    data = f.read()
                write_bytes_safely(dst, data)
                with open(dst, "rb") as f:
                    if f.read() != data:
                        raise FixError(ERR_VERIFY, dst)
                ff.ok = True
            except FixError as e:
                ff.error_code, ff.error_detail = e.code, e.detail
            except OSError as e:
                ff.error_code, ff.error_detail = classify_os_error(e), str(e)
    return report
