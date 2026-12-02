import { useEffect, useMemo, useRef, useState } from 'react';
import {
  ApiClientError,
  api,
  newOperationId,
  type CalendarInfo,
  type Candidate,
  type EventInfo,
  type OffsetTable,
  type ReminderRuleInfo,
} from '../api/client';
import { getZone, resolveDateTime, utcToLocal, type Choice } from '../core/tz';
import { advanceLabel, fmtUtcMin, normalizeAdvanceList, parseAdvanceInput } from '../core/reminderUtils';
import { hhmmToMin, minToHHMM, todayStr } from '../utils/date';

export interface ModalState {
  mode: 'create' | 'edit';
  calendarId?: number | null;
  zoneId?: string;
  presetStart?: { date: string; minute: number };
  presetEnd?: { date: string; minute: number };
  event?: EventInfo;
}

type ChoiceState = Choice | null;

interface EndpointState {
  status: 'ok' | 'zero' | 'ambiguous';
  candidate?: Candidate;
  candidates: Candidate[];
}

function evaluate(cands: Candidate[], choice: ChoiceState): EndpointState {
  if (cands.length === 0) return { status: 'zero', candidates: cands };
  if (cands.length === 1) return { status: 'ok', candidate: cands[0], candidates: cands };
  if (choice === null || choice === undefined) return { status: 'ambiguous', candidates: cands };
  let c: Candidate | undefined;
  if (choice === 'earlier') c = cands[0];
  else if (choice === 'later') c = cands[cands.length - 1];
  else c = cands.find((x) => x.utc_min === choice);
  return c ? { status: 'ok', candidate: c, candidates: cands } : { status: 'ambiguous', candidates: cands };
}

interface Props {
  table: OffsetTable;
  defaultZoneId: string;
  calendars: CalendarInfo[];
  state: ModalState;
  onClose: () => void;
  onSaved: (res: { event: EventInfo; conflict_count?: number; conflicts?: EventInfo[] }, isCreate: boolean) => void;
  onConflict: (current: EventInfo) => void;
  onDeleted: (ev: EventInfo) => void;
  notify: (text: string, kind?: 'info' | 'success' | 'error') => void;
}

