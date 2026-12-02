import type { LayoutAssignment, Slice } from '../api/client';
import { minToHHMM } from '../utils/date';
import { PX_PER_MIN, withAlpha } from '../calendar/viewUtils';

interface Props {
  slice: Slice;
  assignment: LayoutAssignment;
  color: string;
  conflict: boolean;
  sourceDragging: boolean;
  onMovePointerDown: (e: React.PointerEvent<HTMLDivElement>) => void;
  onResizePointerDown: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerMove: (e: React.PointerEvent<HTMLDivElement>) => void;
  onPointerUp: (e: React.PointerEvent<HTMLDivElement>) => void;
}

export default function EventBlock(p: Props) {
  const { slice: s, assignment: a } = p;
  const height = Math.max(22, (a.end - a.start) * PX_PER_MIN);
  const leftPct = (a.col / a.cols) * 100;
  const widthPct = 100 / a.cols;
  const endLabel = s.end_local_min >= 1440 ? '24:00' : minToHHMM(s.end_local_min);
  const startLabel = minToHHMM(s.start_local_min);

  return (
    <div
      data-event-block={s.event_uid}
      className={`event-block ${p.conflict ? 'conflict' : ''} ${p.sourceDragging ? 'dragging-source' : ''}`}
      style={{
        top: `${a.start * PX_PER_MIN}px`,
        height: `${height}px`,
        left: `calc(${leftPct}% + 3px)`,
        width: `calc(${widthPct}% - 6px)`,
        background: withAlpha(p.color, '26'),
        borderLeftColor: p.color,
      }}
      title={`${s.title}\n${s.date} ${startLabel}–${endLabel}（显示区本地）\nUTC ${s.start_utc_min}–${s.end_utc_min} 分钟坐标 · 修订 r${s.revision}${p.conflict ? '\n⚠ 与其他日程存在 UTC 交叠冲突' : ''}`}
      onPointerDown={p.onMovePointerDown}
      onPointerMove={p.onPointerMove}
      onPointerUp={p.onPointerUp}
    >
      {p.conflict && <span className="eb-conflict-tag">⚠ 冲突</span>}
      <div className="eb-title">{s.title}</div>
      <div className="eb-time">
        {startLabel}–{endLabel} · {s.calendar_name}
      </div>
      <div
        className="eb-resize"
        title="拖动调整结束时间（重新反解并核正时长）"
        onPointerDown={p.onResizePointerDown}
      />
    </div>
  );
}
