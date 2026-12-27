// A text as it is read on paper (`editor/reading.ts`): all of it, in the elements that its Markdown
// means, and nothing in it that acts.
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, describe, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import type { Pictures } from '../src/editor/reading'
import './selection'

let editor: Editor | undefined
let notes: string[] = [] // what the paper says of itself
const NONE: Pictures = { shows: () => null, draws: () => null }
function read(text: string, by: Partial<Pictures> = {}, readOnly = false): HTMLElement {
  editor?.close()
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text', readOnly, typed: () => undefined, untaken: () => undefined, follow: () => undefined })
  const paper = document.createElement('article')
  const its = editor.reading({ ...NONE, ...by })
  notes = its.notes
  paper.append(its.text)
  expect(editor.text()).toBe(text)
  return paper
}
/** What a text is read as, in the page's own words. */
const html = (text: string, by: Partial<Pictures> = {}) => {
  const paper = read(text, by)
  // eslint-disable-next-line no-restricted-properties -- read, never written
  return paper.innerHTML
}
const leaves = (node: Node): string[] => (node.childNodes.length ? [...node.childNodes].flatMap(leaves) : [node.textContent ?? ''])
afterEach(() => { editor?.close(); document.body.replaceChildren() })

describe('a text on paper', () => {
  it.each([
    ['headings, of both kinds', '# One\n\n### Two ###\n\nThree\n===\n', '<h1>One</h1><h3>Two</h3><h1>Three</h1>'],
    ['paragraphs, with the lines as they were typed', 'one\ntwo  \nthree\\\nfour\n\nfive', '<p>one<br>two<br>three<br>four</p><p>five</p>'],
    ['bold, italics, struck, and code', '**a *b*** ~~c~~ `d * e` ``f`g``', '<p><strong>a <em>b</em></strong> <del>c</del> <code>d * e</code> <code>f`g</code></p>'],
    ['a sign that is escaped', '\\*no\\* a\\_b 1 < 2 &amp; <b>x</b>', '<p>*no* a_b 1 &lt; 2 &amp;amp; &lt;b&gt;x&lt;/b&gt;</p>'],
    ['a line across', 'a\n\n---\n\nb', '<p>a</p><hr><p>b</p>'],
    ['a list in a list, with its numbers as they were typed', '3. a\n3. b\n   - c\n   - d\n     e\n', '<ol><li value="3">a</li><li value="3">b<ul><li>c</li><li>d<br>e</li></ul></li></ol>'],
    ['a list with room between its lines', '- a\n\n  b\n\n- c\n', '<ul><li><p>a</p><p>b</p></li><li><p>c</p></li></ul>'],
    ['a checklist', '- [ ] a **b**\n- [x] c\n', '<ul><li class="is-task"><span class="todo-box">☐</span> a <strong>b</strong></li><li class="is-task"><span class="todo-box">☑</span> c</li></ul>'],
    ['a quote, and a box', '> a\n> b\n>\n> - c\n\n> [!WARNING]\n> Mind *this*\n', '<blockquote><p>a<br>b</p><ul><li>c</li></ul></blockquote><blockquote class="callout"><b>Warning</b><p>Mind <em>this</em></p></blockquote>'],
    ['code, letter for letter', '```python\ndef a():\n\treturn "**b**"  \n\n\n  # [[c]]\n```\n', '<pre><code>def a():\n\treturn "**b**"  \n\n\n  # [[c]]</code></pre>'],
    ['code that nothing closes, and by its room', '    a\n     b\n\n~~~\nc\n', '<pre><code>a\n b</code></pre><pre><code>c</code></pre>'],
    ['code in a quote', '> ```\n> a\n>  b\n> ```\n', '<blockquote><pre><code>a\n b</code></pre></blockquote>'],
    ['what is said to nobody', 'a\n\n<!-- a hint\nof two lines -->\n\nb <!-- c -->d', '<p>a</p><p>b d</p>'],
    ['HTML as it was typed, and a line break', '<div onclick="x()">\n**a**\n</div>\n\na<br/>b', '<p class="as-typed">&lt;div onclick="x()"&gt;\n**a**\n&lt;/div&gt;</p><p>a<br>b</p>'],
    ['a letter that hides', 'a\u202eb\u200b', '<p>a⟨202E⟩b⟨200B⟩</p>'],
    ['nothing', '', ''],
  ])('has %s', (_what, text, wanted) => {
    expect(html(text)).toBe(wanted)
    expect(html(text.replaceAll('\n', '\r\n'))).toBe(wanted)
  })

  it('has a table, each column on its side, as wide as its widest row', () => {
    const text = 'x\n\n| A | **B** | C |\n|:--|--:|:-:|\n| 1 \\| 2 | `3` |\n| | [[n\\|m]] | 5 | 6 |\n'
    expect(html(text)).toBe('<p>x</p><table><thead><tr><th>A</th><th class="is-right"><strong>B</strong></th><th class="is-center">C</th><th></th></tr></thead><tbody>'
      + '<tr><td>1 | 2</td><td class="is-right"><code>3</code></td><td class="is-center"></td><td></td></tr>'
      + '<tr><td></td><td class="is-right"><span class="names">m</span></td><td class="is-center">5</td><td>6</td></tr></tbody></table>')
  })
  it('has the words of a link, and the address of one that leads out', () => {
    expect(html('[[Kafka naming]] [[Kafka|what *we* agreed]] **[[query:orders]]** [[a \\[b\\]]] `[[c]]`')).toBe(
      '<p><span class="names">Kafka naming</span> <span class="names">what *we* agreed</span> <strong><span class="names">query:orders</span></strong> <span class="names">a [b]</span> <code>[[c]]</code></p>')
    expect(html('[the *docs*](https://x.example/a "t") <https://y.example> https://z.example/b')).toBe(
      '<p><a href="https://x.example/a">the <em>docs</em></a> <span class="address">(https://x.example/a)</span> <a href="https://y.example/">https://y.example</a> <a href="https://z.example/b">https://z.example/b</a></p>')
    expect(html('[words] [a][b] [ ] x')).toBe('<p>[words] [a][b] [ ] x</p>')
  })
  it('leads nowhere but to the web and to mail', () => {
    for (const to of ['javascript:alert(1)', 'data:text/html,x', '/l/acme/runs', 'file:///C:/x', 'vbscript:x', '//evil.example']) {
      const paper = read(`[a](${to}) <${to}>`)
      expect([...paper.querySelectorAll('a')], to).toEqual([])
      expect(paper.textContent, to).toContain(`a (${to})`)
    }
    expect(read('[m](mailto:dba@acme.example)').querySelector('a')?.getAttribute('href')).toBe('mailto:dba@acme.example')
  })
  it('asks no other computer for a picture, and says where it is', () => {
    const paper = read('![A *plan*](https://x.example/p.png) ![](https://x.example/q.png)')
    expect(paper.querySelectorAll('img, iframe, script, link, style')).toHaveLength(0)
    expect(paper.textContent).toBe('A *plan* (a picture at https://x.example/p.png) A picture (a picture at https://x.example/q.png)')
  })
  it('has what its page draws in place of what the text shows', () => {
    const asked: string[] = []
    const drawn = (what: string) => (text: string) => { asked.push(`${what} ${text}`); return Object.assign(document.createElement('i'), { textContent: what }) }
    const text = '![[a.png]]\n\n- ![[preset:nightly]]\n\n```mermaid\nflowchart LR\n  a --> b\n```\n\n```sql\nSELECT 1\n```\n'
    expect(html(text, { shows: drawn('shows'), draws: drawn('draws') })).toBe('<p><i>shows</i></p><ul><li><i>shows</i></li></ul><i>draws</i><pre><code>SELECT 1</code></pre>')
    expect(asked).toEqual(['shows ![[a.png]]', 'shows ![[preset:nightly]]', 'draws flowchart LR\n  a --> b'])
    // and the words of it where the page has nothing for it
    expect(html(text)).toBe('<p><span class="names">a.png</span></p><ul><li><span class="names">preset:nightly</span></li></ul><pre><code>flowchart LR\n  a --&gt; b</code></pre><pre><code>SELECT 1</code></pre>')
  })
  it('is all of it, however long, and also what is read-only', () => {
    const words = Array.from({ length: 4000 }, (_, at) => `word${at}`)
    const text = words.map((word, at) => (at % 40 ? word : `\n## ${word}\n`)).join('\n')
    for (const readOnly of [false, true]) {
      const paper = read(text, {}, readOnly)
      expect(paper.querySelectorAll('h2')).toHaveLength(100)
      expect(paper.textContent?.match(/word\d+/g)).toEqual(words)
    }
  })
  it('is as it was typed when one of its paragraphs is too long to be read as Markdown', () => {
    const text = `# A\n${'x *y* '.repeat(20_000)}\n`
    expect(html(text)).toBe(`<p class="as-typed">${text}</p>`)
    expect(notes).toEqual(['The text is as it was typed: one of its paragraphs or tables is very long.'])
    read(`| a | b |\n|---|---|\n${'| a long enough row | of a long table |\n'.repeat(5000)}`)
    expect(notes).toHaveLength(1)
    read('# A\n\nshort\n')
    expect(notes).toEqual([])
  })
  it.each([
    ['quotes', `${'>'.repeat(5000)} deep`], ['more quotes', `${'>'.repeat(20_000)} deep`], ['points', `${'- '.repeat(5000)}deep`],
    ['signs', `${'**a '.repeat(2000)}deep${' b**'.repeat(2000)}`], ['brackets', `${'['.repeat(5000)}deep${']'.repeat(5000)}`],
  ])('is as it was typed when its %s stand thousands deep in each other, and says so', (_, text) => {
    const asked: string[] = []
    const paper = read(`![[a.png]]\n\n${text}\n`, { shows: (link) => { asked.push(link); return null } })
    expect(paper.textContent?.replace(/\s/g, '')).toContain(text.replace(/\s/g, '').slice(-20))
    if (!paper.querySelector('.as-typed')) return // the reader of Markdown makes less of it than its signs
    expect(notes).toEqual(['The text is as it was typed: its lists, quotes or signs are nested too deep to be laid out.'])
    expect(asked).toEqual([]) // nothing is fetched for it
  })
  it('says letters that hide in code, and in a text as it was typed', () => {
    expect(html('```\na\u202Eb\n```\n\n`c\u200Bd`')).toBe('<pre><code>a⟨202E⟩b</code></pre><p><code>c⟨200B⟩d</code></p>')
    expect(read(`${'>'.repeat(5000)} a\u202Eb`).textContent).toContain('a⟨202E⟩b')
    expect(read('<!-- never\u202Eclosed').textContent).toBe('<!-- never⟨202E⟩closed')
    expect(notes[0]).toContain('⟨202E⟩')
  })
  it('has the words beside a comment, and says that comments are left out', () => {
    expect(html('<!-- a hint --> WORD01 behind it\n\nnext')).toBe('<p class="as-typed">WORD01 behind it</p><p>next</p>')
    expect(notes).toEqual(['1 comment (<!-- … -->) is left out.'])
    expect(read('- a\n  <!-- one\n  two --> WORD02 <!-- three --> WORD03\n\nx <!-- four --> y\n\n<!-- five -->').textContent?.replace(/\s+/g, ' ')).toBe('aWORD02 WORD03x y')
    expect(notes).toEqual(['4 comments (<!-- … -->) are left out.'])
    expect(read('<!-- a --> WORD04 <!-- never closed\n\n## Next').textContent).toBe('WORD04 <!-- never closedNext')
  })
  it('has all that follows a comment which nobody closed, and says where it begins', () => {
    const behind = '<!-- a hint\n\n## Steps\n\nOPEN02 *b*\n\n> OPEN03\n'
    expect(read(`OPEN01\n${behind}`).textContent?.trimEnd()).toBe(`OPEN01${behind.trimEnd()}`)
    expect(notes).toEqual(['Nothing closes the comment that begins with “<!-- a hint”: what follows is as it was typed.'])
    expect(read(`> <!-- ${'x'.repeat(200)}\n\nafter`).textContent).toContain('after')
    expect(notes[0]?.length).toBeLessThan(140)
  })
  it('loses no word of what toft writes itself, nor of a text with each thing in it', () => {
    const texts = Object.values(JSON.parse(readFileSync(join(__dirname, 'answers.json'), 'utf-8')).templates ?? {}).flatMap((one) => JSON.stringify(one).match(/"text":\s*"(?:[^"\\]|\\.)*"/g) ?? []).map((one) => JSON.parse(`{${one}}`).text as string)
    expect(texts.length).toBeGreaterThan(3)
    const every = '# a1\n\nb1 **b2** _b3_ b4[b5](https://b6.example)\n> c1\nc2\n1) d1\n   ```\n   d2\n   ```\n   > d3\n\n|e1|e2\n|-|-\n|e3|e4|e5\n\n- [ ] f1\n  f2\n\n    f3\n\n[g1]: https://g2.example\n\n***h1*h2**\n[[i1#i2]] [[i3 `i4` i5]]\n\n* j1\n+ j2\n'
    for (const text of [...texts, every]) {
      const words = text.replace(/<!--[^]*?-->|^ *\d+[.)] /gm, ' ').match(/[\p{L}\d]+/gu) ?? []
      const said = new Set(leaves(read(text)).flatMap((one) => one.match(/[\p{L}\d]+/gu) ?? []))
      expect(words.filter((word) => !said.has(word) && !['NOTE', 'TIP', 'WARNING', 'x', 'mermaid', 'sql', 'python'].includes(word)), text.slice(0, 80)).toEqual([])
    }
  })
})
