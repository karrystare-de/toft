// The blocks of code in a text (`code.ts`): their colours, which are loaded when one is there, and the
// copy of one, letter for letter. And what the browser's spelling has to do with, and what not.
import type { EditorView } from '@codemirror/view'
import { tags } from '@lezer/highlight'
import { describe, expect, it, vi } from 'vitest'
import { signs } from '../src/editor/look'
import { opened, pressIn, useEditors } from './hands'

useEditors()
/** The words of the block that have a colour of their own: of SQL, or another colour than the rest of it. */
const coloured = (view: EditorView) => [...view.contentDOM.querySelectorAll<HTMLElement>('.cm-code:not(.is-first) span[class]')]
  .filter((one) => one.className.startsWith('sql-') || [...one.classList].some((name) => COLOURS.has(name))).map((one) => one.textContent)
/** The classes that the editor gives a colour. */
const COLOURS = new Set([tags.keyword, tags.string, tags.number, tags.atom, tags.comment, tags.propertyName, tags.definition(tags.variableName), tags.meta].flatMap((tag) => signs.style([tag])?.split(' ') ?? []))

describe('a block of code has the colours of its language', () => {
  it.each([
    ['python', 'def f(x):  # why\n    return "a" + 1', ['def', 'f', '# why', 'return', '"a"', '1']], ['json', '{"a": 1, "b": true}', ['"a"', '1', '"b"', 'true']], ['js', 'f({ a: "b" }).c = `d${e}`', ['a', '"b"', 'c']], ['yaml', '# b\na: "c"\nd: true', ['# b', 'a', '"c"', 'true']],
    ['toml', '[a]\nb = "c"', ['"c"']], ['sh', 'if true; then echo "a"; fi # b', ['if', 'then', '"a"', 'fi', '# b']], ['powershell', 'if ($a) { "b" } # c', ['if', '"b"', '# c']], ['ts', 'const a: string = null', ['const', 'null']],
    ['SQL', "select 'a' from b -- c", ['select', "'a'", 'from', '-- c']], ['oracle', 'select q\'[a\'b]\' from c where d = :e', ['select', "q'[a'b]'", 'from', 'where', ':e']],
  ])('%s', async (language, code, want) => {
    const view = opened(`\`\`\`${language}\n${code}\n\`\`\`\n\nlast¦`)
    const warned = vi.spyOn(console, 'warn')
    await vi.waitFor(() => { expect(coloured(view)).toEqual(expect.arrayContaining(want)) }, 5000)
    expect(view.state.doc.toString()).toContain(code)
    expect(warned).not.toHaveBeenCalled()
  })
  it('and none for one that is not known, or that has no name', async () => {
    for (const language of ['', 'cobol', 'constructor', 'mermaid']) {
      const view = opened(`\`\`\`${language}\nselect "a" 1\n\`\`\`\n\n¦`)
      await new Promise((ok) => { setTimeout(ok, 30) })
      expect([language, coloured(view)]).toEqual([language, []])
    }
  })
  it('in a quote too, where a comment goes on over its signs', () => {
    const view = opened('> ```sql\n> select /* a\n> b */ 1\n> ```\n\n¦')
    expect([...view.contentDOM.querySelectorAll('.sql-comment')].map((one) => one.textContent)).toEqual(['/* a', 'b */'])
  })
})

describe('the copy of a block', () => {
  const copied = (text: string, press = (view: EditorView) => { (view.contentDOM.querySelector('.cm-copy') as HTMLElement).click() }): (string | null)[] => {
    const copies: (string | null)[] = []
    press(opened(text, { copies: (code) => copies.push(code) }))
    return copies
  }
  it.each([
    ['is what is between its fences', '```sql\nselect 1\n\n  from a  \n```\n¦', 'select 1\n\n  from a  '], ['with its line ends', '```\r\na\r\nb\r\n```\r\n¦', 'a\r\nb'], ['of one that is not closed', '```\na\n- b¦', 'a\n- b'], ['of an empty one', '```\n```\n¦', ''],
    ['with no sign of a quote', '> ```\n> a\n>   b\n> ```\n¦', 'a\n  b'], ['nor the indent of its list', '- ```\n  a\n    b\n  ```\n¦', 'a\n  b'], ['with what looks like Markdown', '~~~\n**a** ``` \\* \u00a0\n~~~\n¦', '**a** ``` \\* \u00a0'],
  ])('%s', (_what, text, want) => { expect(copied(text)).toEqual([want]) })
  it('by the key is of the block the cursor is in, and says so when it is in none', () => {
    const key = (view: EditorView) => { expect(pressIn(view, 'Ctrl+Shift+H')).toBe(true) }
    expect(copied('```\na\n```\n```\nb¦\n```', key)).toEqual(['b'])
    expect(copied('```\na\n```\n\n¦', key)).toEqual([null])
  })
  it('leaves the cursor and the focus where they are, and is there in a read-only text', () => {
    const view = opened('```\na\n```\n\nb¦', { copies: () => undefined, readOnly: true })
    const button = view.contentDOM.querySelector('.cm-copy') as HTMLButtonElement
    const press = new MouseEvent('mousedown', { bubbles: true, cancelable: true })
    button.dispatchEvent(press)
    button.click()
    expect([press.defaultPrevented, view.state.selection.main.head, view.hasFocus, button.tabIndex, button.getAttribute('aria-label')]).toEqual([true, 12, true, -1, 'Copy the code'])
  })
})

it('the browser looks for misspelt words in what is written, and not in code, an address or a link', () => {
  const view = opened('a `b` https://c.d [e](http://f.g) [[h]]\n\n```\ni\n```\n¦', { spells: true })
  expect(view.contentDOM.getAttribute('spellcheck')).toBe('true')
  view.dispatch({ selection: { anchor: view.state.doc.length } })
  const without = (selector: string) => [...view.contentDOM.querySelectorAll(selector)].map((one) => one.closest('[spellcheck]')?.getAttribute('spellcheck'))
  for (const one of ['.cm-code-word', '.cm-url', '.cm-code']) expect([one, new Set(without(one))]).toEqual([one, new Set(['false'])])
  const linked = opened('[[h]]\n¦', { follow: () => undefined, spells: true })
  expect(linked.contentDOM.querySelector('.cm-mention')?.getAttribute('spellcheck')).toBe('false')
})
it('and looks for none in SQL, nor in a text that its page does not ask that for', () => {
  for (const language of ['sql', 'markdown'] as const) expect([language, opened('select 1¦', { language }).contentDOM.getAttribute('spellcheck')]).toEqual([language, 'false'])
})
