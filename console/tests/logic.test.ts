import { describe, expect, it } from 'vitest'
import { merged } from '../src/list'
import {
  appended, earlier, endsAt, type Held, litIn, LOG_MAX, startOf, startsAt, textOf,
} from '../src/screens/runs/log'
import { folded, wordsOf as findable } from '../src/gridfind'
import { marked, wordsOf } from '../src/marks'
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

describe('the rows loaded so far, as pages come again', () => {
  const run = (run_id: string, status = 'success') => ({ run_id, status })
  const id = (one: { run_id: string }) => one.run_id
  it('keeps the newest first and adds what is new', () => {
    const rows = merged([run('B'), run('A')], { rows: [run('C'), run('B')], more: true }, id)
    expect(rows.map((r) => r.run_id)).toEqual(['C', 'B', 'A'])
  })
  it('drops what the page no longer has: it no longer matches the filters', () => {
    const rows = merged([run('C', 'running'), run('B', 'running'), run('A')], {
      rows: [run('C', 'running'), run('A')],
      more: true,
    }, id)
    expect(rows.map((r) => r.run_id)).toEqual(['C', 'A'])
  })
  it('knows the last page is all there is', () => {
    expect(merged([run('B'), run('A')], { rows: [run('B')], more: false }, id)).toEqual([run('B')])
    expect(merged([run('B')], { rows: [], more: false }, id)).toEqual([])
  })
  it('changes nothing newer than the run an older page starts before', () => {
    const rows = merged([run('D'), run('C'), run('B', 'running')], {
      rows: [run('B'), run('A')],
      more: false,
    }, id, 'C')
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

describe('what matched, marked', () => {
  const said = (text: string, typed: string) => marked(text, wordsOf(typed)).map(({ text, hit }) => (hit ? `[${text}]` : text)).join('')
  it.each([
    ['Sales orders', 'sal ord', '[Sal]es [ord]ers'], ['aaa', 'aa', '[aa]a'], ['orders', 'der ord', '[order]s'],
    ['none', 'zzz', 'none'], ['', 'x', ''], ['Straße', 'STRA', '[Stra]ße'],
  ])('%s for %s', (text, typed, shown) => {
    expect(said(text, typed)).toBe(shown)
  })
  it('of a text that is longer in small letters is marked in its own place', () => {
    expect('İzmir orders'.toLowerCase()).toHaveLength('İzmir orders'.length + 1)
    expect(said('İzmir orders 👍 ORDERS', 'orders')).toBe('İzmir [orders] 👍 [ORDERS]')
  })
  it('is marked where the finder finds it: with its accents, however they are written', () => {
    const found = (text: string, typed: string) => marked(text, findable(typed), folded).map(({ text, hit }) => (hit ? `[${text}]` : text)).join('')
    expect(found('Nguyễn Văn Đức', 'duc NGUYEN')).toBe('[Nguyễn] Văn [Đức]')
    expect(found('cafe\u0301s', 'cafe')).toBe('[cafe\u0301]s')
    expect(found('a <b>row</b>', '<b>')).toBe('a [<b>]row</b>')
  })
})

describe('a line of a log that was found', () => {
  const lit = (text: string, typed: string) => litIn(text, findable(typed))
  it('is the first one of the part that begins there', () => {
    expect(lit('row 2: bad\r\nrow 3\n', 'BAD')).toEqual({ line: [{ text: 'row 2: ', hit: false }, { text: 'bad', hit: true }], rest: '\r\nrow 3\n' })
    expect(lit('row 2', 'row').rest).toBe('')
  })
  it('shows only so many marks, and all of its text', () => {
    const { line } = lit('ab'.repeat(20_000), 'a')
    expect(line).toHaveLength(1001)
    expect(line.map(({ text }) => text).join('')).toBe('ab'.repeat(20_000))
  })
})
