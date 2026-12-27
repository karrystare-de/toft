// What is picked over several lines is taken out by the editor itself, before a letter comes in its
// place (`picked.ts`). That the browser would take rows of a table apart is only to be seen in a
// browser: here it is that the event is ours, and what it writes. `«` and `»` stand around what is picked.
import type { EditorView } from '@codemirror/view'
import { describe, expect, it, vi } from 'vitest'
import { now, opened, pressIn, useEditors } from './hands'

useEditors()
const TABLE = '| a | b |\n| - | - |\n| c | d |\n| e | f |'
/** What a browser says before it changes the page; whether it was kept from it. */
function says(view: EditorView, inputType: string, more: { data?: string; pasted?: string; over?: [from: number, to: number] } = {}): boolean {
  const event = new InputEvent('beforeinput', { inputType, data: more.data ?? null, bubbles: true, cancelable: inputType !== 'insertCompositionText', composed: true })
  Object.defineProperty(event, 'data', { value: more.data ?? null }) // happy-dom has '' for none
  const given = new DataTransfer()
  if (more.pasted !== undefined) given.setData('text/plain', more.pasted)
  Object.defineProperty(event, 'dataTransfer', { value: more.pasted === undefined ? null : given })
  const [start, end] = (more.over ?? []).map((at) => view.domAtPos(at))
  Object.defineProperty(event, 'getTargetRanges', { value: () => (start && end ? [{ startContainer: start.node, startOffset: start.offset, endContainer: end.node, endOffset: end.offset }] : []) })
  view.contentDOM.dispatchEvent(event)
  return event.defaultPrevented
}

