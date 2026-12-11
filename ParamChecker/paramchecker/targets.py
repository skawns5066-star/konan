"""검사 대상 폴더 찾기 / PC IP 로 TOP·BOTTOM 판별."""
import os
import re
import socket
import subprocess
import sys


def find_model_folders(root, model):
    """root 안에서 '모델명-숫자' 폴더 목록 [(번호, 폴더이름, 전체경로)] 을 번호 큰 순서로."""
    model = (model or "").strip()
    if not model or not os.path.isdir(root):
        return []
    pat = re.compile(r"^" + re.escape(model) + r"-(\d+)$", re.IGNORECASE)
    out = []
    try:
        names = os.listdir(root)
    except OSError:
        return []
    for name in names:
        m = pat.match(name)
        full = os.path.join(root, name)
        if m and os.path.isdir(full):
            out.append((int(m.group(1)), name, full))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return out


def find_latest(root, model):
    lst = find_model_folders(root, model)
    return lst[0] if lst else None


# ---------------------------------------------------------------- IP
def local_ipv4s():
    """이 PC 네트워크 어댑터의 IPv4 주소들 (중복 제거, 순서 유지)."""
    ips = []

    def add(ip):
        if ip and ip not in ips and not ip.startswith("127."):
            ips.append(ip)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            add(info[4][0])
    except OSError:
        pass
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            add(ip)
    except OSError:
        pass
    try:
        import psutil  # 있으면 사용 (필수 아님)
        for addrs in psutil.net_if_addrs().values():
            for a in addrs:
                if a.family == socket.AF_INET:
                    add(a.address)
    except Exception:
        pass
    if sys.platform.startswith("win"):
        try:
            out = subprocess.run(["ipconfig"], capture_output=True, timeout=5,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
            text = out.decode("cp949", "replace") if isinstance(out, bytes) else out
            for ip in re.findall(r"IPv4[^:\n]*:\s*([\d.]+)", text):
                add(ip)
        except Exception:
            pass
    return ips


def detect_station(ip_map, ips=None):
    """ip_map: [{"ip","line","side","index"}...] -> 일치 항목(dict) 또는 None."""
    ips = local_ipv4s() if ips is None else ips
    by_ip = {str(e.get("ip", "")).strip(): e for e in ip_map}
    for ip in ips:
        if ip in by_ip:
            return dict(by_ip[ip])
    return None
