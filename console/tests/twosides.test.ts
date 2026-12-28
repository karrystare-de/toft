// One text in several editors at once (`keeper.ts`): whatever is typed, taken back, said late or broken, all of them
// show one text, and what was typed is with the document in the end.
import { redo, undo } from '@codemirror/commands'
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import { failing } from '../src/poll'
import { type Editing, findKeeper, type Keeper, keepers, keepText } from '../src/screens/documents/keeper'
import { Server } from './docserver'

let server: Server
const later = (ms: number) => vi.advanceTimersByTimeAsync(ms)
beforeEach(() => {
  vi.useFakeTimers({ now: new Date('2026-12-22T15:00:00Z') })
  server = new Server()
})
afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  vi.useRealTimers()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})
const kept = () => keepText({ level: 'acme', document: server.shown(), versionAfter: () => 3 })

describe('a letter that breaks another side', () => {
  /** An editor without its page. What it is given can break it, as a fault in the editor's own code does. */
  class Side implements Editing {
    its = server.text
    breaks: 'nothing' | 'echo' | 'all' = 'nothing'
    asked: string[] = []
    text = () => this.its
    echo = () => {
      this.asked.push('echo')
      if (this.breaks !== 'nothing') throw new RangeError('no such place')
      this.its = this.of.text()
    }
    show = (text: string) => {
      this.asked.push('show')
      if (this.breaks === 'all') throw new RangeError('no such place')
      this.its = text
    }
    of!: Keeper
    in(keeper: Keeper) { this.of = keeper; keeper.attach(this); return this }
    types(more: string) { this.its += more; this.of.typed(this, {} as never) }
  }
  let keeper: Keeper
  let sides: [Side, Side, Side]
  beforeEach(() => {
    vi.stubGlobal('fetch', server.fetch)
    vi.spyOn(console, 'error').mockImplementation(() => undefined)
    keeper = kept()
    sides = [new Side().in(keeper), new Side().in(keeper), new Side().in(keeper)]
  })
  const all = () => sides.map((one) => one.its)

  it('is counted and sent all the same, and that side is given the whole text', async () => {
    const [first, second] = sides
    second.breaks = 'echo'
    expect(() => { first.types(' two') }).not.toThrow()
    expect([all(), keeper.state.phase]).toEqual([['one two', 'one two', 'one two'], 'typing'])
    await later(3000)
    expect([server.text, keeper.state.phase, keeper.state.untaken]).toEqual(['one two', 'kept', false])
  })
  it('is said, where that side can’t take the whole text either, until it can or is closed', async () => {
    const [first, second, third] = sides
    second.breaks = 'all'
    first.types(' two')
    expect([all(), keeper.state.untaken, keeper.fails()]).toEqual([['one two', 'one', 'one two'], true, true])
    await later(3000)
    expect([server.text, keeper.state.untaken]).toEqual(['one two', true])
    second.breaks = 'nothing'
    second.asked = []
    third.types(' three')
    // it has another text than the one the change is of: that would come to the wrong place in it
    expect([all(), second.asked, keeper.state.untaken]).toEqual([['one two three', 'one two three', 'one two three'], ['show'], false])
    second.breaks = 'all'
    third.types(' four')
    keeper.leave(second)
    expect([keeper.state.untaken, keeper.fails()]).toEqual([false, false])
  })
  it('stays, as somebody types in the side that could not take it, which has an older text', async () => {
    const [first, second] = sides
    second.breaks = 'all'
    first.types(' two')
    second.types('!')
    expect([all(), keeper.text(), keeper.state.untaken]).toEqual([['one two', 'one!', 'one two'], 'one two', true])
    await later(3000)
    expect([server.text, keeper.state.untaken]).toEqual(['one two', true])
    second.breaks = 'nothing'
    second.types('?') // it has the text again, and takes what comes after that
    expect([all(), keeper.state.untaken]).toEqual([['one two', 'one two', 'one two'], false])
    second.types(' three')
    await later(3000)
    expect([all(), server.text]).toEqual([['one two three', 'one two three', 'one two three'], 'one two three'])
  })
  it('stays, as the sides that have it are closed', async () => {
    const [first, second, third] = sides
    second.breaks = 'all'
    first.types(' two')
    keeper.leave(first)
    keeper.leave(third)
    expect([keeper.text(), second.its]).toEqual(['one two', 'one'])
    second.types('!')
    await later(3000)
    expect([server.text, keeper.text(), keeper.state.untaken]).toEqual(['one two', 'one two', true])
    expect(new Side().in(keeper).its).toBe('one two')
  })
  it('of somebody else stays too, that the side which was typed in last could not take', async () => {
    const [first, second] = sides
    first.types(' two')
    await later(3000)
    first.breaks = 'all'
    server.text = 'theirs'
    server.edit = 50
    keeper.seen(server.shown())
    expect([all(), keeper.text(), keeper.state.untaken]).toEqual([['one two', 'theirs', 'theirs'], 'theirs', true])
    first.types('!')
    second.types(' too')
    await later(3000)
    expect([server.text, keeper.text()]).toEqual(['theirs too', 'theirs too'])
  })
  it('stays, whichever side breaks, is mended, closed or opened, in any order', async () => {
    for (let seed = 1; seed <= 60; seed += 1) {
      let state = seed * 7919 + 17
      const chance = (n: number) => { state = (state * 1103515245 + 12345) % 2147483648; return Math.floor(state / 65536) % n }
      server = new Server()
      vi.stubGlobal('fetch', server.fetch)
      keeper = kept()
      const open = [new Side().in(keeper), new Side().in(keeper)]
      let is = 'one'
      for (let step = 0; step < 40; step += 1) {
        const one = open[chance(open.length)] as Side
        const breaks = (['nothing', 'echo', 'all'] as const)[chance(3)] ?? 'nothing'
        const what = chance(10)
        if (what < 5) {
          if (one.its === is) is += ` ${step}` // else it has an older text, and is given this one
          one.types(` ${step}`)
        } else if (what < 7) one.breaks = breaks
        else if (what === 7 && open.length > 1) { keeper.leave(one); open.splice(open.indexOf(one), 1) }
        else if (what === 8 && open.length < 4) open.push(Object.assign(new Side(), { breaks }).in(keeper))
        else await later(chance(4000))
        expect([keeper.text(), keeper.state.untaken], `seed ${seed}, step ${step}`).toEqual([is, open.some(({ its }) => its !== is)])
      }
      await later(5000)
      expect(server.text, `seed ${seed}`).toBe(is)
      keeper.drop()
    }
  })
  it('is in a side that was made before it, and comes in after it', () => {
    const late = new Side()
    sides[0].types(' two')
    late.its = 'one'
    late.in(keeper)
    expect(late.its).toBe('one two')
  })
  it('that this side did not take is said until this side has it, or is closed', () => {
    const [first, second, third] = sides
    first.types(' one')
    keeper.missed(true, first)
    second.types(' two')
    keeper.missed(true, second)
    keeper.missed(false, second)
    expect(keeper.state.untaken).toBe(true)
    keeper.leave(third)
    expect(keeper.state.untaken).toBe(true)
    keeper.leave(first)
    expect([keeper.state.untaken, keeper.fails()]).toEqual([false, false])
  })
})

