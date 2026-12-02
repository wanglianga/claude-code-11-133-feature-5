import type { OffsetTable, UserInfo } from '../api/client';
import { formatDateCN, todayStr, weekRangeLabel } from '../utils/date';

export type ViewMode = 'day' | 'week';

interface Props {
  user: UserInfo;
  table: OffsetTable | null;
  zoneId: string;
  onZoneChange: (id: string) => void;
  view: ViewMode;
  onViewChange: (v: ViewMode) => void;
  cursor: string;
  weekStart: string;
  onPrev: () => void;
  onNext: () => void;
  onToday: () => void;
  onCursorChange: (d: string) => void;
  onLogout: () => void;
  reminderCount: number;
  onOpenReminders: () => void;
}

export default function TopBar(p: Props) {
  const isWeek = p.view === 'week';
  return (
    <header className="topbar">
      <div className="brand">
        <div className="logo-mark">
          <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
            <rect x="3" y="4.5" width="18" height="16" rx="3" />
            <path d="M3 9h18M8 2.5v4M16 2.5v4" />
          </svg>
        </div>
        <div>
          <div className="title">虚构时区日历</div>
          <div className="sub">FICTIONAL TZ CALENDAR</div>
        </div>
      </div>

      <div className="view-seg" role="tablist" aria-label="视图切换">
        <button className={p.view === 'day' ? 'active' : ''} onClick={() => p.onViewChange('day')}>
          日视图
        </button>
        <button className={p.view === 'week' ? 'active' : ''} onClick={() => p.onViewChange('week')}>
          周视图
        </button>
      </div>

      <div className="nav-group">
        <button className="icon-btn" title="上一段" onClick={p.onPrev}>‹</button>
        <button className="btn ghost sm" onClick={p.onToday}>今天</button>
        <button className="icon-btn" title="下一段" onClick={p.onNext}>›</button>
        <input
          className="date-input"
          type="date"
          value={p.cursor}
          onChange={(e) => e.target.value && p.onCursorChange(e.target.value)}
          aria-label="选择日期"
        />
        <span style={{ color: 'var(--text-2)', fontWeight: 700, minWidth: 150 }}>
          {isWeek ? weekRangeLabel(p.weekStart, 7) : formatDateCN(p.cursor)}
          {p.cursor === todayStr() ? ' · 今天' : ''}
        </span>
      </div>

      <div className="topbar-spacer" />

      <button
        className="icon-btn bell-btn"
        title="提醒中心（应用内提醒，不发送邮件/系统推送）"
        onClick={p.onOpenReminders}
        aria-label="打开提醒中心"
      >
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
          <path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9" />
          <path d="M13.7 21a2 2 0 0 1-3.4 0" />
        </svg>
        {p.reminderCount > 0 && <em className="bell-badge">{p.reminderCount > 99 ? '99+' : p.reminderCount}</em>}
      </button>

      <div className="zone-select-wrap">
        <label htmlFor="zone-select">显示时区</label>
        <select
          id="zone-select"
          className="zone-select"
          value={p.zoneId}
          onChange={(e) => p.onZoneChange(e.target.value)}
          title="显示区改变只改投影，不改变事件 UTC 记录"
        >
          {p.table?.zones.map((z) => (
            <option key={z.id} value={z.id}>
              {z.id} · {z.name.replace(/（.*?）/g, '')}
            </option>
          ))}
        </select>
      </div>

      <div className="user-chip">
        <div className="avatar">{p.user.display_name.slice(0, 1)}</div>
        <div>
          <div className="uname">{p.user.display_name}</div>
          <div className="urole">@{p.user.username} · 本地账号</div>
        </div>
        <button className="btn ghost sm" onClick={p.onLogout} title="退出登录">
          退出
        </button>
      </div>
    </header>
  );
}
