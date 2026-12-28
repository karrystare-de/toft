// The editor itself (`editor.ts`): what it leaves out for a text that would make each letter wait.
import { readFileSync } from 'node:fs'
import { Text } from '@codemirror/state'
import { redo, undo } from '@codemirror/commands'
import { gotoLine, openSearchPanel } from '@codemirror/search'
import { EditorView, keymap } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import type { Drawn } from '../src/editor/embeds'
import type { Spot } from '../src/editor/files'
import { carrying, hand } from './page'
import { sectionAt } from '../src/editor/sections'
import './selection'

let editor: Editor | undefined
let typed = 0
const followed: (string | null)[] = []
function opened(text: string, readOnly = false): EditorView {
  typed = 0
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 }, untaken: () => undefined, follow: (target) => followed.push(target) })
  return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
afterEach(() => { editor?.close(); document.body.replaceChildren(); followed.length = 0 })

it('changes no letter of a text that is read-only, whatever key is pressed', () => {
  const text = 'one two\n  three\ntwo\n'
  const bindings = opened(text).state.facet(keymap).flat()
  expect(bindings.length).toBeGreaterThan(50)
  for (const { key, mac, linux, run, shift } of bindings) {
    for (const wasOpen of [false, true]) {
      for (const command of [run, shift]) {
        editor?.close()
        const view = opened(text, !wasOpen)
        if (wasOpen) { // it was written in, then moved to the trash: there is a change to take back
          view.dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
          editor?.fix(true)
        }
        const before = [view.state.doc.toString(), typed]
        for (const [from, to] of [[0, 0], [4, 7], [8, 18], [18, 18]] as const) {
          view.dispatch({ selection: { anchor: from, head: to } })
          command?.(view)
          expect([view.state.doc.toString(), typed], `${key ?? mac ?? linux} from ${from} to ${to}`).toEqual(before)
        }
      }
    }
  }
}, 20_000) // each of 100 keys has an editor of its own

describe('what stays over the page', () => {
  let view: EditorView
  let box: HTMLElement
  /** The text is on the page beside, which begins further down, and has a bar of its own. */
  function isBeside(): void {
    document.body.className = 'beside-page'
    document.body.style.overflowY = 'auto'
    document.body.getBoundingClientRect = () => new DOMRect(900, 60, 500, 700)
    box.style.setProperty('--over', '37px')
  }
  beforeEach(() => {
    view = opened('one\ntwo\n')
    box = (view.root as ShadowRoot).host as HTMLElement
    box.style.setProperty('--over', '55px')
  })
  afterEach(() => {
    document.body.removeAttribute('class')
    document.body.removeAttribute('style')
    document.body.scrollTop = 0
    Reflect.deleteProperty(document.body, 'getBoundingClientRect')
  })

  it('covers the text as far as it goes down the window, wherever the text begins', () => {
    const covered = () => view.state.facet(EditorView.coveredMargins).map((of) => of(view)?.top)
    expect(covered()).toContain(65)
    isBeside()
    expect(covered()).toContain(107)
  })
  it('is left where it was by a jump to a line that the text can’t bring to its top', () => {
    isBeside()
    /** Where the page beside is after a jump that scrolled it to 330, with its line at `top` once it is back at 30. */
    const jumped = (y: 'start' | 'center' | 'nearest', top: number) => {
      document.body.scrollTop = 30
      let read: (() => unknown) | undefined
      vi.spyOn(view, 'requestMeasure').mockImplementation((asked) => { read = () => asked?.read(view) })
      vi.spyOn(view, 'coordsAtPos').mockImplementation(() => ({ left: 0, right: 0, top: top + 30 - document.body.scrollTop, bottom: top + 50 - document.body.scrollTop }))
      expect(view.state.facet(EditorView.scrollHandler).map((does) => does(view, view.state.selection.main, { x: 'nearest', y, xMargin: 0, yMargin: 0 }))).toEqual([false])
      document.body.scrollTop = 330 // CodeMirror goes the rest of the way with the page
      read?.()
      return document.body.scrollTop
    }
    expect([jumped('start', 400), jumped('center', 400)]).toEqual([30, 30])
    // only as far as its line needs to show: from below, and from under the bar
    expect([jumped('start', window.innerHeight), jumped('start', 87)]).toEqual([30 + 30, 30 - 20])
    expect(jumped('nearest', 400)).toBe(330) // typing, an arrow: that is as far as it must, as CodeMirror does it
  })
})

