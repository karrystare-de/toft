// The editor itself (`editor.ts`): what it leaves out for a text that would make each letter wait.
import { Text } from '@codemirror/state'
import { gotoLine, openSearchPanel } from '@codemirror/search'
import { EditorView, keymap } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import { sectionAt } from '../src/editor/sections'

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
    expect(marks(view)).toEqual(['[[One]]', '[[Two#x|y]]', '[[T\\]hree]]', '[[Four]]', '[[Five]]'])
    view.dispatch({ changes: { from: 0, insert: '[[Six]] ' } })
    expect(marks(view)[0]).toBe('[[Six]]')
  })
  it.each([[0, null], [2, 'One'], [5, 'One'], [9, 'One'], [10, null]])('Ctrl+Enter with the cursor at %i follows %s', (at, target) => {
    const view = opened('a [[One]] b', true) // of one that is read-only too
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

describe('a section of a text', () => {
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
  expect([editor?.leftOut(), coloured(view)]).toEqual([expect.stringMatching(/very long.*not coloured/), false])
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
