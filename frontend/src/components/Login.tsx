import { useState } from 'react';
import { api, saveAuth, type UserInfo } from '../api/client';

interface Props {
  onAuthed: (token: string, user: UserInfo) => void;
}

const DEMO_ACCOUNTS = [
  { username: 'ana', label: 'ana · 组织者（含完整场景）' },
  { username: 'bo', label: 'bo · 成员' },
  { username: 'chen', label: 'chen · 成员' },
];

export default function Login({ onAuthed }: Props) {
  const [mode, setMode] = useState<'login' | 'register'>('login');
  const [username, setUsername] = useState('ana');
  const [displayName, setDisplayName] = useState('');
  const [password, setPassword] = useState('fictional123');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    setBusy(true);
    try {
      const res =
        mode === 'login'
          ? await api.login(username.trim(), password)
          : await api.register(username.trim(), displayName.trim() || username.trim(), password);
      saveAuth(res.token, res.user);
      onAuthed(res.token, res.user);
    } catch (err) {
      const msg = (err as { message?: string }).message || '登录失败';
      const code = (err as { errorCode?: string }).errorCode;
      setError(code === 'BAD_CREDENTIALS' ? '用户名或密码不正确。测试账号：ana / fictional123' : msg);
    } finally {
      setBusy(false);
    }
  }

  function fillDemo(u: string) {
    setMode('login');
    setUsername(u);
    setPassword('fictional123');
    setError('');
  }

  return (
    <div className="login-page">
      <div className="login-hero">
        <h1>
          跨地区团队的<br />
          <span className="accent">多时区日历</span>
        </h1>
        <p>
          每个地区看到的钟面时间都来自同一张<b>虚构偏移表</b>：会议以 UTC 整数分钟落库，
          显示时区只做投影。拖动会议保持真实时长，遇到跳变空缺拒绝、回拨重复请你选择早一次或晚一次——
          绝不会把某个地区的钟面时间当成所有人的共同时间。
        </p>
        <div className="anchor-card">
          <h3>📐 随项目提供的偏移表锚点（FIC-ALPHA，epoch 2026-01-01T00:00Z）</h3>
          <ul>
            <li>
              UTC 第 <code>120</code> 分钟偏移 <code>+60 → +120</code>：本地
              <code> [180,240) </code>（03:00–04:00）<b>不存在</b>，反解零解、拒绝保存。
            </li>
            <li>
              UTC 第 <code>300</code> 分钟偏移 <code>+120 → +60</code>：本地
              <code> [360,420) </code>（06:00–07:00）<b>出现两次</b>：早一次 UTC
              <code> 270 </code>（+120）、晚一次 UTC <code>330</code>（+60）。
            </li>
            <li>本应用只有本地虚构账号，不接真实邮箱；覆盖范围外不猜测浏览器时区。</li>
          </ul>
        </div>
      </div>

      <div className="login-card">
        <div className="logo-row">
          <div className="logo-mark">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
              <rect x="3" y="4.5" width="18" height="16" rx="3" />
              <path d="M3 9h18M8 2.5v4M16 2.5v4" />
              <path d="M8 14h3v3H8z" fill="currentColor" stroke="none" />
            </svg>
          </div>
          <h2>虚构时区日历</h2>
        </div>
        <div className="sub">React + TypeScript · FastAPI · PostgreSQL</div>

        <div className="seg-tabs">
          <button type="button" className={mode === 'login' ? 'active' : ''} onClick={() => setMode('login')}>
            登录
          </button>
          <button type="button" className={mode === 'register' ? 'active' : ''} onClick={() => setMode('register')}>
            注册本地账号
          </button>
        </div>

        {error && <div className="login-error">{error}</div>}

        <form onSubmit={submit}>
          <div className="field">
            <label>用户名（虚构，无需邮箱）</label>
            <input value={username} onChange={(e) => setUsername(e.target.value)} placeholder="ana" autoComplete="username" />
          </div>
          {mode === 'register' && (
            <div className="field">
              <label>显示名称</label>
              <input value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="你的名字" />
            </div>
          )}
          <div className="field">
            <label>密码</label>
            <input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
          </div>
          <button className="btn block" type="submit" disabled={busy}>
            {busy ? <span className="spinner" /> : null}
            {mode === 'login' ? '进入日历' : '创建账号并进入'}
          </button>
        </form>

        <div className="demo-accounts">
          <div className="hint">一键填入演示账号（密码均为 <b>fictional123</b>），ana 含完整场景数据：</div>
          <div className="demo-chips">
            {DEMO_ACCOUNTS.map((a) => (
              <button key={a.username} type="button" className="demo-chip" onClick={() => fillDemo(a.username)} title={a.label}>
                {a.username}
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
