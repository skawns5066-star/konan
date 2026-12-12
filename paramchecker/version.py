"""버전 번호는 여기 한 곳에서만 관리한다 (build.bat 가 version.txt 를 이 값으로 만든다)."""
__version__ = "1.1.2"


def parse_version(text):
    """'1.2.0' -> (1, 2, 0). 숫자가 아닌 부분은 무시한다."""
    parts = []
    for p in str(text).strip().split("."):
        digits = "".join(ch for ch in p if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)
