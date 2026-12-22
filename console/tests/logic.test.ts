import { describe, expect, it } from 'vitest'
import {
  appended, earlier, endsAt, type Held, LOG_MAX, startOf, startsAt, textOf,
} from '../src/screens/runs/log'
import { merged } from '../src/screens/runs/rows'
import { visible } from '../src/text'
import { startedAt } from '../src/time'

describe('visible: text of another program, shown as it is', () => {
  it('shows terminal codes and control characters, which do nothing', () => {
    expect(visible('\x1b[31mERROR\x1b[0m\x07\x00\x7f')).toBe('^[[31mERROR^[[0m^G^@^?')
  })
  it('keeps lines and tabs, and starts a line where a progress bar did', () => {
    expect(visible('a\tb\r\nc\n 10%\r 20%\r')).toBe('a\tb\nc\n 10%\n 20%\n')
  })
  it('shows the marks that turn text around, so a name cannot pose as another', () => {
    expect(visible('invoice\u202Efdp.exe\u200B\u2066')).toBe('invoice⟨202E⟩fdp.exe⟨200B⟩⟨2066⟩')
    expect(visible('\u0085\u2028')).toBe('⟨0085⟩⟨2028⟩')
  })
  it('leaves every other letter alone', () => {
    expect(visible('Doanh thu quý 3 <b>é</b> 🎉')).toBe('Doanh thu quý 3 <b>é</b> 🎉')
  })
})

describe('the runs loaded so far, as pages come again', () => {
  const run = (run_id: string, status = 'success') => ({ run_id, status })
  it('keeps the newest first and adds what is new', () => {
    const rows = merged([run('B'), run('A')], { runs: [run('C'), run('B')], more: true })
    expect(rows.map((r) => r.run_id)).toEqual(['C', 'B', 'A'])
  })
  it('drops what the page no longer has: it no longer matches the filters', () => {
    const rows = merged([run('C', 'running'), run('B', 'running'), run('A')], {
      runs: [run('C', 'running'), run('A')],
      more: true,
    })
    expect(rows.map((r) => r.run_id)).toEqual(['C', 'A'])
  })
  it('knows the last page is all there is', () => {
    expect(merged([run('B'), run('A')], { runs: [run('B')], more: false })).toEqual([run('B')])
    expect(merged([run('B')], { runs: [], more: false })).toEqual([])
  })
  it('changes nothing newer than the run an older page starts before', () => {
    const rows = merged([run('D'), run('C'), run('B', 'running')], {
      runs: [run('B'), run('A')],
      more: false,
    }, 'C')
    expect(rows).toEqual([run('D'), run('C'), run('B'), run('A')])
  })
})

describe('the stretch of a log the page holds', () => {
  const part = (log: string, start: number) => ({
    log, start, end: start + log.length, size: 10_000_000, live: true,
  })
  const at = (held: Held) => [startsAt(held), endsAt(held)]
  const lines = `${'x'.repeat(99)}\n`.repeat(1000) // 100,000 characters
  it('grows at its end as the job writes', () => {
    const now = appended(startOf(part('one\n', 100)), part('two\n', 104))
    expect(textOf(now)).toBe('one\ntwo\n')
    expect(at(now)).toEqual([100, 108])
  })
  it('starts again when a part does not go on from it', () => {
    const now = appended(startOf(part('one\n', 100)), part('zz\n', 500))
    expect(textOf(now)).toBe('zz\n')
    expect(at(now)).toEqual([500, 503])
  })
  it('lets its start go when it is long, and knows where it starts then', () => {
    let now = startOf(part(lines, 0))
    for (let i = 1; i < 30; i += 1) now = appended(now, part(lines, i * lines.length))
    expect(textOf(now).length).toBe(LOG_MAX)
    expect(at(now)).toEqual([20 * lines.length, 30 * lines.length])
  })
  it('goes back, and lets its end go when it is long, to go on from there', () => {
    expect(textOf(earlier(startOf(part('two\n', 104)), part('one\n', 100)))).toBe('one\ntwo\n')
    let now = startOf(part(lines, 30 * lines.length))
    for (let i = 29; i >= 0; i -= 1) now = earlier(now, part(lines, i * lines.length))
    expect(at(now)).toEqual([0, 10 * lines.length])
    now = appended(now, part(lines, 10 * lines.length))
    expect(at(now)).toEqual([lines.length, 11 * lines.length])
  })
})

describe('when a run started', () => {
  const now = new Date('2026-12-22T15:00:00')
  it('says the time for one of today, and the day for another', () => {
    expect(startedAt('2026-12-22T09:05:07', now)).toBe('09:05:07')
    expect(startedAt('2026-12-21T09:05:07', now)).toBe('21 Dec 09:05')
    expect(startedAt('2025-12-21T09:05:07', now)).toBe('21 Dec 2025')
    expect(startedAt(null, now)).toBe('–')
    expect(startedAt('nonsense', now)).toBe('–')
  })
})
