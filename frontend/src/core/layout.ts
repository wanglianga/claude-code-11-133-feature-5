/**
 * 每日片段区间分栏布局（前端渲染用，与 backend/app/layout.py 同语义）。
 *
 * 排序键 (start, end, eventNo, key)；逐项取最小可用列；
 * 冲突连通组独立分栏，组列宽 = 组内最大同时占用列数。
 * 半开区间：end == next.start 不算交叠。
 */

export interface LayoutItem {
  key: string;
  event_uid: string;
  event_no: number;
  start: number;
  end: number;
  title?: string;
}

export interface ColumnAssignment {
  key: string;
  event_uid: string;
  event_no: number;
  group_id: number;
  col: number;
  cols: number;
  start: number;
  end: number;
}

export interface LayoutGroup {
  group_id: number;
  item_keys: string[];
  event_uids: string[];
  max_columns: number;
  range_start: number;
  range_end: number;
}

export interface LayoutReport {
  items: LayoutItem[];
  groups: LayoutGroup[];
  assignments: Record<string, ColumnAssignment>;
}

function overlaps(a: LayoutItem, b: LayoutItem): boolean {
  return a.start < b.end && b.start < a.end;
}

function buildConnectedGroups(items: LayoutItem[]): number[][] {
  const n = items.length;
  const parent = Array.from({ length: n }, (_, i) => i);
  const find = (x: number): number => {
    while (parent[x] !== x) {
      parent[x] = parent[parent[x]];
      x = parent[x];
    }
    return x;
  };
  const union = (a: number, b: number) => {
    const ra = find(a);
    const rb = find(b);
    if (ra !== rb) parent[rb] = ra;
  };
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (overlaps(items[i], items[j])) union(i, j);
    }
  }
  const comps = new Map<number, number[]>();
  for (let i = 0; i < n; i++) {
    const r = find(i);
    if (!comps.has(r)) comps.set(r, []);
    comps.get(r)!.push(i);
  }
  const groups = [...comps.values()];
  // 确定性组顺序：组内最早起点、最早事件号
  groups.sort((ia, ib) => {
    const sa = Math.min(...ia.map((i) => items[i].start));
    const sb = Math.min(...ib.map((i) => items[i].start));
    if (sa !== sb) return sa - sb;
    const ea = Math.min(...ia.map((i) => items[i].event_no));
    const eb = Math.min(...ib.map((i) => items[i].event_no));
    return ea - eb;
  });
  return groups;
}

export function layoutDay(itemsInput: LayoutItem[]): LayoutReport {
  const ordered = [...itemsInput].sort(
    (a, b) => a.start - b.start || a.end - b.end || a.event_no - b.event_no || a.key.localeCompare(b.key),
  );
  const groupsIdx = buildConnectedGroups(ordered);
  const assignments: Record<string, ColumnAssignment> = {};
  const groups: LayoutGroup[] = [];

  groupsIdx.forEach((idxs, gid) => {
    const groupItems = idxs.map((i) => ordered[i]).sort(
      (a, b) => a.start - b.start || a.end - b.end || a.event_no - b.event_no || a.key.localeCompare(b.key),
    );
    const colEnds: number[] = [];
    const keyToCol = new Map<string, number>();
    for (const it of groupItems) {
      let chosen = colEnds.findIndex((lastEnd) => lastEnd <= it.start);
      if (chosen === -1) {
        chosen = colEnds.length;
        colEnds.push(it.end);
      } else {
        colEnds[chosen] = it.end;
      }
      keyToCol.set(it.key, chosen);
    }
    // 组列宽在贪心结束后才定型；组内所有片段的渲染分母必须统一为 maxCols，
    // 否则先处理的片段会用更小的 cols 渲染成超宽块并与同组片段重叠。
    const maxCols = colEnds.length;
    for (const it of groupItems) {
      assignments[it.key] = {
        key: it.key,
        event_uid: it.event_uid,
        event_no: it.event_no,
        group_id: gid,
        col: keyToCol.get(it.key)!,
        cols: maxCols,
        start: it.start,
        end: it.end,
      };
    }
    groups.push({
      group_id: gid,
      item_keys: groupItems.map((i) => i.key),
      event_uids: groupItems.map((i) => i.event_uid),
      max_columns: maxCols,
      range_start: Math.min(...groupItems.map((i) => i.start)),
      range_end: Math.max(...groupItems.map((i) => i.end)),
    });
  });

  return { items: ordered, groups, assignments };
}

