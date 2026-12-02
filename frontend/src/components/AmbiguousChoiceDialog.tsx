import type { Candidate } from '../api/client';
import { minToHHMM } from '../utils/date';

interface Props {
  date: string;
  minute: number;
  candidates: Candidate[];
  onChoose: (c: Candidate) => void;
  onCancel: () => void;
}

/** 拖拽/调整结束落到回拨重复窗口时，强制用户明确选择早一次或晚一次。 */
export default function AmbiguousChoiceDialog(p: Props) {
  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && p.onCancel()}>
      <div className="modal" style={{ maxWidth: 520 }} role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>该落点本地时间对应两个实际时刻</h3>
          <button className="modal-close" onClick={p.onCancel} aria-label="取消">✕</button>
        </div>
        <div className="modal-body">
          <div className="resolve-note warn" style={{ marginTop: 0 }}>
            你拖到了虚构偏移表的回拨重复窗口：本地 <b>{p.date} {minToHHMM(p.minute)}</b> 在
            UTC 时间轴上出现两次。请明确选择要保存的实际时刻（选择后才提交移动）：
          </div>
          <div className="choice-list">
            {p.candidates.map((c, i) => (
              <button
                type="button"
                key={c.utc_min}
                className="choice-card"
                onClick={() => p.onChoose(c)}
              >
                <span className="radio-dot" />
                <span>
                  <div className="cc-title">{i === 0 ? '早一次（UTC 较早）' : '晚一次（UTC 较晚）'}</div>
                  <div className="cc-sub">
                    实际 UTC：{c.utc_label} ｜ 偏移 {c.offset_min >= 0 ? '+' : ''}
                    {c.offset_min} 分钟 ｜ 本地 {c.local_label}
                  </div>
                </span>
              </button>
            ))}
          </div>
        </div>
        <div className="modal-foot">
          <button className="btn ghost" onClick={p.onCancel}>取消拖动</button>
        </div>
      </div>
    </div>
  );
}
