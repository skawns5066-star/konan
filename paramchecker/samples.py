"""견본(정확한 파라미터 / 과검 완화 파라미터) 저장소.

data\\specs\\<분류>\\<견본이름>\\{TOP,BOTTOM}\\LIGHT0~2\\InspectionSpec.xml + sample.json
업로드 방식: (a) TOP/BOTTOM 폴더 통째로, (b) LIGHT 폴더 따로따로, (c) zip 파일.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from datetime import datetime

from . import paths
from .compare import LIGHTS, SPEC_FILE
from .xmlspec import SpecDoc, SpecFormatError

CAT_CORRECT = "정확한파라미터"
CAT_RELAX = "과검완화"
CATEGORIES = (CAT_CORRECT, CAT_RELAX)
SIDES = ("TOP", "BOTTOM")
META = "sample.json"
_BAD_NAME = re.compile(r'[\\/:*?"<>|]')


class SampleError(Exception):
    pass


def valid_name(name):
    name = (name or "").strip()
    return bool(name) and not _BAD_NAME.search(name) and name not in (".", "..") and not name.endswith(".")


def cat_dir(cat, root=None):
    return os.path.join(root or paths.specs_dir(), cat)


def sample_dir(cat, name, root=None):
    return os.path.join(cat_dir(cat, root), name)


def list_samples(cat, root=None):
    d = cat_dir(cat, root)
    if not os.path.isdir(d):
        return []
    out = [n for n in os.listdir(d) if os.path.isdir(os.path.join(d, n)) and not n.startswith("~")
           and not n.endswith("~sync")]     # 동기화 중 임시 폴더는 견본이 아님
    return sorted(out, key=str.lower)


def sides_of(cat, name, root=None):
    d = sample_dir(cat, name, root)
    return [s for s in SIDES if any(os.path.isfile(os.path.join(d, s, l, SPEC_FILE)) for l in LIGHTS)]


def lights_of(cat, name, side, root=None):
    d = sample_dir(cat, name, root)
    return [l for l in LIGHTS if os.path.isfile(os.path.join(d, side, l, SPEC_FILE))]


def read_meta(cat, name, root=None):
    p = os.path.join(sample_dir(cat, name, root), META)
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def write_meta(cat, sample, root=None, **kw):
    meta = read_meta(cat, sample, root)
    meta.update(kw)
    p = os.path.join(sample_dir(cat, sample, root), META)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


def fingerprint(folder):
    """견본 폴더의 InspectionSpec.xml 들로 만든 지문 (공유 폴더 동기화 비교용)."""
    h = hashlib.sha256()
    found = False
    for side in SIDES:
        for light in LIGHTS:
            p = os.path.join(folder, side, light, SPEC_FILE)
            if os.path.isfile(p):
                found = True
                h.update(("%s/%s\n" % (side, light)).encode())
                with open(p, "rb") as f:
                    h.update(hashlib.sha256(f.read()).digest())
    return h.hexdigest() if found else None


def _check_spec(path):
    try:
        SpecDoc.from_file(path)
    except (OSError, SpecFormatError, UnicodeDecodeError) as e:
        raise SampleError("InspectionSpec.xml 형식 오류: %s (%s)" % (path, e))


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


# ---------------------------------------------------------------- 업로드 해석
def collect_side_folder(folder):
    """TOP 또는 BOTTOM 폴더 -> {LIGHTn: 파일경로}."""
    out = {}
    for light in LIGHTS:
        p = os.path.join(folder, light, SPEC_FILE)
        if os.path.isfile(p):
            out[light] = p
    return out


def side_from_name(folder):
    base = os.path.basename(os.path.normpath(folder)).upper()
    return base if base in SIDES else None


def find_sides(root):
    """폴더 안 어디든 있는 TOP/BOTTOM 폴더 -> {side: {LIGHTn: 파일}} (zip/모델 폴더 업로드용)."""
    found = {}
    for cur, dirs, _files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith("__MACOSX")]
        side = side_from_name(cur)
        if side and side not in found:
            lights = collect_side_folder(cur)
            if lights:
                found[side] = lights
    return found


def import_files(cat, name, files_by_side, source="", replace=False, root=None):
    """files_by_side: {"TOP": {"LIGHT0": 경로, ...}, ...} 를 견본으로 복사 저장."""
    if not valid_name(name):
        raise SampleError("견본 이름에 쓸 수 없는 글자가 있습니다: %r" % name)
    if not any(files_by_side.values()):
        raise SampleError("가져올 InspectionSpec.xml 이 없습니다 (TOP/BOTTOM \\ LIGHT0~2 \\ InspectionSpec.xml)")
    for lights in files_by_side.values():
        for p in lights.values():
            _check_spec(p)
    d = sample_dir(cat, name, root)
    exists = os.path.isdir(d)
    if exists and not replace:
        raise SampleError("같은 이름의 견본이 이미 있습니다: %s" % name)
    for side, lights in files_by_side.items():
        for light, src in lights.items():
            dst = os.path.join(d, side, light, SPEC_FILE)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
    now = _now()
    if exists:
        write_meta(cat, name, root, modified=now, source=source)
    else:
        write_meta(cat, name, root, name=name, created=now, modified=now, source=source, origin="local")
    return d


def import_zip(cat, name, zip_path, replace=False, root=None):
    with tempfile.TemporaryDirectory(prefix="pc_zip_") as tmp:
        try:
            with zipfile.ZipFile(zip_path) as z:
                for info in z.infolist():
                    # zip 안의 경로가 밖으로 나가지 않게 (../ 방지)
                    parts = [p for p in re.split(r"[\\/]", info.filename) if p not in ("", ".", "..")]
                    if not parts or info.is_dir():
                        continue
                    if parts[-1].lower() != SPEC_FILE.lower():
                        continue          # InspectionSpec.xml 만 가져온다
                    dst = os.path.join(tmp, *parts[:-1], SPEC_FILE)
                    os.makedirs(os.path.dirname(dst), exist_ok=True)
                    with z.open(info) as src, open(dst, "wb") as out:
                        shutil.copyfileobj(src, out)
        except (zipfile.BadZipFile, OSError) as e:
            raise SampleError("zip 파일을 열 수 없습니다: %s" % e)
        found = find_sides(tmp)
        if not found:
            raise SampleError("zip 안에 TOP 또는 BOTTOM \\ LIGHT0~2 \\ InspectionSpec.xml 이 없습니다")
        import_files(cat, name, found, source=os.path.basename(zip_path), replace=replace, root=root)
        return sorted(found)


# ---------------------------------------------------------------- 관리
def delete_sample(cat, name, backup_root, root=None):
    d = sample_dir(cat, name, root)
    if not os.path.isdir(d):
        raise SampleError("견본이 없습니다: %s" % name)
    dst = os.path.join(backup_root, "_deleted_specs", cat,
                       "%s_%s" % (name, datetime.now().strftime("%Y%m%d_%H%M%S")))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(d, dst)
    return dst


def rename_sample(cat, old, new, root=None):
    if not valid_name(new):
        raise SampleError("견본 이름에 쓸 수 없는 글자가 있습니다: %r" % new)
    src, dst = sample_dir(cat, old, root), sample_dir(cat, new, root)
    if os.path.exists(dst) and os.path.normcase(src) != os.path.normcase(dst):
        raise SampleError("같은 이름의 견본이 이미 있습니다: %s" % new)
    tmp = src + "~ren"
    os.rename(src, tmp)          # 대소문자만 바꾸는 경우(Windows)도 되게 두 단계로
    os.rename(tmp, dst)
    write_meta(cat, new, root, name=new, modified=_now())
    return dst


def backup_sample(cat, name, backup_root, reason="edit", root=None):
    src = sample_dir(cat, name, root)
    dst = os.path.join(backup_root, "_specs", cat, name,
                       "%s_%s" % (datetime.now().strftime("%Y%m%d_%H%M%S"), reason))
    d, n = dst, 2
    while os.path.exists(d):
        d = "%s_%d" % (dst, n)
        n += 1
    shutil.copytree(src, d)
    return d


DEFAULT_SAMPLE = "기본 견본"


def default_zips():
    ddir = os.path.join(paths.resource_dir(), "defaults")
    if not os.path.isdir(ddir):
        return []
    return [os.path.join(ddir, fn) for fn in sorted(os.listdir(ddir)) if fn.lower().endswith(".zip")]


def import_default_zips(root=None):
    """묶여 있는 기본 견본 zip 들(TOP.zip, BOTTOM.zip ...)을 하나의 '기본 견본' 으로 등록."""
    sides = []
    for z in default_zips():
        try:
            sides += import_zip(CAT_CORRECT, DEFAULT_SAMPLE, z, replace=bool(sides), root=root)
        except SampleError:
            continue
    if sides:
        write_meta(CAT_CORRECT, DEFAULT_SAMPLE, root, origin="default",
                   source=", ".join(os.path.basename(z) for z in default_zips()))
    return sorted(set(sides))


def ensure_default_sample(root=None):
    """견본이 하나도 없으면 묶여 있는 기본 견본(resources\\defaults\\*.zip)을 등록한다."""
    if list_samples(CAT_CORRECT, root):
        return None
    return DEFAULT_SAMPLE if import_default_zips(root) else None