it('opens at its cursor without scrolling further than it must, so that the head of its page stays in sight', () => {
  const asked = vi.spyOn(EditorView, 'scrollIntoView')
  try {
    const box = document.body.appendChild(document.createElement('div'))
    editor = openEditor({ box, text: 'one\ntwo', name: 'Text of today', readOnly: false, typed: () => undefined, untaken: () => undefined, follow: () => undefined, start: { kept: { line: 2, letter: 1 } } })
    // `y: 'center'` scrolled the page too, past its own head. Some lines under it: what comes over the text later
    // pushes it down, and at the very bottom it went out of sight
    expect(asked.mock.calls).toEqual([[5, { yMargin: 90 }]])
  } finally {
    asked.mockRestore()
  }
})

it('wraps its words at its own edge beside a table that is wider than it', () => {
  const view = opened('| a | b |\n|---|---|\n| 1 | 2 |\n')
  expect(getComputedStyle(view.contentDOM).minWidth).toBe('0')
})

// Of a long text only a part is drawn, with a gap above it. When a browser puts several lines in at
// once, CodeMirror 6.44 reads all of the page back, and forgets the line break behind that gap.
describe('several lines that come in one piece', () => {
  const START = 700
  /** The page as Edge leaves it: the first line in the line of the cursor, each other in a new one. */
  function comes(view: EditorView, lines: string[]): void {
    const { node, offset } = view.domAtPos(view.state.selection.main.head)
    const text = (node.nodeType === Node.TEXT_NODE ? node : node.childNodes[Math.max(offset - 1, 0)]) as CharacterData
    text.data += lines[0]
    let last = text.parentElement as HTMLElement
    for (const one of lines.slice(1)) {
      const line = document.createElement('div')
      line.className = 'cm-line'
      line.append(one || document.createElement('br'))
      last.after(line)
      last = line
    }
  }
  const all = (blank: boolean) => Array.from({ length: 1500 }, (_, at) => (blank && at % 2 ? '' : `line ${at}`))
  it.each([['', '\n', false], ['with blank lines', '\n', true], ['that ends its lines as Windows does', '\r\n', false]])('are taken as they are, and nothing else changes: a text %s', async (_, end, blank) => {
    const lines = all(blank)
    // one line of it ends as no other does, and stays so
    const text = lines.join(end).replace(`line ${START - 2}${end}`, `line ${START - 2}${end === '\n' ? '\r\n' : '\n'}`)
    const view = opened(text)
    const at = view.state.doc.line(START + 1).to
    view.dispatch({ selection: { anchor: at }, effects: EditorView.scrollIntoView(at) })
    expect(view.viewport.from).toBeGreaterThan(1000)
    expect(view.contentDOM.firstElementChild?.className).toBe('cm-gap')
    for (const piece of [['say', '', 'more'], ['x', '']]) {
      typed = 0
      comes(view, piece)
      await vi.waitFor(() => { expect(typed).toBe(1) })
    }
    expect(editor?.text()).toBe(text.replace(`line ${START}${end}`, `line ${START}say${end}${end}morex${end}${end}`))
    expect(view.state.sliceDoc(0, view.state.selection.main.head)).toMatch(/morex\n$/)
  })
})

describe('what is typed over several lines', () => {
  const lines = (n: number) => Array.from({ length: n }, (_, at) => `line ${at} of it`)
  afterEach(() => { vi.restoreAllMocks() })
  // Of a long text only a part is drawn, with a gap below. CodeMirror 6.44.4 went round for ever
  // at that gap (for about 5 seconds, until a list could hold no more), and the letter was lost.
  it.each([[20, 1], [20, 3], [400, 1], [400, 3], [400, 8]])('is taken: of %i lines, %i more than one', async (all, more) => {
    const view = opened(lines(all).join('\n'))
    const drawn = [...view.contentDOM.querySelectorAll('.cm-line')]
    expect([drawn.length < all, view.contentDOM.querySelector('.cm-gap') !== null]).toEqual([all > 100, all > 100])
    const next = Object.getOwnPropertyDescriptor(Node.prototype, 'nextSibling')?.get as () => ChildNode | null
    let asked = 0
    vi.spyOn(Node.prototype, 'nextSibling', 'get').mockImplementation(function (this: Node) {
      if ((asked += 1) > 100_000) throw new Error('the editor goes round for ever as it reads the page')
      return next.call(this)
    })
    // as Edge does it: in the page, where the editor finds it, with what is taken put for a moment
    // behind all the rest
    const first = drawn[5]?.firstChild as CharacterData
    first.data = `linx ${5 + more} of it`
    for (const gone of drawn.slice(6, 6 + more)) gone.remove()
    view.contentDOM.appendChild(document.createElement('div')).remove()
    await vi.waitFor(() => { expect(typed).toBe(1) })
    const want = lines(all)
    want.splice(5, more + 1, `linx ${5 + more} of it`)
    expect(editor?.text()).toBe(want.join('\n'))
  })
})

