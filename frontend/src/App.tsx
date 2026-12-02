import { useCallback, useEffect, useMemo, useState } from 'react';
import {
  ApiClientError,
  ZONE_KEY,
  VIEW_KEY,
  api,
  clearAuth,
  getToken,
  loadUser,
  newOperationId,
  type CalendarInfo,
  type Candidate,
  type EventInfo,
  type GridResponse,
  type OffsetTable,
  type UserInfo,
} from './api/client';
import { getZone, resolveDateTime, formatUtcMin } from './core/tz';
import { relayoutDiff } from './core/layout';
import { dayLayoutReport } from './calendar/viewUtils';
import { addDays, formatDateCN, normalizeDayMinute, todayStr, weekRangeLabel, weekStartMonday } from './utils/date';
import Login from './components/Login';
import TopBar, { type ViewMode } from './components/TopBar';
import Sidebar from './components/Sidebar';
import CalendarGrid from './components/CalendarGrid';
import EventModal, { type ModalState } from './components/EventModal';
import AmbiguousChoiceDialog from './components/AmbiguousChoiceDialog';
import Diagnostics, { type DiffRecord } from './components/Diagnostics';
import ReminderCenter from './components/ReminderCenter';

interface Toast {
  id: number;
  text: string;
  kind: 'info' | 'success' | 'error';
}

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(() => loadUser());
  const [booting, setBooting] = useState(true);
  const [table, setTable] = useState<OffsetTable | null>(null);
  const [calendars, setCalendars] = useState<CalendarInfo[]>([]);
  const [zoneId, setZoneId] = useState<string>(() => localStorage.getItem(ZONE_KEY) || 'FIC-ALPHA');
  const [view, setView] = useState<ViewMode>(() => (localStorage.getItem(VIEW_KEY) as ViewMode) || 'day');
  const [cursor, setCursor] = useState<string>(todayStr());
  const [selectedCalId, setSelectedCalId] = useState<number | null>(null);
  const [grid, setGrid] = useState<GridResponse | null>(null);
  const [loadingGrid, setLoadingGrid] = useState(false);
  const [gridError, setGridError] = useState<string | null>(null);
  const [modal, setModal] = useState<ModalState | null>(null);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [diagOpen, setDiagOpen] = useState(false);
  const [lastDiff, setLastDiff] = useState<DiffRecord | null>(null);
  const [reminderOpen, setReminderOpen] = useState(false);
  const [reminderCount, setReminderCount] = useState(0);
  // 拖拽/改结束落到回拨重复窗口时，等待用户明确选择早一次/晚一次
  const [pendingChoice, setPendingChoice] = useState<{
    kind: 'move' | 'resize';
    uid: string;
    dateStr: string;
    minute: number;
    candidates: Candidate[];
  } | null>(null);

  const weekStart = useMemo(() => weekStartMonday(cursor), [cursor]);
  const gridStart = view === 'week' ? weekStart : cursor;
  const gridDays = view === 'week' ? 7 : 1;

  const notify = useCallback((text: string, kind: Toast['kind'] = 'info') => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, text, kind }]);
    window.setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), 6000);
  }, []);

  // 启动时用本地令牌恢复会话
  useEffect(() => {
    if (!getToken()) {
      setBooting(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => {
        clearAuth();
        setUser(null);
      })
      .finally(() => setBooting(false));
  }, []);

  // API 客户端在令牌失效时派发事件，回到登录页
  useEffect(() => {
    const onUnauthorized = () => {
      setUser(null);
      setModal(null);
      setPendingChoice(null);
    };
    window.addEventListener('ftc:unauthorized', onUnauthorized);
    return () => window.removeEventListener('ftc:unauthorized', onUnauthorized);
  }, []);

  // 登录后加载偏移表与日历
  useEffect(() => {
    if (!user) return;
    api
      .table()
      .then(setTable)
      .catch((e) => notify(`偏移表加载失败：${e.message}`, 'error'));
    api
      .calendars()
      .then((r) => setCalendars(r.calendars))
      .catch((e) => notify(`日历加载失败：${e.message}`, 'error'));
  }, [user, notify]);

  // 提醒角标：每 30 秒轮询未读数（服务端常驻扫描 ≤45s 保证发现，前端只读结果）
  const refreshReminderSummary = useCallback(() => {
    if (!getToken()) return;
    api
      .reminderSummary()
      .then((s) => setReminderCount(s.unread + s.missed_unread))
      .catch(() => undefined);
  }, []);
  useEffect(() => {
    if (!user) return;
    refreshReminderSummary();
    const t = window.setInterval(refreshReminderSummary, 30000);
    return () => window.clearInterval(t);
  }, [user, refreshReminderSummary]);

  useEffect(() => {
    localStorage.setItem(ZONE_KEY, zoneId);
  }, [zoneId]);
  useEffect(() => {
    localStorage.setItem(VIEW_KEY, view);
  }, [view]);

  const loadGrid = useCallback(async (): Promise<GridResponse | null> => {
    if (!user) return null;
    setLoadingGrid(true);
    setGridError(null);
    try {
      const g = await api.grid(zoneId, gridStart, gridDays, selectedCalId);
      setGrid(g);
      return g;
    } catch (e) {
      const msg = (e as Error).message;
      setGridError(msg);
      return null;
    } finally {
      setLoadingGrid(false);
    }
  }, [user, zoneId, gridStart, gridDays, selectedCalId]);

  useEffect(() => {
    void loadGrid();
  }, [loadGrid]);

  function handleLogout() {
    api.logout().catch(() => undefined);
    clearAuth();
    setUser(null);
    setGrid(null);
    setModal(null);
  }

  async function createCalendar(name: string, color: string) {
    const r = await api.createCalendar(name, color);
    setCalendars((list) => [...list, r.calendar]);
    notify(`日历「${name}」已创建`, 'success');
  }

  async function toggleVisible(cal: CalendarInfo) {
    const r = await api.updateCalendar(cal.id, { is_visible: !cal.is_visible });
    setCalendars((list) => list.map((c) => (c.id === cal.id ? r.calendar : c)));
  }

  function shift(delta: number) {
    setCursor((d) => addDays(d, delta));
  }

  function jumpToScenario() {
    setView('day');
    setZoneId('FIC-ALPHA');
    setCursor('2026-01-01');
    setDiagOpen(true);
    notify('已跳转到题目场景日 2026-01-01（FIC-ALPHA）：可见 03:00–04:00 空缺、06:00–07:00 重复底纹与早晚密会布局', 'info');
  }

  function openCreate(date: string, startMin: number, endMin: number) {
    setModal({
      mode: 'create',
      calendarId: selectedCalId ?? calendars.find((c) => c.is_visible)?.id ?? calendars[0]?.id ?? null,
      zoneId,
      presetStart: { date, minute: startMin },
      presetEnd: { date, minute: endMin },
    });
  }

  function openEdit(ev: EventInfo) {
    setModal({ mode: 'edit', event: ev });
  }

  async function handleSaved(
    res: { event: EventInfo; conflict_count?: number; conflicts?: EventInfo[] },
    isCreate: boolean,
  ) {
    setModal(null);
    await loadGrid();
    refreshReminderSummary(); // 改期会影响提醒时间版，角标同步刷新
    const cc = res.conflict_count ?? res.conflicts?.length ?? 0;
    notify(
      isCreate
        ? `会议「${res.event.title}」已保存：UTC 分钟 ${res.event.start_utc_min}–${res.event.end_utc_min}（修订 r${res.event.revision}）${cc ? `；提示 ${cc} 个时间冲突，冲突不阻止保存` : ''}`
        : `修改已保存：修订 r${res.event.revision}，UTC 时长 ${res.event.duration_min} 分钟${cc ? `；冲突提示 ${cc} 条` : ''}`,
      cc ? 'info' : 'success',
    );
  }

  function handleConflict(current: EventInfo) {
    setModal({ mode: 'edit', event: current });
    void loadGrid();
  }

  function mutationError(e: unknown) {
    const ae = e as ApiClientError;
    if (ae.status === 409 && ae.errorCode === 'REVISION_CONFLICT') {
      notify('版本冲突：该事件已有更新的修订，旧标签保存未覆盖；已刷新数据，请重新打开编辑', 'error');
      void loadGrid();
    } else {
      notify(ae.message || '操作失败', 'error');
    }
  }

  /** 拖拽/缩放落点反解：1440 归一到次日零点；返回候选（0/1/2）。 */
  function resolveDrop(dateStr: string, minute: number): { date: string; minute: number; cands: Candidate[] } {
    const norm = normalizeDayMinute(dateStr, minute);
    if (!table) return { ...norm, cands: [] };
    const zone = getZone(table, zoneId);
    try {
      return { ...norm, cands: resolveDateTime(zone, norm.date, norm.minute, table) };
    } catch {
      return { ...norm, cands: [] };
    }
  }

  const visibleSlicesOf = (d: GridResponse['days_payload'][number]) => ({
    ...d,
    slices: d.slices.filter((s) => calendars.find((c) => c.id === s.calendar_id)?.is_visible !== false),
  });

  async function commitMove(uid: string, dateStr: string, cand: Candidate) {
    if (!grid) return;
    const ev = grid.events.find((e) => e.uid === uid);
    const day = grid.days_payload.find((d) => d.date === dateStr);
    const before = day ? dayLayoutReport(visibleSlicesOf(day)) : null;
    try {
      const res = await api.moveEvent(uid, {
        start_utc_min: cand.utc_min,
        expected_revision: ev?.revision,
        operation_id: newOperationId(),
      });
      const fresh = await loadGrid();
      const afterDay = fresh?.days_payload.find((d) => d.date === dateStr);
      if (before && afterDay) {
        const after = dayLayoutReport(visibleSlicesOf(afterDay));
        setLastDiff({ date: dateStr, movedUid: uid, diff: relayoutDiff(before, after) });
      }
      const cc = res.conflict_count ?? 0;
      notify(
        `已拖动「${res.event.title}」到 ${cand.utc_label}（偏移 ${cand.offset_min}）；原 UTC 时长 ${res.event.duration_min} 分钟保持${cc ? `；冲突提示 ${cc} 条` : ''}`,
        cc ? 'info' : 'success',
      );
    } catch (e) {
      mutationError(e);
    }
  }

  /** 拖拽移动：落点本地分钟反解；零解拒绝；两解弹选择框由用户明确决定；唯一解直接提交（UTC 时长由服务端保留）。 */
  const handleMove = async (uid: string, dateStr: string, targetMin: number) => {
    if (!table || !grid) return;
    const { date, minute, cands } = resolveDrop(dateStr, targetMin);
    if (cands.length === 0) {
      notify('落点本地时间在虚构偏移表中不存在（跳变空缺，零解），会议未移动', 'error');
      return;
    }
    if (cands.length === 2) {
      setPendingChoice({ kind: 'move', uid, dateStr: date, minute, candidates: cands });
      return;
    }
    await commitMove(uid, date, cands[0]);
  };

  async function commitResize(uid: string, dateStr: string, cand: Candidate) {
    if (!grid) return;
    const ev = grid.events.find((e) => e.uid === uid);
    try {
      const res = await api.updateEvent(uid, {
        end_utc_min: cand.utc_min,
        expected_revision: ev?.revision,
        operation_id: newOperationId(),
      });
      await loadGrid();
      notify(
        `结束时刻反解为 ${cand.local_label}（UTC ${cand.utc_label}）；时长核正为 ${res.event.duration_min} 分钟`,
        'success',
      );
    } catch (e) {
      mutationError(e);
    }
  }

  /** 拖拽结束手柄：新结束本地时刻反解；两解同样要求显式选择。 */
  const handleResize = async (uid: string, dateStr: string, targetEndMin: number) => {
    if (!table || !grid) return;
    const { date, minute, cands } = resolveDrop(dateStr, targetEndMin);
    if (cands.length === 0) {
      notify('新结束时间在偏移表中不存在（零解），未修改', 'error');
      return;
    }
    if (cands.length === 2) {
      setPendingChoice({ kind: 'resize', uid, dateStr: date, minute, candidates: cands });
      return;
    }
    await commitResize(uid, date, cands[0]);
  };

  async function choosePending(cand: Candidate) {
    const p = pendingChoice;
    setPendingChoice(null);
    if (!p) return;
    if (p.kind === 'move') await commitMove(p.uid, p.dateStr, cand);
    else await commitResize(p.uid, p.dateStr, cand);
  }

  async function handleDeleted(ev: EventInfo) {
    setModal(null);
    await loadGrid();
    refreshReminderSummary(); // 取消会议使未完成提醒作废
    notify(`会议「${ev.title}」已删除，其在各显示日的分片已一并移除`, 'success');
  }

  if (booting) {
    return (
      <div style={{ display: 'grid', placeItems: 'center', height: '100%', color: 'var(--text-2)', fontWeight: 700 }}>
        <span className="spinner dark" style={{ width: 22, height: 22, marginRight: 10 }} />
        正在恢复会话…
      </div>
    );
  }

  if (!user) {
    return <Login onAuthed={(_token, u) => setUser(u)} />;
  }

  const maxSegEnd = table ? Math.max(...table.zones.flatMap((z) => z.segments.map((s) => s.end_utc_min))) : 0;
  const coverage = table ? `${table.epoch_utc.slice(0, 10)} 至 ${formatUtcMin(maxSegEnd, table).slice(0, 10)} UTC` : '—';

  return (
    <div className="app-shell">
      <TopBar
        user={user}
        table={table}
        zoneId={zoneId}
        onZoneChange={setZoneId}
        view={view}
        onViewChange={setView}
        cursor={cursor}
        weekStart={weekStart}
        onPrev={() => shift(view === 'day' ? -1 : -7)}
        onNext={() => shift(view === 'day' ? 1 : 7)}
        onToday={() => setCursor(todayStr())}
        onCursorChange={setCursor}
        onLogout={handleLogout}
        reminderCount={reminderCount}
        onOpenReminders={() => setReminderOpen(true)}
      />

      <div className="main-row">
        <Sidebar
          calendars={calendars}
          selectedCalId={selectedCalId}
          onSelect={setSelectedCalId}
          onToggleVisible={toggleVisible}
          onCreate={createCalendar}
          diagnosticsOpen={diagOpen}
          onToggleDiagnostics={() => setDiagOpen((v) => !v)}
          tzCoverage={coverage}
        />

        <main className="content">
          <div className="content-head">
            <h2>{view === 'day' ? formatDateCN(gridStart) : `周视图 · ${weekRangeLabel(weekStart, 7)}`}</h2>
            <span className="meta">
              显示时区 <b>{zoneId}</b>（切换只改投影） · 事件以 UTC 整数分钟存储于 PostgreSQL
            </span>
            <span className="spacer" />
            <button className="hint-pill" onClick={jumpToScenario} title="加载题目规定的锚点场景日">
              🎯 跳转 2026-01-01 锚点场景
            </button>
          </div>

          <CalendarGrid
            grid={grid}
            loading={loadingGrid}
            error={gridError}
            view={view}
            weekStart={weekStart}
            calendars={calendars}
            onOpenCreate={openCreate}
            onOpenEdit={openEdit}
            onMove={handleMove}
            onResize={handleResize}
          />

          {diagOpen && <Diagnostics grid={grid} lastDiff={lastDiff} onClose={() => setDiagOpen(false)} />}
        </main>
      </div>

      {modal && table && (
        <EventModal
          key={`${modal.mode}-${modal.event?.uid ?? 'new'}-${modal.event?.revision ?? 0}-${modal.presetStart?.minute ?? 0}`}
          table={table}
          defaultZoneId={zoneId}
          calendars={calendars}
          state={modal}
          onClose={() => setModal(null)}
          onSaved={handleSaved}
          onConflict={handleConflict}
          onDeleted={handleDeleted}
          notify={notify}
        />
      )}

      {pendingChoice && (
        <AmbiguousChoiceDialog
          date={pendingChoice.dateStr}
          minute={pendingChoice.minute}
          candidates={pendingChoice.candidates}
          onChoose={choosePending}
          onCancel={() => setPendingChoice(null)}
        />
      )}

      {table && (
        <ReminderCenter
          table={table}
          open={reminderOpen}
          onClose={() => setReminderOpen(false)}
          onChanged={refreshReminderSummary}
          notify={notify}
        />
      )}

      <div className="toast-stack">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            {t.text}
          </div>
        ))}
      </div>
    </div>
  );
}