export default function EventModal(p: Props) {
  const { state, table, calendars } = p;
  const isCreate = state.mode === 'create';
  const ev = state.event;
  const opIdRef = useRef<string>(newOperationId());

  const [title, setTitle] = useState(ev?.title ?? '');
  const [description, setDescription] = useState(ev?.description ?? '');
  const [calendarId, setCalendarId] = useState<number>(
    state.calendarId ?? ev?.calendar_id ?? calendars[0]?.id ?? 0,
  );
  const [zoneId, setZoneId] = useState<string>(ev?.created_zone_id ?? state.zoneId ?? p.defaultZoneId);
  const zone = getZone(table, zoneId);

  const initial = useMemo(() => {
    if (ev) {
      const z = getZone(table, ev.created_zone_id);
      const s = utcToLocal(z, ev.start_utc_min, table);
      const e = utcToLocal(z, ev.end_utc_min, table);
      return {
        sDate: s.date,
        sTime: minToHHMM(s.minute_of_day),
        eDate: e.date,
        eTime: minToHHMM(e.minute_of_day),
        sChoice: ev.start_utc_min as ChoiceState,
        eChoice: ev.end_utc_min as ChoiceState,
      };
    }
    const ps = state.presetStart ?? { date: todayStr(), minute: 9 * 60 };
    const pe = state.presetEnd ?? { date: ps.date, minute: Math.min(1440, ps.minute + 60) };
    return {
      sDate: ps.date,
      sTime: minToHHMM(ps.minute),
      eDate: pe.date,
      eTime: minToHHMM(pe.minute),
      sChoice: null as ChoiceState,
      eChoice: null as ChoiceState,
    };
    // 仅在挂载时初始化
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const [sDate, setSDate] = useState(initial.sDate);
  const [sTime, setSTime] = useState(initial.sTime);
  const [eDate, setEDate] = useState(initial.eDate);
  const [eTime, setETime] = useState(initial.eTime);
  const [sChoice, setSChoice] = useState<ChoiceState>(initial.sChoice);
  const [eChoice, setEChoice] = useState<ChoiceState>(initial.eChoice);
  const [busy, setBusy] = useState(false);
  const [formError, setFormError] = useState('');
  const [unknownOp, setUnknownOp] = useState(false);
  const [querying, setQuerying] = useState(false);
  // 提醒：非负提前分钟数集合（锚定会议开始，与页面刷新时间无关）
  const [reminderMinutes, setReminderMinutes] = useState<number[]>([]);
  const [reminderInput, setReminderInput] = useState('');
  const [reminderRules, setReminderRules] = useState<ReminderRuleInfo[]>([]);
  const [remindersBusy, setRemindersBusy] = useState(false);

  // 编辑模式：加载当前时间版的提醒集合
  useEffect(() => {
    if (!ev) return;
    api
      .eventReminders(ev.uid)
      .then((r) => {
        const pending = r.reminders.filter((x) => x.status === 'pending');
        setReminderMinutes(pending.map((x) => x.advance_min));
        setReminderRules(pending);
      })
      .catch(() => undefined);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ev?.uid]);

  function addReminderMinute() {
    const n = parseAdvanceInput(reminderInput);
    if (n === null) {
      setFormError('提前量必须是非负整数分钟（0 表示会议开始时）。');
      return;
    }
    setFormError('');
    setReminderMinutes((list) => normalizeAdvanceList([...list, n]));
    setReminderInput('');
  }

  async function saveReminders() {
    if (!ev) return;
    setRemindersBusy(true);
    try {
      const r = await api.putEventReminders(ev.uid, reminderMinutes);
      setReminderRules(r.reminders.filter((x) => x.status === 'pending'));
      setReminderMinutes(r.reminders.filter((x) => x.status === 'pending').map((x) => x.advance_min));
      p.notify(`提醒已保存：${r.reminders.length} 条（时间版 v${r.time_version}，到期=开始-提前量）`, 'success');
    } catch (err) {
      p.notify((err as Error).message, 'error');
    } finally {
      setRemindersBusy(false);
    }
  }

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !busy) p.onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy]);

  const sCands = useMemo(() => {
    try {
      return resolveDateTime(zone, sDate, hhmmToMin(sTime), table);
    } catch {
      return [];
    }
  }, [zone, sDate, sTime, table]);
  const eCands = useMemo(() => {
    try {
      return resolveDateTime(zone, eDate, hhmmToMin(eTime), table);
    } catch {
      return [];
    }
  }, [zone, eDate, eTime, table]);

  const sState = evaluate(sCands, sChoice);
  const eState = evaluate(eCands, eChoice);
  const orderOk = sState.candidate && eState.candidate ? eState.candidate.utc_min > sState.candidate.utc_min : false;
  const canSave =
    title.trim().length > 0 && calendarId > 0 && sState.status === 'ok' && eState.status === 'ok' && orderOk && !busy;

  function changeZone(id: string) {
    setZoneId(id);
    // 切换创作时区后，原选择是按旧时区 UTC 存的，需要用户在新解释下重新确认
    setSChoice(null);
    setEChoice(null);
    setFormError('');
  }

  async function submit() {
    if (!canSave) {
      if (!orderOk) setFormError('结束的实际 UTC 时刻必须严格晚于开始（区间左闭右开）。');
      return;
    }
    setFormError('');
    setUnknownOp(false);
    setBusy(true);
    const opId = opIdRef.current;
    const startInput = {
      date: sDate,
      minute_of_day: hhmmToMin(sTime),
      ...(sCands.length === 2 ? { choice: sState.candidate!.utc_min } : {}),
    };
    const endInput = {
      date: eDate,
      minute_of_day: hhmmToMin(eTime),
      ...(eCands.length === 2 ? { choice: eState.candidate!.utc_min } : {}),
    };
    try {
      if (isCreate) {
        const res = await api.createEvent(
          { calendar_id: calendarId, title: title.trim(), description, created_zone_id: zoneId, start: startInput, end: endInput, operation_id: opId },
          opId,
        );
        // 创建后顺带登记提醒（到期=开始-提前量，锚定会议开始）
        if (reminderMinutes.length > 0) {
          try {
            await api.putEventReminders(res.event.uid, reminderMinutes);
          } catch (err) {
            p.notify(`会议已创建，但提醒登记失败：${(err as Error).message}`, 'error');
          }
        }
        p.onSaved(res, true);
      } else if (ev) {
        const res = await api.updateEvent(
          ev.uid,
          {
            title: title.trim(),
            description,
            calendar_id: calendarId,
            created_zone_id: zoneId,
            start: startInput,
            end: endInput,
            expected_revision: ev.revision,
            operation_id: opId,
          },
          opId,
        );
        p.onSaved(res, false);
      }
    } catch (err) {
      const ae = err as ApiClientError;
      if (ae.status === 409 && ae.errorCode === 'REVISION_CONFLICT') {
        const current = (ae.detail as { current?: EventInfo })?.current;
        p.notify('保存被拒绝：事件存在更新的修订版本（旧标签冲突，未覆盖）', 'error');
        if (current) p.onConflict(current);
        else p.onClose();
        return;
      }
      if (ae.status === 0) {
        setUnknownOp(true);
        p.notify('请求结果未知（网络异常），可用操作号查询首次结果', 'error');
      } else {
        setFormError(ae.message || '保存失败');
      }
    } finally {
      setBusy(false);
    }
  }

  async function queryOperation() {
    setQuerying(true);
    try {
      const rec = await api.operation(opIdRef.current);
      const resp = rec.response as { event?: EventInfo; conflict_count?: number; conflicts?: EventInfo[] } | null;
      if (rec.completed && resp?.event) {
        p.notify('已按操作号确认首次保存结果', 'success');
        p.onSaved(resp as never, isCreate);
      } else {
        p.notify('该操作号尚无完成结果，请稍后再查询', 'info');
      }
    } catch (err) {
      p.notify((err as Error).message, 'error');
    } finally {
      setQuerying(false);
    }
  }

  async function remove() {
    if (!ev) return;
    if (!window.confirm(`确定删除会议「${ev.title}」吗？\n删除后它在各显示日的所有切片都会移除，且不可撤销。`)) return;
    setBusy(true);
    try {
      await api.deleteEvent(ev.uid, newOperationId(), ev.revision);
      p.onDeleted(ev);
    } catch (err) {
      const ae = err as ApiClientError;
      if (ae.status === 409 && ae.errorCode === 'REVISION_CONFLICT') {
        p.notify('删除被拒绝：事件已有更新的修订，请刷新后重试', 'error');
        p.onClose();
      } else {
        setFormError(ae.message || '删除失败');
        setBusy(false);
      }
    }
  }

  return (
    <div className="modal-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && p.onClose()}>
      <div className="modal" role="dialog" aria-modal="true">
        <div className="modal-head">
          <h3>{isCreate ? '新建会议' : '编辑会议'}</h3>
          <button className="modal-close" onClick={p.onClose} disabled={busy} aria-label="关闭">✕</button>
        </div>

        <div className="modal-body">
          {formError && <div className="conflict-banner">{formError}</div>}
          {unknownOp && (
            <div className="revision-banner">
              保存响应未知。该操作已带操作号 <code>{opIdRef.current}</code> 提交，可查询服务端记录的首次结果：
              <div className="op-query-box">
                <button className="btn sm" onClick={queryOperation} disabled={querying}>
                  {querying ? <span className="spinner dark" /> : null} 按操作号查询结果
                </button>
              </div>
            </div>
          )}

          <div className="form-grid">
            <div className="field full">
              <label>会议标题</label>
              <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="例如：跨区同步评审" maxLength={200} autoFocus />
            </div>

            <div className="field">
              <label>所属日历</label>
              <select value={calendarId} onChange={(e) => setCalendarId(Number(e.target.value))}>
                {calendars.map((c) => (
                  <option key={c.id} value={c.id}>{c.name}</option>
                ))}
              </select>
            </div>
            <div className="field">
              <label>创作时区（偏移表虚构区）</label>
              <select value={zoneId} onChange={(e) => changeZone(e.target.value)}>
                {table.zones.map((z) => (
                  <option key={z.id} value={z.id}>{z.id} · {z.name}</option>
                ))}
              </select>
            </div>

            <TimeEndpoint
              label="开始（本地钟面）"
              date={sDate}
              time={sTime}
              onDate={setSDate}
              onTime={setSTime}
              state={sState}
              choice={sChoice}
              onChoose={setSChoice}
              table={table}
            />
            <TimeEndpoint
              label="结束（本地钟面）"
              date={eDate}
              time={eTime}
              onDate={setEDate}
              onTime={setETime}
              state={eState}
              choice={eChoice}
              onChoose={setEChoice}
              table={table}
            />

            {!orderOk && sState.status === 'ok' && eState.status === 'ok' && (
              <div className="field full">
                <div className="resolve-note err">终点实际时刻必须晚于起点；当前反解结果不满足，请调整结束时间或选择。</div>
              </div>
            )}

            <div className="field full">
              <label>描述 / 备注</label>
              <textarea rows={3} value={description} onChange={(e) => setDescription(e.target.value)} placeholder="议程、参会地区、注意事项（不接真实邮箱）" maxLength={10000} />
            </div>

            <div className="field full">
              <label>提醒（应用内提醒中心 · 非负提前分钟数）</label>
              <div className="reminder-edit">
                <div className="chip-row">
                  {reminderMinutes.length === 0 && <span className="chip-empty">未设置提醒</span>}
                  {reminderMinutes.map((m) => (
                    <span key={m} className="chip">
                      {advanceLabel(m)}
                      <button
                        type="button"
                        className="chip-x"
                        aria-label={`移除${advanceLabel(m)}`}
                        onClick={() => setReminderMinutes((list) => list.filter((x) => x !== m))}
                      >
                        ✕
                      </button>
                    </span>
                  ))}
                </div>
                <div className="reminder-add-row">
                  <input
                    value={reminderInput}
                    onChange={(e) => setReminderInput(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && (e.preventDefault(), addReminderMinute())}
                    placeholder="提前分钟数，如 10（0=开始时）"
                    inputMode="numeric"
                  />
                  <button type="button" className="btn ghost sm" onClick={addReminderMinute}>
                    添加
                  </button>
                  {!isCreate && (
                    <button type="button" className="btn sm" onClick={saveReminders} disabled={remindersBusy}>
                      {remindersBusy ? '保存中…' : '保存提醒设置'}
                    </button>
                  )}
                </div>
                {!isCreate && reminderRules.length > 0 && (
                  <div className="reminder-due-list">
                    {reminderRules.map((r) => (
                      <div key={r.id} className="reminder-due-item">
                        {advanceLabel(r.advance_min)} → 到期 {fmtUtcMin(r.due_utc_min)}
                        {r.expected_discover_utc_min !== r.due_utc_min && `（安静延后至 ${fmtUtcMin(r.expected_discover_utc_min)}）`}
                        {r.quiet_status === 'undetermined' && '（安静时段无法确定）'}
                      </div>
                    ))}
                  </div>
                )}
                <div className="quiet-hint">
                  到期 UTC = 会议开始 − 提前量；改期后按新时间版重新登记，旧提醒自动作废。{isCreate ? '创建会议后一并登记。' : ''}
                </div>
              </div>
            </div>

            <div className="field full">
              <div className="resolve-note ok">
                时间按虚构偏移表 <b>{zone.id}</b> 解释，不使用浏览器时区；保存的是反解后的 <b>UTC 整数分钟</b>
                {ev ? `；当前修订号 r${ev.revision}（保存时携带预期修订，冲突不会覆盖）` : '；提交携带 operation_id 幂等键'}。
              </div>
            </div>
          </div>
        </div>

        <div className="modal-foot">
          {!isCreate && ev && (
            <button className="btn danger" onClick={remove} disabled={busy} style={{ marginRight: 'auto' }}>
              删除会议
            </button>
          )}
          <button className="btn ghost" onClick={p.onClose} disabled={busy}>取消</button>
          <button className="btn" onClick={submit} disabled={!canSave}>
            {busy ? <span className="spinner" /> : null}
            {isCreate ? '创建会议' : '保存修改'}
          </button>
        </div>
      </div>
    </div>
  );
}

