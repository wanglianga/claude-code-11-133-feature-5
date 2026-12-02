/** 提醒中心纯函数助手：输入解析、标签格式化（不依赖 API，便于单测）。 */

/** 解析提前分钟数输入：非负整数；非法返回 null。 */
export function parseAdvanceInput(raw: string): number | null {
  const t = raw.trim();
  if (!/^\d{1,7}$/.test(t)) return null;
  const n = Number(t);
  if (!Number.isSafeInteger(n) || n < 0 || n > 1_000_000) return null;
  return n;
}

/** 把提前量集合规整为排序去重后的列表。 */
export function normalizeAdvanceList(list: number[]): number[] {
  return [...new Set(list.filter((n) => Number.isInteger(n) && n >= 0))].sort((a, b) => a - b);
}

/** 安静时段边界是否合法（启用时起点≠终点，否则永远没有非安静分钟）。 */
export function quietHoursValid(enabled: boolean, startMod: number, endMod: number): boolean {
  if (!enabled) return true;
  const ok = (m: number) => Number.isInteger(m) && m >= 0 && m < 1440;
  return ok(startMod) && ok(endMod) && startMod !== endMod;
}

const EPOCH_MS = Date.UTC(2026, 0, 1);

/** UTC 整数分钟（表坐标）格式化为简短标签。 */
export function fmtUtcMin(utcMin: number): string {
  const d = new Date(EPOCH_MS + utcMin * 60_000);
  const mm = String(d.getUTCMinutes()).padStart(2, '0');
  const hh = String(d.getUTCHours()).padStart(2, '0');
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}-${String(
    d.getUTCDate(),
  ).padStart(2, '0')} ${hh}:${mm}Z`;
}

/** 提前量的人性化标签。 */
export function advanceLabel(min: number): string {
  if (min === 0) return '会议开始时';
  if (min < 60) return `提前 ${min} 分钟`;
  const h = Math.floor(min / 60);
  const m = min % 60;
  return m === 0 ? `提前 ${h} 小时` : `提前 ${h} 小时 ${m} 分`;
}

/** 作废原因标签。 */
export function invalidateReasonLabel(reason?: string | null): string {
  switch (reason) {
    case 'rescheduled':
      return '会议改期';
    case 'cancelled':
      return '会议取消';
    case 'removed':
      return '提醒被移除';
    default:
      return '已作废';
  }
}

/** 待办状态标签。 */
export function stateLabel(state: string): string {
  switch (state) {
    case 'unread':
      return '未读';
    case 'read':
      return '已读';
    case 'snoozed':
      return '已稍后';
    case 'done':
      return '已完成';
    case 'invalidated':
      return '已作废';
    default:
      return state;
  }
}
