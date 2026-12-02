import { useState } from 'react';
import type { CalendarInfo } from '../api/client';

interface Props {
  calendars: CalendarInfo[];
  selectedCalId: number | null;
  onSelect: (id: number | null) => void;
  onToggleVisible: (cal: CalendarInfo) => void;
  onCreate: (name: string, color: string) => Promise<void>;
  diagnosticsOpen: boolean;
  onToggleDiagnostics: () => void;
  tzCoverage: string;
}

const COLORS = ['#4f6ef7', '#db2777', '#16a34a', '#d97706', '#0ea5e9', '#7c3aed', '#e5484d', '#0d9488'];

export default function Sidebar(p: Props) {
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState('');
  const [color, setColor] = useState(COLORS[0]);
  const [busy, setBusy] = useState(false);

  async function submit() {
    if (!name.trim()) return;
    setBusy(true);
    try {
      await p.onCreate(name.trim(), color);
      setName('');
      setAdding(false);
    } finally {
      setBusy(false);
    }
  }

  return (
    <aside className="sidebar">
      <section className="side-section">
        <h4>
          日历
          <button className="btn ghost sm" onClick={() => setAdding((v) => !v)}>
            + 新建
          </button>
        </h4>

        <div
          className={`cal-row ${p.selectedCalId === null ? 'selected' : ''}`}
          onClick={() => p.onSelect(null)}
          title="显示全部可见日历"
        >
          <span className="cal-dot" style={{ background: 'linear-gradient(135deg,#4f6ef7,#8b5cf6)' }} />
          <span className="cal-name">全部日历</span>
        </div>

        {p.calendars.map((c) => (
          <div
            key={c.id}
            className={`cal-row ${p.selectedCalId === c.id ? 'selected' : ''} ${c.is_visible ? '' : 'hidden-cal'}`}
            onClick={() => p.onSelect(p.selectedCalId === c.id ? null : c.id)}
            title={c.is_visible ? '点击按此日历筛选；点眼睛隐藏' : '已隐藏；点眼睛显示'}
          >
            <span className="cal-dot" style={{ background: c.color }} />
            <span className="cal-name">{c.name}</span>
            <button
              className="cal-eye"
              title={c.is_visible ? '隐藏该日历' : '显示该日历'}
              onClick={(e) => {
                e.stopPropagation();
                p.onToggleVisible(c);
              }}
            >
              {c.is_visible ? '👁' : '🚫'}
            </button>
          </div>
        ))}

        {adding && (
          <div className="add-cal-form">
            <input
              autoFocus
              value={name}
              placeholder="日历名称，如：华东项目组"
              onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && submit()}
            />
            <div className="color-swatches">
              {COLORS.map((c) => (
                <button
                  key={c}
                  type="button"
                  className={`swatch ${color === c ? 'active' : ''}`}
                  style={{ background: c }}
                  onClick={() => setColor(c)}
                  aria-label={`颜色 ${c}`}
                />
              ))}
            </div>
            <button className="btn sm" onClick={submit} disabled={busy || !name.trim()}>
              {busy ? '…' : '创建'}
            </button>
          </div>
        )}
      </section>

      <section className="side-section">
        <h4>布局诊断</h4>
        <button className={`btn diag-toggle ${p.diagnosticsOpen ? 'active' : ''}`} onClick={p.onToggleDiagnostics}>
          {p.diagnosticsOpen ? '▾ 收起分栏/重排诊断' : '▸ 展开分栏/重排诊断'}
        </button>
      </section>

      <div className="side-note">
        🧭 时区完全依据项目自带的<b>虚构偏移表</b>，覆盖：{p.tzCoverage}。
        <br />
        覆盖范围外的时间会被拒绝，<b>不读取浏览器时区</b>。
        <br />
        冲突仅提示、不阻止保存；结束等于下一开始不算交叠。
      </div>
    </aside>
  );
}
