import type { GridResponse } from '../api/client';
import type { RelayoutDiff } from '../core/layout';
import { dayLayoutReport } from '../calendar/viewUtils';
import { minToHHMM } from '../utils/date';

export interface DiffRecord {
  date: string;
  movedUid: string;
  diff: RelayoutDiff;
}

interface Props {
  grid: GridResponse | null;
  lastDiff: DiffRecord | null;
  onClose: () => void;
}

export default function Diagnostics(p: Props) {
  const days = p.grid?.days_payload ?? [];
  return (
    <div className="diag-dock">
      <div className="diag-head">
        <strong>🧮 布局诊断（区间分栏 · 冲突连通组 · 重排范围）</strong>
        <span style={{ color: 'var(--text-3)', fontSize: 12 }}>
          排序键 (起点, 终点, 事件号)；逐项最小可用列；组列宽 = 组内最大同时占用
        </span>
        <span className="spacer" />
        <button className="btn ghost sm" onClick={p.onClose}>收起</button>
      </div>
      <div className="diag-body">
        {p.lastDiff && (
          <div className="diff-line changed">
            <b>最近拖动重排（{p.lastDiff.date}）：</b>
            共 {p.lastDiff.diff.changed_count} 个片段的几何/列分配发生变化；
            重排范围墙钟 {minToHHMM(p.lastDiff.diff.relayout_range.min_start)}–
            {minToHHMM(p.lastDiff.diff.relayout_range.max_end)}。
            {p.lastDiff.diff.changed_items.slice(0, 6).map((c) => (
              <span key={String(c.key)} style={{ marginRight: 10 }}>
                · {String(c.key).slice(0, 24)} [{String(c.change)}]
              </span>
            ))}
          </div>
        )}
        <div className="diag-grid">
          {days.map((d) => {
            const report = dayLayoutReport(d);
            return (
              <div key={d.date} className="diag-group">
                <h5>
                  {d.date} ｜ {d.slices.length} 片段 ｜ {report.groups.length} 个连通组 ｜ 服务端校验问题{' '}
                  {d.layout_problems.length}
                </h5>
                {report.groups.map((g) => (
                  <div key={g.group_id} style={{ marginBottom: 6 }}>
                    <div style={{ fontWeight: 700, color: 'var(--text-2)', marginBottom: 2 }}>
                      组 #{g.group_id} · 列宽 {g.max_columns} · 范围 {minToHHMM(g.range_start)}–{minToHHMM(g.range_end)}
                    </div>
                    {g.item_keys.map((key) => {
                      const a = report.assignments[key];
                      const slice = d.slices.find((s) => s.key === key);
                      if (!a) return null;
                      return (
                        <div className="diag-row" key={key}>
                          <span className="col-badge">c{a.col + 1}/{a.cols}</span>
                          <span title={slice?.title} style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                            {minToHHMM(a.start)}–{minToHHMM(a.end)} {slice?.title ?? key}
                          </span>
                        </div>
                      );
                    })}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
