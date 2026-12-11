"""ParamChecker 시작점.  python main.py  /  ParamChecker.exe  /  ParamChecker.exe --selftest"""
import json
import os
import shutil
import sys


def selftest():
    """Updater 가 새 exe 를 확인할 때 쓴다: 화면 없이 모듈만 불러보고 끝낸다."""
    from paramchecker import compare, fixer, mapping, samples, shared, sync, xmlspec  # noqa: F401
    from paramchecker.gv import core, sync as gvsync  # noqa: F401
    from paramchecker.version import __version__
    import PySide6.QtWidgets  # noqa: F401
    if sys.stdout is not None:      # 창 모드 exe 는 stdout 이 없을 수 있다
        print("ParamChecker %s OK" % __version__)
    return 0


def first_run_setup():
    from paramchecker import i18n, paths, samples
    for d in (paths.data_dir(), paths.mapping_dir(), paths.logs_dir(), paths.backup_root(),
              os.path.join(paths.specs_dir(), samples.CAT_CORRECT), os.path.join(paths.specs_dir(), samples.CAT_RELAX)):
        os.makedirs(d, exist_ok=True)
    i18n.install_defaults()
    src = os.path.join(paths.resource_dir(), "mapping")
    if os.path.isdir(src):
        for fn in os.listdir(src):
            dst = os.path.join(paths.mapping_dir(), fn)
            if fn.lower().endswith(".xml") and not os.path.isfile(dst):
                shutil.copy2(os.path.join(src, fn), dst)
    return samples.ensure_default_sample()


def main():
    if "--selftest" in sys.argv:
        return selftest()
    from PySide6.QtWidgets import QApplication
    from paramchecker import config, i18n, logger, paths
    from paramchecker.ui.common import app_font, message
    from paramchecker.ui.main_window import MainWindow, maybe_copy_local
    from paramchecker.version import __version__

    app = QApplication(sys.argv)
    app.setFont(app_font(14))
    if maybe_copy_local(None):
        return 0
    default = first_run_setup()
    cfg = config.load()
    i18n.set_lang(cfg.get("language", "ko"))
    if "--reset-password" in sys.argv:       # 비밀번호를 잊었을 때: 13대 모두 7777 로
        from paramchecker.shared import Shared
        st = Shared(cfg).reset_password()
        logger.log("PASSWORD", "비밀번호 초기화 (--reset-password, 공유 동기화: %s)" % st)
        message(None, "ok" if st == "ok" else "warn", i18n.t("pw_title"), i18n.t("pw_reset_done" if st == "ok" else "pw_reset_local"))
        return 0
    w = MainWindow(cfg)
    logger.log("START", "ParamChecker %s 시작 (%s)" % (__version__, paths.app_dir()))
    if default:
        logger.log("SAMPLE_ADD", "기본 견본 등록: %s" % default)
        w.reload_samples(default)
    w.show()          # 창 모드 (크기는 설정 → 창 크기, 13대 공통)

    marker = os.path.join(paths.app_dir(), "update_result.json")
    if os.path.isfile(marker):
        try:
            with open(marker, "r", encoding="utf-8") as f:
                r = json.load(f)
            os.remove(marker)
            if r.get("code") == 0:
                logger.log("UPDATE", "업데이트 완료 %s -> %s" % (r.get("old"), r.get("new")))
                message(w, "ok", i18n.t("update_check_btn"), i18n.t("update_done", v=__version__))
            else:
                logger.log("UPDATE", "업데이트 실패, 이전 버전 복구 (%s)" % r)
                message(w, "error", i18n.t("update_check_btn"), i18n.t("update_restored", v=r.get("new")))
        except (OSError, ValueError):
            pass
    from PySide6.QtCore import QTimer
    QTimer.singleShot(800, lambda: w.check_share(manual=False))
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
