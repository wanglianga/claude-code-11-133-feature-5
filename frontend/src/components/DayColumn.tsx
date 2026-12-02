import { useRef, useState } from 'react';
import type { CalendarInfo, DayPayload, EventInfo } from '../api/client';
import type { LayoutReport } from '../core/layout';
import { PX_PER_MIN, SNAP_MIN, clampMinute, snapMinute } from '../calendar/viewUtils';
import { minToHHMM } from '../utils/date';
import EventBlock from './EventBlock';

type DragState =
  | { kind: 'create'; startMin: number; curMin: number }
  | {
      kind: 'move';
      uid: string;
      startClientY: number;
      grabOffsetMin: number;
      curStartMin: number;
      origStart: number;
      origEnd: number;
      pointerMoved: boolean;
    }
  | {
      kind: 'resize';
      uid: string;
      startClientY: number;
      origStart: number;
      origEnd: number;
      curEndMin: number;
      pointerMoved: boolean;
    };

interface Props {
  dateStr: string;
  day: DayPayload;
  report: LayoutReport;
  calendarById: Map<number, CalendarInfo>;
  eventById: Map<string, EventInfo>;
  conflictUids: Set<string>;
  onCreateSelection: (date: string, startMin: number, endMin: number) => void;
  onEdit: (ev: EventInfo) => void;
  onMove: (uid: string, date: string, startMin: number) => void;
  onResize: (uid: string, date: string, endMin: number) => void;
}

