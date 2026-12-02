"""(관리자) 13대 공통 비밀번호를 초기 비밀번호(1234)로 되돌린다. 사용: python reset_password.py"""
import sys

import lgv_sync as sync

if __name__ == "__main__":
    d = sync.load_site().get("shared_dir", "")
    if not d or not sync.reachable(d):
        print(f"공유 폴더에 연결할 수 없습니다: {d}")
        sys.exit(1)
    sync.reset_key(d, "password")
    print("초기화했습니다. 각 PC 는 메인 화면으로 돌아오거나 다시 켜면 비밀번호가 1234 가 됩니다.")