describe('the [[links]] of a text', () => {
  const marks = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-mention')].map((one) => one.textContent)
  const ENTER = { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true }
  it('show as links, but for those Markdown shows as they are typed', () => {
    const view = opened('a [[One]] and ![[Two#x|y]] [[T\\]hree]] `[[code]]` \\[[no]]\n[[]] [[[Four]] [[a [[Five]]\n\n```\n[[block]]\n```\n')
    view.focus()
    view.dispatch({ selection: { anchor: 0, head: view.state.doc.length } }) // so all lines show their signs
    expect(marks(view)).toEqual(['[[One]]', '![[Two#x|y]]', '[[T\\]hree]]', '[[Four]]', '[[Five]]'])
    view.dispatch({ changes: { from: 0, insert: '[[Six]] ' } })
    expect(marks(view)[0]).toBe('[[Six]]')
  })
  it.each([[0, null], [2, 'One'], [5, 'One'], [9, 'One'], [10, null], [11, null], [12, '![[Two|x]]'], [21, '![[Two|x]]']])('Ctrl+Enter with the cursor at %i follows %s', (at, target) => {
    const view = opened('a [[One]] b ![[Two|x]]', true) // of one that is read-only too
    view.dispatch({ selection: { anchor: at } })
    const enter = new KeyboardEvent('keydown', ENTER)
    view.contentDOM.dispatchEvent(enter)
    expect([followed, typed, enter.defaultPrevented]).toEqual([[target], 0, true])
  })
  it('a click with Ctrl follows one, and leaves the cursor; a plain click does not', () => {
    const view = opened('a [[One]] b')
    const link = view.contentDOM.querySelector('.cm-mention') as HTMLElement
    for (const ctrlKey of [false, true]) {
      link.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey }))
    }
    expect([followed, view.state.selection.main.head]).toEqual([['One'], 0])
  })
  it('are found in no time, whatever the text is', () => {
    const view = opened(`${'[[a'.repeat(300_000)}\n${'[[x]] '.repeat(50_000)}\n${'\\'.repeat(500_000)}`)
    const began = performance.now()
    for (const at of [0, 450_000, 1_000_000, view.state.doc.length]) {
      view.dispatch({ selection: { anchor: at } })
      view.contentDOM.dispatchEvent(new KeyboardEvent('keydown', ENTER))
    }
    expect(followed[2]).toBe('x')
    expect(performance.now() - began).toBeLessThan(1000)
  })
})

describe('what a text shows', () => {
  let drawn: { links: string[]; tell: (known: ReadonlyMap<string, Drawn>) => void }
  function showing(text: string): EditorView {
    const sights: string[][] = []
    const box = document.body.appendChild(document.createElement('div'))
    editor = openEditor({ box, text, name: 'Text of Plan', readOnly: false, typed: () => { typed += 1 }, untaken: () => undefined, follow: () => undefined, sees: (links) => sights.push(links) })
    drawn = { get links() { return sights.at(-1) ?? [] }, tell: (known) => editor?.draw(known) }
    return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  }
  const card = (same: string): Drawn => ({ same, make: () => Object.assign(document.createElement('b'), { textContent: same }) })
  const lines = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-line')].map((line) => [line.firstChild?.textContent ?? '', ...[...line.querySelectorAll('.cm-shows')].map((one) => one.textContent)])

  it('is drawn under the line that names it, and changes no letter', () => {
    const text = 'see ![[a.png]] and ![[b.pdf]] here\n[[a.png]] `![[code]]` \\![[no]]\n![[a.png]]'
    const view = showing(text)
    expect(drawn.links).toEqual(['![[a.png]]', '![[b.pdf]]'])
    typed = 0
    drawn.tell(new Map([['![[a.png]]', card('A')], ['![[b.pdf]]', card('B')]]))
    expect(lines(view).map((line) => line.slice(1))).toEqual([['A', 'B'], [], ['A']])
    expect([editor?.text(), typed]).toEqual([text, 0])
  })
  it('follows the text as it is written: what is in sight is told, what is gone goes', () => {
    const view = showing('![[a.png]]')
    drawn.tell(new Map([['![[a.png]]', card('A')]]))
    const [first] = view.contentDOM.querySelectorAll('.cm-shows')
    view.dispatch({ changes: { from: 0, insert: 'x ' } })
    expect(view.contentDOM.querySelector('.cm-shows')).toBe(first) // a picture does not flicker as one types
    view.dispatch({ changes: { from: view.state.doc.length, insert: '\n![[b.pdf]]' } })
    expect(drawn.links).toEqual(['![[a.png]]', '![[b.pdf]]'])
    drawn.tell(new Map([['![[a.png]]', card('Another A')]]))
    expect(lines(view).map((line) => line.slice(1))).toEqual([['Another A'], []])
    view.dispatch({ changes: { from: 0, to: view.state.doc.length } })
    expect([drawn.links, view.contentDOM.querySelector('.cm-shows')]).toEqual([[], null])
  })
})

