import os
import shutil
import stat
import sys
import zipfile

import pytest

from conftest import SPEC, make_side, write
from paramchecker import compare as C
from paramchecker import config, fixer, samples, spec_edit, sync, targets
from paramchecker.mapping import NameMapper
from paramchecker.xmlspec import SpecDoc, format_like, pretty_number, values_equal

KO = {"light_n": "{n}번조명", "current": "현재", "correct_value": "정확한 값", "none_value": "(없음)",
      "diff_missing": "누락", "diff_extra": "추가됨", "diff_file_missing": "파일 없음", "diff_file_error": "오류"}


def tr(k, **kw):
    return KO[k].format(**kw)


def setup_pair(tmp_path, target_text, side="BOTTOM", lights=("LIGHT0", "LIGHT1", "LIGHT2")):
    sample = make_side(str(tmp_path / "sample"), side)
    model = tmp_path / "INSPECT_SPEC" / "7P05-R69-03"
    tgt = make_side(str(model), side, SPEC, lights)
    write(os.path.join(tgt, "LIGHT0", "InspectionSpec.xml"), target_text)
    return sample, tgt, str(model)


def read(p):
    with open(p, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- 기본 도구
def test_numbers():
    assert values_equal("1.0", "1.00000")
    assert not values_equal("12.00000", "10.00000")
    assert values_equal("-0", "0.00000")
    assert pretty_number("12.00000") == "12"
    assert pretty_number("0.50000") == "0.5"
    assert pretty_number("-3.00000") == "-3"
    assert format_like("10", "40.00000") == "10.00000"
    assert format_like("0.123456", "1.00") == "0.12"
    assert format_like("1", "0") == "1"


def test_parse_keeps_everything(tmp_path):
    doc = SpecDoc(SPEC.encode())
    keys = [k for k in doc.order]
    assert ("N", ("GPNODE", "1"), ("PNODE", "1"), ("CNODE", "12")) in keys
    assert ("P", ("GPNODE", "1"), ("PNODE", "1"), ("CNODE", "20"), ("SUBMASTER", "600")) in keys
    assert doc.text == SPEC


# ---------------------------------------------------------------- 이름
def test_names(mapper):
    assert mapper.path_name((("GPNODE", "1"), ("PNODE", "1"), ("CNODE", "12"))) == "Unit_AU_C-Pad"
    assert mapper.param_name("1024") == "Bright Defect Offest2(TH)"      # 한국어(LangCode=1) 무시
    assert mapper.param_name("9999") == "Key_9999"
    assert mapper.node_name((("GPNODE", "1"), ("PNODE", "99"))) == "ID_99"


def test_mapping_missing_files_never_fail(tmp_path):
    m = NameMapper(str(tmp_path / "no.xml"), str(tmp_path / "no2.xml"))
    assert m.param_name(5) == "Key_5" and m.errors


def test_mapping_flat_formats(tmp_path):
    write(str(tmp_path / "t.xml"), '<R><Node Type="CNODE" ID="7"><Lang LangCode="1" Name="한"/>'
                                   '<Lang LangCode="0" Name="Pad"/></Node></R>')
    write(str(tmp_path / "p.xml"), '<R><Item Key="55"><Name LangCode="1">한글</Name>'
                                   '<Name LangCode="0">Gain</Name></Item></R>')
    m = NameMapper(str(tmp_path / "t.xml"), str(tmp_path / "p.xml"))
    assert m.node_name((("GPNODE", "1"), ("PNODE", "1"), ("CNODE", "7"))) == "Pad"
    assert m.param_name("55") == "Gain"


# ---------------------------------------------------------------- 비교
def test_same_is_ok(tmp_path, mapper):
    s, t, _ = setup_pair(tmp_path, SPEC)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    assert res.ok and len(res.files) == 3


def test_value_diffs_and_text(tmp_path, mapper):
    txt = SPEC.replace('ValG="0.00000"', 'ValG="3.00000"').replace(' Val="10.00000"', ' Val="12.00000"') \
              .replace('<CNODE ID="20" NodeCheck="0">', '<CNODE ID="20" NodeCheck="1">') \
              .replace(' Val="1.00000"', ' Val="1.0"')          # 1.0 == 1.00000 -> 차이 아님
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    lines = [C.describe(i, tr) for i in res.items]
    assert lines == [
        "[1번조명] Unit_AU_C-Pad_Bright Defect Offest2(TH) (G) : 현재 3 → 정확한 값 0",
        "[1번조명] Unit_AU_C-Pad_Size(Pixel) : 현재 12 → 정확한 값 10",
        "[1번조명] Unit_AU_Space1 (NodeCheck) : 현재 1 → 정확한 값 0",
    ]


def test_missing_and_extra(tmp_path, mapper):
    txt = SPEC.replace('\t\t\t\t<SUBMASTER ParamKey="601" Val="5.00000" MinVal="0.00000" MaxVal="10.00000"/>\r\n', '')
    txt = txt.replace('\t\t\t\t<MASTER ParamKey="3000"', '\t\t\t\t<MASTER ParamKey="3001" Val="1.0"/>\r\n'
                                                         '\t\t\t\t<MASTER ParamKey="3000"')
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    kinds = [(i.kind, i.name) for i in res.items]
    assert (C.MISSING, "Unit_AU_Space1_Key_601") in kinds
    assert (C.EXTRA, "Unit_NonMetal_Space2_Key_3001") in kinds
    assert len(kinds) == 2


def test_missing_node_reported_once(tmp_path, mapper):
    start = SPEC.index('\t\t<PNODE ID="2"')
    end = SPEC.index('\t</GPNODE>')
    s, t, _ = setup_pair(tmp_path, SPEC[:start] + SPEC[end:])
    items = C.compare_side(t, s, mapper, "BOTTOM").items
    assert [(i.kind, i.name) for i in items] == [(C.MISSING, "Unit_NonMetal")]
    assert "3000" in items[0].param_keys


def test_missing_target_file(tmp_path, mapper):
    s, t, _ = setup_pair(tmp_path, SPEC, lights=("LIGHT0", "LIGHT1"))
    res = C.compare_side(t, s, mapper, "BOTTOM")
    assert [i.kind for i in res.items] == [C.FILE_MISSING]
    assert res.items[0].light == "LIGHT2"


# ---------------------------------------------------------------- 수정
def test_partial_fix_preserves_format(tmp_path, mapper):
    txt = SPEC.replace('ValR="40.00000"', 'ValR="41.00000"').replace(' Val="10.00000"', ' Val="12.00000"') \
              .replace(' Val="-3.00000"', ' Val="-4.00000"')
    s, t, model = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    assert len(res.items) == 3
    pick = [i for i in res.items if i.attr in ("ValR", "Val") and "Size" in i.name or i.channel == "R"]
    rep = fixer.apply_fix(res, pick, str(tmp_path / "backup"), "7P05-R69-03")
    assert rep.all_ok and rep.files[0].mode == "partial"
    out = read(os.path.join(t, "LIGHT0", "InspectionSpec.xml"))
    # 고른 두 값만 바뀌고 나머지 글자는 그대로
    assert out == txt.replace('ValR="41.00000"', 'ValR="40.00000"').replace(' Val="12.00000"', ' Val="10.00000"').encode()
    assert b"\r\n\t\t\t\t<" in out and b"<!-- sub master -->" in out
    # 백업
    bk = read(os.path.join(rep.backup_dir, "BOTTOM", "LIGHT0", "InspectionSpec.xml"))
    assert bk == txt.encode()
    assert os.path.relpath(rep.backup_dir, str(tmp_path / "backup")).startswith("7P05-R69-03")
    # 600 은 재시작 키지만 선택하지 않았으므로 Revision 안내
    assert not fixer.needs_restart(rep, config.DEFAULT_RESTART_KEYS)
    left = C.compare_side(t, s, mapper, "BOTTOM").items
    assert [i.param_keys for i in left] == [("600",)]


def test_restart_message_keys(tmp_path, mapper):
    txt = SPEC.replace(' Val="-3.00000"', ' Val="-4.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert rep.all_ok and rep.files[0].mode == "overwrite"
    assert fixer.needs_restart(rep, config.DEFAULT_RESTART_KEYS)


def test_full_selection_overwrites_with_sample(tmp_path, mapper):
    txt = SPEC.replace("\r\n", "\n").replace(' Val="10.00000"', ' Val="12.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert rep.all_ok
    assert read(os.path.join(t, "LIGHT0", "InspectionSpec.xml")) == SPEC.encode()


def test_partial_insert_and_remove(tmp_path, mapper):
    txt = SPEC.replace('\t\t\t\t<SUBMASTER ParamKey="601" Val="5.00000" MinVal="0.00000" MaxVal="10.00000"/>\r\n', '')
    txt = txt.replace('\t\t\t\t<MASTER ParamKey="3000"', '\t\t\t\t<MASTER ParamKey="3001" Val="1.0"/>\r\n'
                                                         '\t\t\t\t<MASTER ParamKey="3000"')
    txt = txt.replace('ValR="40.00000"', 'ValR="1.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    pick = [i for i in res.items if i.kind in (C.MISSING, C.EXTRA)]
    rep = fixer.apply_fix(res, pick, str(tmp_path / "b"), "m-1")
    assert rep.all_ok, [(f.error_code, f.error_detail) for f in rep.files]
    out = read(os.path.join(t, "LIGHT0", "InspectionSpec.xml")).decode()
    assert out == SPEC.replace('ValR="40.00000"', 'ValR="1.00000"')


def test_insert_missing_node_block(tmp_path, mapper):
    start = SPEC.index('\t\t<PNODE ID="2"')
    end = SPEC.index('\t</GPNODE>')
    txt = SPEC[:start] + SPEC[end:]
    txt = txt.replace('ValR="40.00000"', 'ValR="1.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    pick = [i for i in res.items if i.kind == C.MISSING]
    rep = fixer.apply_fix(res, pick, str(tmp_path / "b"), "m-1")
    assert rep.all_ok
    assert read(os.path.join(t, "LIGHT0", "InspectionSpec.xml")).decode() == SPEC.replace('ValR="40.00000"', 'ValR="1.00000"')


def test_file_missing_creates_from_sample(tmp_path, mapper):
    s, t, _ = setup_pair(tmp_path, SPEC, lights=("LIGHT0", "LIGHT1"))
    os.makedirs(os.path.join(t, "LIGHT2"))
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert rep.all_ok and read(os.path.join(t, "LIGHT2", "InspectionSpec.xml")) == SPEC.encode()


def test_path_missing_fails(tmp_path, mapper):
    s, t, _ = setup_pair(tmp_path, SPEC, lights=("LIGHT0", "LIGHT1"))
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert not rep.all_ok and rep.failed_files[0].error_code == fixer.ERR_NOT_FOUND


@pytest.mark.skipif(sys.platform.startswith("win") is False and os.geteuid() == 0,
                    reason="root 는 읽기 전용 권한을 무시함 (Windows 에서는 속성으로 확인)")
def test_readonly_fails_and_partial_report(tmp_path, mapper):
    txt = SPEC.replace(' Val="10.00000"', ' Val="12.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    for l in ("LIGHT1",):
        write(os.path.join(t, l, "InspectionSpec.xml"), txt)
    p0 = os.path.join(t, "LIGHT0", "InspectionSpec.xml")
    os.chmod(p0, stat.S_IREAD)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert len(rep.ok_files) == 1 and rep.failed_files[0].error_code == fixer.ERR_READONLY


def test_readonly_detected_by_flag(tmp_path, mapper, monkeypatch):
    txt = SPEC.replace(' Val="10.00000"', ' Val="12.00000"')
    s, t, _ = setup_pair(tmp_path, txt)
    write(os.path.join(t, "LIGHT1", "InspectionSpec.xml"), txt)
    p0 = os.path.join(t, "LIGHT0", "InspectionSpec.xml")
    monkeypatch.setattr(fixer, "is_readonly", lambda p: os.path.normpath(p) == os.path.normpath(p0))
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert len(rep.ok_files) == 1 and rep.failed_files[0].error_code == fixer.ERR_READONLY
    assert read(p0) == txt.encode()        # 실패한 파일은 그대로


def test_locked_file_reported(tmp_path, mapper, monkeypatch):
    txt = SPEC.replace(' Val="10.00000"', ' Val="12.00000"')
    s, t, _ = setup_pair(tmp_path, txt)

    def boom(a, b):
        e = PermissionError(13, "The process cannot access the file")
        e.winerror = 32
        raise e
    monkeypatch.setattr(fixer.os, "replace", boom)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "m-1")
    assert rep.failed_files[0].error_code == fixer.ERR_LOCKED
    assert not [f for f in os.listdir(os.path.join(t, "LIGHT0")) if f.endswith(".pc_tmp")]


def test_restore(tmp_path, mapper):
    txt = SPEC.replace(' Val="10.00000"', ' Val="12.00000"')
    s, t, model = setup_pair(tmp_path, txt)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    rep = fixer.apply_fix(res, res.items, str(tmp_path / "b"), "7P05-R69-03")
    bks = fixer.list_backups(str(tmp_path / "b"), "7P05-R69-03")
    assert len(bks) == 1
    rr = fixer.restore_backup(bks[0][1], model, str(tmp_path / "b"), "7P05-R69-03")
    assert rr.all_ok and read(os.path.join(t, "LIGHT0", "InspectionSpec.xml")) == txt.encode()


def test_bom_and_lf_preserved(tmp_path, mapper):
    bom_lf = b"\xef\xbb\xbf" + SPEC.replace("\r\n", "\n").replace(' Val="10.00000"', ' Val="12.00000"').encode()
    s, t, _ = setup_pair(tmp_path, SPEC)
    write(os.path.join(t, "LIGHT0", "InspectionSpec.xml"), bom_lf, raw=True)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    extra = SPEC.replace('ValR="40.00000"', 'ValR="9.00000"')
    write(os.path.join(s, "LIGHT0", "InspectionSpec.xml"), extra)
    res = C.compare_side(t, s, mapper, "BOTTOM")
    pick = [i for i in res.items if i.attr == "Val"]
    rep = fixer.apply_fix(res, pick, str(tmp_path / "b"), "m-1")
    assert rep.all_ok
    out = read(os.path.join(t, "LIGHT0", "InspectionSpec.xml"))
    assert out == b"\xef\xbb\xbf" + SPEC.replace("\r\n", "\n").encode()


# ---------------------------------------------------------------- 대상 폴더 / IP
def test_find_model_folders(tmp_path):
    root = tmp_path / "INSPECT_SPEC"
    for n in ("7P05-R69-01", "7P05-R69-03", "7P05-R69-12", "7p05-r69-100", "7P05-R69X-99",
              "7P05-R69-03-old", "7P05-R69-"):
        os.makedirs(root / n)
    write(str(root / "7P05-R69-500"), "file, not folder")
    lst = targets.find_model_folders(str(root), "7P05-R69")
    assert [x[1] for x in lst] == ["7p05-r69-100", "7P05-R69-12", "7P05-R69-03", "7P05-R69-01"]
    assert targets.find_latest(str(root), "7P05-R69")[0] == 100
    assert targets.find_model_folders(str(root), "") == []
    assert targets.find_model_folders(str(root / "none"), "7P05") == []


def test_station():
    ipmap = config.DEFAULTS["ip_map"]
    s = targets.detect_station(ipmap, ["10.0.0.1", "192.168.0.23"])
    assert s["line"] == 3 and s["side"] == "BOTTOM"
    s = targets.detect_station(ipmap, ["192.168.0.17"])
    assert s["line"] == 2 and s["side"] == "TOP" and s["index"] == 2
    assert targets.detect_station(ipmap, ["192.168.0.99"]) is None


# ---------------------------------------------------------------- 설정 / 비밀번호
def test_config_password(home):
    cfg = config.load()
    assert os.path.isfile(os.path.join(str(home / "app"), "data", "config.json"))
    assert config.verify_password(cfg, "7777") and not config.verify_password(cfg, "1234")
    config.set_password(cfg, "abcd")
    config.save(cfg)
    cfg2 = config.load()
    assert config.verify_password(cfg2, "abcd") and not config.verify_password(cfg2, "7777")
    assert cfg2["update_dir"] == r"\\192.168.0.5\Pixel\konan"


def test_config_migration(home):
    import json
    p = os.path.join(str(home / "app"), "data", "config.json")
    os.makedirs(os.path.dirname(p))
    with open(p, "w") as f:
        json.dump({"ip_map": {"10.1.1.1": "top"}, "inspect_root": "X:\\spec"}, f)
    cfg = config.load()
    assert cfg["ip_map"] == [{"ip": "10.1.1.1", "line": 0, "side": "TOP", "index": 0}]
    assert cfg["inspect_root"] == "X:\\spec" and cfg["data_version"] == config.DATA_VERSION


# ---------------------------------------------------------------- 견본
def test_import_zip_and_folders(home, tmp_path):
    src = tmp_path / "src"
    make_side(str(src / "BOTTOM_pkg"), "TOP")
    make_side(str(src / "BOTTOM_pkg"), "BOTTOM")
    write(str(src / "BOTTOM_pkg" / "BOTTOM" / "LIGHT0" / "AlignSpec.xml"), "<a/>")
    zp = str(tmp_path / "BOTTOM.zip")
    with zipfile.ZipFile(zp, "w") as z:
        for cur, _d, files in os.walk(str(src)):
            for fn in files:
                full = os.path.join(cur, fn)
                z.write(full, os.path.relpath(full, str(src)))
        z.writestr("../evil/InspectionSpec.xml", SPEC)
    sides = samples.import_zip(samples.CAT_CORRECT, "기본 견본", zp)
    assert sides == ["BOTTOM", "TOP"]
    assert samples.sides_of(samples.CAT_CORRECT, "기본 견본") == ["TOP", "BOTTOM"]
    d = samples.sample_dir(samples.CAT_CORRECT, "기본 견본")
    assert not os.path.exists(os.path.join(d, "BOTTOM", "LIGHT0", "AlignSpec.xml"))
    with pytest.raises(samples.SampleError):
        samples.import_zip(samples.CAT_CORRECT, "기본 견본", zp)
    # (a) TOP 폴더 통째로
    samples.import_files(samples.CAT_RELAX, "완화1",
                         {"TOP": samples.collect_side_folder(str(src / "BOTTOM_pkg" / "TOP"))})
    assert samples.lights_of(samples.CAT_RELAX, "완화1", "TOP") == ["LIGHT0", "LIGHT1", "LIGHT2"]
    # (b) LIGHT 따로
    samples.import_files(samples.CAT_RELAX, "완화2",
                         {"BOTTOM": {"LIGHT1": str(src / "BOTTOM_pkg" / "BOTTOM" / "LIGHT1" / "InspectionSpec.xml")}})
    assert samples.lights_of(samples.CAT_RELAX, "완화2", "BOTTOM") == ["LIGHT1"]
    # 이름 변경 / 삭제
    samples.rename_sample(samples.CAT_RELAX, "완화2", "완화 B")
    assert samples.list_samples(samples.CAT_RELAX) == ["완화 B", "완화1"]
    dst = samples.delete_sample(samples.CAT_RELAX, "완화 B", str(tmp_path / "bk"))
    assert os.path.isdir(dst) and samples.list_samples(samples.CAT_RELAX) == ["완화1"]
    with pytest.raises(samples.SampleError):
        samples.rename_sample(samples.CAT_RELAX, "완화1", "a/b")


def test_bad_xml_rejected(home, tmp_path):
    write(str(tmp_path / "x" / "TOP" / "LIGHT0" / "InspectionSpec.xml"), "<pixel><a></pixel>")
    with pytest.raises(samples.SampleError):
        samples.import_files(samples.CAT_CORRECT, "bad",
                             {"TOP": samples.collect_side_folder(str(tmp_path / "x" / "TOP"))})


def test_sample_editor_save(home, tmp_path, mapper):
    make_side(samples.sample_dir(samples.CAT_CORRECT, "S"), "TOP")
    rows = spec_edit.rows_for_side(os.path.join(samples.sample_dir(samples.CAT_CORRECT, "S"), "TOP"), mapper)
    r = [x for x in rows if x.light == "LIGHT1" and x.param_key == "2001"][0]
    assert r.label("2번조명") == "[2번조명] Unit_AU_C-Pad_Size(Pixel)"
    assert r.out_of_range("101") and not r.out_of_range("50")
    nc = [x for x in rows if x.light == "LIGHT1" and x.attr == "NodeCheck"][0]
    spec_edit.save_changes([(r, "55"), (nc, "0")])
    p = os.path.join(samples.sample_dir(samples.CAT_CORRECT, "S"), "TOP", "LIGHT1", "InspectionSpec.xml")
    out = read(p).decode()
    assert out == SPEC.replace(' Val="10.00000"', ' Val="55.00000"').replace(
        '<PNODE ID="1" NodeCheck="1">', '<PNODE ID="1" NodeCheck="0">')


# ---------------------------------------------------------------- 공유 동기화
def _spec(cat, name, root=None, light="LIGHT0", side="TOP"):
    return os.path.join(samples.sample_dir(cat, name, root), side, light, "InspectionSpec.xml")


def _as_pc(monkeypatch, tmp_path, name):
    """PC 한 대 = 자기 data 폴더 (견본, 동기화 기록)."""
    monkeypatch.setenv("PARAMCHECKER_HOME", str(tmp_path / name))
    os.makedirs(tmp_path / name, exist_ok=True)
    return str(tmp_path / name / "backup")


def test_auto_sync_between_two_pcs(monkeypatch, tmp_path):
    C = samples.CAT_CORRECT
    share = str(tmp_path / "share" / "ParamChecker")
    sroot = os.path.join(share, "specs")
    write(os.path.join(share, "mapping", "SpecParameter.xml"), "<P/>")

    # PC A: 견본 추가 -> 자동으로 올라감
    bk = _as_pc(monkeypatch, tmp_path, "A")
    make_side(samples.sample_dir(C, "S1"), "TOP")
    rep = sync.auto_sync(share, bk)
    assert rep.uploaded == [C + "/S1"] and rep.files == ["mapping/SpecParameter.xml"] and not rep.failed
    assert read(_spec(C, "S1", sroot)) == read(_spec(C, "S1"))

    # PC B: 시작하면 묻지 않고 받아옴
    bk = _as_pc(monkeypatch, tmp_path, "B")
    rep = sync.auto_sync(share, bk)
    assert rep.downloaded == [C + "/S1"] and rep.changed_local
    assert not sync.auto_sync(share, bk)               # 두 번째는 할 일 없음

    # PC B 에서 수정 -> 올라감
    write(_spec(C, "S1"), SPEC.replace("40.00000", "41.00000"))
    assert sync.auto_sync(share, bk).uploaded == [C + "/S1"]
    assert b"41.00000" in read(_spec(C, "S1", sroot))
    assert os.path.isdir(os.path.join(sroot, "_old", C))          # 공유의 이전 것은 보관

    # PC A: 다른 PC 에서 고친 것을 받음 (A 는 안 고쳤음), 이전 것은 백업
    bk = _as_pc(monkeypatch, tmp_path, "A")
    rep = sync.auto_sync(share, bk)
    assert rep.downloaded == [C + "/S1"] and b"41.00000" in read(_spec(C, "S1"))
    assert os.path.isdir(os.path.join(bk, "_sync"))

    # PC A 에서 이름변경(= 지우고 새로) -> B 에서도 바뀜
    samples.rename_sample(C, "S1", "S2")
    rep = sync.auto_sync(share, bk)
    assert rep.uploaded == [C + "/S2"] and rep.deleted_share == [C + "/S1"]
    assert samples.list_samples(C, sroot) == ["S2"]
    bk = _as_pc(monkeypatch, tmp_path, "B")
    rep = sync.auto_sync(share, bk)
    assert rep.downloaded == [C + "/S2"] and rep.deleted_local == [C + "/S1"]
    assert samples.list_samples(C) == ["S2"]
    assert os.path.isdir(os.path.join(bk, "_deleted_specs", C))   # 지운 것은 백업에 남음


def test_auto_sync_both_changed_newer_wins_and_new_pc_takes_share(monkeypatch, tmp_path):
    C = samples.CAT_CORRECT
    share = str(tmp_path / "share")
    sroot = os.path.join(share, "specs")
    bk = _as_pc(monkeypatch, tmp_path, "A")
    make_side(samples.sample_dir(C, "S"), "TOP")
    sync.auto_sync(share, bk)
    # 같은 견본을 공유(다른 PC)와 이 PC 에서 모두 고침 -> 나중에 고친 쪽
    write(_spec(C, "S", sroot), SPEC.replace("40.00000", "50.00000"))
    os.utime(_spec(C, "S", sroot), (1000, 1000))                  # 공유 쪽이 예전
    write(_spec(C, "S"), SPEC.replace("40.00000", "60.00000"))
    assert sync.auto_sync(share, bk).uploaded == [C + "/S"]
    assert b"60.00000" in read(_spec(C, "S", sroot))
    # 새로 설치한 PC: 같은 이름의 (기본) 견본이 있어도 공유본을 받는다
    bk = _as_pc(monkeypatch, tmp_path, "NEW")
    make_side(samples.sample_dir(C, "S"), "TOP")
    assert sync.auto_sync(share, bk).downloaded == [C + "/S"]
    assert b"60.00000" in read(_spec(C, "S"))
    # 공유에서 지워졌는데 이 PC 에서 그 사이 고쳤으면 고친 것을 살려서 다시 올린다
    shutil.rmtree(samples.sample_dir(C, "S", sroot))
    write(_spec(C, "S"), SPEC.replace("40.00000", "70.00000"))
    assert sync.auto_sync(share, bk).uploaded == [C + "/S"]


def test_receive_from_usb_folder_only_downloads(home, tmp_path):
    C = samples.CAT_CORRECT
    usb = str(tmp_path / "usb")
    make_side(samples.sample_dir(C, "U", os.path.join(usb, "specs")), "TOP")
    make_side(samples.sample_dir(C, "LOCAL"), "TOP")
    rep = sync.receive_from_folder(usb, str(home / "bk"))
    assert rep.downloaded == [C + "/U"] and not rep.uploaded
    assert samples.list_samples(C, os.path.join(usb, "specs")) == ["U"]      # USB 에 올리지 않음
    assert sorted(samples.list_samples(C)) == ["LOCAL", "U"]


def test_app_update_detection(tmp_path):
    app = tmp_path / "app"
    write(str(app / "ParamChecker.exe"), "exe")
    write(str(app / "version.txt"), "9.1.0\n")
    write(str(app / "CHANGELOG.md"), "# 변경 내역\n\n## 9.1.0 (2026-12-20)\n- 새 기능\n\n## 9.0.0\n- 이전\n\n## 1.0.0\n- 처음\n")
    new, notes = sync.app_update_available(str(app), "9.0.0")
    assert new == "9.1.0" and "새 기능" in notes and "이전" not in notes
    assert sync.app_update_available(str(app), "9.1.0") is None
    assert sync.app_update_available(str(tmp_path / "none"), "1.0.0") is None


def test_probe_error_message(tmp_path):
    with pytest.raises(sync.ShareError):
        sync.probe(str(tmp_path / "nope"))
    with pytest.raises(sync.ShareError):
        sync.probe("")


def test_updater_replaces_and_rolls_back(tmp_path, monkeypatch):
    import updater
    app = tmp_path / "app"
    write(str(app / "ParamChecker.exe"), "OLD")
    write(str(tmp_path / "stage" / "ParamChecker.exe"), "NEW")
    rc = updater.main(["--target", str(app / "ParamChecker.exe"), "--new", str(tmp_path / "stage" / "ParamChecker.exe"),
                       "--backup", str(tmp_path / "bk"), "--logs", str(tmp_path / "logs"),
                       "--old-version", "1.0.0", "--new-version", "1.1.0", "--no-start", "--no-selftest"])
    assert rc == 0 and read(str(app / "ParamChecker.exe")) == b"NEW"
    assert [f for f in os.listdir(str(tmp_path / "bk")) if f.startswith("ParamChecker_1.0.0_")]
    # selftest 실패 -> 이전 exe 로 복구
    # 가짜 exe(글자 파일)를 정말 실행하면 Windows 가 '지원되지 않는 16비트 응용 프로그램' 창을 띄우므로
    # 실행하지 않고 '확인 실패' 결과만 돌려준다
    monkeypatch.setattr(updater, "selftest", lambda exe: (False, "가짜 exe (테스트)"))
    write(str(tmp_path / "stage2" / "ParamChecker.exe"), "BROKEN")
    rc = updater.main(["--target", str(app / "ParamChecker.exe"), "--new", str(tmp_path / "stage2" / "ParamChecker.exe"),
                       "--backup", str(tmp_path / "bk"), "--logs", str(tmp_path / "logs"),
                       "--old-version", "1.1.0", "--new-version", "1.2.0", "--no-start"])
    assert rc == 1 and read(str(app / "ParamChecker.exe")) == b"NEW"
    log = open(os.path.join(str(tmp_path / "logs"), os.listdir(str(tmp_path / "logs"))[0]), encoding="utf-8").read()
    assert "이전 exe 로 복구함" in log


def test_default_sample_registered(home, tmp_path, monkeypatch):
    from paramchecker import paths
    res = tmp_path / "res"
    make_side(str(tmp_path / "z"), "BOTTOM")
    os.makedirs(res / "defaults")
    with zipfile.ZipFile(str(res / "defaults" / "BOTTOM.zip"), "w") as z:
        for l in ("LIGHT0", "LIGHT1", "LIGHT2"):
            z.write(str(tmp_path / "z" / "BOTTOM" / l / "InspectionSpec.xml"), "BOTTOM/%s/InspectionSpec.xml" % l)
    monkeypatch.setattr(paths, "resource_dir", lambda: str(res))
    assert samples.ensure_default_sample() == "기본 견본"
    assert samples.ensure_default_sample() is None
    assert samples.read_meta(samples.CAT_CORRECT, "기본 견본")["origin"] == "default"


def test_rename_and_delete_reach_every_pc_and_never_come_back(monkeypatch, tmp_path):
    """현장 오류: 이름변경했는데 다른 PC 에는 '추가' 로 보이거나 아예 반영 안 됨."""
    C = samples.CAT_CORRECT
    share = str(tmp_path / "share")
    sroot = os.path.join(share, "specs")
    pcs = {}
    for name in ("A", "B", "OFF"):                    # 세 PC 모두 같은 견본 S1 으로 시작
        pcs[name] = _as_pc(monkeypatch, tmp_path, name)
        make_side(samples.sample_dir(C, "S1"), "TOP")
        sync.auto_sync(share, pcs[name], host=name)

    # A 에서 이름변경 S1 -> S2
    _as_pc(monkeypatch, tmp_path, "A")
    samples.rename_sample(C, "S1", "S2")
    sync.auto_sync(share, pcs["A"], host="A")
    # B: 옛 이름은 지워지고 새 이름만 (추가로 보이지 않음)
    _as_pc(monkeypatch, tmp_path, "B")
    sync.auto_sync(share, pcs["B"], host="B")
    assert samples.list_samples(C) == ["S2"]
    # 꺼져 있던 PC 가 나중에 켜져도 S1 을 되살리지 않고 S2 로 바뀜
    _as_pc(monkeypatch, tmp_path, "OFF")
    sync.auto_sync(share, pcs["OFF"], host="OFF")
    assert samples.list_samples(C) == ["S2"]
    assert samples.list_samples(C, sroot) == ["S2"]
    # 누가 옛 패키지/옛 폴더를 공유 폴더에 복사해서 S1 이 다시 생겨도 치워진다
    make_side(samples.sample_dir(C, "S1", sroot), "TOP")
    sync.auto_sync(share, pcs["OFF"], host="OFF")
    assert samples.list_samples(C, sroot) == ["S2"] and samples.list_samples(C) == ["S2"]
    # 새로 설치한 PC 의 기본 견본(같은 이름 S1)도 되살아나지 않는다
    bk = _as_pc(monkeypatch, tmp_path, "NEWPC")
    make_side(samples.sample_dir(C, "S1"), "TOP")
    sync.auto_sync(share, bk, host="NEWPC")
    assert samples.list_samples(C) == ["S2"]
    # 삭제도 같다: B 에서 S2 삭제 -> 모두에서 사라짐
    _as_pc(monkeypatch, tmp_path, "B")
    samples.delete_sample(C, "S2", pcs["B"])
    sync.auto_sync(share, pcs["B"], host="B")
    for name in ("A", "OFF"):
        _as_pc(monkeypatch, tmp_path, name)
        sync.auto_sync(share, pcs[name], host=name)
        assert samples.list_samples(C) == []
    # 지운 이름으로 다시 추가하면 살아난다
    make_side(samples.sample_dir(C, "S2"), "TOP")
    assert sync.auto_sync(share, pcs["OFF"], host="OFF").uploaded == [C + "/S2"]
    _as_pc(monkeypatch, tmp_path, "B")
    sync.auto_sync(share, pcs["B"], host="B")
    assert samples.list_samples(C) == ["S2"]


def test_sample_sync_last_upload_wins_regardless_of_clock(monkeypatch, tmp_path):
    C = samples.CAT_CORRECT
    share = str(tmp_path / "share")
    a = _as_pc(monkeypatch, tmp_path, "A")
    make_side(samples.sample_dir(C, "S"), "TOP")
    sync.auto_sync(share, a, host="A")
    b = _as_pc(monkeypatch, tmp_path, "B")
    sync.auto_sync(share, b, host="B")
    # B 에서 고침 (B 의 파일 시각은 아주 옛날로) -> 그래도 B 가 나중에 올렸으므로 B 것이 이긴다
    write(_spec(C, "S"), SPEC.replace("40.00000", "77.00000"))
    os.utime(_spec(C, "S"), (1000, 1000))
    assert sync.auto_sync(share, b, host="B").uploaded == [C + "/S"]
    _as_pc(monkeypatch, tmp_path, "A")
    assert sync.auto_sync(share, a, host="A").downloaded == [C + "/S"]
    assert b"77.00000" in read(_spec(C, "S"))
