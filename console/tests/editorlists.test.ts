// What Enter, a tick, Ctrl+B and Ctrl+I do to a text. `¦` is the cursor, `«` and `»` what is picked.
import { describe, expect, it } from 'vitest'
import { editorNow as editor, linesShown, now, opened, pressIn, putIn, useEditors } from './hands'

useEditors()

describe('Enter', () => {
  it.each([
    ['goes on with a list', '- a¦', '- a\n- ¦'], ['with its own sign and space', '*   a¦', '*   a\n*   ¦'], ['with the next number', '1. a¦\n2. b', '1. a\n2. ¦\n2. b'],
    ['of another kind', '9) a¦', '9) a\n10) ¦'], ['as it was written', '01. a¦', '01. a\n02. ¦'], ['with a box, not ticked', '- [x] a¦', '- [x] a\n- [ ] ¦'],
    ['with a numbered box', '1. [ ] a¦', '1. [ ] a\n2. [ ] ¦'], ['with a quote', '> a¦', '> a\n> ¦'], ['with a quote in one', '> > a¦', '> > a\n> > ¦'], ['with one that has no space', '>a¦', '>a\n>¦'],
    ['with a list in a quote', '> - a¦', '> - a\n> - ¦'], ['with one further in', '- a\n  - b¦', '- a\n  - b\n  - ¦'], ['by a tab', '- a\n\t- b¦', '- a\n\t- b\n\t- ¦'], ['in a callout', '> [!NOTE]¦', '> [!NOTE]\n> ¦'],
    ['in the middle of a line', '- a¦b', '- a\n- ¦b'], ['with no space taken', '- a¦ b', '- a\n- ¦ b'], ['at the start of its words', '- ¦ab', '- \n- ¦ab'],
    ['where words are picked', '- a«bc»d', '- a\n- ¦d'], ['over more lines', '- a«b\n- c»d', '- a\n- ¦d'],
    ['is a line before the sign', '¦- a', '\n¦- a'], ['in the sign', '-¦ a', '-\n¦ a'], ['before the box', '- ¦[ ] a', '- \n¦[ ] a'], ['before the sign in a quote', '> ¦- a', '> \n> ¦- a'],
    ['is a line of words', 'a¦', 'a\n¦'], ['under a heading', '# a¦', '# a\n¦'], ['of an indented line', '  a¦', '  a\n¦'], ['in the words of an item', '- a\n  b¦', '- a\n  b\n¦'],
    ['after a rule', '* * *¦', '* * *\n¦'], ['after a sign alone', '-¦', '-\n¦'], ['after a year in a sentence', 'It was in\n2026. a¦', 'It was in\n2026. a\n¦'], ['after bold words', '**a** b¦', '**a** b\n¦'],
    ['in a row of a table', '| a |\n|---|\n| 1 |¦', '| a |\n|---|\n| 1 |\n¦'],
  ])('%s', (_what, before, after) => {
    const view = opened(before)
    expect(pressIn(view, 'Enter')).toBe(true)
    expect(now(view)).toBe(after)
    pressIn(view, 'Ctrl+Z')
    expect(view.state.doc.toString()).toBe(before.replace(/[¦«»]/g, ''))
  })
  it.each([
    ['a list', ['- a\n- ¦', '- a\n¦', '- a\n\n¦']], ['a checklist', ['- [ ] a\n- [ ] ¦', '- [ ] a\n¦']], ['a quote', ['> a\n> ¦', '> a\n¦']],
    ['a list in a list, a level at a time', ['1. a\n   - b\n   - ¦', '1. a\n   - b\n2. ¦', '1. a\n   - b\n¦']],
    ['a list in a checklist', ['- [x] a\n  - b\n  - ¦\n- [ ] c', '- [x] a\n  - b\n- [ ] ¦\n- [ ] c']],
    ['a list in a quote', ['> - a\n> - ¦', '> - a\n> ¦', '> - a\n¦']], ['a quote in a quote', ['> > a\n> > ¦', '> > a\n> ¦', '> > a\n¦']], ['a quote with no space', ['>a\n>¦', '>a\n¦']],
    ['one with a paragraph in it', ['- a\n\n  b\n  - c\n  - ¦', '- a\n\n  b\n  - c\n- ¦']],
  ])('ends %s on an empty line', (_what, [before = '', ...steps]) => {
    const view = opened(before)
    for (const after of steps) {
      pressIn(view, 'Enter')
      expect(now(view)).toBe(after)
    }
  })
  it.each([
    ['keeps the indent', '```py\nif a:\n    b¦\n```', '```py\nif a:\n    b\n    ¦\n```'], ['makes no list', '```\n- a¦\n```', '```\n- a\n¦\n```'], ['stays in the quote', '> ```\n>   a¦', '> ```\n>   a\n>   ¦'],
    ['after the fence', '```sql¦\n```', '```sql\n¦\n```'], ['of one in a list', '- ```sql¦', '- ```sql\n  ¦'], ['that is indented', '    a¦', '    a\n    ¦'], ['before the indent', '```\n  ¦  a\n```', '```\n  \n¦  a\n```'],
  ])('in code %s', (_what, before, after) => {
    const view = opened(before)
    pressIn(view, 'Enter')
    expect(now(view)).toBe(after)
  })
  it('with Shift is a new line and not a letter more, everywhere', () => {
    for (const before of ['- a¦', '> a¦', '1. [ ] a¦', '```\n  a¦\n```', 'a¦']) {
      const view = opened(before)
      expect(pressIn(view, 'Shift+Enter')).toBe(true)
      expect(now(view)).toBe(before.replace('¦', '\n¦'))
      editor()?.close()
    }
  })
  it('is a new line and not a letter more in SQL, in a read-only text nothing, and in one that is too long a new line', () => {
    const sql = opened('- a¦', { language: 'sql' })
    pressIn(sql, 'Enter')
    expect(now(sql)).toBe('- a\n¦')
    editor()?.close()
    const query = opened('- select «a»', { language: 'sql' })
    expect(['Ctrl+B', 'Ctrl+I', 'Ctrl+.'].map((key) => pressIn(query, key))).toEqual([false, false, false]) // Markdown's alone
    expect(now(query)).toBe('- select «a»')
    editor()?.close()
    const fixed = opened('- [ ] a¦', { readOnly: true })
    for (const key of ['Enter', 'Shift+Enter', 'Ctrl+B', 'Ctrl+I', 'Ctrl+.']) pressIn(fixed, key)
    expect(now(fixed)).toBe('- [ ] a¦')
    editor()?.close()
    const long = opened(`- ${'a '.repeat(60_000)}¦`)
    expect(editor()?.leftOut()).toMatch(/very long/)
    pressIn(long, 'Enter')
    expect(long.state.doc.lineAt(long.state.selection.main.head).text).toBe('')
  })
  it('keeps the line ends of its text', () => {
    const view = opened('- a\r\n- b¦\r\n')
    pressIn(view, 'Enter')
    expect(editor()?.text()).toBe('- a\r\n- b\r\n- \r\n')
  })
  it('that a word is being made with is the input method’s', async () => {
    const view = opened('- a¦')
    view.contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
    await putIn(view, 'b')
    for (const keys of ['Enter', 'Ctrl+B', 'Tab', 'Space']) expect(pressIn(view, keys)).toBe(false)
    expect(now(view)).toBe('- ab¦')
  })
})

