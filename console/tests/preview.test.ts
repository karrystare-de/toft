// The live preview (`preview.ts`): what a text shows while the cursor is elsewhere, and that it is a
// look alone, whatever is pressed, clicked or picked.
import { EditorSelection } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import { cellsOf } from '../src/editor/tables'
import { linesShown, pressIn, putIn, typeIn } from './hands'

let editor: Editor | undefined
let typed = 0
let untaken: boolean[] = []
function opened(text: string, readOnly = false): EditorView {
  typed = 0
  untaken = []
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 }, untaken: (is) => { untaken.push(is) }, follow: () => undefined })
  return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
beforeEach(() => { vi.spyOn(document, 'hasFocus').mockReturnValue(true) })
afterEach(async () => {
  editor?.close()
  await new Promise((ok) => { setTimeout(ok, 15) }) // the editor looks a moment later whether it has the focus
  document.body.replaceChildren()
})
const at = (view: EditorView, no: number, letter = 0) => { view.dispatch({ selection: { anchor: view.state.doc.line(no).from + letter } }) }

const SHOWN: [what: string, text: string, shown: string][] = [
  ['a heading', '## Two ##', 'Two'], ['a heading with spaces', '#   One', 'One'], ['a line under a heading', 'Title\n=====', 'Title\n====='],
  ['bold, italic and struck', 'a **b** _c_ ~~d~~ ***e***', 'a b c d e'], ['code', 'a `b*c*` ``d`e``', 'a b*c* d`e'],
  ['a link', 'see [the *page*](https://example.com "why") now', 'see the page now'], ['an address', '<https://example.com>', 'https://example.com'],
  ['words in brackets', 'a [note] and [one][two]', 'a [note] and [one][two]'], ['an escaped sign', '\\*no\\* 1\\. x\\y', '*no* 1. x\\y'],
  ['a [[link]]', 'a [[One two]] b', 'a One two b'], ['one with its own words', '[[One#x|the words]]', 'the words'], ['one with a sign for them alone', '[[One|]]', 'One|'],
  ['a file', '![[a.png]]', 'a.png'], ['a quote', '> a\n> > b', 'a\nb'], ['a list', '- a\n* b\n+ c\n1) d', '- a\n* b\n+ c\n1) d'],
  ['HTML', '<b>a</b> &amp;', '<b>a</b> &amp;'], ['signs that mean nothing', '2 * 3 * 4 _ a_b_c #x', '2 * 3 * 4 _ a_b_c #x'],
  ['a block of code', '```sql\n# **a**\n- [x](y)\n```', 'sql\n# **a**\n- [x](y)\n'],
  ['code that is not closed yet', '```\na `b', '\na `b'], ['a callout', '> [!NOTE]\n> **a**', 'Note\na'], ['one in small letters', '> [!tip] \n> a', 'Tip \na'], ['one that nobody knows', '> [!a]\n> [!NOTE] b', '[!a]\n[!NOTE] b'], ['nor a word that every object has', '> [!constructor]\n> a', '[!constructor]\na'],
  ['a checklist', '- [ ] a **b**\n- [x] c\n1. [ ] d\n- [ ]', ' a b\n c\n1.  d\n- [ ]'],
]
it.each(SHOWN)('%s shows as it means, and its signs in the line of the cursor', (_what, text, shown) => {
  const view = opened(`${text}\n\nlast`)
  expect(linesShown(view).join('\n')).toBe(`${shown}\n\nlast`) // nobody is in the text
  view.focus()
  const all = text.split('\n')
  all.forEach((line, no) => {
    at(view, no + 1)
    const want = shown.split('\n').map((one, other) => (other === no ? line : one))
    expect(linesShown(view).slice(0, all.length), `the cursor in line ${no + 1}`).toEqual(want)
  })
  view.contentDOM.blur()
  expect(linesShown(view).join('\n')).toBe(`${shown}\n\nlast`)
  expect([editor?.text(), typed]).toEqual([`${text}\n\nlast`, 0])
})

