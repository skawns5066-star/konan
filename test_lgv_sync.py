import json
import tempfile
from pathlib import Path

import lgv_sync as s


def cfg_with(items, **kw):
    c = {"item_list": {"BT": [{"name": n, "preset": "BT_TOP", "file": ""} for n in items], "ABF": []}, "targets": {}}
    c.update(kw)
    return c


def names(c, kind="BT"):
    return [i["name"] for i in c["item_list"][kind]]


def test_add_on_one_pc_appears_on_others_and_deletes_propagate():
    d = tempfile.mkdtemp()
    a, b = cfg_with(["Top", "Bottom"]), cfg_with(["Top", "Bottom"])
    assert s.sync(a, d, "A", now="2026-01-01T10:00:00") == "ok"
    assert s.sync(b, d, "B", now="2026-01-01T10:00:01") == "ok"
    a["item_list"]["BT"].append({"name": "New", "preset": "BT_TOP", "file": "", "custom": {"label": "New"}})
    a["targets"]["M|BT|Top|1|0|R"] = 150
    s.sync(a, d, "A", now="2026-01-01T10:01:00")
    s.sync(b, d, "B", now="2026-01-01T10:02:00")
    assert names(b) == ["Top", "Bottom", "New"] and b["item_list"]["BT"][2]["custom"] == {"label": "New"}
    assert b["targets"] == {"M|BT|Top|1|0|R": 150}
    del b["item_list"]["BT"][1]                                  # B 에서 Bottom 삭제
    s.sync(b, d, "B", now="2026-01-01T10:03:00")
    s.sync(a, d, "A", now="2026-01-01T10:04:00")
    assert names(a) == ["Top", "New"]
    # 처음 동기화하는 PC 는 기본 목록을 가지고 있어도 지워진 항목을 되살리지 않는다
    c = cfg_with(["Top", "Bottom"])
    s.sync(c, d, "C", now="2026-01-01T10:05:00")
    assert names(c) == ["Top", "New"]


def test_offline_changes_merge_later_without_losing_other_pcs_changes():
    d = tempfile.mkdtemp()
    a, b = cfg_with(["Top"]), cfg_with(["Top"])
    s.sync(a, d, "A", now="2026-01-01T10:00:00")
    s.sync(b, d, "B", now="2026-01-01T10:00:01")
    a["item_list"]["BT"].append({"name": "OfflineA", "preset": "BT_TOP", "file": ""})
    assert s.sync(a, str(Path(d) / "missing"), "A", now="2026-01-01T11:00:00") == "offline"   # 공유 폴더 없음
    b["item_list"]["BT"].append({"name": "OnlineB", "preset": "BT_TOP", "file": ""})
    b["password"] = {"salt": "00", "hash": "x"}
    s.sync(b, d, "B", now="2026-01-01T11:10:00")
    s.sync(a, d, "A", now="2026-01-01T12:00:00")                # 다시 연결
    s.sync(b, d, "B", now="2026-01-01T12:01:00")
    assert set(names(a)) == set(names(b)) == {"Top", "OfflineA", "OnlineB"}
    assert a["password"] == {"salt": "00", "hash": "x"}
    assert json.loads((Path(d) / s.SHARED_FILE).read_text(encoding="utf-8"))["map"]


def test_no_shared_dir_means_standalone():
    c = cfg_with(["Top"])
    assert s.sync(c, "", "A") == "off" and names(c) == ["Top"]


def test_publish_check_apply_update_with_hash_check_and_backup():
    app, rel, new = (Path(tempfile.mkdtemp()) for _ in range(3))
    (app / "light_gv_tool.py").write_text("VERSION = '1'", encoding="utf-8")
    (new / "light_gv_tool.py").write_text("VERSION = '2'", encoding="utf-8")
    (new / "presets.json").write_text("{}", encoding="utf-8")
    s.publish(rel, "2026.12.2-12", ["light_gv_tool.py", "presets.json"], new, "memo")
    try:
        s.publish(rel, "2026.12.2-12", ["presets.json"], new)
        assert False, "same version must be refused"
    except ValueError:
        pass
    assert s.check_update(str(rel), "2026.12.2-12") is None
    info = s.check_update(str(rel), "2026.12.1-11")
    assert info["notes"] == "memo"
    (rel / "presets.json").write_text("{broken", encoding="utf-8")           # 배포 도중 바뀐 파일 -> 해시 불일치
    try:
        s.apply_update(rel, info, app, "1")
        assert False
    except ValueError:
        pass
    assert (app / "light_gv_tool.py").read_text(encoding="utf-8") == "VERSION = '1'"   # 그대로
    (rel / "presets.json").write_text("{}", encoding="utf-8")
    assert s.apply_update(rel, info, app, "1") == 2
    assert (app / "light_gv_tool.py").read_text(encoding="utf-8") == "VERSION = '2'"
    assert (app / "_backup_1" / "light_gv_tool.py").read_text(encoding="utf-8") == "VERSION = '1'"
    assert s.version_tuple("2026.12.10-3") > s.version_tuple("2026.12.2-12")


def test_bat_files_are_never_self_updated():
    info = {"files": {"LightGV.bat": "x", "../evil.py": "x"}}
    app, rel = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
    assert s.apply_update(rel, info, app) == 0


def test_admin_password_reset_reaches_all_pcs():
    d = tempfile.mkdtemp()
    a = cfg_with(["Top"], password={"salt": "00", "hash": "x"})
    s.sync(a, d, "A", now="2026-01-01T10:00:00")
    s.reset_key(d, "password")
    s.sync(a, d, "A", now="2000-01-01T00:00:00")
    assert "password" not in a
