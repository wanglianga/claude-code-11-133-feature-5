import { useCallback, useEffect, useState } from 'react';
import {
  api,
  type OffsetTable,
  type QuietHoursInfo,
  type ReminderCenterResponse,
  type ReminderInvalidatedItem,
  type ReminderTodoInfo,
  type UpcomingInfo,
} from '../api/client';
import {
  advanceLabel,
  fmtUtcMin,
  invalidateReasonLabel,
  quietHoursValid,
  stateLabel,
} from '../core/reminderUtils';
import { hhmmToMin, minToHHMM } from '../utils/date';

type TabKey = 'todos' | 'missed' | 'upcoming' | 'invalidated' | 'done';

interface Props {
  table: OffsetTable;
  open: boolean;
  onClose: () => void;
  onChanged: () => void; // 动作后让 App 刷新角标
  notify: (text: string, kind?: 'info' | 'success' | 'error') => void;
}

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: 'todos', label: '待办' },
  { key: 'missed', label: '错过' },
  { key: 'upcoming', label: '即将到期' },
  { key: 'invalidated', label: '已作废' },
  { key: 'done', label: '已完成' },
];

export default function ReminderCenter(p: Props) {
  const [center, setCenter] = useState<ReminderCenterResponse | null>(null);
  const [tab, setTab] = useState<TabKey>('todos');
  const [busyId, setBusyId] = useState<number | null>(null);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    try {
      const c = await api.reminderCenter();
      setCenter(c);
      setError('');
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  // 打开期间每 15 秒轮询；服务端另有 ≤45s 常驻扫描保证发现
  useEffect(() => {
    if (!p.open) return;
    void load();
    const t = window.setInterval(() => void load(), 15000);
    return () => window.clearInterval(t);
  }, [p.open, load]);

  async function act(id: number, fn: () => Promise<unknown>, okMsg: string) {
    setBusyId(id);
    try {
      await fn();
      p.notify(okMsg, 'success');
      await load();
      p.onChanged();
    } catch (e) {
      p.notify((e as Error).message, 'error');
    } finally {
      setBusyId(null);
    }
  }

  if (!p.open) return null;
  const counts: Record<TabKey, number> = {
    todos: center?.todos.length ?? 0,
    missed: center?.missed.length ?? 0,
    upcoming: center?.upcoming.length ?? 0,
    invalidated: center?.invalidated.length ?? 0,
    done: center?.done.length ?? 0,
  };

  return (
    <div className="drawer-backdrop" onMouseDown={(e) => e.target === e.currentTarget && p.onClose()}>
      <aside className="drawer" role="dialog" aria-label="提醒中心">
        <div className="drawer-head">
          <h3>提醒中心</h3>
          <span className="drawer-sub">应用内提醒 · 不发送邮件/系统推送</span>
          <button className="modal-close" onClick={p.onClose} aria-label="关闭">
            ✕
          </button>
        </div>

        {center && (
          <QuietHoursEditor
            table={p.table}
            value={center.quiet_hours}
            onSaved={() => {
              void load();
              p.onChanged();
            }}
            notify={p.notify}
          />
        )}

        <div className="drawer-tabs" role="tablist">
          {TABS.map((t) => (
            <button
              key={t.key}
              role="tab"
              aria-selected={tab === t.key}
              className={tab === t.key ? 'active' : ''}
              onClick={() => setTab(t.key)}
            >
              {t.label}
              {counts[t.key] > 0 && <em className="tab-count">{counts[t.key]}</em>}
            </button>
          ))}
        </div>

        {error && <div className="conflict-banner">{error}</div>}

        <div className="drawer-body">
          {!center && <div className="empty-hint">加载中…</div>}
          {center && tab === 'todos' && <TodoList items={center.todos} busyId={busyId} act={act} empty="当前没有待办提醒" />}
          {center && tab === 'missed' && (
            <TodoList items={center.missed} busyId={busyId} act={act} empty="没有错过的提醒" missed />
          )}
          {center && tab === 'upcoming' && <UpcomingList items={center.upcoming} />}
          {center && tab === 'invalidated' && <InvalidatedList items={center.invalidated} />}
          {center && tab === 'done' && <DoneList items={center.done} />}
        </div>
      </aside>
    </div>
  );
}

function QuietHoursEditor(props: {
  table: OffsetTable;
  value: QuietHoursInfo;
  onSaved: () => void;
  notify: Props['notify'];
}) {
  const [enabled, setEnabled] = useState(props.value.enabled);
  const [zoneId, setZoneId] = useState(props.value.zone_id ?? props.table.zones[0]?.id ?? 'FIC-ALPHA');
  const [start, setStart] = useState(minToHHMM(props.value.start_minute_of_day ?? 22 * 60));
  const [end, setEnd] = useState(minToHHMM(props.value.end_minute_of_day ?? 7 * 60));
  const [saving, setSaving] = useState(false);
  const valid = quietHoursValid(enabled, hhmmToMin(start), hhmmToMin(end));

  async function save() {
    if (!valid) {
      props.notify('安静时段起点与终点不能相同（全天安静将永远没有非安静分钟）', 'error');
      return;
    }
    setSaving(true);
    try {
      await api.putQuietHours({
        enabled,
        zone_id: zoneId,
        start_minute_of_day: hhmmToMin(start),
        end_minute_of_day: hhmmToMin(end),
      });
      props.notify('安静时段已保存：依虚构偏移表解释为 UTC 禁打扰区间', 'success');
      props.onSaved();
    } catch (e) {
      props.notify((e as Error).message, 'error');
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="quiet-box">
      <div className="quiet-row">
        <label className="quiet-toggle">
          <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          本地安静时段
        </label>
        <select value={zoneId} onChange={(e) => setZoneId(e.target.value)} disabled={!enabled}>
          {props.table.zones.map((z) => (
            <option key={z.id} value={z.id}>
              {z.id}
            </option>
          ))}
        </select>
        <input type="time" step={60} value={start} onChange={(e) => setStart(e.target.value)} disabled={!enabled} />
        <span>至</span>
        <input type="time" step={60} value={end} onChange={(e) => setEnd(e.target.value)} disabled={!enabled} />
        <button className="btn sm" onClick={save} disabled={saving || (enabled && !valid)}>
          {saving ? '…' : '保存'}
        </button>
      </div>
      {enabled && !valid && <div className="resolve-note err">起点与终点不能相同。</div>}
      {enabled && (
        <div className="quiet-hint">
          到期落安静区将在下一已确认非安静分钟才生成待办；偏移表覆盖不够时报「无法确定」而不猜。
        </div>
      )}
    </div>
  );
}

function MeetingLine({
  item,
}: {
  item: {
    event_title: string;
    event?: { start_utc_min: number; time_version: number } | null;
    advance_min: number;
    time_version: number;
  };
}) {
  return (
    <div className="rc-title">
      <b>{item.event_title || '（会议已取消）'}</b>
      <span className="rc-meta">
        {item.event ? `开始 ${fmtUtcMin(item.event.start_utc_min)} · ` : item.event === null ? '会议已取消 · ' : ''}
        {advanceLabel(item.advance_min)} · 时间版 v{item.time_version}
      </span>
    </div>
  );
}

function TodoList({
  items,
  busyId,
  act,
  empty,
  missed,
}: {
  items: ReminderTodoInfo[];
  busyId: number | null;
  act: (id: number, fn: () => Promise<unknown>, okMsg: string) => void;
  empty: string;
  missed?: boolean;
}) {
  if (items.length === 0) return <div className="empty-hint">{empty}</div>;
  return (
    <ul className="rc-list">
      {items.map((t) => (
        <li key={t.id} className={`rc-item state-${t.state}`}>
          <MeetingLine item={t} />
          <div className="rc-badges">
            <span className={`badge state-${t.state}`}>{stateLabel(t.state)}</span>
            {missed && <span className="badge missed">错过</span>}
            {t.kind === 'snooze' && <span className="badge snooze">稍后产生</span>}
            {t.deferred && <span className="badge quiet">安静延后</span>}
            {t.quiet_status === 'undetermined' && <span className="badge warn">安静无法确定</span>}
          </div>
          <div className="rc-times">
            原到期 {fmtUtcMin(t.due_utc_min)} · 实际发现 {fmtUtcMin(t.discovered_at_min)}
            {t.deferred && t.expected_discover_utc_min !== t.due_utc_min && (
              <> · 延后至 {fmtUtcMin(t.expected_discover_utc_min)}</>
            )}
          </div>
          {t.defer_reason && <div className="rc-reason">{t.defer_reason}</div>}
          <div className="rc-actions">
            {t.state === 'unread' && (
              <button className="btn ghost sm" disabled={busyId === t.id} onClick={() => act(t.id, () => api.todoRead(t.id), '已标为已读（已读不等于完成）')}>
                标为已读
              </button>
            )}
            {(t.state === 'unread' || t.state === 'read') && (
              <button className="btn ghost sm" disabled={busyId === t.id} onClick={() => act(t.id, () => api.todoSnooze(t.id, 10), '已稍后 10 分钟：产生带父提醒身份的新到期记录')}>
                稍后 10 分钟
              </button>
            )}
            <button className="btn sm" disabled={busyId === t.id} onClick={() => act(t.id, () => api.todoDone(t.id), '已完成：完成历史在改期/取消后仍保留')}>
              完成
            </button>
          </div>
        </li>
      ))}
    </ul>
  );
}

function UpcomingList({ items }: { items: UpcomingInfo[] }) {
  if (items.length === 0) return <div className="empty-hint">没有即将到期的提醒</div>;
  return (
    <ul className="rc-list">
      {items.map((u) => (
        <li key={u.due_id} className="rc-item">
          <MeetingLine item={u} />
          <div className="rc-badges">
            {u.kind === 'snooze' && <span className="badge snooze">稍后产生</span>}
            {u.quiet_status === 'deferred' && <span className="badge quiet">将安静延后</span>}
            {u.quiet_status === 'undetermined' && <span className="badge warn">安静无法确定</span>}
          </div>
          <div className="rc-times">
            到期 {fmtUtcMin(u.due_utc_min)}
            {u.expected_discover_utc_min !== u.due_utc_min && <> · 预计 {fmtUtcMin(u.expected_discover_utc_min)} 发现</>}
          </div>
          {u.defer_reason && <div className="rc-reason">{u.defer_reason}</div>}
        </li>
      ))}
    </ul>
  );
}

function InvalidatedList({ items }: { items: ReminderInvalidatedItem[] }) {
  if (items.length === 0) return <div className="empty-hint">没有已作废的提醒</div>;
  return (
    <ul className="rc-list">
      {items.map((it) => (
        <li key={String(it.id)} className="rc-item state-invalidated">
          <MeetingLine item={it} />
          <div className="rc-badges">
            <span className="badge state-invalidated">{invalidateReasonLabel(it.invalidate_reason)}</span>
            {it.item_type === 'scheduled' && <span className="badge">未被发现</span>}
            {it.item_type === 'todo' && it.kind === 'snooze' && <span className="badge snooze">稍后产生</span>}
          </div>
          <div className="rc-times">
            原到期 {fmtUtcMin(it.due_utc_min)}
            {it.invalidated_at_min != null && <> · 作废于 {fmtUtcMin(it.invalidated_at_min)}</>}
          </div>
        </li>
      ))}
    </ul>
  );
}

function DoneList({ items }: { items: ReminderTodoInfo[] }) {
  if (items.length === 0) return <div className="empty-hint">还没有完成历史</div>;
  return (
    <ul className="rc-list">
      {items.map((t) => (
        <li key={t.id} className="rc-item state-done">
          <MeetingLine item={t} />
          <div className="rc-badges">
            <span className="badge state-done">已完成</span>
            {t.kind === 'snooze' && <span className="badge snooze">稍后产生</span>}
          </div>
          <div className="rc-times">
            原到期 {fmtUtcMin(t.due_utc_min)} · 发现 {fmtUtcMin(t.discovered_at_min)}
            {t.done_at_min != null && <> · 完成于 {fmtUtcMin(t.done_at_min)}</>}
          </div>
        </li>
      ))}
    </ul>
  );
}
