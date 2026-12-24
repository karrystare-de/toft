// The editor itself (`editor.ts`): what it leaves out for a text that would make each letter wait.
import { Text } from '@codemirror/state'
import { redo, undo } from '@codemirror/commands'
import { gotoLine, openSearchPanel } from '@codemirror/search'
import { EditorView, keymap } from '@codemirror/view'
import { afterEach, describe, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import type { Drawn } from '../src/editor/embeds'
import type { Spot } from '../src/editor/files'
import { carrying, hand } from './page'
import { sectionAt } from '../src/editor/sections'

let editor: Editor | undefined
let typed = 0
const followed: (string | null)[] = []
function opened(text: string, readOnly = false): EditorView {
  typed = 0
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 }, follow: (target) => followed.push(target) })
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

describe('the [[links]] of a text', () => {
  const marks = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-mention')].map((one) => one.textContent)
  const ENTER = { key: 'Enter', ctrlKey: true, bubbles: true, cancelable: true }
  it('show as links, but for those Markdown shows as they are typed', () => {
    const view = opened('a [[One]] and ![[Two#x|y]] [[T\\]hree]] `[[code]]` \\[[no]]\n[[]] [[[Four]] [[a [[Five]]\n\n```\n[[block]]\n```\n')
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
    editor = openEditor({ box, text, name: 'Text of Plan', readOnly: false, typed: () => { typed += 1 }, follow: () => undefined, sees: (links) => sights.push(links) })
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
      box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 },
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
    expect(put?.()).toBe(true)
    expect(editor?.text()).toBe('zero one two')
    expect(put?.()).toBe(true) // it is out of it
  })
  it('stay when the writer changed them since', () => {
    const view = taking('one')
    give(view, 'drop', [file('a.png')])
    const put = kept[0]?.spot.put('![[a.png]]')
    const at = view.state.doc.toString().indexOf('a.png')
    view.dispatch({ changes: { from: at, insert: 'x' } })
    expect([put?.(), editor?.text().includes('![[xa.png]]')]).toEqual([false, true])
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
  const at = (text: string, heading: string) => {
    const place = sectionAt(Text.of(text.split('\n')), heading)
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