/** 校验布局：同列不遮挡、列数==最大同时占用。返回问题列表。 */
export function validateLayoutNoOcclusion(report: LayoutReport): string[] {
  const problems: string[] = [];
  const byGroup = new Map<number, ColumnAssignment[]>();
  for (const a of Object.values(report.assignments)) {
    if (!byGroup.has(a.group_id)) byGroup.set(a.group_id, []);
    byGroup.get(a.group_id)!.push(a);
  }
  for (const [gid, arr] of byGroup) {
    const cols = Math.max(...arr.map((a) => a.cols));
    // 渲染分母必须全组统一（否则块宽度/左定位不一致会造成视觉遮挡）
    for (const a of arr) {
      if (a.cols !== cols) {
        problems.push(`group ${gid}: ${a.key} 的 cols=${a.cols} 与组宽 ${cols} 不一致`);
      }
    }
    const perCol = new Map<number, ColumnAssignment[]>();
    for (const a of arr) {
      if (!perCol.has(a.col)) perCol.set(a.col, []);
      perCol.get(a.col)!.push(a);
    }
    for (const [col, lst] of perCol) {
      lst.sort((a, b) => a.start - b.start || a.end - b.end);
      for (let i = 0; i + 1 < lst.length; i++) {
        if (lst[i].end > lst[i + 1].start) {
          problems.push(
            `group ${gid} col ${col}: ${lst[i].key} 与 ${lst[i + 1].key} 遮挡`,
          );
        }
      }
    }
    const events: Array<[number, number]> = [];
    for (const a of arr) {
      events.push([a.start, +1], [a.end, -1]);
    }
    events.sort((x, y) => x[0] - y[0] || x[1] - y[1]);
    let cur = 0;
    let peak = 0;
    for (const [, delta] of events) {
      cur += delta;
      peak = Math.max(peak, cur);
    }
    if (peak !== cols) problems.push(`group ${gid}: 列数 ${cols} != 最大同时占用 ${peak}`);
  }
  return problems;
}

export interface RelayoutDiff {
  changed_items: Array<Record<string, unknown>>;
  changed_count: number;
  groups_before: LayoutGroup[];
  groups_after: LayoutGroup[];
  relayout_range: { min_start: number; max_end: number };
}

export function relayoutDiff(before: LayoutReport, after: LayoutReport): RelayoutDiff {
  const b = before.assignments;
  const a = after.assignments;
  const changed: RelayoutDiff['changed_items'] = [];
  for (const key of [...new Set([...Object.keys(b), ...Object.keys(a)])].sort()) {
    if (!b[key]) changed.push({ key, change: 'added', after: a[key] });
    else if (!a[key]) changed.push({ key, change: 'removed', before: b[key] });
    else {
      const laneChanged =
        b[key].col !== a[key].col ||
        b[key].cols !== a[key].cols ||
        b[key].group_id !== a[key].group_id;
      const geoChanged = b[key].start !== a[key].start || b[key].end !== a[key].end;
      if (laneChanged || geoChanged) {
        changed.push({
          key,
          event_uid: a[key].event_uid,
          change: laneChanged ? 'repositioned' : 'moved',
          geometry_before: { start: b[key].start, end: b[key].end },
          geometry_after: { start: a[key].start, end: a[key].end },
          before: { group_id: b[key].group_id, col: b[key].col, cols: b[key].cols },
          after: { group_id: a[key].group_id, col: a[key].col, cols: a[key].cols },
        });
      }
    }
  }
  const allA = Object.values(a);
  return {
    changed_items: changed,
    changed_count: changed.length,
    groups_before: before.groups,
    groups_after: after.groups,
    relayout_range: {
      min_start: allA.length ? Math.min(...allA.map((x) => x.start)) : 0,
      max_end: allA.length ? Math.max(...allA.map((x) => x.end)) : 0,
    },
  };
}
