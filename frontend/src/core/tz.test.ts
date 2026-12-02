import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import {
  dayAnomalies,
  getZone,
  resolveDateTime,
  resolveLocal,
  sliceEventToDay,
  utcToLocal,
  type OffsetTable,
} from './tz';

const table = JSON.parse(
  readFileSync(resolve(process.cwd(), '../tz/offset_table.json'), 'utf-8'),
) as OffsetTable;
const alpha = getZone(table, 'FIC-ALPHA');

describe('虚构偏移表锚点（TS 镜像）', () => {
  it('段边界与偏移精确', () => {
    expect(alpha.segments.map((s) => [s.start_utc_min, s.end_utc_min, s.offset_min])).toEqual([
      [-720, 120, 60],
      [120, 300, 120],
      [300, 1058400, 60],
    ]);
  });

  it('本地 [180,240) 零解', () => {
    for (const m of [180, 200, 239]) expect(resolveLocal(alpha, m, table)).toEqual([]);
    expect(resolveLocal(alpha, 179, table).map((c) => [c.utc_min, c.offset_min])).toEqual([[119, 60]]);
    expect(resolveLocal(alpha, 240, table).map((c) => [c.utc_min, c.offset_min])).toEqual([[120, 120]]);
  });

  it('本地 [360,420) 两解 utc 270(+120)/330(+60)', () => {
    const c390 = resolveLocal(alpha, 390, table);
    expect(c390.map((c) => [c.utc_min, c.offset_min])).toEqual([
      [270, 120],
      [330, 60],
    ]);
    expect(resolveLocal(alpha, 360, table)).toHaveLength(2);
    expect(resolveLocal(alpha, 420, table).map((c) => c.utc_min)).toEqual([360]);
  });

  it('跨午夜切片 UTC/本地严格对应且拼接', () => {
    const s = resolveDateTime(alpha, '2026-01-01', 23 * 60 + 30, table)[0].utc_min;
    const e = resolveDateTime(alpha, '2026-01-02', 30, table)[0].utc_min;
    expect([s, e]).toEqual([1350, 1410]);
    const sl1 = sliceEventToDay('X', s, e, alpha, '2026-01-01', table)!;
    const sl2 = sliceEventToDay('X', s, e, alpha, '2026-01-02', table)!;
    expect([sl1.start_local_min, sl1.end_local_min]).toEqual([1410, 1440]);
    expect([sl2.start_local_min, sl2.end_local_min]).toEqual([1440, 1470]);
    expect(sl1.end_utc_min).toBe(sl2.start_utc_min);
    expect(sl1.end_utc_min).toBe(1380);
    for (const p of [...sl1.geometry, ...sl2.geometry]) {
      expect(p.start_local_min - p.start_utc_min).toBe(p.offset_min);
      expect(p.end_local_min - p.end_utc_min).toBe(p.offset_min);
    }
  });

  it('异常带 exactly gap/fold', () => {
    const a = dayAnomalies(alpha, '2026-01-01', table);
    expect(a.map((x) => [x.kind, x.start_min, x.end_min])).toEqual([
      ['gap', 180, 240],
      ['fold', 360, 420],
    ]);
  });

  it('Beta 10:00 == UTC180，Alpha 投影 05:00', () => {
    const beta = getZone(table, 'FIC-BETA');
    expect(resolveDateTime(beta, '2026-01-01', 600, table)[0].utc_min).toBe(180);
    expect(utcToLocal(alpha, 180, table).local_min).toBe(300);
  });
});
