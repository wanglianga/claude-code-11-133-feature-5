import { describe, expect, it } from 'vitest';
import { layoutDay, relayoutDiff, validateLayoutNoOcclusion, type LayoutItem } from './layout';

function items(spec: Array<[string, number, number, number]>): LayoutItem[] {
  return spec.map(([key, eventNo, start, end]) => ({
    key,
    event_uid: `uid-${key}`,
    event_no: eventNo,
    start,
    end,
    title: key,
  }));
}

const SEED_DAY: Array<[string, number, number, number]> = [
  ['L', 1, 60, 1440],
  ['A1', 2, 370, 400],
  ['A2', 3, 370, 400],
  ['B0', 4, 395, 445],
  ['M3', 5, 435, 480],
  ['M4', 6, 465, 510],
  ['M5', 7, 480, 510],
  ['E1', 8, 1140, 1200],
  ['E2', 9, 1170, 1230],
  ['E3', 10, 1200, 1260],
  ['E4', 11, 1215, 1290],
];

describe('layoutDay', () => {
  it('排序键 (start,end,eventNo) 决定最小可用列', () => {
    const r = layoutDay(items([
      ['b', 2, 600, 660],
      ['a', 1, 600, 660],
      ['c', 3, 600, 660],
    ]));
    expect(r.assignments.a.col).toBe(0);
    expect(r.assignments.b.col).toBe(1);
    expect(r.assignments.c.col).toBe(2);
    expect(validateLayoutNoOcclusion(r)).toEqual([]);
  });

  it('end==next.start 不算交叠且可复用列/分组', () => {
    const r = layoutDay(items([['A', 1, 600, 660], ['B', 2, 660, 720]]));
    expect(r.groups).toHaveLength(2);
    expect(r.assignments.A.col).toBe(0);
    expect(r.assignments.B.col).toBe(0);
    expect(validateLayoutNoOcclusion(r)).toEqual([]);
  });

  it('种子拓扑：长会桥接单组、组宽4、同列无遮挡', () => {
    const r = layoutDay(items(SEED_DAY));
    expect(validateLayoutNoOcclusion(r)).toEqual([]);
    expect(r.groups).toHaveLength(1);
    expect(r.groups[0].max_columns).toBe(4);
    const a = r.assignments;
    expect(a.L.col).toBe(0);
    expect(new Set(['L', 'A1', 'A2', 'B0'].map((k) => a[k].col))).toEqual(new Set([0, 1, 2, 3]));
    expect(a.M3.col).toBe(a.M5.col);
  });

  it('回归：组内每条 assignment 的 cols 必须等于组宽（渲染分母统一，A1/A2 不得重叠）', () => {
    const r = layoutDay(items(SEED_DAY));
    for (const g of r.groups) {
      for (const key of g.item_keys) {
        expect(r.assignments[key].cols).toBe(g.max_columns);
      }
    }
    // 旗舰锚点拓扑的精确车道与宽度（与后端 Python 权威布局一致）
    const a = r.assignments;
    expect([a.L.col, a.L.cols]).toEqual([0, 4]); // 长会只占左 1/4，不得全宽覆盖
    expect([a.A1.col, a.A1.cols]).toEqual([1, 4]); // 25%–50%
    expect([a.A2.col, a.A2.cols]).toEqual([2, 4]); // 50%–75%，与 A1 水平不重叠
    expect([a.B0.col, a.B0.cols]).toEqual([3, 4]);
    // 模拟 DayColumn 的渲染矩形，断言垂直交叠的不同片段水平矩形不相交
    const rects = SEED_DAY.map(([key, , s, e]) => {
      const asg = a[key];
      return { key, s, e, left: (asg.col / asg.cols) * 100, right: ((asg.col + 1) / asg.cols) * 100 };
    });
    for (let i = 0; i < rects.length; i++) {
      for (let j = i + 1; j < rects.length; j++) {
        const x = rects[i];
        const y = rects[j];
        const verticalOverlap = x.s < y.e && y.s < x.e;
        const horizontalOverlap = x.left < y.right && y.left < x.right;
        if (verticalOverlap) expect(horizontalOverlap).toBe(false);
      }
    }
  });

  it('删除桥接长会 -> 拆成宽3/宽3两组且 diff 记录重排', () => {
    const before = layoutDay(items(SEED_DAY));
    const after = layoutDay(items(SEED_DAY.filter((s) => s[0] !== 'L')));
    expect(validateLayoutNoOcclusion(after)).toEqual([]);
    expect(after.groups).toHaveLength(2);
    expect(after.groups.map((g) => g.max_columns).sort()).toEqual([3, 3]);
    const diff = relayoutDiff(before, after);
    expect(diff.changed_count).toBeGreaterThanOrEqual(1);
    const keys = new Set(diff.changed_items.map((c) => c.key));
    expect(keys.has('A1')).toBe(true);
    expect(keys.has('E1')).toBe(true);
  });

  it('拖动移动保持时长并被 diff 捕获', () => {
    const before = layoutDay(items(SEED_DAY));
    const moved = SEED_DAY.map((s) => (s[0] === 'M4' ? (['M4', 6, 495, 540] as [string, number, number, number]) : s));
    const after = layoutDay(items(moved));
    expect(validateLayoutNoOcclusion(after)).toEqual([]);
    const diff = relayoutDiff(before, after);
    const m4 = diff.changed_items.find((c) => c.key === 'M4')!;
    expect(m4).toBeTruthy();
    expect((m4.geometry_after as { start: number; end: number })).toEqual({ start: 495, end: 540 });
  });
});
