"""실제 견본(resources\\defaults\\TOP.zip, BOTTOM.zip)과 실제 매핑 XML 로 하는 테스트."""
import os
import shutil

import pytest

from paramchecker import compare as C
from paramchecker import config, fixer, paths, samples
from paramchecker.mapping import NameMapper
from paramchecker.xmlspec import SpecDoc

RES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources")
KO = {"light_n": "{n}번조명", "current": "현재", "correct_value": "정확한 값", "none_value": "(없음)",
      "diff_missing": "누락", "diff_extra": "추가됨", "diff_file_missing": "파일 없음", "diff_file_error": "오류"}


def tr(k, **kw):
    return KO[k].format(**kw)


@pytest.fixture
def real(home):
    """기본 견본을 등록하고, 그 견본을 대상 모델 폴더(7P05-P37-00)에도 복사."""
    assert samples.ensure_default_sample() == samples.DEFAULT_SAMPLE
    sdir = samples.sample_dir(samples.CAT_CORRECT, samples.DEFAULT_SAMPLE)
    model = os.path.join(str(home), "INSPECT_SPEC", "7P05-P37-00")
    for side in ("TOP", "BOTTOM"):
        shutil.copytree(os.path.join(sdir, side), os.path.join(model, side))
    m = NameMapper(os.path.join(RES, "mapping", "SpecTreeNode.xml"), os.path.join(RES, "mapping", "SpecParameter.xml"))
    return sdir, model, m


def path(base, side, light):
    return os.path.join(base, side, light, "InspectionSpec.xml")


def read(p):
    with open(p, "rb") as f:
        return f.read()


def test_default_sample_has_top_and_bottom(real):
    sdir, _model, _m = real
    assert samples.sides_of(samples.CAT_CORRECT, samples.DEFAULT_SAMPLE) == ["TOP", "BOTTOM"]
    for side in ("TOP", "BOTTOM"):
        assert samples.lights_of(samples.CAT_CORRECT, samples.DEFAULT_SAMPLE, side) == list(C.LIGHTS)
        assert sorted(os.listdir(os.path.join(sdir, side, "LIGHT0"))) == ["InspectionSpec.xml"]
    meta = samples.read_meta(samples.CAT_CORRECT, samples.DEFAULT_SAMPLE)
    assert meta["origin"] == "default" and "TOP.zip" in meta["source"]


def test_real_mapping_names(real):
    _s, _m, m = real
    assert m.param_name("1024") == "Min Defect Size(Pixel)"        # English, Korea 는 사용 안 함
    assert m.param_name("702") == "Min Skeleton Width"
    assert m.path_name((("GPNODE", "1"), ("PNODE", "5"), ("CNODE", "50"))) == "Unit_NonMetal_SR All"
    assert m.path_name((("GPNODE", "1"), ("PNODE", "5"), ("CNODE", "50", 2))) == "Unit_NonMetal_SR All(2)"
    assert m.node_name((("GPNODE", "9"),)) == "ID_9"


def test_real_files_all_known_and_same(real):
    sdir, model, m = real
    for side in ("TOP", "BOTTOM"):
        res = C.compare_side(os.path.join(model, side), os.path.join(sdir, side), m, side)
        assert res.ok and len(res.files) == 3
        for light in C.LIGHTS:
            d = SpecDoc.from_file(path(sdir, side, light))
            names = [C._entry_name(d, e, m) for e in d.entries.values()]
            assert not [n for n in names if "Key_" in n or "ID_" in n]


