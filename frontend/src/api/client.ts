/** 后端 API 客户端：token 管理、operation_id 注入、统一错误。 */

export const TOKEN_KEY = 'ftc_token_v1';
export const USER_KEY = 'ftc_user_v1';
export const ZONE_KEY = 'ftc_zone_v1';
export const VIEW_KEY = 'ftc_view_v1';

export interface UserInfo {
  id: number;
  username: string;
  display_name: string;
}

export interface CalendarInfo {
  id: number;
  owner_id: number;
  name: string;
  color: string;
  is_visible: boolean;
  created_at?: string | null;
}

export interface EventInfo {
  id: number;
  uid: string;
  calendar_id: number;
  title: string;
  description: string;
  created_zone_id: string;
  start_utc_min: number;
  end_utc_min: number;
  duration_min: number;
  revision: number;
  time_version: number;
  seed_key?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface Candidate {
  utc_min: number;
  offset_min: number;
  segment_index: number;
  utc_label: string;
  local_label: string;
}

export interface OffsetTable {
  schema: string;
  epoch_utc: string;
  zones: Array<{
    id: string;
    name: string;
    description?: string;
    segments: Array<{ start_utc_min: number; end_utc_min: number; offset_min: number }>;
  }>;
}

export interface GeometryPiece {
  start_utc_min: number;
  end_utc_min: number;
  start_local_min: number;
  end_local_min: number;
  offset_min: number;
}

export interface Slice {
  key: string;
  event_uid: string;
  event_no: number;
  calendar_id: number;
  calendar_name: string;
  color: string;
  title: string;
  description: string;
  created_zone_id: string;
  revision: number;
  date: string;
  start_utc_min: number;
  end_utc_min: number;
  start_local_min: number;
  end_local_min: number;
  layout_start: number;
  layout_end: number;
  geometry: GeometryPiece[];
}

export interface Anomaly {
  kind: 'gap' | 'fold';
  start_min: number;
  end_min: number;
  segments?: number[];
  candidates?: Candidate[];
}

export interface LayoutAssignment {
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

export interface DayPayload {
  date: string;
  anomalies: Anomaly[];
  slices: Slice[];
  layout: {
    items: Array<Record<string, unknown>>;
    groups: LayoutGroup[];
    assignments: Record<string, LayoutAssignment>;
  };
  layout_problems: string[];
}

export interface GridResponse {
  zone: { id: string; name: string };
  start_date: string;
  days: number;
  end_date: string;
  table_epoch_utc: string;
  days_payload: DayPayload[];
  events: EventInfo[];
  conflict_pairs: Array<{ event_uid_a: string; event_uid_b: string }>;
}

export interface LocalTimeInput {
  date: string;
  minute_of_day: number;
  choice?: 'earlier' | 'later' | number | null;
}

export interface EventCreateBody {
  calendar_id: number;
  title: string;
  description?: string;
  created_zone_id: string;
  start: LocalTimeInput;
  end: LocalTimeInput;
  operation_id?: string;
}

export interface EventUpdateBody {
  title?: string;
  description?: string;
  calendar_id?: number;
  created_zone_id?: string;
  start?: LocalTimeInput;
  end?: LocalTimeInput;
  start_utc_min?: number;
  end_utc_min?: number;
  expected_revision?: number;
  operation_id?: string;
}

export interface MutationResult {
  event: EventInfo;
  conflicts?: EventInfo[];
  conflict_count?: number;
  operation_id?: string;
}

// ---------------------------------------------------------------------------
// 提醒中心
// ---------------------------------------------------------------------------

export type QuietStatus = 'not_quiet' | 'deferred' | 'undetermined';
export type TodoState = 'unread' | 'read' | 'snoozed' | 'done' | 'invalidated';

export interface ReminderRuleInfo {
  id: number;
  event_uid: string;
  time_version: number;
  advance_min: number;
  due_utc_min: number;
  status: 'pending' | 'invalidated';
  expected_discover_utc_min: number;
  quiet_status: QuietStatus;
  defer_reason?: string | null;
  invalidated_at_min?: number | null;
  invalidate_reason?: string | null;
}

export interface EventRemindersResponse {
  event_uid: string;
  event_id: number;
  time_version: number;
  start_utc_min: number;
  reminders: ReminderRuleInfo[];
}

export interface ReminderEventBrief {
  uid: string;
  id: number;
  title: string;
  start_utc_min: number;
  end_utc_min: number;
  revision: number;
  time_version: number;
}

export interface ReminderTodoInfo {
  item_type: 'todo';
  id: number;
  event_uid: string;
  event_id: number;
  event_title: string;
  time_version: number;
  advance_min: number;
  kind: 'initial' | 'snooze';
  parent_todo_id?: number | null;
  due_utc_min: number;
  expected_discover_utc_min: number;
  discovered_at_min: number;
  missed: boolean;
  deferred: boolean;
  defer_reason?: string | null;
  quiet_status: QuietStatus;
  state: TodoState;
  state_updated_at_min: number;
  done_at_min?: number | null;
  invalidated_at_min?: number | null;
  invalidate_reason?: string | null;
  event: ReminderEventBrief | null;
}

export interface ReminderScheduledInfo {
  item_type: 'scheduled';
  id: string;
  due_id: number;
  event_uid: string;
  event_id: number | null;
  event_title: string;
  time_version: number;
  advance_min: number;
  kind: 'initial' | 'snooze';
  parent_todo_id?: number | null;
  due_utc_min: number;
  state: 'invalidated';
  invalidated_at_min?: number | null;
  invalidate_reason?: string | null;
  event: ReminderEventBrief | null;
}

export type ReminderInvalidatedItem = ReminderTodoInfo | ReminderScheduledInfo;

export interface UpcomingInfo {
  due_id: number;
  event_uid: string;
  event_id: number | null;
  event_title: string;
  time_version: number;
  advance_min: number;
  kind: 'initial' | 'snooze';
  parent_todo_id?: number | null;
  due_utc_min: number;
  expected_discover_utc_min: number;
  quiet_status: QuietStatus;
  defer_reason?: string | null;
}

export interface QuietHoursInfo {
  enabled: boolean;
  zone_id: string | null;
  start_minute_of_day: number | null;
  end_minute_of_day: number | null;
}

export interface ReminderCenterResponse {
  now_utc_min: number;
  quiet_hours: QuietHoursInfo;
  todos: ReminderTodoInfo[];
  missed: ReminderTodoInfo[];
  invalidated: ReminderInvalidatedItem[];
  done: ReminderTodoInfo[];
  upcoming: UpcomingInfo[];
}

export interface ReminderSummary {
  now_utc_min: number;
  unread: number;
  missed_unread: number;
  next_pending_due_utc_min: number | null;
}

export class ApiClientError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    const d = detail as { message?: string; error?: string } | null;
    super(d?.message || `请求失败 (${status})`);
    this.name = 'ApiClientError';
    this.status = status;
    this.detail = detail;
  }
  get errorCode(): string | undefined {
    return (this.detail as { error?: string } | null)?.error;
  }
}

