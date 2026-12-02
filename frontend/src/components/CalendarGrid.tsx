import { useEffect, useMemo, useRef } from 'react';
import type { CalendarInfo, EventInfo, GridResponse } from '../api/client';
import { conflictUidSet, dayLayoutReport } from '../calendar/viewUtils';
import { weekdayCN, formatShort, todayStr } from '../utils/date';
import type { ViewMode } from './TopBar';
import DayColumn from './DayColumn';

interface Props {
  grid: GridResponse | null;
  loading: boolean;
  error: string | null;
  view: ViewMode;
  weekStart: string;
  calendars: CalendarInfo[];
  onOpenCreate: (date: string, startMin: number, endMin: number) => void;
  onOpenEdit: (ev: EventInfo) => void;
  onMove: (uid: string, date: string, startMin: number) => void;
  onResize: (uid: string, date: string, endMin: number) => void;
}

export default function CalendarGrid(p: Props) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const conflictUids = useMemo(() => conflictUidSet(p.grid), [p.grid]);
  const calendarById = useMemo(() => new Map(p.calendars.map((c) => [c.id, c])), [p.calendars]);
  const eventById = useMemo(() => new Map((p.grid?.events ?? []).map((e) => [e.uid, e])), [p.grid]);

  useEffect(() => {
    // 打开/切换日期后滚动到清晨位置，便于看到早间密会与异常带
    if (scrollRef.current) scrollRef.current.scrollTop = 260;
  }, [p.grid?.start_date, p.view]);

  const days = p.grid?.days_payload ?? [];
  const today = todayStr();

  return (
    <div className="grid-scroll" ref={scrollRef}>
      {p.loading && <div className="grid-loading">加载日历切片与布局…</div>}
      {p.error && <div className="grid-error">加载失败：{p.error}</div>}
      {!p.loading && !p.error && days.length === 0 && (
        <div className="empty-state">
          <div className="big">🗓️</div>
          该区间没有日历数据
        </div>
      )}

      <div className="grid-inner" style={{ minWidth: p.view === 'week' ? 1080 : 760 }}>
        <div className="grid-header-row">
          <div className="gutter-corner" />
          {days.map((d) => {
            const isToday = d.date === today;
            return (
              <div key={d.date} className={`day-header ${isToday ? 'today' : ''}`}>
                <div className="wd">{weekdayCN(d.date)}</div>
                <div className="dt">{formatShort(d.date)}</div>
                <span className="zone-tag">
                  {p.grid?.zone.id} · {d.anomalies.length > 0 ? `异常段 ${d.anomalies.length}` : '正常日'}
                </span>
              </div>
            );
          })}
        </div>

        <div className="grid-body-row">
          <div className="time-gutter">
            {Array.from({ length: 24 }, (_, h) => (
              <span key={h} className="hour-label" style={{ top: `${h * 60}px` }}>
                {String(h).padStart(2, '0')}:00
              </span>
            ))}
          </div>

          {days.map((d) => {
            // 客户端按日历可见性过滤后再算列，保证隐藏日历不占位
            const visibleSlices = d.slices.filter((s) => calendarById.get(s.calendar_id)?.is_visible !== false);
            const visibleDay = { ...d, slices: visibleSlices };
            const report = dayLayoutReport(visibleDay);
            return (
              <DayColumn
                key={d.date}
                dateStr={d.date}
                day={visibleDay}
                report={report}
                calendarById={calendarById}
                eventById={eventById}
                conflictUids={conflictUids}
                onCreateSelection={p.onOpenCreate}
                onEdit={p.onOpenEdit}
                onMove={p.onMove}
                onResize={p.onResize}
              />
            );
          })}
        </div>
      </div>
    </div>
  );
}