describe('files that come into a text', () => {
  const kept: { files: string[]; spot: Spot }[] = []
  const file = (name: string, type = '') => new File(['x'], name, { type })
  function taking(text: string, readOnly = false): EditorView {
    typed = 0
    kept.length = 0
    const box = document.body.appendChild(document.createElement('div'))
    editor = openEditor({
      box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 }, untaken: () => undefined,
      takes: ({ files }, spot) => { kept.push({ files: files.map(({ name }) => name), spot }) },
    })
    return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  }
  const give = (view: EditorView, what: 'paste' | 'drop', given: File[], words = '') => hand(what, view.contentDOM, carrying(given, [], words))

  it('are handed over with the place they go to, and the text stays as it is', () => {
    const view = taking('one two')
    view.dispatch({ selection: { anchor: 3 } })
    expect(give(view, 'paste', [file('a.png'), file('b.pdf')]).defaultPrevented).toBe(true)
    expect([kept[0]?.files, editor?.text(), typed]).toEqual([['a.png', 'b.pdf'], 'one two', 0])
    view.dispatch({ changes: { from: 0, insert: 'zero ' } }) // typed while they are sent
    kept[0]?.spot.put('![[a.png]]')
    expect([editor?.text(), typed]).toEqual(['zero one![[a.png]] two', 2])
  })
  it('go after what is selected, which stays', () => {
    const view = taking('one two')
    view.dispatch({ selection: { anchor: 0, head: 3 } })
    give(view, 'paste', [file('a.png')])
    kept[0]?.spot.put('![[a.png]]')
    expect(editor?.text()).toBe('one![[a.png]] two')
  })
  it('leave it to the text when the clipboard has words too', () => {
    const view = taking('')
    give(view, 'paste', [file('table.png', 'image/png')], 'a\tb')
    expect([kept, editor?.text()]).toEqual([[], 'a\tb'])
  })
  it('are one step of the writer’s to take back, and the notice’s too', () => {
    const view = taking('one')
    view.dispatch({ selection: { anchor: 3 }, changes: [] })
    view.dispatch({ changes: { from: 3, insert: ' two' }, selection: { anchor: 7 }, userEvent: 'input.type' })
    give(view, 'paste', [file('a.png')])
    const put = kept[0]?.spot.put('\n![[a.png]]\n![[b.png]]')
    undo(view)
    expect(editor?.text()).toBe('one two')
    redo(view)
    view.dispatch({ changes: { from: 0, insert: 'zero ' } })
    expect(put?.out()).toBe(true)
    expect(editor?.text()).toBe('zero one two')
    expect(put?.out()).toBe(true) // it is out of it
    view.dispatch({ changes: { from: 0, insert: 'x' } })
    put?.again()
    expect(editor?.text()).toBe('xzero one two\n![[a.png]]\n![[b.png]]')
    expect([put?.out(), editor?.text()]).toEqual([true, 'xzero one two'])
  })
  it('stay when the writer changed them since', () => {
    const view = taking('one')
    give(view, 'drop', [file('a.png')])
    const put = kept[0]?.spot.put('![[a.png]]')
    const at = view.state.doc.toString().indexOf('a.png')
    view.dispatch({ changes: { from: at, insert: 'x' } })
    expect([put?.out(), editor?.text().includes('![[xa.png]]')]).toEqual([false, true])
  })
  it('go nowhere once the text is read-only, or its page is left', () => {
    const view = taking('one')
    give(view, 'paste', [file('a.png')])
    editor?.fix(true)
    expect([kept[0]?.spot.put('![[a.png]]'), editor?.text()]).toEqual([null, 'one'])
    editor?.fix(false)
    editor?.close()
    expect(kept[0]?.spot.put('![[a.png]]')).toBeNull()
  })
  it('are handed over for a read-only text too, whose page says why it takes none', () => {
    const view = taking('one', true)
    expect(give(view, 'drop', [file('a.png')]).defaultPrevented).toBe(true)
    expect([kept.length, editor?.text()]).toEqual([1, 'one'])
  })
})

