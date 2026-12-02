"""时区引擎锚点与切片语义测试（题目给定的两个偏移表例子必须精确命中）。"""

from __future__ import annotations

import pytest

from app import tzengine as tz


@pytest.fixture(scope="module")
def table():
    return tz.load_table()


@pytest.fixture(scope="module")
def alpha(table):
    return tz.get_zone(table, "FIC-ALPHA")


def test_table_has_exact_anchor_transitions(alpha):
    seg = alpha.segments
    assert [(s.start_utc_min, s.end_utc_min, s.offset_min) for s in seg[:3]] == [
        (-720, 120, 60),
        (120, 300, 120),
        (300, 1058400, 60),
    ]
    assert alpha.offset_at(119) == 60
    assert alpha.offset_at(120) == 120
    assert alpha.offset_at(299) == 120
    assert alpha.offset_at(300) == 60


def test_gap_local_180_240_has_zero_solutions(alpha):
    for m in (180, 200, 239):
        assert tz.resolve_local(alpha, m) == []
    # 边界外侧唯一解
    assert [(c.utc_min, c.offset_min) for c in tz.resolve_local(alpha, 179)] == [(119, 60)]
    assert [(c.utc_min, c.offset_min) for c in tz.resolve_local(alpha, 240)] == [(120, 120)]


def test_fold_local_360_420_has_two_solutions_with_exact_utc(alpha):
    for m in (360, 390, 419):
        cands = tz.resolve_local(alpha, m)
        assert len(cands) == 2
    at_390 = tz.resolve_local(alpha, 390)
    assert [(c.utc_min, c.offset_min, c.segment_index) for c in at_390] == [
        (270, 120, 1),  # 早一次：UTC 04:30Z，+120
        (330, 60, 2),   # 晚一次：UTC 05:30Z，+60
    ]
    # 区间右端点 420 只属于新段（半开）
    assert [(c.utc_min, c.offset_min) for c in tz.resolve_local(alpha, 420)] == [(360, 60)]


def test_resolve_or_raise_choice_semantics(alpha):
    # 零解拒绝
    with pytest.raises(tz.NonexistentLocalTime):
        tz.resolve_or_raise(alpha, "2026-01-01", 3 * 60 + 30)  # 03:30 = 210
    # 两解不选 -> Ambiguous
    with pytest.raises(tz.AmbiguousLocalTime) as ei:
        tz.resolve_or_raise(alpha, "2026-01-01", 6 * 60 + 30)
    assert [c.utc_min for c in ei.value.candidates] == [270, 330]
    # 显式选择
    early = tz.resolve_or_raise(alpha, "2026-01-01", 390, "earlier")
    late = tz.resolve_or_raise(alpha, "2026-01-01", 390, "later")
    assert (early.utc_min, early.offset_min) == (270, 120)
    assert (late.utc_min, late.offset_min) == (330, 60)
    explicit = tz.resolve_or_raise(alpha, "2026-01-01", 390, 330)
    assert explicit.utc_min == 330


def test_out_of_coverage_does_not_fallback(alpha):
    with pytest.raises(tz.OutOfCoverage):
        alpha.offset_at(1_000_000_000)
    with pytest.raises(tz.OutOfCoverage):
        alpha.offset_at(-100_000)


def test_day_anomalies_exact_bands(alpha):
    anomalies = tz.day_anomalies(alpha, "2026-01-01")
    kinds = [(a["kind"], a["start_min"], a["end_min"]) for a in anomalies]
    assert ("gap", 180, 240) in kinds
    assert ("fold", 360, 420) in kinds
    fold = next(a for a in anomalies if a["kind"] == "fold")
    # 异常报告用区间起点 +1（墙钟 361）探测反解：361-120=241、361-60=301
    assert {c["utc_min"] for c in fold["candidates"]} == {241, 301}


def test_cross_midnight_slices_keep_utc_local_consistency(alpha):
    # 2026-01-01 23:30 -> 2026-01-02 00:30 => UTC [1350,1410)
    s = tz.resolve_date_time(alpha, "2026-01-01", 23 * 60 + 30)[0].utc_min
    e = tz.resolve_date_time(alpha, "2026-01-02", 30)[0].utc_min
    assert (s, e) == (1350, 1410)
    sl1 = tz.slice_event_to_day("X", s, e, alpha, "2026-01-01")
    sl2 = tz.slice_event_to_day("X", s, e, alpha, "2026-01-02")
    assert sl1 is not None and sl2 is not None
    assert sl1.date == "2026-01-01" and sl2.date == "2026-01-02"
    # 每片 UTC 起止与墙钟起止严格对应（同一段线性平移）
    for sl, day_start in ((sl1, 0), (sl2, 1440)):
        for p in sl.geometry:
            assert p.start_local_min - p.start_utc_min == p.offset_min
            assert p.end_local_min - p.end_utc_min == p.offset_min
        assert sl.start_utc_min < sl.end_utc_min
    # 日界处无缝拼接
    assert sl1.end_utc_min == sl2.start_utc_min == 1380
    assert sl1.start_local_min == 1410 and sl1.end_local_min == 1440
    assert sl2.start_local_min == 1440 and sl2.end_local_min == 1470


def test_long_spanning_meeting_has_three_geometry_pieces(alpha):
    sl = tz.slice_event_to_day("L", 0, 1380, alpha, "2026-01-01")
    assert sl is not None
    assert [(p.start_local_min, p.end_local_min, p.offset_min) for p in sl.geometry] == [
        (60, 180, 60),
        (240, 420, 120),
        (360, 1440, 60),
    ]


def test_beta_projection_differs_from_alpha(table):
    beta = tz.get_zone(table, "FIC-BETA")
    # Beta 10:00 = local_min 600 -> utc 180；同一 UTC 在 Alpha 投影为墙钟 300 (05:00)
    c = tz.resolve_date_time(beta, "2026-01-01", 10 * 60)[0]
    assert c.utc_min == 180
    in_alpha = tz.utc_to_local(tz.get_zone(table, "FIC-ALPHA"), 180)
    assert in_alpha["local_min"] == 300 and in_alpha["minute_of_day"] == 300
    in_beta = tz.utc_to_local(beta, 180)
    assert in_beta["local_min"] == 600


def test_half_open_overlap_rule():
    assert tz.intervals_overlap_utc(0, 60, 60, 120) is False  # 首尾相接
    assert tz.intervals_overlap_utc(0, 61, 60, 120) is True
