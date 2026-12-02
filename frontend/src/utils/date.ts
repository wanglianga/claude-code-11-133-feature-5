/** 纯日期工具：全部基于显式 YYYY-MM-DD 与 Date.UTC，不依赖浏览器时区。 */

export function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

export function todayStr(): string {
  const d = new Date();
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function parseDate(s: string): [number, number, number] {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!m) throw new Error(`非法日期 ${s}`);
  return [Number(m[1]), Number(m[2]), Number(m[3])];
}

export function addDays(dateStr: string, days: number): string {
  const [y, m, d] = parseDate(dateStr);
  const dt = new Date(Date.UTC(y, m - 1, d + days));
  return `${dt.getUTCFullYear()}-${pad2(dt.getUTCMonth() + 1)}-${pad2(dt.getUTCDate())}`;
}

/** 以周一为一周起点，返回 cursor 所在周的周一日期。 */
export function weekStartMonday(dateStr: string): string {
  const [y, m, d] = parseDate(dateStr);
  const dow = new Date(Date.UTC(y, m - 1, d)).getUTCDay(); // 0=周日
  return addDays(dateStr, -((dow + 6) % 7));
}

export function minToHHMM(min: number): string {
  const clamped = Math.max(0, Math.min(1440, Math.round(min)));
  return `${pad2(Math.floor(clamped / 60))}:${pad2(clamped % 60)}`;
}

/**
 * 把网格落点的当日分钟归一化为合法的 (日期, 当日分钟)。
 * 网格底边允许产生 1440（= 次日 00:00，半开区间终点），
 * 反解引擎只接受 [0,1440)，故在此翻到次日零点。
 * 注意：todayStr 仅用于 UI 默认游标/「今天」高亮，不参与任何时区换算。
 */
export function normalizeDayMinute(dateStr: string, minute: number): { date: string; minute: number } {
  if (minute >= 1440) {
    const extraDays = Math.floor(minute / 1440);
    return { date: addDays(dateStr, extraDays), minute: minute % 1440 };
  }
  if (minute < 0) return { date: dateStr, minute: 0 };
  return { date: dateStr, minute };
}

export function hhmmToMin(s: string): number {
  const m = /^(\d{2}):(\d{2})$/.exec(s);
  if (!m) return 0;
  return Number(m[1]) * 60 + Number(m[2]);
}

const WEEK_CN = ['周日', '周一', '周二', '周三', '周四', '周五', '周六'];

export function weekdayCN(dateStr: string): string {
  const [y, m, d] = parseDate(dateStr);
  return WEEK_CN[new Date(Date.UTC(y, m - 1, d)).getUTCDay()];
}

export function formatDateCN(dateStr: string): string {
  const [y, m, d] = parseDate(dateStr);
  return `${y} 年 ${m} 月 ${d} 日`;
}

export function formatShort(dateStr: string): string {
  const [, m, d] = parseDate(dateStr);
  return `${Number(m)}/${Number(d)}`;
}

export function weekRangeLabel(start: string, days: number): string {
  const end = addDays(start, days - 1);
  return `${formatShort(start)} – ${formatShort(end)}`;
}