export default function DayColumn(p: Props) {
  const colRef = useRef<HTMLDivElement>(null);
  const dragRef = useRef<DragState | null>(null);
  const [dragView, setDragView] = useState<DragState | null>(null);

  function setDrag(d: DragState | null) {
    dragRef.current = d;
    setDragView(d);
  }

  function yToMin(clientY: number): number {
    const rect = colRef.current!.getBoundingClientRect();
    return snapMinute((clientY - rect.top) / PX_PER_MIN);
  }

  // ---- 空白处框选创建 ----
  function onColumnPointerDown(e: React.PointerEvent<HTMLDivElement>) {
    if (e.button !== 0) return;
    if ((e.target as HTMLElement).closest('[data-event-block]')) return;
    const min = yToMin(e.clientY);
    setDrag({ kind: 'create', startMin: min, curMin: min });
    colRef.current?.setPointerCapture(e.pointerId);
  }

  function onColumnPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (!d || d.kind !== 'create') return;
    setDrag({ ...d, curMin: yToMin(e.clientY) });
  }

  function onColumnPointerUp(e: React.PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (d?.kind === 'create') {
      const lo = Math.min(d.startMin, d.curMin);
      const hi = Math.max(d.startMin, d.curMin);
      if (hi - lo < SNAP_MIN) {
        // 单击空白：创建 30 分钟会议
        const start = Math.min(d.startMin, 1410);
        p.onCreateSelection(p.dateStr, start, Math.min(1440, start + 30));
      } else {
        p.onCreateSelection(p.dateStr, lo, hi);
      }
    }
    setDrag(null);
    try {
      colRef.current?.releasePointerCapture(e.pointerId);
    } catch {
      /* ignore */
    }
  }

  // ---- 拖动移动（保留 UTC 时长由服务端保证；这里给落点本地分钟）----
  function beginMove(e: React.PointerEvent<HTMLDivElement>, uid: string, start: number) {
    if (e.button !== 0) return;
    e.stopPropagation();
    const rect = colRef.current!.getBoundingClientRect();
    const pointerMin = (e.clientY - rect.top) / PX_PER_MIN;
    setDrag({
      kind: 'move',
      uid,
      startClientY: e.clientY,
      grabOffsetMin: pointerMin - start,
      curStartMin: start,
      origStart: start,
      origEnd: p.report.assignments[`${uid}@${p.dateStr}`]?.end ?? start + 60,
      pointerMoved: false,
    });
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }

  function beginResize(e: React.PointerEvent<HTMLDivElement>, uid: string, start: number, end: number) {
    if (e.button !== 0) return;
    e.stopPropagation();
    setDrag({
      kind: 'resize',
      uid,
      startClientY: e.clientY,
      origStart: start,
      origEnd: end,
      curEndMin: end,
      pointerMoved: false,
    });
    (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
  }

  function onBlockPointerMove(e: React.PointerEvent<HTMLDivElement>) {
    const d = dragRef.current;
    if (!d) return;
    if (d.kind === 'move') {
      const rect = colRef.current!.getBoundingClientRect();
      const pointerMin = (e.clientY - rect.top) / PX_PER_MIN;
      const target = snapMinute(pointerMin - d.grabOffsetMin);
      const moved = d.pointerMoved || Math.abs(e.clientY - d.startClientY) > 5;
      setDrag({ ...d, curStartMin: target, pointerMoved: moved });
    } else if (d.kind === 'resize') {
      const target = clampMinute(yToMin(e.clientY));
      const curEnd = Math.max(d.origStart + SNAP_MIN, target);
      const moved = d.pointerMoved || Math.abs(e.clientY - d.startClientY) > 5;
      setDrag({ ...d, curEndMin: curEnd, pointerMoved: moved });
    }
  }

  function onBlockPointerUp() {
    const d = dragRef.current;
    setDrag(null);
    if (!d) return;
    if (d.kind === 'move') {
      const ev = p.eventById.get(d.uid);
      if (!d.pointerMoved && ev) p.onEdit(ev);
      else p.onMove(d.uid, p.dateStr, d.curStartMin);
    } else if (d.kind === 'resize') {
      const ev = p.eventById.get(d.uid);
      if (!d.pointerMoved && ev) p.onEdit(ev);
      else p.onResize(d.uid, p.dateStr, d.curEndMin);
    }
  }

  const hours = Array.from({ length: 24 }, (_, i) => i);
  const createDrag = dragView?.kind === 'create' ? dragView : null;
  const moveDrag = dragView?.kind === 'move' ? dragView : null;
  const resizeDrag = dragView?.kind === 'resize' ? dragView : null;

  return (
    <div
      ref={colRef}
      className="day-column"
      style={{ height: 1440 * PX_PER_MIN }}
      onPointerDown={onColumnPointerDown}
      onPointerMove={onColumnPointerMove}
      onPointerUp={onColumnPointerUp}
    >
      {/* 小时网格线 */}
      {hours.map((h) => (
        <div key={h} className={`hour-line ${h % 3 === 0 ? 'major' : ''}`} style={{ top: h * 60 * PX_PER_MIN }} />
      ))}

      {/* 偏移表异常时段底纹 */}
      {p.day.anomalies.map((a, i) => (
        <div
          key={`${a.kind}-${a.start_min}-${i}`}
          className={`anomaly-band ${a.kind === 'gap' ? 'anomaly-gap' : 'anomaly-fold'}`}
          style={{ top: `${a.start_min * PX_PER_MIN}px`, height: `${(a.end_min - a.start_min) * PX_PER_MIN}px` }}
        >
          <span className="band-label">
            {a.kind === 'gap' ? `不存在 ${minToHHMM(a.start_min)}–${minToHHMM(a.end_min)}` : `重复 ${minToHHMM(a.start_min)}–${minToHHMM(a.end_min)}`}
          </span>
        </div>
      ))}

      {/* 事件块（按布局报告的组内列号渲染） */}
      {p.day.slices.map((s) => {
        const a = p.report.assignments[s.key];
        if (!a) return null;
        const cal = p.calendarById.get(s.calendar_id);
        const isMoveSource = moveDrag?.uid === s.event_uid;
        const isResizeSource = resizeDrag?.uid === s.event_uid;
        return (
          <EventBlock
            key={s.key}
            slice={s}
            assignment={a}
            color={cal?.color ?? s.color}
            conflict={p.conflictUids.has(s.event_uid)}
            sourceDragging={Boolean(isMoveSource || isResizeSource)}
            onMovePointerDown={(e) => beginMove(e, s.event_uid, a.start)}
            onResizePointerDown={(e) => beginResize(e, s.event_uid, a.start, a.end)}
            onPointerMove={onBlockPointerMove}
            onPointerUp={onBlockPointerUp}
          />
        );
      })}

      {/* 框选创建预览 */}
      {createDrag && (
        <div
          className="selection-rect"
          style={{
            top: `${Math.min(createDrag.startMin, createDrag.curMin) * PX_PER_MIN}px`,
            height: `${Math.max(SNAP_MIN, Math.abs(createDrag.curMin - createDrag.startMin)) * PX_PER_MIN}px`,
            left: 2,
            right: 2,
          }}
        >
          <span className="sel-label">
            {minToHHMM(Math.min(createDrag.startMin, createDrag.curMin))}–
            {minToHHMM(Math.max(createDrag.startMin, createDrag.curMin))}（松开新建）
          </span>
        </div>
      )}

      {/* 拖动移动幽灵 */}
      {moveDrag && (
        <div
          className="drag-ghost"
          style={{
            top: `${moveDrag.curStartMin * PX_PER_MIN}px`,
            height: `${(moveDrag.origEnd - moveDrag.origStart) * PX_PER_MIN}px`,
            left: 6,
            right: 6,
          }}
        >
          <span className="sel-label" style={{ position: 'absolute', top: 2, left: 4 }}>
            移到 {minToHHMM(moveDrag.curStartMin)}（时长保持 {moveDrag.origEnd - moveDrag.origStart} 分钟）
          </span>
        </div>
      )}

      {/* 调整结束幽灵 */}
      {resizeDrag && (
        <div
          className="drag-ghost"
          style={{
            top: `${resizeDrag.origStart * PX_PER_MIN}px`,
            height: `${(resizeDrag.curEndMin - resizeDrag.origStart) * PX_PER_MIN}px`,
            left: 6,
            right: 6,
          }}
        >
          <span className="sel-label" style={{ position: 'absolute', bottom: 2, left: 4 }}>
            结束 {minToHHMM(resizeDrag.curEndMin)}（重新反解核正时长）
          </span>
        </div>
      )}
    </div>
  );
}