function TimeEndpoint(props: {
  label: string;
  date: string;
  time: string;
  onDate: (v: string) => void;
  onTime: (v: string) => void;
  state: EndpointState;
  choice: ChoiceState;
  onChoose: (c: ChoiceState) => void;
  table: OffsetTable;
}) {
  const { state } = props;
  return (
    <div className="field">
      <label>{props.label}</label>
      <div className="time-row">
        <input type="date" value={props.date} onChange={(e) => props.onDate(e.target.value)} />
        <input type="time" value={props.time} step={60} onChange={(e) => props.onTime(e.target.value)} />
      </div>

      {state.status === 'zero' && (
        <div className="resolve-note err">
          ⚠ 该本地时间在虚构偏移表中<b>不存在</b>（跳变空缺，零解），无法保存，请改选相邻时间。
        </div>
      )}
      {state.status === 'ambiguous' && (
        <>
          <div className="resolve-note warn">
            该钟面时间在回拨窗口内对应 <b>两个</b> 实际 UTC 时刻，请明确选择早一次或晚一次：
          </div>
          <div className="choice-list">
            {state.candidates.map((c, i) => {
              const key = i === 0 ? 'earlier' : 'later';
              const active = props.choice === key || props.choice === c.utc_min;
              return (
                <button
                  type="button"
                  key={c.utc_min}
                  className={`choice-card ${active ? 'active' : ''}`}
                  onClick={() => props.onChoose(key as Choice)}
                >
                  <span className="radio-dot" />
                  <span>
                    <div className="cc-title">{i === 0 ? '早一次（UTC 较早）' : '晚一次（UTC 较晚）'}</div>
                    <div className="cc-sub">
                      实际 UTC：{c.utc_label} ｜ 偏移 {c.offset_min >= 0 ? '+' : ''}{c.offset_min} 分钟 ｜ 本地 {c.local_label.slice(11)}
                    </div>
                  </span>
                </button>
              );
            })}
          </div>
        </>
      )}
      {state.status === 'ok' && state.candidate && (
        <div className="resolve-note ok">
          ✓ 唯一/已选实际时刻：UTC <code>{state.candidate.utc_label}</code>，相对 UTC 偏移 {state.candidate.offset_min >= 0 ? '+' : ''}{state.candidate.offset_min} 分钟
        </div>
      )}
    </div>
  );
}