describe('what is picked over several lines', () => {
  it.each([
    ['a letter', 'insertText', { data: 'x' }, '| x¦e | f |'], ['a word with a space', 'insertText', { data: 'x y' }, '| x y¦e | f |'],
    ['what a program types', 'insertText', { data: 'x\r\ny' }, '| x\ny¦e | f |'], ['a word that is offered', 'insertReplacementText', { pasted: 'two' }, '| two¦e | f |'],
    ['what is let go', 'insertFromDrop', { pasted: 'x' }, '| x¦e | f |'], ['a line end', 'insertParagraph', {}, '| \n¦e | f |'], ['the other', 'insertLineBreak', {}, '| \n¦e | f |'],
    ['Delete in a menu', 'deleteContentForward', {}, '| ¦e | f |'], ['a word back', 'deleteWordBackward', {}, '| ¦e | f |'],
  ])('%s takes its place, and nothing besides', (_name, inputType, more, row) => {
    const view = opened(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
    expect(says(view, inputType, more)).toBe(true)
    expect(now(view)).toBe(`| a | b |\n| - | - |\n${row}`)
    pressIn(view, 'Ctrl+Z') // one step to take back
    expect(now(view)).toBe(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
  })
  it('stays as it is when a word is offered in place of another', () => {
    const view = opened(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
    expect(says(view, 'insertReplacementText', { pasted: 'two', over: [2, 3] })).toBe(false) // one line: the browser's own
    expect(now(view)).toBe(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
  })
  it('stays as it is when the browser would only underline it, or the text can’t be changed', () => {
    const view = opened(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
    expect(says(view, 'formatUnderline')).toBe(true)
    expect(now(view)).toBe(TABLE.replace('c | d |\n| ', '«c | d |\n| »'))
    const fixed = opened(`«${TABLE}»`, { readOnly: true })
    expect(says(fixed, 'insertText', { data: 'x' })).toBe(true)
    expect(now(fixed)).toBe(`«${TABLE}»`)
  })
})
it('what the browser deletes by itself is one line at most: a row is not joined to the one before it by it', () => {
  const view = opened(TABLE.replace('| e', '¦| e'))
  const at = TABLE.indexOf('| e')
  expect(says(view, 'deleteContentBackward', { over: [at - 1, at] })).toBe(true)
  expect(now(view)).toBe(TABLE.replace('\n| e', '¦| e'))
})
it.each([
  ['a letter at the cursor', 'c¦', 'insertText', { data: 'x' }], ['one over words of one line', '«c»', 'insertText', { data: 'x' }], ['a word an input method makes', '«c | d |\n| e»', 'insertCompositionText', { data: 'x' }],
])('%s is the browser’s, as in any text', (_name, picked, inputType, more) => {
  const view = opened(TABLE.replace(picked.replace(/[¦«»]/g, ''), picked))
  expect(says(view, inputType, more)).toBe(false)
})

describe('the word of an input method', () => {
  const composition = (view: EditorView, what: string, data = '') => view.contentDOM.dispatchEvent(new CompositionEvent(what, { data, bubbles: true, composed: true }))
  /** What a browser does with the first letters: they are in the page, and the cursor is where it counted. */
  async function first(view: EditorView, letters: string, cursor?: [Node, number]): Promise<void> {
    const { node, offset } = view.domAtPos(view.state.selection.main.head)
    const comes = document.createTextNode(letters)
    if (node instanceof Text) node.parentNode?.insertBefore(comes, offset ? node.nextSibling : node)
    else node.insertBefore(comes, node.childNodes[offset] ?? null)
    document.getSelection()?.collapse(...cursor ?? [comes, 0])
    const event = new InputEvent('input', { inputType: 'insertCompositionText', data: letters, bubbles: true, composed: true })
    Object.defineProperty(event, 'data', { value: letters })
    view.contentDOM.dispatchEvent(event)
    await new Promise((ok) => { setTimeout(ok) })
  }

  it.each([['several lines', '| «c | d |\n| »e | f |'], ['one line', '| «c» | d |\n| e | f |']])('what is picked over %s goes as it begins, and the word is one step with that', (_name, rows) => {
    const view = opened(`| a | b |\n| - | - |\n${rows}`)
    composition(view, 'compositionstart')
    expect(now(view)).toBe(`| a | b |\n| - | - |\n${rows.replace(/«[^»]*»/, '¦')}`)
    const fixed = opened(`${rows}`, { readOnly: true })
    composition(fixed, 'compositionstart')
    expect(now(fixed)).toBe(rows)
  })
  it('the cursor is behind its first letters, also when the browser counted it into another line', async () => {
    const view = opened('one\n«two\nthree\n»four')
    composition(view, 'compositionstart')
    const last = view.contentDOM.querySelector('.cm-line:last-child') as HTMLElement
    await first(view, 'v', [last, last.childNodes.length])
    expect(now(view)).toBe('one\nv¦four')
  })
  it('and when the browser left it before them', async () => {
    const view = opened('| a | b |\n|--«-»|---|\n| c | d |')
    composition(view, 'compositionstart')
    await first(view, 'v')
    expect(now(view)).toBe('| a | b |\n|--v¦|---|\n| c | d |')
  })
  it('also when another part of the page heard of them first', async () => {
    const view = opened('| a | b |\n|--«-»|---|\n| c | d |')
    composition(view, 'compositionstart')
    const { node } = view.domAtPos(view.state.selection.main.head)
    const comes = document.createTextNode('v')
    node.parentNode?.insertBefore(comes, node.nextSibling)
    document.getSelection()?.collapse(comes, 0)
    await Promise.resolve() // between two that listen, a browser tells of what changed in the page
    const event = new InputEvent('input', { inputType: 'insertCompositionText', data: 'v', bubbles: true, composed: true })
    Object.defineProperty(event, 'data', { value: 'v' })
    view.contentDOM.dispatchEvent(event)
    expect(document.getSelection()?.focusOffset).toBe(1)
  })
  it('it is so in SQL too, where a word of another colour would end it', () => {
    const view = opened('«SELECT one», two', { language: 'sql', engine: 'oracle' })
    composition(view, 'compositionstart')
    expect(now(view)).toBe('¦, two')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('«SELECT one», two')
  })
  it('and what is picked over several lines of SQL is still put between brackets', () => {
    const view = opened('«a,\nb»', { language: 'sql', engine: 'oracle' })
    expect(says(view, 'insertText', { data: '(' })).toBe(false)
  })
  it('also in a text that is too long for a look', () => {
    const view = opened(`${'a '.repeat(60_000)}\n«one» three`)
    composition(view, 'compositionstart')
    expect(view.state.doc.toString().slice(-7)).toBe('\n three')
  })
  it('a first event without letters moves no cursor', () => {
    const view = opened('one\n«two\nthree\n»four')
    composition(view, 'compositionstart')
    view.contentDOM.querySelector('.cm-line:last-child')?.append('xyz')
    const moves = vi.spyOn(document.getSelection() as Selection, 'collapse')
    view.contentDOM.dispatchEvent(new InputEvent('input', { inputType: 'deleteContentBackward', bubbles: true, composed: true }))
    expect(moves).not.toHaveBeenCalled()
  })
  it('no line changes its look before the word is done', async () => {
    const rowsIn = (view: EditorView) => view.contentDOM.querySelectorAll('.cm-row').length
    const view = opened('| a | b |\n| - | -¦ |\n| c | d |')
    composition(view, 'compositionstart')
    view.dispatch({ changes: { from: view.state.selection.main.head, insert: 'v' }, userEvent: 'input.type.compose' })
    expect(rowsIn(view)).toBe(3) // it is no table with that
    composition(view, 'compositionend', 'v')
    await new Promise((ok) => { setTimeout(ok, 5) })
    expect(rowsIn(view)).toBe(0)
  })
})
