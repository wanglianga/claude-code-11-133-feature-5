"""区间分栏布局测试：排序键、最小可用列、组宽、半开边界、重排差异与拆组。"""

from __future__ import annotations

from app.layout import LayoutItem, layout_day, relayout_diff, validate_layout_no_occlusion


def _items(spec):
    """spec: list of (key, event_no, start, end)."""
    return [
        LayoutItem(key=k, event_uid=f"uid-{k}", event_no=no, start=s, end=e, title=k)
        for k, no, s, e in spec
    ]


def test_sorted_tiebreak_and_smallest_available_column():
    # 三个同时段片段：排序按 (start,end,event_no)；事件号小的先拿列 0
    report = layout_day(_items([("b", 2, 600, 660), ("a", 1, 600, 660), ("c", 3, 600, 660)]))
    a = report["assignments"]
    assert a["a"]["col"] == 0 and a["b"]["col"] == 1 and a["c"]["col"] == 2
    assert report["groups"][0]["max_columns"] == 3
    assert validate_layout_no_occlusion(report) == []


def test_end_equals_next_start_reuses_column():
    # A [600,660)，B [660,720)：首尾相接不算交叠，B 应复用列 0，且同组？
    # 交叠图中二者不相连 -> 两个连通组，各自 col0/cols1。
    report = layout_day(_items([("A", 1, 600, 660), ("B", 2, 660, 720)]))
    assert validate_layout_no_occlusion(report) == []
    assert len(report["groups"]) == 2
    assert report["assignments"]["A"]["col"] == 0
    assert report["assignments"]["B"]["col"] == 0


def test_dense_cluster_with_bridge_and_long_meeting():
    """复刻种子日拓扑：长会 L 贯穿 + 早间 6 片段 + 晚间 4 片段。"""
    spec = [
        ("L", 1, 60, 1440),
        ("A1", 2, 370, 400),
        ("A2", 3, 370, 400),
        ("B0", 4, 395, 445),
        ("M3", 5, 435, 480),
        ("M4", 6, 465, 510),
        ("M5", 7, 480, 510),
        ("E1", 8, 1140, 1200),
        ("E2", 9, 1170, 1230),
        ("E3", 10, 1200, 1260),
        ("E4", 11, 1215, 1290),
    ]
    report = layout_day(_items(spec))
    assert validate_layout_no_occlusion(report) == []
    # 长会桥接所有片段 -> 单个连通组，组宽 = 长会 + 早间峰值 3 = 4
    assert len(report["groups"]) == 1
    g = report["groups"][0]
    assert g["max_columns"] == 4
    a = report["assignments"]
    assert a["L"]["col"] == 0 and a["L"]["cols"] == 4
    # 早间峰值时刻 [395,400)：L,A1,A2,B0 占满 4 列
    assert {a[k]["col"] for k in ("L", "A1", "A2", "B0")} == {0, 1, 2, 3}
    # 首尾相接的 M3/M5 复用列
    assert a["M3"]["col"] == a["M5"]["col"]


def test_remove_bridge_splits_groups_and_narrows_width():
    spec_full = [
        ("L", 1, 60, 1440),
        ("A1", 2, 370, 400),
        ("A2", 3, 370, 400),
        ("B0", 4, 395, 445),
        ("M3", 5, 435, 480),
        ("M4", 6, 465, 510),
        ("M5", 7, 480, 510),
        ("E1", 8, 1140, 1200),
        ("E2", 9, 1170, 1230),
        ("E3", 10, 1200, 1260),
        ("E4", 11, 1215, 1290),
    ]
    before = layout_day(_items(spec_full))
    # 删除中间贯穿长会（桥接）
    spec_no_l = [s for s in spec_full if s[0] != "L"]
    after = layout_day(_items(spec_no_l))
    assert validate_layout_no_occlusion(after) == []
    # 早间链与晚间链拆成两个连通组（A1/A2...M5 一条链；E1..E4 一条链）
    assert len(after["groups"]) == 2
    widths = sorted(g["max_columns"] for g in after["groups"])
    assert widths == [3, 3]  # 早间峰值 3（A1,A2,B0），晚间峰值 3（E2,E3,E4）
    diff = relayout_diff(before, after)
    assert diff["changed_count"] >= 1
    changed_keys = {c["key"] for c in diff["changed_items"] if c["change"] == "repositioned"}
    # 所有剩余片段的列分配都因组宽变化而重排
    assert {"A1", "E1"} <= changed_keys


def test_drag_move_preserves_duration_and_relayouts_day():
    """模拟拖动 M4：起点平移 30 分钟、UTC 时长不变（布局坐标同步平移）。"""
    spec = [
        ("L", 1, 60, 1440),
        ("M3", 5, 435, 480),
        ("M4", 6, 465, 510),  # 时长 45
        ("M5", 7, 480, 510),
    ]
    before = layout_day(_items(spec))
    # 拖动 M4：整体 +30 分钟，时长仍 45（465-510 -> 495-540）
    spec_moved = [
        ("L", 1, 60, 1440),
        ("M3", 5, 435, 480),
        ("M4", 6, 495, 540),
        ("M5", 7, 480, 510),
    ]
    after = layout_day(_items(spec_moved))
    assert validate_layout_no_occlusion(after) == []
    diff = relayout_diff(before, after)
    m4_change = next(c for c in diff["changed_items"] if c["key"] == "M4")
    assert m4_change["change"] in ("moved", "repositioned")
    assert m4_change["geometry_after"] == {"start": 495, "end": 540}
    assert diff["relayout_range"]["min_start"] <= 495
