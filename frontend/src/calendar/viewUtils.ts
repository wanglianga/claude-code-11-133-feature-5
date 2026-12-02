import type { DayPayload, GridResponse } from '../api/client';
import { layoutDay, type LayoutReport } from '../core/layout';

/** 网格像素密度：1 分钟 = 1px（小时行高 60px）。 */
export const PX_PER_MIN = 1;
/** 拖拽吸附步长（分钟）。 */
export const SNAP_MIN = 15;

export function clampMinute(m: number): number {
  return Math.max(0, Math.min(1440, m));
}

export function snapMinute(m: number, step: number = SNAP_MIN): number {
  return clampMinute(Math.round(m / step) * step);
}

/** 由后端日切片计算前端布局报告（与服务端 /api/calendar/day-layout 同算法）。 */
export function dayLayoutReport(day: DayPayload): LayoutReport {
  return layoutDay(
    day.slices.map((s) => ({
      key: s.key,
      event_uid: s.event_uid,
      event_no: s.event_no,
      start: s.layout_start,
      end: s.layout_end,
      title: s.title,
    })),
  );
}

export function conflictUidSet(grid: GridResponse | null): Set<string> {
  const set = new Set<string>();
  grid?.conflict_pairs.forEach((p) => {
    set.add(p.event_uid_a);
    set.add(p.event_uid_b);
  });
  return set;
}

/** 颜色加 alpha 十六进制后缀（输入为 #rrggbb）。 */
export function withAlpha(hex: string, alphaHex: string): string {
  if (/^#[0-9a-fA-F]{6}$/.test(hex)) return `${hex}${alphaHex}`;
  return hex;
}
