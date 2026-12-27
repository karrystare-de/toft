import { describe, expect, it } from 'vitest'
import { merged } from '../src/list'
import {
  appended, earlier, endsAt, type Held, litIn, LOG_MAX, startOf, startsAt, textOf,
} from '../src/screens/runs/log'
import { bare, folded, holds, marked, wordsOf } from '../src/marks'
import { visible } from '../src/text'
import { startedAt } from '../src/time'
import words from './words.json'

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
  it.each([
    ['Đối soát đơn hàng', 'don doi', '[Đối] soát [đơn] hàng'], ['Đo\u0302\u0301i soa\u0301t', 'soat doi', '[Đo\u0302\u0301i] [soa\u0301t]'],
    ['İzmir orders', 'orders', 'İzmir [orders]'], ['Straße số', 'asse so', 'Str[aße] [số]'], ['Straße', 's', '[S]tra[ß]e'],
    ['🚀 đ\u0323i 🚀', 'di', '🚀 [đ\u0323i] 🚀'], ['\u1112\u1161\u11ab글', '한', '[\u1112\u1161\u11ab]글'], ['ạ', 'a', '[ạ]'],
  ])('is the text itself, marks and all: %s for %s', (text, typed, shown) => {
    expect(said(text, typed)).toBe(shown)
  })
})
describe('one rule for finding words, which the server holds to the same table', () => {
  it.each(words.folded as [string, string][])('%j is %j', (text, plain) => {
    expect(folded(text)).toBe(plain)
    expect(folded(plain)).toBe(plain)
  })
  it.each(words.found as [string, string, boolean][])('%j for %j: %s', (text, typed, found) => {
    expect(holds(text, wordsOf(typed))).toBe(found)
    expect(found && !!wordsOf(typed).length).toBe(found && marked(text, wordsOf(typed)).some(({ hit }) => hit))
  })
  it.each(words.bare as [string, string][])('%j without the signs around it is %j', (word, plain) => { expect(bare(word)).toBe(plain) })
  it.each(words.signs as [string, string, boolean][])('%j for %j, signs alone: %s', (text, typed, found) => {
    expect(holds(text, wordsOf(typed))).toBe(found)
  })
  it('every hit in random texts is one the rule finds, and what is marked joins to the text', () => {
    const parts = ['Đ', 'ố', 'o\u0302\u0301', 'i', ' ', 'ß', 'İ', '🚀', '\u0301', 'a', 'đ\u0323', '한', '\u1112\u1161', '_', 'Ω', 'й', 'и\u0306']
    let seed = 7
    const one = () => { seed = (seed * 48271) % 2147483647; return parts[seed % parts.length] ?? '' }
    for (let time = 0; time < 500; time += 1) {
      const [text, typed] = [Array.from({ length: 12 }, one).join(''), one() + one()]
      const pieces = marked(text, wordsOf(typed))
      expect(pieces.map((piece) => piece.text).join('')).toBe(text)
      const all = wordsOf(typed)
      if (all.length) expect(pieces.some(({ hit }) => hit)).toBe(all.some((word) => folded(text).includes(word)))
      if (all.length === 1) for (const { text: lit, hit } of pieces) if (hit) expect(folded(lit)).toContain(all[0])
    }
  })
})

describe('a line of a log that was found', () => {
  const lit = (text: string, typed: string) => litIn(text, wordsOf(typed))
  it('is the first one of the part that begins there', () => {
    expect(lit('row 2: bad\r\nrow 3\n', 'BAD')).toEqual({ line: [{ text: 'row 2: ', hit: false }, { text: 'bad', hit: true }], rest: '\r\nrow 3\n' })
    expect(lit('row 2', 'row').rest).toBe('')
    const said = lit('Đối soát: Straße 7\n', 'strasse doi').line.map(({ text, hit }) => (hit ? `[${text}]` : text)).join('')
    expect(said).toBe('[Đối] soát: [Straße] 7') // the words as the server found them, in their own place
  })
  it('shows only so many marks, and all of its text', () => {
    const { line } = lit('ab'.repeat(20_000), 'a')
    expect(line).toHaveLength(1001)
    expect(line.map(({ text }) => text).join('')).toBe('ab'.repeat(20_000))
  })
})
