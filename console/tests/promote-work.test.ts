// Screen 31's own logic: a copy's text after the owner changed it, and what is left to do.
import { describe, expect, it } from 'vitest'
import { changedLines, coveredIn, fromField, inField, Lines, LINES, placed, replaced, shownLines } from '../src/screens/promote/lines'
import type { Call, Copy, Finding, Thing } from '../src/screens/promote/shapes'
import {
  askedOf, change, doubted, isChanged, mineOf, nameOf, nextToDo, nothing, pick, replace, say, scanned, stateOf, textOf, unsaved,
  verdictOf, without, type Work,
} from '../src/screens/promote/work'

const at = (text: string, hit: string, from = 0): Finding => {
  const start = text.indexOf(hit, from)
  return { part: 'text', kind: 'word', line: new Lines(text).of(start) + 1, start, end: start + hit.length, first: start, last: start + hit.length }
}

describe('a text by its lines', () => {
  it('has the lines the server counts, however they end', () => {
    const lines = new Lines('one\r\ntwo\rthree\n\nfive\n')
    expect(Array.from({ length: lines.count }, (_, line) => lines.at(line))).toEqual(['one', 'two', 'three', '', 'five'])
    expect([0, 3, 5, 8, 9, 15, 16, 21].map((place) => lines.of(place))).toEqual([0, 0, 1, 1, 2, 3, 4, 5])
    expect(new Lines('').count).toBe(0)
    expect(new Lines('a').count).toBe(1)
  })
  it('shows a stretch of them, with what was found marked, also over a line end', () => {
    const text = 'a KOBOLT b\nplain\nKOB\nOLT\n'
    const lines = shownLines(new Lines(text), [{ from: 17, to: 24 }, null, { from: 2, to: 8 }], 0)
    expect(lines.map(({ pieces }) => pieces.map(({ text: said, hit }) => (hit ? `[${said}]` : said)).join(''))).toEqual(['a [KOBOLT] b', 'plain', '[KOB]', '[OLT]'])
    expect(shownLines(new Lines(text), [{ from: 2, to: 8 }], 1).map(({ number, pieces }) => [number, pieces.some(({ hit }) => hit)])).toEqual([[2, false], [3, false], [4, false]])
    expect(shownLines(new Lines('x\n'.repeat(5000)), [], 4900)).toHaveLength(100)
    expect(shownLines(new Lines('x\n'.repeat(5000)), [], 0)).toHaveLength(LINES)
  })
  it('cuts a line that is too long around what was found in it', () => {
    const text = `${'x'.repeat(50_000)}KOBOLT${'y'.repeat(50_000)}`
    const [line] = shownLines(new Lines(text), [at(text, 'KOBOLT')].map(({ start, end }) => ({ from: start, to: end })), 0)
    const said = line?.pieces.map((piece) => piece.text).join('') ?? ''
    expect(line?.pieces.find(({ hit }) => hit)?.text).toBe('KOBOLT')
    expect(said.length).toBeLessThan(2100)
    expect(said).toContain('(100006 letters)')
  })
  it('shows what would act as what it is', () => {
    expect(shownLines(new Lines('a\u001b[31m\u202eb'), [], 0)[0]?.pieces[0]?.text).toBe('a^[[31m⟨202E⟩b')
  })
})

describe('findings in a text that was changed', () => {
  const was = 'db1 at KOBOLT\nask KOBOLT\n\nlast KOBOLT\n'
  const three = [at(was, 'KOBOLT'), at(was, 'KOBOLT', 10), at(was, 'KOBOLT', 24)]
  const left = (now: string) => placed(three, was, now).map((mark) => mark && now.slice(mark.from, mark.to))

  it('stay where nothing changed, and move with the text before them', () => {
    expect(left(was)).toEqual(['KOBOLT', 'KOBOLT', 'KOBOLT'])
    expect(left(`new line\n${was}`)).toEqual(['KOBOLT', 'KOBOLT', 'KOBOLT'])
  })
  it('go when they are changed, each by itself', () => {
    expect(left(was.replace('ask KOBOLT', 'ask them'))).toEqual(['KOBOLT', null, 'KOBOLT'])
    expect(left(was.replace('ask KOBOLT\n', ''))).toEqual(['KOBOLT', null, 'KOBOLT'])
    expect(left('')).toEqual([null, null, null])
  })
  it('keep the order they came in', () => {
    expect(placed([...three].reverse(), was, was).map((mark) => mark?.from)).toEqual([...three].reverse().map(({ start }) => start))
  })
})

