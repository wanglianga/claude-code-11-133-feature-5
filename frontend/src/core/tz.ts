/**
 * 虚构偏移表时区引擎（前端镜像实现，与 backend/app/tzengine.py 语义一致）。
 *
 * 所有时间坐标都是自表 epoch_utc 起算的 UTC 整数分钟；不使用任何浏览器
 * 时区 API（不调用 Intl/Date 的本地时区分量）。覆盖范围外抛 OutOfCoverage。
 */

export const MINUTES_PER_DAY = 1440;

export interface OffsetSegment {
  start_utc_min: number;
  end_utc_min: number;
  offset_min: number;
}

export interface OffsetZone {
  id: string;
  name: string;
  description?: string;
  segments: OffsetSegment[];
}

export interface OffsetTable {
  schema: string;
  epoch_utc: string;
  anchor_facts?: unknown;
  zones: OffsetZone[];
}

export interface Candidate {
  utc_min: number;
  offset_min: number;
  segment_index: number;
  utc_label: string;
  local_label: string;
}

export interface GeometryPiece {
  start_utc_min: number;
  end_utc_min: number;
  start_local_min: number;
  end_local_min: number;
  offset_min: number;
}

export interface DaySlice {
  event_uid: string;
  zone_id: string;
  date: string;
  start_utc_min: number;
  end_utc_min: number;
  start_local_min: number;
  end_local_min: number;
  layout_start: number;
  layout_end: number;
  geometry: GeometryPiece[];
}

export interface DayAnomaly {
  kind: 'gap' | 'fold';
  start_min: number;
  end_min: number;
  segments?: number[];
  candidates?: Candidate[];
}

export class TzEngineError extends Error {}
export class UnknownZoneError extends TzEngineError {}
export class OutOfCoverageError extends TzEngineError {}
export class NonexistentLocalTimeError extends TzEngineError {
  zoneId: string;
  localMin: number;
  constructor(zoneId: string, localMin: number) {
    super(`zone ${zoneId}: 本地墙钟分钟 ${localMin} 不存在（零解）`);
    this.name = 'NonexistentLocalTimeError';
    this.zoneId = zoneId;
    this.localMin = localMin;
  }
}
export class AmbiguousLocalTimeError extends TzEngineError {
  zoneId: string;
  localMin: number;
  candidates: Candidate[];
  constructor(zoneId: string, localMin: number, candidates: Candidate[]) {
    super(`zone ${zoneId}: 本地时间有 ${candidates.length} 个解，需明确选择早/晚一次`);
    this.name = 'AmbiguousLocalTimeError';
    this.zoneId = zoneId;
    this.localMin = localMin;
    this.candidates = candidates;
  }
}