it('shows the signs of every line that is picked, also of several cursors', () => {
  const view = opened('**a**\n**b**\n**c**\n**d**')
  view.focus()
  view.dispatch({ selection: { anchor: 8, head: 14 } })
  expect(linesShown(view)).toEqual(['a', '**b**', '**c**', 'd'])
  pressIn(view, 'Ctrl+A')
  expect(linesShown(view)).toEqual(['**a**', '**b**', '**c**', '**d**'])
  view.dispatch({ selection: EditorSelection.single(20) })
  expect(linesShown(view)).toEqual(['a', 'b', 'c', '**d**'])
})

it('changes no line while a button of the mouse is down', async () => {
  const view = opened('**a**\n**b**')
  view.focus()
  view.contentDOM.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, button: 0, detail: 1 }))
  at(view, 2)
  expect(linesShown(view)).toEqual(['**a**', 'b'])
  document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true }))
  await vi.waitFor(() => { expect(linesShown(view)).toEqual(['a', '**b**']) })
})

it('goes on showing the line when another window comes to the front, or its own find', async () => {
  const view = opened('**a**\nb')
  view.focus()
  vi.mocked(document.hasFocus).mockReturnValue(false)
  view.contentDOM.dispatchEvent(new FocusEvent('focusout', { bubbles: true }))
  expect(linesShown(view)).toEqual(['**a**', 'b'])
  vi.mocked(document.hasFocus).mockReturnValue(true)
  pressIn(view, 'Ctrl+F')
  await vi.waitFor(() => { expect(view.dom.querySelector('.cm-search')).not.toBeNull() })
  expect(linesShown(view)).toEqual(['**a**', 'b'])
})

it('asks no other computer for a picture, makes nothing of HTML, and says so in its place', () => {
  const view = opened('![a chart](https://example.com/x.png) ![](http://y.z/a)\n<img src="https://example.com/z.png"><script>x</script>\n[a](javascript:x)\nlast')
  view.focus()
  at(view, 4)
  expect(view.dom.querySelectorAll('img:not(.cm-widgetBuffer), script, a, iframe')).toHaveLength(0)
  expect([...view.contentDOM.querySelectorAll('.cm-elsewhere')].map((one) => one.textContent)).toEqual([
    'a chart (a picture at another address: toft does not load it)', 'A picture (a picture at another address: toft does not load it)',
  ])
  at(view, 1)
  expect(linesShown(view)[0]).toBe('![a chart](https://example.com/x.png) ![](http://y.z/a)')
})

describe('a table', () => {
  const TABLE = '| a | b\\|c |\n|:--|--:|\n| **1** | [[x]] |\n| 2 |'
  const rows = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-row')].map((row) => [...row.querySelectorAll('.cm-cell')].map((cell) => cell.textContent))
  it('is its own lines, laid out as rows and cells', () => {
    const view = opened(`${TABLE}\n\nlast`)
    expect(rows(view)).toEqual([['| a ', '| b|c |'], ['|:--', '|--:|'], ['| 1 ', '| x |'], ['| 2 |']])
    expect([...view.contentDOM.querySelectorAll('.cm-row')].map(({ className }) => className.replace(/cm-(line|row|activeLine)\s?/g, '').trim())).toEqual(['is-head', 'is-rule', '', 'is-last'])
    expect(view.contentDOM.querySelectorAll('.cm-cell.is-right')).toHaveLength(3)
    view.focus()
    at(view, 3)
    expect(rows(view)[2]).toEqual(['| **1** ', '| [[x]] |'])
  })
  it.each([['no outer signs', 'a | b\n--|--\n1 | 2', [['a ', '| b'], ['--', '|--'], ['1 ', '| 2']]], ['one in a quote', '> | a |\n> |---|\n> | 1 |', [['| a |'], ['|---|'], ['| 1 |']]]])('%s: too', (_what, text, want) => {
    expect(rows(opened(`${text}\n\nlast`))).toEqual(want)
  })
  it('has the same columns whatever part of it is in sight', () => {
    const long = 'a long cell of the last row, wider than all'
    const view = opened(`| a |\n|---|\n${'| 1 |\n'.repeat(1500)}| ${long} |\n`)
    expect(view.contentDOM.textContent).not.toContain(long)
    expect((view.contentDOM.querySelector('.cm-cell') as HTMLElement).style.width).toBe(`${long.length + 3}ch`)
  })
  it.each([
    ['| a | b |', 0, ['a', 'b']], ['a|b', 0, ['a', 'b']], ['|a||b', 0, ['a', '', 'b']], ['  | a | b |  ', 0, ['a', 'b']], ['| a \\| b | `c|d` |', 0, ['a \\| b', '`c', 'd`']],
    ['> | a |', 2, ['a']], ['|', 0, ['']], ['', 0, ['']], ['| |', 0, ['']], ['a \\\\| b', 0, ['a \\\\', 'b']],
  ])('%j has the cells %j', (line, after, want) => {
    const cells = cellsOf(line, after)
    expect(cells.map(({ text }) => text)).toEqual(want)
    for (const { from, to, text } of cells) expect(line.slice(from, to).trim()).toBe(text)
  })
})