describe('what the owner changed', () => {
  const said = (was: string, now: string) => {
    const { lines, added, removed } = changedLines(was, now)
    return { lines: lines.map(({ sign, number, text }) => `${sign}${number} ${text}`), added, removed }
  }
  it.each([
    ['the same', 'a\nb\n', 'a\nb\n', []],
    ['a line in between', 'a\nc\n', 'a\nb\nc\n', ['+2 b']],
    ['a line at the end', 'a\n', 'a\nb\n', ['+2 b']],
    ['a line gone', 'a\nb\nc\n', 'a\nc\n', ['-2 b']],
    ['a word in a line', 'a one\nb\n', 'a two\nb\n', ['-1 a one', '+1 a two']],
    ['two places', 'a\nb\nc\nd\n', 'A\nb\nc\nD\n', ['-1 a', '+1 A', '-4 d', '+4 D']],
    ['all of it', 'a\nb', '', ['-1 a', '-2 b']],
    ['from nothing', '', 'a\nb', ['+1 a', '+2 b']],
    ['the last line end alone', 'a\nb', 'a\nb\n', []],
    ['none of the lines between that stayed', '- ask ops@x.internal first\n\npassword: ‹password, covered›\n', '- ask its owner first\n\npassword: <from the vault>\n',
      ['-1 - ask ops@x.internal first', '+1 - ask its owner first', '-3 password: ‹password, covered›', '+3 password: <from the vault>']],
    ['two on one line', 'one two three\n', 'ONE two THREE\n', ['-1 one two three', '+1 ONE two THREE']],
  ])('is shown in whole lines: %s', (_name, was, now, lines) => {
    expect(said(was, now).lines).toEqual(lines)
    expect(said(was, now).added).toBe(lines.filter((line) => line.startsWith('+')).length)
    expect(said(was, now).removed).toBe(lines.filter((line) => line.startsWith('-')).length)
  })
  it('is counted whole, and shown as far as anybody reads', () => {
    const { lines, added, removed } = changedLines('x\n'.repeat(3000), 'y\n'.repeat(5000))
    expect([lines.length, added, removed]).toEqual([LINES, 5000, 3000])
  })
})

describe('a text that is typed', () => {
  it('keeps the line ends of the text where nothing was typed', () => {
    const text = 'one\r\ntwo\nthree\r\n'
    expect(inField(text)).toBe('one\ntwo\nthree\n')
    expect(fromField(text, inField(text))).toBe(text)
    expect(fromField(text, 'one\ntwo\nmore\nthree\n')).toBe('one\r\ntwo\nmore\r\nthree\r\n')
    expect(fromField('a\r\nb', 'a')).toBe('a')
    expect(fromField('a\rb', 'a\nc\nb')).toBe('a\rc\rb')
    expect(fromField('a\nb', 'a\nc')).toBe('a\nc')
  })
  it('has a word replaced where it stands by itself, whatever is in it', () => {
    expect(replaced('acme, Acme acmeton x.acme-1', 'acme', '$&1')).toEqual({ text: '$&1, Acme acmeton x.$&1-1', places: 2 })
    expect(replaced('a (b.c) a.b*c', 'b.c', 'x')).toEqual({ text: 'a (x) a.b*c', places: 1 })
    expect(replaced('pw=‹password, covered›;‹password, covered›', '‹password, covered›', '<v>')).toEqual({ text: 'pw=<v>;<v>', places: 2 })
    expect(replaced('Žižkov žižkova', 'Žižkov', 'there')).toEqual({ text: 'there žižkova', places: 1 })
    expect(replaced('none', 'x', 'y')).toEqual({ text: 'none', places: 0 })
  })
  it('says what a cover stands for', () => {
    expect(coveredIn('‹access token, covered›')).toBe('access token')
    expect(coveredIn('KOBOLT')).toBeNull()
  })
})

// -- the owner's work ----------------------------------------------------------------------------

const thing = (id: string, more: Partial<Thing> = {}): Thing =>
  ({ id, type: 'document', kind: 'note', name: `Doc ${id}`, description: null, updated_at: '2026-12-22T14:00:00Z', ...more })