/** What a server that is slow, gone or loses an answer, a rename, a carried line, another writer and up to three
 * sides do to one text, in any order: the same one for a seed. What went wrong; null when nothing did. */
async function anyOrder(seed: number, { others, steps }: { others: boolean; steps: number }): Promise<string | null> {
  let state = seed * 7919 + 17
  const chance = (below: number) => { state = (state * 1103515245 + 12345) % 2147483648; return Math.floor(state / 65536) % below }
  const some = <One>(of: readonly One[]) => of[chance(of.length)] as One
  const did: string[] = []
  let wrong: string | null = null
  const say = (what: string) => { wrong ??= `seed ${seed}, after ${did.slice(-5).join(' | ')}: ${what}` }
  // a side that breaks is mended by the keeper, and is a fault all the same
  vi.spyOn(console, 'error').mockImplementation((error) => { say(String(error)) })
  const first = some(['one', 'See [[T0]].\n\n# Head\n\n- [ ] a\n- [ ] b\n', 'a\r\nb\nc\r\nd\ne\r\nf\ng\r\nh\r\n', 'one\r\ntwo\r\nthree\n', '1\n2\r\n3\n4\r\n5\n6\r\n\r\n', 'đơn 😀 hàng\n\n```\n# no\n```\nend'])
  server = new Server()
  Object.assign(server, { text: first, versions: [first] })
  /** Each text that the document had, or that is kept beside it: none that shows may go without being one. */
  const had = new Set([first])
  const [answer, put] = [server.answer.bind(server), server.put.bind(server)]
  server.put = (body) => {
    const said = put(body)
    if (!said.stale && said.kept) had.add(body.text ?? '') // with a line that was carried over above it, maybe
    return said
  }
  server.answer = (path, body) => {
    const said = answer(path, body)
    had.add(server.text)
    if (path === '/aside') had.add(body.text ?? '')
    return said
  }
  let isGone = false
  const slow: Server['before'][number] = async () => {
    const [ms, isLost] = [chance(5) * 900, chance(8) === 0]
    if (isGone) throw new TypeError('Failed to fetch')
    if (!isLost) return void await new Promise((done) => { setTimeout(done, ms) })
    const { path, body } = server.asked.at(-1) ?? { path: '', body: {} }
    if (ms) setTimeout(() => { server.answer(path, body) }, ms)
    else server.answer(path, body)
    throw new TypeError('Failed to fetch')
  }
  vi.stubGlobal('fetch', server.fetch)

  let keeper = kept()
  interface Side { page: object; editor: Editor; mine: Editing; view: EditorView; box: HTMLElement }
  const sides: Side[] = []
  function opens(): void {
    const its = findKeeper('acme', 'D')
    keeper = its && !its.ended() ? its : kept()
    const of = keeper
    const [page, box] = [{}, document.createElement('div')]
    of.stay(page)
    document.body.append(box)
    const editor = openEditor({
      box, text: of.text(), name: 'x', readOnly: false, outlined: () => undefined,
      typed: (made) => { of.typed(mine, made) }, untaken: (is) => { of.missed(is, mine) },
    })
    const mine: Editing = { text: editor.text, show: editor.show, echo: editor.echo }
    of.attach(mine)
    sides.push({ page, editor, mine, box, view: EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView })
  }
  function closes(at: number): void {
    const [one] = sides.splice(at, 1)
    if (!one) return
    keeper.leave(one.page)
    keeper.leave(one.mine)
    one.editor.close()
    one.box.remove()
  }
  let before: string | null = first
  /** All sides show one text, and the keeper has it; one that went, but not by `own` hands, is kept somewhere. */
  function look(own = false): void {
    const [now, ...others] = sides.map(({ editor }) => editor.text())
    if (now === undefined) return
    if (others.some((one) => one !== now) || keeper.text() !== now) say(`the sides show ${JSON.stringify([now, ...others])}, the keeper has ${JSON.stringify(keeper.text())}`)
    if (!own && before !== null && now !== before && !had.has(before)) say(`${JSON.stringify(before)} went for ${JSON.stringify(now)}, and nobody has it`)
    before = now
  }
  opens()
  opens()
  let no = 0
  for (let step = 0; step < steps && !wrong; step += 1) {
    while (server.before.length < 4) server.before.push(slow)
    const side = sides[chance(Math.max(sides.length, 1))]
    const [what, at] = [chance(24), sides.indexOf(side as Side)]
    if (!side) opens()
    const { view } = side ?? sides[0] as Side
    /** A place in the text, and never within a letter. */
    const place = () => {
      const to = chance(view.state.doc.length + 1)
      return /^[\ud800-\udbff][\udc00-\udfff]$/.test(view.state.sliceDoc(to - 1, to + 1)) ? to - 1 : to
    }
    if (what < 8) {
      const [from, word] = [place(), `${some(['x', 'y ', 'đ', '😀', '\n', '# H', '- [ ] t\n', 'a\r\nb', '[[T0]]', '`'])}${no += 1}`]
      did.push(`${JSON.stringify(word)} at ${from} on ${at}`)
      view.dispatch({ changes: { from, insert: view.state.toText(word) }, selection: { anchor: from }, userEvent: 'input.type' })
    } else if (what < 11) {
      const [from, to] = [place(), place()].sort((one, other) => one - other) as [number, number]
      did.push(`${from} to ${Math.min(to, from + 12)} out on ${at}`)
      if (to <= from + 12) view.dispatch({ changes: { from, to }, userEvent: 'delete' })
    } else if (what < 13) { did.push(`undo on ${at}`); undo(view) }
    else if (what === 13) { did.push(`redo on ${at}`); redo(view) }
    else if (what === 14 && sides.length < 3) { did.push('another side'); opens() }
    else if (what === 15) {
      did.push(`${at} closes`)
      closes(at)
      if (!sides.length) { await later(chance(3) * 1200); opens(); before = null }
    } else if (what === 16) { did.push('a version'); keeper.keepVersion().catch(() => undefined) }
    else if (what === 17) { isGone = !isGone; did.push(isGone ? 'the server goes' : 'the server is back') }
    else if (what === 18) { did.push('a line is carried over'); server.carry(`- [ ] line ${step}`); had.add(server.text) }
    else if (what === 19) { did.push('a rename'); server.rename('T0', 'T0'); had.add(server.text) }
    else if (what === 20 && others) { did.push('another writes'); server.elsewhere(`${server.text}E${step}`, 'other'); had.add(server.text) }
    else if (keeper.state.apart) { did.push('one of two goes on'); void (chance(2) ? keeper.takeMine() : keeper.takeTheirs()).catch(() => undefined) }
    else {
      did.push('the page asks')
      const [of, now] = [keeper, server.shown()]
      if (of.edit() === now.edit) now.text = null
      setTimeout(() => { if (!of.ended()) of.seen(now) }, chance(4) * 800)
    }
    look(true)
    for (let ms = some([0, 0, 1, 300, 1100, 2100, 5000]); ms > 0; ms -= 300) { await later(Math.min(300, ms)); look() }
  }
  isGone = false
  server.before = []
  for (let i = 0; i < 4 && !wrong; i += 1) {
    did.push('the end')
    await later(70_000)
    if (keeper.state.apart) await keeper.takeMine().catch(({ code }) => { say(`nothing takes it: ${code}`) })
    if (!keeper.ended()) keeper.seen(server.shown())
    look(true)
  }
  if (keeper.state.phase !== 'kept' || keeper.text() !== server.text) say(`${keeper.state.phase}: the document has ${JSON.stringify(server.text)}, the page ${JSON.stringify(keeper.text())}`)
  while (sides.length) closes(0)
  await later(100_000)
  if (keepers.size || failing.size) say(`${keepers.size} keepers are left`)
  for (const one of [...keepers]) one.drop()
  failing.clear()
  return wrong
}
/** How many there are of each: enough that each fault this was made for shows. */
const SEEDS = 40
it.each([['one writer', false], ['two writers', true]])('whatever is done on up to three sides, with %s, no letter is lost', async (_name, others) => {
  const wrong: string[] = []
  for (let seed = 1; seed <= SEEDS; seed += 1) {
    const its = await anyOrder(seed, { others, steps: 40 }).catch((error) => `seed ${seed} ${error}`)
    if (its) wrong.push(its)
  }
  expect(wrong).toEqual([])
}, 60_000)