/** Texts as other programs and older notes have them. */
const ODD: Record<string, string> = {
  'line ends of Windows': '# a\r\n\r\n- **b**\r\n  - c\r\n| a |\r\n|---|\r\n| 1 |\r\n', 'line ends of all kinds': '**a**\r\nb\n> c\rd\r\n',
  tabs: '\t- a\n-\tb\n\t\tc\n|\ta\t|\tb\t|\n|---|---|\n', 'front matter': '---\ntitle: a\ntags: [b, c]\n---\n\n# d\n', 'HTML blocks': '<details>\n<summary>**a**</summary>\n\nb\n</details>\n<!-- c\n\nd -->\n',
  'other lists': '* a\n+ b\n1) c\n   10. d\n- [X] e\n- [ ]\n-\n', 'a table with no outer signs': 'a|b\n-|-\n1|2|3\n4\ntext\n', 'signs that are not closed': '**a *b `c [d](e ~~f\n```\n# g\n',
  'links over two lines': '[a\nb](\nhttp://c "d\ne") ![f\ng](http://h)\n**i\nj**\n', 'signs alone': '#\n##\n>\n- \n****\n``\n[]()\n![]()\n[[]]\n|\n|-|\n***\n',
  'letters of two units': '**🙂** _👩‍👩‍👧_ `é` [[עברית]] | 🙂 |\n', 'hidden letters': 'a\u200b**b\u0000**\u202e _c_\ufeff\n', 'a quote in a list in a quote': '> - > **a**\n>   > | b |\n>   > |---|\n>   > | 1 |\n',
}
it.each(Object.entries(ODD))('%s: shown somehow, and changed in nothing by a walk through it', (_what, text) => {
  const errors = vi.spyOn(console, 'error')
  const view = opened(text)
  view.focus()
  for (let to = 0; to <= view.state.doc.length; to += 1) view.dispatch({ selection: { anchor: to } })
  for (const key of ['Ctrl+A', 'ArrowDown', 'ArrowUp', 'End', 'Home', 'ArrowRight', 'Shift+ArrowDown', 'Escape']) pressIn(view, key)
  view.contentDOM.blur()
  expect([editor?.text(), typed, errors.mock.calls]).toEqual([text, 0, []])
})

it('takes each letter where it was typed, in a line whose signs just came back', async () => {
  const view = opened('# One\n\nSome **bold** words\n\n| a | b |\n|---|---|\n| 1 | 2 |')
  view.focus()
  for (const [no, letter, word] of [[1, 5, ' đầu'], [3, 11, 'er'], [7, 3, ' người'], [2, 0, 'new']] as const) {
    at(view, no, letter)
    const want = view.state.doc.toString()
    const { from } = view.state.doc.line(no)
    await putIn(view, word)
    expect(view.state.doc.toString()).toBe(want.slice(0, from + letter) + word + want.slice(from + letter))
  }
  await typeIn(view, ' and **more**')
  expect(view.state.doc.line(2).text).toBe('new and **more**')
})

it('knows what the page shows of a line whose signs are out of sight, when an exception comes', async () => {
  vi.spyOn(console, 'error').mockImplementation(() => undefined)
  const view = opened('one **two** [[three|x]] ![a](http://b.c)\nlast')
  view.focus()
  at(view, 2, 4)
  await putIn(view, 's')
  window.dispatchEvent(new ErrorEvent('error', { message: 'of something else' }))
  await new Promise((ok) => { setTimeout(ok, 400) })
  expect(untaken).toEqual([])
})
