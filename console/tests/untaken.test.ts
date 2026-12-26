// What the editor did not take of what was typed (`src/editor/untaken.ts`): a letter that stands in
// the page and not in the text is never called saved.
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import './selection'

let editor: Editor | undefined
let said: boolean[] = []
let view: EditorView
function opened(text: string, language: 'markdown' | 'sql' = 'markdown'): void {
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', language, readOnly: false, typed: () => undefined, untaken: (is) => said.push(is) })
  view = EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
/** What a browser does with a letter: into the page, where the editor finds it. */
function types(letters: string, line = 1): void {
  const words = document.createTreeWalker(view.contentDOM.querySelectorAll('.cm-line')[line - 1] as Element, NodeFilter.SHOW_TEXT)
  let last = words.nextNode() as Text
  for (let next = words.nextNode(); next; next = words.nextNode()) last = next as Text
  last.data += letters
  view.contentDOM.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }))
}
const error = () => window.dispatchEvent(new ErrorEvent('error', { error: new RangeError('made to fail') }))
/** The next change that the editor reads from the page fails, as an exception on the way does. */
function failsOnce(): void {
  const { dispatch } = view
  view.dispatch = () => { view.dispatch = dispatch; error() }
}
const after = (ms: number) => vi.advanceTimersByTimeAsync(ms)
beforeEach(() => { vi.useFakeTimers(); said = [] })
afterEach(() => { editor?.close(); document.body.replaceChildren(); vi.useRealTimers(); vi.restoreAllMocks() })

describe('what an exception kept out of the text', () => {
  it.each(['markdown', 'sql'] as const)('is said, and stays so while more is typed (%s)', async (language) => {
    opened('one\ntwo\nthree', language)
    failsOnce()
    types('N', 2)
    await after(400)
    expect([editor?.text(), said]).toEqual(['one\ntwo\nthree', [true]])
    types(' and more') // and the editor takes that
    await after(1000)
    expect([editor?.text(), said]).toEqual(['one and more\ntwo\nthree', [true]])
  })
  it('is said no more once it is in the text', async () => {
    opened('one\ntwo')
    failsOnce()
    types('N', 2)
    await after(400)
    types('N', 2)
    await after(400)
    expect([editor?.text(), said]).toEqual(['one\ntwoN', [true, false]])
  })
  it('is said of what the editor caught itself too, which still goes to the browser’s console', async () => {
    opened('one\ntwo')
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const [sink] = view.state.facet(EditorView.exceptionSink)
    const { dispatch } = view
    view.dispatch = () => { view.dispatch = dispatch; sink?.(new RangeError('caught')) }
    types('N')
    await after(400)
    expect([said, logged.mock.calls]).toEqual([[true], [[new RangeError('caught')]]])
  })
  it('is said of letters that were taken out, and in a line with a hidden character', async () => {
    opened('one\u200b two\nthree')
    failsOnce()
    const words = document.createTreeWalker(view.contentDOM, NodeFilter.SHOW_TEXT)
    ;(words.nextNode() as Text).data = 'on'
    view.contentDOM.dispatchEvent(new InputEvent('input', { bubbles: true }))
    await after(400)
    expect([editor?.text(), said]).toEqual(['one\u200b two\nthree', [true]])
  })
})

describe('nothing is said', () => {
  it('of an exception after which the editor has it all, or that comes before it read the last letter', async () => {
    opened('one\u200b two\n\n```mermaid\nflowchart LR\n```\nthree')
    types('N')
    await after(0)
    error()
    await after(400)
    types('M')
    error() // the letter is in the page, and the editor is told of it in a moment
    expect(editor?.text()).not.toContain('NM')
    await after(1000)
    expect(editor?.text()).toContain('twoNM\n')
    expect(said).toEqual([])
  })
  it('of a line of which only a part is drawn, and of a text of many screens', async () => {
    opened(`${'long words '.repeat(3000)}\n${'a line\n'.repeat(3000)}`)
    expect(view.contentDOM.textContent.length).toBeLessThan(60_000) // happy-dom has no sizes: CodeMirror draws some
    types('N')
    error()
    await after(1000)
    expect(said).toEqual([])
  })
  it('while an IME composes', async () => {
    opened('one\ntwo')
    view.focus()
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true, data: '' }))
    for (const letters of ['t', 'i', 'e']) {
      types(letters, 2)
      error()
      await after(50)
      error()
    }
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionend', { bubbles: true, data: 'tie' }))
    error()
    await after(1000)
    expect([editor?.text(), said]).toEqual(['one\ntwotie', []])
  })
  it('as a change from elsewhere arrives, also in what was typed just now', async () => {
    opened(Array.from({ length: 300 }, (_, i) => `line ${i}`).join('\n'))
    types('N')
    await after(0)
    editor?.show(`before\n${editor.text().replace('line 3\n', '')}`)
    error()
    await after(100)
    error()
    await after(1000)
    expect([editor?.text().startsWith('before\nline 0N\nline 1\nline 2\nline 4'), said]).toEqual([true, []])
  })
  it('of one that has nothing to do with typing, or of an editor that is closed', async () => {
    opened('one\ntwo')
    ;(view.contentDOM.querySelector('.cm-line') as HTMLElement).firstChild?.remove() // the page is drawn wrong
    vi.spyOn(view, 'dispatch').mockImplementation(() => undefined)
    error()
    await after(1000)
    expect(said).toEqual([])
    types('N', 2)
    error()
    editor?.close()
    error()
    await after(1000)
    expect(said).toEqual([])
  })
})