def test_real_partial_fix_byte_exact(real):
    sdir, model, m = real
    p = path(model, "BOTTOM", "LIGHT1")
    orig = read(p)
    text = orig.decode()
    # 두 번째 CNODE 50 (중복 ID) 안의 값과 INSPECTION 채널 하나, NodeCheck 하나를 바꾼다
    i2 = text.index('<CNODE ID="50"', text.index('<CNODE ID="50"') + 1)
    j = text.index('Val="', i2)
    k = text.index('"', j + 5)
    changed = text[:j + 5] + "77.00000" + text[k:]
    changed = changed.replace('<PNODE ID="4" NodeCheck="0">', '<PNODE ID="4" NodeCheck="1">', 1)
    with open(p, "wb") as f:
        f.write(changed.encode())
    res = C.compare_side(os.path.join(model, "BOTTOM"), os.path.join(sdir, "BOTTOM"), m, "BOTTOM")
    lines = [C.describe(i, tr) for i in res.items]
    assert len(lines) == 2
    assert lines[0] == "[2번조명] Unit_Drill (NodeCheck) : 현재 1 → 정확한 값 0"
    assert lines[1].startswith("[2번조명] Unit_NonMetal_SR All(2)_") and "현재 77 → 정확한 값" in lines[1]
    rep = fixer.apply_fix(res, [res.items[1]], paths.backup_root(), "7P05-P37-00")
    assert rep.all_ok and rep.files[0].mode == "partial"
    # 고른 값만 원래대로, 고르지 않은 NodeCheck 는 그대로
    assert read(p) == (changed[:j + 5] + text[j + 5:k] + changed[j + 5 + 8:]).encode()
    # 나머지 하나는 덮어쓰기
    res = C.compare_side(os.path.join(model, "BOTTOM"), os.path.join(sdir, "BOTTOM"), m, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, paths.backup_root(), "7P05-P37-00")
    assert rep.all_ok and read(p) == orig
    assert not fixer.needs_restart(rep, config.DEFAULT_RESTART_KEYS)


def test_real_missing_duplicate_node_reinserted(real):
    sdir, model, m = real
    p = path(model, "BOTTOM", "LIGHT1")
    orig = read(p).decode()
    a = orig.index('\t\t\t<CNODE ID="50"', orig.index('<CNODE ID="50"') + 1)
    b = orig.index('</CNODE>\r\n', a) + len('</CNODE>\r\n')
    removed = orig[:a] + orig[b:]
    # 다른 값도 하나 바꿔 두어 '부분 수정' 경로를 타게 한다
    removed = removed.replace('<PNODE ID="4" NodeCheck="0">', '<PNODE ID="4" NodeCheck="1">', 1)
    with open(p, "wb") as f:
        f.write(removed.encode())
    res = C.compare_side(os.path.join(model, "BOTTOM"), os.path.join(sdir, "BOTTOM"), m, "BOTTOM")
    miss = [i for i in res.items if i.kind == C.MISSING]
    # 첫 번째 CNODE 50 은 그대로 있으므로, 순번 기준으로 '마지막' SR All 이 누락된 것으로 보고된다
    assert len(miss) == 1 and miss[0].name.startswith("Unit_NonMetal_SR All(")
    assert "100" in miss[0].param_keys
    rep = fixer.apply_fix(res, miss, paths.backup_root(), "7P05-P37-00")
    assert rep.all_ok
    after = C.compare_side(os.path.join(model, "BOTTOM"), os.path.join(sdir, "BOTTOM"), m, "BOTTOM").items
    assert [i.kind for i in after] == [C.NODECHECK]
    # 빠졌던 블록이 원래 자리에 글자 하나 다르지 않게 돌아옴
    assert read(p).decode() == orig.replace('<PNODE ID="4" NodeCheck="0">', '<PNODE ID="4" NodeCheck="1">', 1)
    assert fixer.needs_restart(rep, config.DEFAULT_RESTART_KEYS)      # 다시 넣은 노드 안에 500 번대 키가 있음


def test_top_pc_only_touches_top(real):
    sdir, model, m = real
    pb = path(model, "BOTTOM", "LIGHT0")
    pt = path(model, "TOP", "LIGHT0")
    for p in (pb, pt):
        t = read(p).decode().replace('ValR="40.00000"', 'ValR="41.00000"', 1)
        with open(p, "wb") as f:
            f.write(t.encode())
    bottom_before = read(pb)
    res = C.compare_side(os.path.join(model, "TOP"), os.path.join(sdir, "TOP"), m, "TOP")
    assert [C.describe(i, tr) for i in res.items] == \
        ["[1번조명] Unit_Align / ROI_DMG_Min Defect Size(Pixel) (R) : 현재 41 → 정확한 값 40"]
    rep = fixer.apply_fix(res, res.items, paths.backup_root(), "7P05-P37-00")
    assert rep.all_ok and read(pb) == bottom_before
    assert os.path.isfile(os.path.join(rep.backup_dir, "TOP", "LIGHT0", "InspectionSpec.xml"))