describe('a tick', () => {
  it.each([
    ['is set', '- [ ] a¦ b', '- [x] a¦ b'], ['is taken off', '- [X] a¦', '- [ ] a¦'], ['in a quote, by a number, in a list', '> 1. - [ ] a¦', '> 1. - [x] a¦'], ['with the cursor in the box', '- [ ¦] a', '- [x¦] a'],
    ['sets all when one is open', '«- [x] a\nb\n- [ ] c»', '«- [x] a\nb\n- [x] c»'], ['and takes all off when none is', '«- [x] a\n  - [x] c»', '«- [ ] a\n  - [ ] c»'],
    ['leaves one that is done as it was written', '«- [X] a\n- [ ] c»', '«- [X] a\n- [x] c»'],
    ['is not of the line that what is picked ends before', '«- [ ] a\n»- [ ] b', '«- [x] a\n»- [ ] b'],
    ['changes nothing where there is no box', '- a¦', '- a¦'], ['nor in code', '```\n- [ ] a¦\n```', '```\n- [ ] a¦\n```'], ['nor in the middle of a line', 'a - [ ] b¦', 'a - [ ] b¦'],
  ])('%s', (_what, before, after) => {
    const view = opened(before)
    pressIn(view, 'Ctrl+.')
    expect(now(view)).toBe(after)
    if (before === after) return
    pressIn(view, 'Ctrl+Z')
    expect(now(view).replace(/[¦«»]/g, '')).toBe(before.replace(/[¦«»]/g, ''))
  })
  it('by a click changes that line alone, one step each, and leaves the cursor', () => {
    const view = opened('- [ ] a\n- [x] b\n1. [ ] c\n\nd¦')
    const boxes = () => [...view.contentDOM.querySelectorAll<HTMLInputElement>('.cm-tick')]
    expect(boxes().map((box) => [box.checked, box.getAttribute('aria-label'), box.tabIndex])).toEqual([[false, 'a', -1], [true, 'b', -1], [false, 'c', -1]])
    boxes()[0]?.click()
    boxes()[1]?.click()
    expect([now(view), boxes().map(({ checked }) => checked)]).toEqual(['- [x] a\n- [ ] b\n1. [ ] c\n\nd¦', [true, false, false]])
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('- [x] a\n- [x] b\n1. [ ] c\n\nd¦')
    pressIn(view, 'Ctrl+Z')
    expect(now(view)).toBe('- [ ] a\n- [x] b\n1. [ ] c\n\nd¦')
  })
  it('can’t be set in a text that is read-only, also in one that comes to be', () => {
    const view = opened('- [ ] a\n\nb¦')
    const box = () => view.contentDOM.querySelector<HTMLInputElement>('.cm-tick')
    editor()?.fix(true)
    expect(box()?.disabled).toBe(true)
    box()?.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true }))
    expect(now(view)).toBe('- [ ] a\n\nb¦')
    editor()?.fix(false)
    expect(box()?.disabled).toBe(false)
  })
})