const COVER = '‹password, covered›'
function copyOf(id: string, texts: Record<string, string>, more: Partial<Copy> = {}): Copy {
  const findings = Object.entries(texts).flatMap(([part, text]) =>
    ['KOBOLT', COVER].flatMap((hit) => (text.includes(hit) ? [{ ...at(text, hit), part }] : [])))
  return {
    id, type: 'document', kind: 'note', original: `Doc ${id}`, name: `Doc ${id}`, name_problem: null, problem: null, leave_out: false,
    seen: `seen-${id}`, count: findings.length, findings, notes: [],
    parts: Object.entries(texts).map(([name, text]) => ({ name, text, length: text.length, findings: findings.filter(({ part }) => part === name).length })),
    ...more,
  }
}
const call = (...copies: Copy[]): Call => ({ ended: true, run_id: 'RUN', copied: 0, made: [], copies, errors: [], warnings: [] })
const picked = (...ids: string[]): Work => ids.reduce((work, id) => pick(work, thing(id)), nothing())
/** A and B, picked and scanned; A has a finding. */
const looked = (): Work => {
  const work = picked('A', 'B')
  return scanned(work, work, call(copyOf('A', { text: 'ask KOBOLT\n' }), copyOf('B', { text: 'clean\n' })))
}

describe('what is picked', () => {
  it('is picked, and not any more when it is picked again', () => {
    const work = picked('A', 'B', 'A')
    expect(work.picked.map(({ id }) => id)).toEqual(['B'])
  })
  it('is asked for without a change at first, and says from then on which original was seen', () => {
    expect(askedOf(picked('A', 'B'))).toEqual({ items: ['A', 'B'], copies: {} })
    expect(askedOf(looked())).toEqual({ items: ['A', 'B'], copies: { A: { seen: 'seen-A' }, B: { seen: 'seen-B' } } })
  })
})

