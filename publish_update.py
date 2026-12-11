"""(관리자) 새 버전을 배포 폴더(site.json 의 release_dir)에 올린다. 13대 PC 는 다음 실행/메인 화면 복귀 때 스스로 업데이트한다.

사용: 새 버전 파일이 있는 폴더에서  python publish_update.py ["변경 내용 메모"] [--to 배포폴더]
     (업데이트배포.bat 을 더블클릭해도 된다)
설치용 파일(설치.bat, LightGV.bat, 실행.bat)도 같이 올려서, 새 PC 는 배포 폴더의 설치.bat 만 실행하면 된다.
"""
import re
import shutil
import sys
from pathlib import Path

import lgv_sync as sync
import light_spec_core as core


def main(argv):
    here = Path(__file__).resolve().parent
    to = argv[argv.index("--to") + 1] if "--to" in argv else sync.load_site(here).get("release_dir", "")
    notes = " ".join(a for i, a in enumerate(argv) if not a.startswith("--") and (i == 0 or argv[i - 1] != "--to"))
    if not to:
        print("site.json 에 release_dir 이 없습니다.")
        return 1
    versions = {f: re.search(r'^VERSION = "([^"]+)"', (here / f).read_text(encoding="utf-8"), re.M).group(1)
                for f in ("light_gv_tool.py", "light_spec_core.py", "i18n.py", "lgv_sync.py")}
    if len(set(versions.values())) > 1:
        print(f"프로그램 파일 버전이 서로 다릅니다: {versions} — 같은 버전으로 맞춘 뒤 배포하세요.")
        return 1
    try:
        hashes = sync.publish(to, core.VERSION, sync.PROGRAM_FILES, here, notes)
    except (OSError, ValueError) as ex:
        print(f"배포 실패: {ex}")
        return 1
    for n in sync.INSTALL_FILES:
        if (here / n).exists():
            shutil.copy2(here / n, Path(to) / n)
    print(f"배포 완료: v{core.VERSION} -> {to}  (파일 {len(hashes)}개)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