describe('Ctrl+B', () => {
  it.each([
    ['makes the picked words bold', 'a «b c» d', 'a **«b c»** d'], ['not the space around them', 'a« b c »d', 'a **«b c»** d'], ['each line’s', '- «a\n\n## b»c', '- **«a**\n\n## **b»**c'],
    ['takes in what is bold in it', '«a **b** c»', '**«a b c»**'], ['and what goes on after it', '«a **b» c**', '**«a b» c**'], ['a word that is in part', '**ab**«cd»', '**ab«cd»**'],
    ['with the word that the cursor is in', 'a b¦c d', 'a **b¦c** d'], ['with nothing: for what is typed next', 'a ¦', 'a **¦**'], ['at the end of a word too', 'ab¦', 'ab**¦**'],
    ['around a word of code', 'a `b«c»` d', 'a **`b«c»`** d'], ['around a [[link]]', 'a [[b «c»]] d', 'a **[[b «c»]]** d'], ['in the words of a link', '[a «b»](http://c) d', '[a **«b»**](http://c) d'], ['around the address of one', '[a](http://«b»)', '**[a](http://«b»)**'],
    ['with what is in italics', '«a *b» c* d', '**«a *b» c*** d'], ['each cell of a row', '| «a | b» |\n|---|---|', '| **«a** | **b»** |\n|---|---|'],
  ])('%s', (_what, before, after) => {
    const view = opened(before)
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe(after)
    pressIn(view, 'Ctrl+Z')
    expect(view.state.doc.toString()).toBe(before.replace(/[¦«»]/g, ''))
  })
  it.each([
    ['takes it off again', 'a **«b c»** d', 'a «b c» d'], ['with its signs picked', 'a «**b c**» d', 'a «b c» d'], ['the other way it is written', '__«a»__', '«a»'], ['of the word that the cursor is in', '**a b¦c**', '**a** b¦c'],
    ['of the words that are picked', '**a «b» c**', '**a** «b» **c**'], ['of all lines', '«**a**\n- **b**»', '«a\n- b»'], ['with nothing between', 'a **¦**', 'a ¦'], ['of what is bold and in italics', '***«a»***', '*«a»*'],
    ['of a link in it, whole', '**a [b «c»](http://d) e**', '**a** [b «c»](http://d) **e**'],
  ])('%s', (_what, before, after) => {
    const view = opened(before)
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe(after)
  })
  it('ends what is bold when the cursor stands at its end, and changes no letter then', () => {
    const view = opened('a ¦')
    pressIn(view, 'Ctrl+B')
    view.dispatch({ changes: { from: 4, insert: 'bc' }, selection: { anchor: 6 } })
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe('a **bc**¦')
  })
  it('writes nothing in code, nor where only space is picked', () => {
    for (const text of ['```\na «b» c\n```', '    a¦b', 'a« »b', '| a |\n|«---»|\n']) {
      const view = opened(text)
      pressIn(view, 'Ctrl+B')
      expect(now(view)).toBe(text)
      editor()?.close()
    }
  })
})
it.each([
  ['a «b» c', 'a *«b»* c'], ['a *«b»* c', 'a «b» c'], ['_«b»_', '«b»'], ['**«b»**', '***«b»***'], ['***«b»***', '**«b»**'], ['a ¦', 'a *¦*'], ['a *¦*', 'a ¦'], ['*a¦*', '*a*¦'], ['**a b**« c»', '**a b** *«c»*'], ['*a **«b»** c*', '*a* **«b»** *c*'],
])('Ctrl+I in %s makes it %s', (before, after) => {
  const view = opened(before)
  pressIn(view, 'Ctrl+I')
  expect(now(view)).toBe(after)
})
it('what Ctrl+B and Ctrl+I write shows as they mean it', () => {
  const view = opened('- one «two» three\n¦')
  view.dispatch({ selection: { anchor: 6, head: 9 } })
  pressIn(view, 'Ctrl+B')
  pressIn(view, 'Ctrl+I')
  view.dispatch({ selection: { anchor: view.state.doc.length } })
  expect([view.state.doc.toString(), linesShown(view)[0]]).toEqual(['- one ***two*** three\n', '- one two three'])
})
describe('Ctrl+B and Ctrl+I pressed twice', () => {
  it.each(['one «two.»Three', 'a«(b)»c', '“«a»”b', 'các«“từ”»này', '中文«中文。»中文', '**ab**«cd»', '«a **b» c**', '**a «b» c**', '***«a»***', 'a ¦', 'a **b¦**', 'a b¦c d', '- «a.»b\n- c.\n\n| «d» | e |'])('leave %s as it was', (before) => {
    for (const keys of ['Ctrl+B', 'Ctrl+I']) {
      const view = opened(before)
      for (let i = 0; i < 3; i += 1) {
        pressIn(view, keys)
        pressIn(view, keys)
        expect(now(view)).toBe(now(opened(before)))
      }
      editor()?.close()
    }
  })
  it('do so later too, where Markdown takes no sign, and with both keys', () => {
    const view = opened('one «two.»Three')
    const again = (from: number, to: number, keys: string) => {
      view.dispatch({ selection: { anchor: 0 } })
      view.dispatch({ selection: { anchor: from, head: to } })
      pressIn(view, keys)
      return now(view)
    }
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe('one **«two.»**Three')
    expect(again(6, 10, 'Ctrl+I')).toBe('one ***«two.»***Three')
    expect(again(7, 11, 'Ctrl+B')).toBe('one *«two.»*Three')
    expect(again(5, 9, 'Ctrl+I')).toBe('one «two.»Three')
    expect(again(4, 8, 'Ctrl+B')).toBe('one **«two.»**Three')
    expect(again(4, 12, 'Ctrl+B')).toBe('one «two.»Three') // with its signs picked
  })
  it.each([['2 \\*«3»\\* 4', '2 \\**«3»*\\* 4'], ['2 \\*«3»* 4', '2 \\**«3»** 4']])('leave a sign that is a letter: %s', (before, after) => {
    const view = opened(before)
    pressIn(view, 'Ctrl+I')
    expect(now(view)).toBe(after)
  })
  it('mark other words when others are picked in between', () => {
    const view = opened('one «two» three')
    pressIn(view, 'Ctrl+B')
    view.dispatch({ selection: { anchor: view.state.doc.length - 'three'.length, head: view.state.doc.length } })
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe('one **two** **«three»**')
  })
  it('take back nothing of a text that has changed since', () => {
    const view = opened('one «two» three')
    pressIn(view, 'Ctrl+B')
    view.dispatch({ changes: { from: view.state.doc.length, insert: ' four' } })
    pressIn(view, 'Ctrl+B')
    expect(now(view)).toBe('one «two» three four')
  })
  it('leave any words as they were, at once and later', () => {
    let seed = 58
    const any = <T>(...all: T[]): T => { seed = (seed * 1103515245 + 12345) % 2147483648; return all[Math.floor(seed / 2147483648 * all.length)] as T }
    const view = opened('')
    for (let i = 0; i < 400; i += 1) {
      const words = Array.from({ length: any(3, 6, 9, 12) }, () => any('a', 'b', 'c ', ' ', '(', ')', '.', '“', '”', ',', '中文', 'từ', '1', '-', '!', '\n'))
      const [text, anchor, head] = [words.join(''), any(0, 1, 2, 3, 4), any(2, 3, 5, 6, 8)]
      const [from, to] = [anchor, head].map((at) => Math.min(at, text.length)) as [number, number]
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: text }, selection: { anchor: from, head: to } })
      const keys = any('Ctrl+B', 'Ctrl+I')
      pressIn(view, keys)
      const [once, { main }] = [view.state.doc.toString(), view.state.selection]
      pressIn(view, keys)
      expect([view.state.doc.toString(), view.state.selection.main.anchor, view.state.selection.main.head], once).toEqual([text, from, to])
      if (from === to) continue
      pressIn(view, keys)
      view.dispatch({ selection: { anchor: 0 } })
      view.dispatch({ selection: { anchor: main.anchor, head: main.head } })
      pressIn(view, keys)
      expect(view.state.doc.toString(), `${JSON.stringify(text)} ${from}-${to} ${keys}: ${JSON.stringify(once)}`).toBe(text)
    }
  })
})