describe('a copy', () => {
  it('has what was found in it open until it is changed and scanned again', () => {
    let work = looked()
    expect([stateOf(work, 'A'), stateOf(work, 'B')]).toEqual(['findings', 'clean'])
    expect(verdictOf(work)).toEqual({ is: 'findings', going: 2, about: 1, findings: 1 })
    const done = replace(work, 'A', 'KOBOLT', 'them')
    expect(done.places).toBe(1)
    work = done.work
    expect(textOf(work, 'A', 'text')).toBe('ask them\n')
    expect([stateOf(work, 'A'), verdictOf(work).is]).toEqual(['stale', 'stale'])
    expect(askedOf(work).copies.A).toEqual({ seen: 'seen-A', parts: { text: 'ask them\n' } })
    work = scanned(work, work, call(copyOf('A', { text: 'ask them\n' }), copyOf('B', { text: 'clean\n' })))
    expect(verdictOf(work)).toEqual({ is: 'clean', going: 2, about: 2, findings: 0 })
    expect([isChanged(work, 'A'), unsaved(work)]).toEqual([true, 1])
    expect(work.originals.A).toEqual({ text: 'ask KOBOLT\n' })
  })
  it('that is as the original again has no change, and is to be scanned all the same', () => {
    const work = looked()
    const changed = scanned(say(work, 'A', 'text', 'x\n'), say(work, 'A', 'text', 'x\n'), call(copyOf('A', { text: 'x\n' }), copyOf('B', { text: 'clean\n' })))
    expect(stateOf(changed, 'A')).toBe('clean')
    const back = say(changed, 'A', 'text', 'ask KOBOLT\n')
    expect(isChanged(back, 'A')).toBe(false)
    expect(stateOf(back, 'A')).toBe('stale')
    expect(textOf(back, 'A', 'text')).toBe('ask KOBOLT\n')
  })
  it('has a credential covered that the owner typed', () => {
    const typed = say(looked(), 'A', 'text', 'password: hunter-22\n')
    const work = scanned(typed, typed, call(copyOf('A', { text: `password: ${COVER}\n` }), copyOf('B', { text: 'clean\n' })))
    expect(textOf(work, 'A', 'text')).toBe(`password: ${COVER}\n`)
    expect(JSON.stringify(work)).not.toContain('hunter')
    expect(stateOf(work, 'A')).toBe('findings')
  })
  it('has a credential covered that the owner typed as its name', () => {
    const typed = change(looked(), 'B', { name: 'password: hunter-22' })
    const covered = copyOf('B', { text: 'clean\n' }, { name: `password: ${COVER}`, name_problem: 'The name holds a password.' })
    const work = scanned(typed, typed, call(copyOf('A', { text: 'ask KOBOLT\n' }), covered))
    expect(nameOf(work, 'B')).toBe(`password: ${COVER}`)
    expect(JSON.stringify(work)).not.toContain('hunter')
    expect(stateOf(work, 'B')).toBe('name')
  })
  it('keeps what was typed while it was scanned, and is to be scanned again', () => {
    const asked = say(looked(), 'A', 'text', 'ask them\n')
    const meanwhile = change(say(asked, 'A', 'text', 'ask them now\n'), 'B', { name: 'Other' })
    const work = scanned(meanwhile, asked, call(copyOf('A', { text: 'ask them\n' }), copyOf('B', { text: 'clean\n' })))
    expect(textOf(work, 'A', 'text')).toBe('ask them now\n')
    expect(nameOf(work, 'B')).toBe('Other')
    expect([stateOf(work, 'A'), stateOf(work, 'B')]).toEqual(['stale', 'stale'])
  })
  it('that is left out holds nothing up, and is looked at again when it comes along after all', () => {
    let work = change(looked(), 'A', { out: true })
    expect(verdictOf(work)).toEqual({ is: 'clean', going: 1, about: 1, findings: 0 })
    expect(askedOf(work).copies.A).toEqual({ seen: 'seen-A', leave_out: true })
    expect(stateOf(change(work, 'A', { out: false }), 'A')).toBe('findings') // it was looked at before
    work = scanned(work, work, call(copyOf('A', { text: 'ask KOBOLT\n' }, { leave_out: true }), copyOf('B', { text: 'clean\n' })))
    expect(stateOf(change(work, 'A', { out: false }), 'A')).toBe('stale')
    expect(verdictOf(change(work, 'B', { out: true }))).toEqual({ is: 'out', going: 0, about: 0, findings: 0 })
  })
  it('has another name, which is no change once it is the first one again', () => {
    const work = change(looked(), 'B', { name: 'Rules' })
    expect([nameOf(work, 'B'), stateOf(work, 'B'), askedOf(work).copies.B]).toEqual(['Rules', 'stale', { seen: 'seen-B', name: 'Rules' }])
    expect(isChanged(change(work, 'B', { name: 'Doc B' }), 'B')).toBe(false)
    const renamed = scanned(work, work, call(copyOf('A', { text: 'x' }), copyOf('B', { text: 'clean\n' }, { name: 'Rules' })))
    expect(nameOf(change(renamed, 'B', { name: 'Doc B' }), 'B')).toBe('Doc B')
  })
  it('whose name is taken is one thing to do, and one that can not be made another', () => {
    const work = picked('A', 'B')
    const taken = scanned(work, work, call(copyOf('A', { text: 'x' }, { name_problem: 'Taken.' }), copyOf('B', { text: 'y' })))
    expect([stateOf(taken, 'A'), verdictOf(taken)]).toEqual(['name', { is: 'name', going: 2, about: 1, findings: 0 }])
    const broken = scanned(work, work, call(copyOf('A', { text: 'x' }, { problem: 'No JSON.' }), copyOf('B', { text: 'y' })))
    expect(verdictOf(broken).is).toBe('problem')
    expect(nextToDo(broken)).toBe('A')
  })
  it('whose name was taken by another copy is to be scanned again once that has another or stays', () => {
    const work = picked('A', 'B')
    const two = { original: 'Same', name: 'Same', name_problem: 'Two of them.' }
    const both = scanned(work, work, call(copyOf('A', { text: 'x' }, two), copyOf('B', { text: 'y' }, { ...two, original: 'SAME', name: 'SAME' })))
    expect(stateOf(both, 'B')).toBe('name')
    expect(stateOf(change(both, 'A', { name: 'Other' }), 'B')).toBe('stale')
    expect(stateOf(change(both, 'A', { out: true }), 'B')).toBe('stale')
  })
  it('that was picked after the scan is to be scanned', () => {
    expect(verdictOf(pick(looked(), thing('C')))).toMatchObject({ is: 'stale', about: 1, going: 3 })
  })
  it('that holds no more when something else changed is to be scanned', () => {
    expect(verdictOf(doubted(looked()))).toMatchObject({ is: 'stale', about: 2 })
  })
  it('that was made is no more to do, and the others are as they were', () => {
    const work = without(change(looked(), 'B', { name: 'Rules' }), ['A'])
    expect(work.picked.map(({ id }) => id)).toEqual(['B'])
    expect([work.mine.A, mineOf(work, 'B').name]).toEqual([undefined, 'Rules'])
  })
  it('has a text that is too long for the page as it is', () => {
    const work = picked('A')
    const long = copyOf('A', { text: 'x' })
    const now = scanned(work, work, call({ ...long, count: 1, parts: long.parts.map((part) => ({ ...part, text: null, length: 9_000_000 })) }))
    expect(textOf(now, 'A', 'text')).toBeNull()
    expect(replace(now, 'A', 'x', 'y').places).toBe(0)
    expect(stateOf(now, 'A')).toBe('findings')
  })
})
