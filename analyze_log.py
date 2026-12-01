"""튜닝 시도 로그(logs/tuning_log.csv)로 보정 계산(반응 지수)을 점검/재추정한다.

사용:  python analyze_log.py [로그.csv ...]          # 현재 상태 점검 + 쓰레기 제외 내역
       python analyze_log.py --fit [로그.csv ...]    # 조명·색별 권장 지수 + 교차검증(현재 지수와 비교)
여러 PC 의 로그 파일을 같이 넘기면 합쳐서 분석한다.

'보정(correct) → 다음 측정' 한 쌍마다 실측 지수 e = ln(GV 비) / ln(앵커 파라미터 비) 를 구한다.
아래는 쓰레기 로그로 보고 버린다 (사유별 개수를 출력):
  · 파라미터를 올렸는데 GV 가 내려가거나 그 반대 (방향 반대)
  · 두 측정 사이에 값을 사람이 따로 바꾼 경우 (보정 후 파라미터 ≠ 다음 측정 때 파라미터)
  · GV 가 포화(250 이상)이거나 0 이하
  · 두 측정 사이가 6시간 넘게 벌어진 경우 (다른 작업)
  · 파라미터 변화가 8% 미만 (측정 노이즈가 지수를 좌우)
"""
import csv
import math
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

MAX_GAP_H, MIN_STEP, SAT_GV = 6, 0.08, 250


def load(paths):
    rows = []
    for p in paths:
        with open(p, newline="", encoding="utf-8-sig") as f:
            rows += list(csv.DictReader(f))
    return rows


def _t(s):
    return datetime.strptime(s, "%Y-%m-%d %H:%M:%S")


def cycles(rows):
    """같은 (PC, 모델, 항목, 조명 키, 소재)의 시도들을 시간순으로 묶는다."""
    groups = defaultdict(list)
    for r in rows:
        groups[(r["pc"], r["model"], r["item"], r["key"], r["material"])].append(r)
    for g in groups.values():
        g.sort(key=lambda r: r["time"])
        yield g


def pairs(rows):
    """(쓸 수 있는 쌍 목록, 버린 사유 Counter). 쌍: dict(kind, light, ch, item, pc, model, e, dp, ga, gb, used)"""
    out, drop = [], Counter()
    for g in cycles(rows):
        for a, b in zip(g, g[1:]):
            if a["action"] != "correct":
                continue
            if b["action"] not in ("correct", "ok", "ok_manual", "no_change"):
                drop["사이에 수동 수정(fix)"] += 1
                continue
            try:
                if (_t(b["time"]) - _t(a["time"])).total_seconds() > MAX_GAP_H * 3600:
                    drop["시간 간격 큼(다른 작업)"] += 1
                    continue
                if b["params_before"] != a["params_after"]:
                    drop["보정값과 다른 값으로 측정(수동 변경)"] += 1
                    continue
                ga, gb = float(a["cur_gv"]), float(b["cur_gv"])
                pa, pb = float(a["anchor_before"]), float(a["anchor_after"])
            except (ValueError, KeyError):
                drop["숫자 아님"] += 1
                continue
            if pa <= 0 or pb <= 0 or pa == pb or min(ga, gb) <= 0:
                drop["파라미터 안 바뀜/0"] += 1
                continue
            if max(ga, gb) >= SAT_GV:
                drop["GV 포화(250 이상)"] += 1
                continue
            dp, dg = math.log(pb / pa), math.log(gb / ga)
            if dp * dg <= 0:
                drop["방향 반대(올렸는데 낮아짐/그 반대)"] += 1
                continue
            if abs(dp) < MIN_STEP:
                drop["파라미터 변화 너무 작음"] += 1
                continue
            out.append({"kind": a["kind"], "light": int(a["light"]), "ch": a["ch"], "item": a["item"], "pc": a["pc"],
                        "model": a["model"], "e": dg / dp, "dp": dp, "ga": ga, "gb": gb, "pa": pa, "pb": pb,
                        "used": float(a["exponent"] or 0)})
    return out, drop