describe('a section of a text', () => {
  it('is the one that the server finds too, in every case of the list that both read', () => {
    // plugins/docs/tests/test_first_lines.py reads it as well
    const cases = JSON.parse(readFileSync('tests/headings.json', 'utf-8')) as { text: string; heading: string; line: number | null }[]
    const found = cases.map(({ text, heading }) => {
      const doc = Text.of(text.split(/\r\n?|\n/)) // as the editor has it
      const place = sectionAt(doc.iterLines(), heading)
      return place === null ? null : doc.lineAt(place).number - 1
    })
    expect(found).toEqual(cases.map(({ line }) => line))
    expect(found.length).toBeGreaterThan(10)
  })
  const at = (text: string, heading: string) => {
    const place = sectionAt(Text.of(text.split('\n')).iterLines(), heading)
    return place === null ? null : text.slice(place).split('\n')[0]
  }
  it.each([
    ['# One\n\n## Two words ##', 'two  WORDS', '## Two words ##'],
    ['x\n\nUnder\n===\n', 'Under', 'Under'],
    ['## `code` and *more*', 'code and more', '## `code` and *more*'],
    ['```\n# One\n```\n# One more\n# One', 'One', '# One'],
    ['~~~\n```\n# One\n~~~\n### One', 'One', '### One'],
    ['#One\n    # One', 'One', null],
    ['# One', 'Two', null],
    ['# One', '#', null],
    ['# Cafe\u0301', 'Caf\u00e9', '# Cafe\u0301'],
  ])('%j has %j at %j', (text, heading, line) => {
    expect(at(text, heading)).toBe(line)
  })
  it('is found in a long text in no time', () => {
    const began = performance.now()
    expect(at(`${'# \t '.repeat(1_000_000)}\n${'# x\n'.repeat(200_000)}# Last`, 'last')).toBe('# Last')
    expect(performance.now() - began).toBeLessThan(2000)
  })
})

it.each([['find', openSearchPanel], ['go to a line', gotoLine]])('lets the browser keep nothing that is typed to %s', (_what, open) => {
  const view = opened('one two')
  open(view)
  const fields = [...view.dom.querySelectorAll('input:not([type=checkbox])')]
  expect(fields.length).toBeGreaterThan(0)
  expect(new Set(fields.map((field) => field.getAttribute('autocomplete')))).toEqual(new Set(['one-time-code']))
})

it('shows another text also in one that is read-only', () => {
  const view = opened('one', true)
  editor?.show('two')
  expect([view.state.doc.toString(), typed]).toEqual(['two', 0])
  view.dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.drop' })
  expect(view.state.doc.toString()).toBe('two')
})

const LINE = 'A line of text, as long as most are.\n'
const TITLED = '# Runbook\n\n'
const coloured = (view: EditorView) => view.contentDOM.querySelectorAll('.cm-line span').length > 0

it('colours the signs of a text of any size, with paragraphs as people write them', () => {
  const view = opened(TITLED + `${LINE.repeat(5)}\n`.repeat(6000)) // over 1 MB
  expect([editor?.leftOut(), coloured(view)]).toEqual([null, true])
})

it.each([['line', 'word '.repeat(30_000)], ['paragraph', LINE.repeat(3000)], ['table', '| a | b |\n|---|---|\n' + '| 1 | 2 |\n'.repeat(12_000)]])('and none of a text with a very long %s, and says so', (_what, long) => {
  const view = opened(TITLED + long)
  expect([editor?.leftOut(), coloured(view)]).toEqual([expect.stringMatching(/very long.*neither shown formatted nor helped with/), false])
  expect(editor?.text()).toBe(TITLED + long)
})

it('looks again when much is pasted, cut, or written elsewhere', () => {
  const view = opened(TITLED)
  view.dispatch({ changes: { from: TITLED.length, insert: LINE.repeat(3000) } })
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([false, false])
  view.dispatch({ changes: { from: TITLED.length, to: view.state.doc.length } })
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([true, true])
  editor?.show(TITLED + LINE.repeat(3000))
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([false, false])
})