export function newOperationId(): string {
  const rnd =
    typeof crypto !== 'undefined' && 'randomUUID' in crypto
      ? crypto.randomUUID().replace(/-/g, '')
      : `${Date.now().toString(16)}${Math.random().toString(16).slice(2)}`;
  return `op-${rnd}`;
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}
export function saveAuth(token: string, user: UserInfo): void {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, JSON.stringify(user));
}
export function loadUser(): UserInfo | null {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as UserInfo) : null;
  } catch {
    return null;
  }
}
export function clearAuth(): void {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

async function request<T>(method: string, path: string, body?: unknown, operationId?: string): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = getToken();
  if (token) headers.Authorization = `Bearer ${token}`;
  if (operationId) headers['X-Operation-Id'] = operationId;
  let res: Response;
  try {
    res = await fetch(`/api${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch (networkErr) {
    throw new ApiClientError(0, { error: 'NETWORK_ERROR', message: `网络请求失败：${(networkErr as Error).message}` });
  }
  const data = await res.json().catch(() => null);
  if (!res.ok) {
    // 令牌失效：清理本地会话并通知 App 回到登录页（登录/注册接口的 401 除外）
    if (res.status === 401 && !path.startsWith('/auth/')) {
      clearAuth();
      if (typeof window !== 'undefined') {
        window.dispatchEvent(new Event('ftc:unauthorized'));
      }
    }
    throw new ApiClientError(res.status, data?.detail ?? data);
  }
  return data as T;
}

export const api = {
  register: (username: string, displayName: string, password: string) =>
    request<{ token: string; user: UserInfo }>('POST', '/auth/register', {
      username,
      display_name: displayName,
      password,
    }),
  login: (username: string, password: string) =>
    request<{ token: string; user: UserInfo }>('POST', '/auth/login', { username, password }),
  me: () => request<UserInfo>('GET', '/auth/me'),
  logout: () => request<{ ok: boolean }>('POST', '/auth/logout'),

  table: () => request<OffsetTable>('GET', '/tz/table'),
  resolveLocal: (zoneId: string, date: string, minuteOfDay: number) =>
    request<{ count: number; status: string; solutions: Candidate[] }>('POST', '/tz/resolve-local', {
      zone_id: zoneId,
      date,
      minute_of_day: minuteOfDay,
    }),

  calendars: () => request<{ calendars: CalendarInfo[] }>('GET', '/calendars'),
  createCalendar: (name: string, color: string) =>
    request<{ calendar: CalendarInfo }>('POST', '/calendars', { name, color }),
  updateCalendar: (id: number, patch: Partial<Pick<CalendarInfo, 'name' | 'color' | 'is_visible'>>) =>
    request<{ calendar: CalendarInfo }>('PATCH', `/calendars/${id}`, patch),
  deleteCalendar: (id: number) => request<{ ok: boolean }>('DELETE', `/calendars/${id}`),

  events: (params?: Record<string, number>) => {
    const qs = params ? '?' + new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString() : '';
    return request<{ events: EventInfo[] }>('GET', `/events${qs}`);
  },
  event: (uid: string) => request<{ event: EventInfo; conflicts: EventInfo[] }>('GET', `/events/${uid}`),
  createEvent: (body: EventCreateBody, opId?: string) =>
    request<MutationResult>('POST', '/events', body, opId ?? body.operation_id),
  updateEvent: (uid: string, body: EventUpdateBody, opId?: string) =>
    request<MutationResult>('PATCH', `/events/${uid}`, body, opId ?? body.operation_id),
  moveEvent: (uid: string, body: { start_utc_min: number; duration_min?: number; expected_revision?: number; operation_id?: string }, opId?: string) =>
    request<MutationResult>('POST', `/events/${uid}/move`, body, opId ?? body.operation_id),
  deleteEvent: (uid: string, operationId?: string, expectedRevision?: number) =>
    request<{ ok: boolean; deleted_uid: string; operation_id: string }>(
      'DELETE',
      `/events/${uid}${expectedRevision !== undefined ? `?expected_revision=${expectedRevision}` : ''}`,
      undefined,
      operationId,
    ),
  operation: (opId: string) =>
    request<{ operation_id: string; kind: string; status_code: number; completed: boolean; response: unknown }>(
      'GET',
      `/operations/${encodeURIComponent(opId)}`,
    ),

  // 提醒中心
  eventReminders: (uid: string) => request<EventRemindersResponse>('GET', `/events/${uid}/reminders`),
  putEventReminders: (uid: string, advanceMinutes: number[]) =>
    request<EventRemindersResponse>('PUT', `/events/${uid}/reminders`, { advance_minutes: advanceMinutes }),
  reminderCenter: () => request<ReminderCenterResponse>('GET', '/reminder-center'),
  reminderSummary: () => request<ReminderSummary>('GET', '/reminder-center/summary'),
  todoRead: (id: number) => request<{ ok: boolean; id: number; state: TodoState }>('POST', `/reminder-todos/${id}/read`),
  todoDone: (id: number) =>
    request<{ ok: boolean; id: number; state: TodoState; done_at_min: number }>('POST', `/reminder-todos/${id}/done`),
  todoSnooze: (id: number, minutes: number) =>
    request<{ ok: boolean; id: number; state: TodoState; snooze_due: { due_id: number; due_utc_min: number } }>(
      'POST',
      `/reminder-todos/${id}/snooze`,
      { minutes },
    ),
  getQuietHours: () => request<QuietHoursInfo>('GET', '/reminder-settings/quiet-hours'),
  putQuietHours: (body: { enabled: boolean; zone_id: string; start_minute_of_day: number; end_minute_of_day: number }) =>
    request<QuietHoursInfo>('PUT', '/reminder-settings/quiet-hours', body),
  discoverNow: () => request<{ ok: boolean; discovered: number[]; count: number }>('POST', '/reminders/discover'),

  grid: (zoneId: string, startDate: string, days: number, calendarId?: number | null) => {
    const p = new URLSearchParams({ zone_id: zoneId, start_date: startDate, days: String(days) });
    if (calendarId != null) p.set('calendar_id', String(calendarId));
    return request<GridResponse>('GET', `/calendar/grid?${p.toString()}`);
  },
  dayLayout: (zoneId: string, date: string, calendarId?: number | null) => {
    const p = new URLSearchParams({ zone_id: zoneId, date });
    if (calendarId != null) p.set('calendar_id', String(calendarId));
    return request<{ zone: { id: string; name: string }; day: DayPayload; conflict_pairs: unknown[] }>(
      'GET',
      `/calendar/day-layout?${p.toString()}`,
    );
  },
};
