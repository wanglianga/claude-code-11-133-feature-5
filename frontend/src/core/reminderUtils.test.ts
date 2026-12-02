import { describe, expect, it } from 'vitest';
import {
  advanceLabel,
  fmtUtcMin,
  invalidateReasonLabel,
  normalizeAdvanceList,
  parseAdvanceInput,
  quietHoursValid,
  stateLabel,
} from './reminderUtils';

describe('parseAdvanceInput', () => {
  it('接受非负整数分钟', () => {
    expect(parseAdvanceInput('0')).toBe(0);
    expect(parseAdvanceInput('10')).toBe(10);
    expect(parseAdvanceInput(' 30 ')).toBe(30);
  });
  it('拒绝负数、小数、非数字与超大值', () => {
    expect(parseAdvanceInput('-1')).toBeNull();
    expect(parseAdvanceInput('1.5')).toBeNull();
    expect(parseAdvanceInput('abc')).toBeNull();
    expect(parseAdvanceInput('')).toBeNull();
    expect(parseAdvanceInput('99999999')).toBeNull();
  });
});

describe('normalizeAdvanceList', () => {
  it('排序去重并过滤非法值', () => {
    expect(normalizeAdvanceList([10, 0, 10, 5])).toEqual([0, 5, 10]);
    expect(normalizeAdvanceList([-1, 3.5, 15])).toEqual([15]);
    expect(normalizeAdvanceList([])).toEqual([]);
  });
});

describe('quietHoursValid', () => {
  it('启用时起点必须不同于终点', () => {
    expect(quietHoursValid(true, 22 * 60, 7 * 60)).toBe(true);
    expect(quietHoursValid(true, 120, 120)).toBe(false);
    expect(quietHoursValid(true, -1, 10)).toBe(false);
    expect(quietHoursValid(true, 0, 1440)).toBe(false);
    expect(quietHoursValid(false, 120, 120)).toBe(true); // 未启用不校验区间
  });
});

describe('标签格式化', () => {
  it('fmtUtcMin 以表 epoch 为基准', () => {
    expect(fmtUtcMin(0)).toBe('2026-01-01 00:00Z');
    expect(fmtUtcMin(1440 + 600)).toBe('2026-01-02 10:00Z');
  });
  it('advanceLabel / invalidateReasonLabel / stateLabel', () => {
    expect(advanceLabel(0)).toBe('会议开始时');
    expect(advanceLabel(10)).toBe('提前 10 分钟');
    expect(advanceLabel(120)).toBe('提前 2 小时');
    expect(invalidateReasonLabel('rescheduled')).toBe('会议改期');
    expect(invalidateReasonLabel('cancelled')).toBe('会议取消');
    expect(stateLabel('snoozed')).toBe('已稍后');
  });
});
