import json
import tempfile
from pathlib import Path

from paramchecker.gv import sync as s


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


def test_admin_password_reset_reaches_all_pcs():
    d = tempfile.mkdtemp()
    a = cfg_with(["Top"], password={"salt": "00", "hash": "x"})
    s.sync(a, d, "A", now="2026-01-01T10:00:00")
    s.reset_key(d, "password")
    s.sync(a, d, "A", now="2000-01-01T00:00:00")
    assert "password" not in a


def test_clock_skew_does_not_revert_newer_change():
    """시계가 늦은 PC 에서 나중에 바꾼 값도 이겨야 한다 (창 크기가 다른 PC 에 안 가고 되돌아가던 문제)."""
    d = tempfile.mkdtemp()
    a, b = cfg_with(["Top"]), cfg_with(["Top"])
    s.sync(a, d, "A", now="2026-01-01T10:00:00")
    s.sync(b, d, "B", now="2026-01-01T10:00:00")
    b["window"] = {"w": 1000, "h": 700, "locked": False}            # B 시계는 빠름 (12:00)
    s.sync(b, d, "B", now="2026-01-01T12:00:00")
    s.sync(a, d, "A", now="2026-01-01T09:00:00")
    assert a["window"]["w"] == 1000
    a["window"] = {"w": 1600, "h": 900, "locked": True}             # 그 뒤 A(시계 느림, 09:01)에서 바꿈
    assert s.sync(a, d, "A", now="2026-01-01T09:01:00") == "ok"
    assert a["window"]["w"] == 1600                                 # 되돌아가지 않음
    s.sync(b, d, "B", now="2026-01-01T12:05:00")
    assert b["window"] == {"w": 1600, "h": 900, "locked": True}     # B 에도 반영


def test_offline_change_is_kept_until_next_connection():
    d = tempfile.mkdtemp()
    a = cfg_with(["Top"])
    s.sync(a, d, "A")
    a["window"] = {"w": 1200, "h": 800, "locked": False}
    assert s.sync(a, str(Path(d) / "missing"), "A") == "offline"
    assert a["sync"]["pending"]["window"]["w"] == 1200               # 올릴 것으로 남아 있음
    assert s.sync(a, d, "A") == "ok" and not a["sync"]["pending"]
    b = cfg_with(["Top"])
    s.sync(b, d, "B")
    assert b["window"]["w"] == 1200