def recommend(ps):
    """권장 지수: 조명·색별 중앙값(기본) + 탑/바텀 차이가 큰 조명은 항목별(각 10회 이상, 차이 0.1 이상)."""
    by = defaultdict(list)
    for p in ps:
        by[(p["kind"], p["light"], p["ch"])].append(p)
    base, group = {}, {}
    for k, v in by.items():
        base[k] = statistics.median(p["e"] for p in v)
        items = defaultdict(list)
        for p in v:
            items[p["item"]].append(p["e"])
        big = {i: statistics.median(e) for i, e in items.items() if len(e) >= 10}
        if len(big) >= 2 and max(big.values()) - min(big.values()) >= 0.1:
            group[k] = big
    return base, group, by


def hit_stats(ps, exp_of):
    errs = [abs(p["gb"] - p["ga"] * (p["pb"] / p["pa"]) ** exp_of(p)) for p in ps]
    return statistics.median(errs), 100 * sum(x <= 10 for x in errs) / len(errs)


def crossval(ps):
    """PC·모델 단위로 빼고 나머지로 지수를 구해 빠진 쪽을 맞혀 본다 (과적합 방지). 현재 지수 vs 로그 재추정 비교."""
    cur = lambda p: max(p["used"], 0.08)
    groups = sorted({(p["pc"], p["model"]) for p in ps})
    err_new = []
    for g in groups:
        tr = [p for p in ps if (p["pc"], p["model"]) != g]
        te = [p for p in ps if (p["pc"], p["model"]) == g]
        base, grp, _ = recommend(tr)
        for p in te:
            k = (p["kind"], p["light"], p["ch"])
            e = grp.get(k, {}).get(p["item"], base.get(k, p["used"]))
            err_new.append(abs(p["gb"] - p["ga"] * (p["pb"] / p["pa"]) ** max(e, 0.08)))
    return hit_stats(ps, cur), (statistics.median(err_new), 100 * sum(x <= 10 for x in err_new) / len(err_new))


def main(argv):
    fit = "--fit" in argv
    paths = [a for a in argv if not a.startswith("--")] or [str(Path("logs") / "tuning_log.csv")]
    rows = load(paths)
    ps, drop = pairs(rows)
    print(f"로그 {len(rows)}행 → 보정→재측정 쌍 중 사용 {len(ps)}개")
    for why, n in drop.most_common():
        print(f"  버림 {n:4d}  {why}")
    if not ps:
        print("아직 쓸 수 있는 '보정 → 재측정' 기록이 없습니다.")
        return
    base, group, by = recommend(ps)
    print(f"\n{'종류':4s} {'조명':4s} {'채널':4s} {'쌍':>4s} {'실측 중앙값':>11s} {'사용한 지수':>10s}")
    for k in sorted(by):
        print(f"{k[0]:4s} {k[1]:<4d} {k[2]:4s} {len(by[k]):4d} {base[k]:11.2f} {statistics.median(p['used'] for p in by[k]):10.2f}")
    if fit:
        (m0, h0), (m1, h1) = crossval(ps)
        print(f"\n교차검증(PC·모델별로 빼고 예측): 현재 지수 GV 오차 중앙값 {m0:.1f}, ±10 이내 {h0:.0f}%  →  로그 재추정 {m1:.1f}, {h1:.0f}%")
        print("\n# light_spec_core.py DEFAULT_EXPONENTS (종류, Page index = 조명번호-1, 색): 지수")
        for k in sorted(base):
            print(f'    ("{k[0]}", {k[1] - 1}, "{k[2]}"): {base[k]:.2f},')
        for k, d in sorted(group.items()):
            print(f"# 항목별로 다름 {k}: " + ", ".join(f"{i}={v:.2f}" for i, v in d.items()) + "  → GROUP_EXPONENTS")


if __name__ == "__main__":
    main(sys.argv[1:])
