"""13대 PC 공통 설정: 비밀번호(초기 7777), 창 크기, 옛 LightGV 설정에서 넘어오기."""
import json
import os
import time

from paramchecker import shared as SH
from paramchecker.gv import core as gvcore


def pc(monkeypatch, tmp_path, name, share):
    """PC 한 대 = 자기 data 폴더 + 같은 공유 폴더."""
    monkeypatch.setenv("PARAMCHECKER_HOME", str(tmp_path / name))
    os.makedirs(tmp_path / name, exist_ok=True)
    return SH.Shared({"update_dir": str(share), "update_subdir": "ParamChecker"})


def test_initial_password_is_7777_and_old_lightgv_password_is_dropped(home):
    os.makedirs(os.path.dirname(gvcore.config_path()), exist_ok=True)
    old = {"item_list": {"BT": [{"name": "X", "preset": "BT_TOP", "file": ""}]}}
    gvcore.set_password(old, "1234")                   # 옛 LightGV 비밀번호
    old["sync"] = {"base": {}}
    gvcore.config_path().write_text(json.dumps(old), encoding="utf-8")
    s = SH.Shared({"update_dir": ""})
    assert s.verify_password("7777") and not s.verify_password("1234")
    assert s.cfg["item_list"]["BT"][0]["name"] == "X"     # 항목 목록은 그대로
    assert "sync" not in s.cfg
    s.set_password("4321")
    s2 = SH.Shared({"update_dir": ""})                    # 다시 켜도 옛 값으로 되돌아가지 않는다
    assert s2.verify_password("4321") and not s2.verify_password("7777")


def test_password_and_window_reach_other_pcs(monkeypatch, tmp_path):
    share = tmp_path / "share"
    share.mkdir()
    a = pc(monkeypatch, tmp_path, "pcA", share)
    assert a.sync() == "ok"
    assert os.path.isdir(share / "ParamChecker" / "shared")
    a.set_password("9999")
    a.set_window(1280, 800, True)

    b = pc(monkeypatch, tmp_path, "pcB", share)
    assert b.window() == {"w": 0, "h": 0, "locked": False}
    assert b.sync() == "ok"
    assert b.verify_password("9999") and not b.verify_password("7777")
    assert b.window() == {"w": 1280, "h": 800, "locked": True}

    time.sleep(1.1)                                      # 기록 시각은 초 단위
    b.set_window(1600, 900, False)                       # 나중에 바꾼 값이 이긴다
    monkeypatch.setenv("PARAMCHECKER_HOME", str(tmp_path / "pcA"))
    assert a.sync() == "ok"
    assert a.window() == {"w": 1600, "h": 900, "locked": False}


def test_offline_share_keeps_working(home):
    s = SH.Shared({"update_dir": str(home / "nowhere"), "update_subdir": "ParamChecker"})
    assert s.sync() == "offline"
    assert s.verify_password("7777")
    assert s.set_window(1000, 700, False) == "offline"
    assert SH.Shared({"update_dir": ""}).window()["w"] == 1000      # 이 PC 에는 저장됨


def test_global_password_check_uses_shared(home):
    from paramchecker import config
    cfg = config.load()
    SH.set_current(None)
    assert SH.verify_password(cfg, "7777")                # PC 설정 초기값도 7777
    s = SH.Shared({"update_dir": ""})
    s.set_password("2468")
    SH.set_current(s)
    try:
        assert SH.verify_password(cfg, "2468") and not SH.verify_password(cfg, "7777")
    finally:
        SH.set_current(None)


def test_reset_password_reaches_other_pcs(monkeypatch, tmp_path):
    share = tmp_path / "share"
    share.mkdir()
    a = pc(monkeypatch, tmp_path, "pcA", share)
    a.set_password("1111")
    b = pc(monkeypatch, tmp_path, "pcB", share)
    b.sync()
    assert b.verify_password("1111")
    time.sleep(1.1)
    assert b.reset_password() == "ok"                   # 잊어버린 PC 에서 초기화
    monkeypatch.setenv("PARAMCHECKER_HOME", str(tmp_path / "pcA"))
    a.sync()
    assert a.verify_password("7777") and not a.verify_password("1111")