/** 解析 epoch 的日历日（epoch_utc 为 Z 午夜），返回 [y,m,d]。 */
export function epochYmd(table: OffsetTable): [number, number, number] {
  const m = /^(\d{4})-(\d{2})-(\d{2})T/.exec(table.epoch_utc);
  if (!m) throw new TzEngineError(`非法 epoch_utc: ${table.epoch_utc}`);
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

function utcDayNumber(y: number, mo: number, d: number): number {
  return Date.UTC(y, mo - 1, d) / 86400000;
}

export function dayIndex(dateStr: string, table: OffsetTable): number {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(dateStr);
  if (!m) throw new TzEngineError(`非法日期 ${dateStr}`);
  const [ey, em, ed] = epochYmd(table);
  return utcDayNumber(Number(m[1]), Number(m[2]), Number(m[3])) - utcDayNumber(ey, em, ed);
}

export function dateFromDayIndex(index: number, table: OffsetTable): string {
  const [ey, em, ed] = epochYmd(table);
  const d = new Date(Date.UTC(ey, em - 1, ed) + index * 86400000);
  const y = d.getUTCFullYear();
  const mo = String(d.getUTCMonth() + 1).padStart(2, '0');
  const dd = String(d.getUTCDate()).padStart(2, '0');
  return `${y}-${mo}-${dd}`;
}

export function getZone(table: OffsetTable, zoneId: string): OffsetZone {
  const z = table.zones.find((z) => z.id === zoneId);
  if (!z) throw new UnknownZoneError(`未知虚构时区 ${zoneId}`);
  return z;
}

export function offsetAt(zone: OffsetZone, utcMin: number): number {
  for (const seg of zone.segments) {
    if (seg.start_utc_min <= utcMin && utcMin < seg.end_utc_min) return seg.offset_min;
  }
  throw new OutOfCoverageError(
    `zone ${zone.id}: UTC 分钟 ${utcMin} 超出覆盖范围 ` +
      `[${zone.segments[0].start_utc_min}, ${zone.segments[zone.segments.length - 1].end_utc_min})`,
  );
}

export function formatUtcMin(utcMin: number, table: OffsetTable): string {
  const [ey, em, ed] = epochYmd(table);
  const d = new Date(Date.UTC(ey, em - 1, ed, 0, 0) + utcMin * 60000);
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}T${p(d.getUTCHours())}:${p(d.getUTCMinutes())}Z`;
}

export function splitLocalMin(localMin: number, table: OffsetTable): { date: string; minuteOfDay: number } {
  const di = Math.floor(localMin / MINUTES_PER_DAY);
  const mod = ((localMin % MINUTES_PER_DAY) + MINUTES_PER_DAY) % MINUTES_PER_DAY;
  return { date: dateFromDayIndex(di, table), minuteOfDay: mod };
}

export function formatLocalMin(localMin: number, table: OffsetTable): string {
  const { date, minuteOfDay } = splitLocalMin(localMin, table);
  return `${date} ${String(Math.floor(minuteOfDay / 60)).padStart(2, '0')}:${String(minuteOfDay % 60).padStart(2, '0')}`;
}

export function localMinFromDateTime(dateStr: string, minuteOfDay: number, table: OffsetTable): number {
  if (!Number.isInteger(minuteOfDay) || minuteOfDay < 0 || minuteOfDay >= MINUTES_PER_DAY) {
    throw new TzEngineError(`minute_of_day 必须在 [0,1440)，收到 ${minuteOfDay}`);
  }
  return dayIndex(dateStr, table) * MINUTES_PER_DAY + minuteOfDay;
}

export function utcToLocal(
  zone: OffsetZone,
  utcMin: number,
  table: OffsetTable,
): { utc_min: number; offset_min: number; local_min: number; date: string; minute_of_day: number; local_label: string } {
  const offset = offsetAt(zone, utcMin);
  const localMin = utcMin + offset;
  const { date, minuteOfDay } = splitLocalMin(localMin, table);
  return {
    utc_min: utcMin,
    offset_min: offset,
    local_min: localMin,
    date,
    minute_of_day: minuteOfDay,
    local_label: `${date} ${String(Math.floor(minuteOfDay / 60)).padStart(2, '0')}:${String(minuteOfDay % 60).padStart(2, '0')}`,
  };
}

export function resolveLocal(zone: OffsetZone, localMin: number, table: OffsetTable): Candidate[] {
  const out: Candidate[] = [];
  zone.segments.forEach((seg, segmentIndex) => {
    const ws = seg.start_utc_min + seg.offset_min;
    const we = seg.end_utc_min + seg.offset_min;
    if (ws <= localMin && localMin < we) {
      const utcMin = localMin - seg.offset_min;
      out.push({
        utc_min: utcMin,
        offset_min: seg.offset_min,
        segment_index: segmentIndex,
        utc_label: formatUtcMin(utcMin, table),
        local_label: formatLocalMin(localMin, table),
      });
    }
  });
  out.sort((a, b) => a.utc_min - b.utc_min || a.segment_index - b.segment_index);
  return out;
}

export function resolveDateTime(
  zone: OffsetZone,
  dateStr: string,
  minuteOfDay: number,
  table: OffsetTable,
): Candidate[] {
  return resolveLocal(zone, localMinFromDateTime(dateStr, minuteOfDay, table), table);
}

export type Choice = 'earlier' | 'later' | number;

export function pickCandidate(candidates: Candidate[], choice: Choice | null): Candidate {
  if (candidates.length === 0) throw new NonexistentLocalTimeError('', 0);
  if (choice === null || choice === undefined) {
    if (candidates.length === 1) return candidates[0];
    throw new AmbiguousLocalTimeError('', 0, candidates);
  }
  if (typeof choice === 'number') {
    const c = candidates.find((x) => x.utc_min === choice);
    if (!c) throw new TzEngineError(`选择的 utc_min=${choice} 不在候选中`);
    return c;
  }
  if (choice === 'earlier') return candidates[0];
  if (choice === 'later') return candidates[candidates.length - 1];
  throw new TzEngineError(`未知 choice=${String(choice)}`);
}

/** 完整反解：零解抛 Nonexistent；两解且无选择抛 Ambiguous。 */
export function resolveOrRaise(
  zone: OffsetZone,
  dateStr: string,
  minuteOfDay: number,
  table: OffsetTable,
  choice: Choice | null = null,
): Candidate {
  const localMin = localMinFromDateTime(dateStr, minuteOfDay, table);
  const candidates = resolveLocal(zone, localMin, table);
  if (candidates.length === 0) throw new NonexistentLocalTimeError(zone.id, localMin);
  if (candidates.length === 1) return candidates[0];
  if (choice === null) throw new AmbiguousLocalTimeError(zone.id, localMin, candidates);
  return pickCandidate(candidates, choice);
}

export function dayWallBounds(dateStr: string, table: OffsetTable): [number, number] {
  const di = dayIndex(dateStr, table);
  return [di * MINUTES_PER_DAY, (di + 1) * MINUTES_PER_DAY];
}

export function sliceEventToDay(
  eventUid: string,
  startUtc: number,
  endUtc: number,
  zone: OffsetZone,
  dateStr: string,
  table: OffsetTable,
): DaySlice | null {
  if (endUtc <= startUtc) throw new TzEngineError('事件区间必须 end > start');
  const [dayStart, dayEnd] = dayWallBounds(dateStr, table);
  const geometry: GeometryPiece[] = [];
  for (const seg of zone.segments) {
    const us = Math.max(startUtc, seg.start_utc_min);
    const ue = Math.min(endUtc, seg.end_utc_min);
    if (us >= ue) continue;
    const ws = us + seg.offset_min;
    const we = ue + seg.offset_min;
    const ls = Math.max(ws, dayStart);
    const le = Math.min(we, dayEnd);
    if (ls >= le) continue;
    const pus = us + (ls - ws);
    const pue = ue - (we - le);
    geometry.push({
      start_utc_min: pus,
      end_utc_min: pue,
      start_local_min: ls,
      end_local_min: le,
      offset_min: seg.offset_min,
    });
  }
  if (geometry.length === 0) return null;
  geometry.sort((a, b) => a.start_local_min - b.start_local_min || a.start_utc_min - b.start_utc_min);
  return {
    event_uid: eventUid,
    zone_id: zone.id,
    date: dateStr,
    start_utc_min: Math.min(...geometry.map((p) => p.start_utc_min)),
    end_utc_min: Math.max(...geometry.map((p) => p.end_utc_min)),
    start_local_min: Math.min(...geometry.map((p) => p.start_local_min)),
    end_local_min: Math.max(...geometry.map((p) => p.end_local_min)),
    layout_start: Math.min(...geometry.map((p) => p.start_local_min)),
    layout_end: Math.max(...geometry.map((p) => p.end_local_min)),
    geometry,
  };
}

export function slicesForDateRange(
  eventUid: string,
  startUtc: number,
  endUtc: number,
  zone: OffsetZone,
  startDate: string,
  endDate: string,
  table: OffsetTable,
): DaySlice[] {
  const out: DaySlice[] = [];
  const cur = new Date(`${startDate}T00:00:00Z`);
  const end = new Date(`${endDate}T00:00:00Z`);
  while (cur.getTime() <= end.getTime()) {
    const ds = cur.toISOString().slice(0, 10);
    const sl = sliceEventToDay(eventUid, startUtc, endUtc, zone, ds, table);
    if (sl) out.push(sl);
    cur.setUTCDate(cur.getUTCDate() + 1);
  }
  return out;
}

export function dayAnomalies(zone: OffsetZone, dateStr: string, table: OffsetTable): DayAnomaly[] {
  const [dayStart, dayEnd] = dayWallBounds(dateStr, table);
  const critical = new Set<number>([dayStart, dayEnd]);
  for (const seg of zone.segments) {
    const [ws, we] = [seg.start_utc_min + seg.offset_min, seg.end_utc_min + seg.offset_min];
    critical.add(Math.max(ws, dayStart));
    critical.add(Math.min(we, dayEnd));
  }
  const points = [...critical].filter((p) => dayStart <= p && p <= dayEnd).sort((a, b) => a - b);
  const raw: DayAnomaly[] = [];
  for (let i = 0; i < points.length - 1; i++) {
    const left = points[i];
    const right = points[i + 1];
    if (right <= left) continue;
    const mid = Math.floor((left + right) / 2);
    const covering = zone.segments
      .map((seg, idx) => ({ seg, idx }))
      .filter(({ seg }) => {
        const ws = seg.start_utc_min + seg.offset_min;
        const we = seg.end_utc_min + seg.offset_min;
        return ws <= mid && mid < we;
      })
      .map(({ idx }) => idx);
    if (covering.length === 0) {
      raw.push({ kind: 'gap', start_min: left - dayStart, end_min: right - dayStart });
    } else if (covering.length >= 2) {
      raw.push({ kind: 'fold', start_min: left - dayStart, end_min: right - dayStart, segments: covering });
    }
  }
  const merged: DayAnomaly[] = [];
  for (const a of raw) {
    const last = merged[merged.length - 1];
    if (last && last.kind === a.kind && last.end_min === a.start_min) {
      last.end_min = a.end_min;
      if (a.segments) last.segments = [...new Set([...(last.segments ?? []), ...a.segments])].sort();
    } else {
      merged.push({ ...a });
    }
  }
  for (const a of merged) {
    if (a.kind === 'fold') {
      const wallAbs = dayStart + a.start_min + 1;
      a.candidates = resolveLocal(zone, wallAbs, table);
    }
  }
  return merged;
}

/** UTC 半开区间交叠：结束等于下一开始不算交叠。 */
export function intervalsOverlapUtc(aStart: number, aEnd: number, bStart: number, bEnd: number): boolean {
  return aStart < bEnd && bStart < aEnd;
}
