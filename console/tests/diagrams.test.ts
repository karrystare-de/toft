// Mermaid's diagrams: what each text becomes (`render.ts`), who waits for it and how long
// (`draw.ts`), and how it shows under its lines (`editor/diagrams.ts`).
import { EditorView } from '@codemirror/view'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Drawn, Picture } from '../src/diagrams/draw'
import { inOurWords, render } from '../src/diagrams/render'
import type { Editor } from '../src/editor/editor'
import type { Start } from '../src/levels'
import './selection'

const picture = async (text: string): Promise<Picture & { svg: string }> => {
  const drawn = await render(text)
  if ('fault' in drawn) throw new Error(drawn.fault)
  const [, kind, svg] = /^data:([^,]*),(.*)$/.exec(drawn.src) ?? []
  expect(kind).toBe('image/svg+xml;charset=utf-8')
  return { ...drawn, svg: decodeURIComponent(svg ?? '') }
}
/** Every element of a picture, as `name attribute=value …`. */
const elements = (svg: string) => {
  const read = new DOMParser().parseFromString(svg, 'text/xml')
  return [...read.querySelectorAll('*')].map((one) => [one.tagName, ...[...one.attributes].map(({ name, value }) => `${name}=${value}`)].join(' '))
}

it('is known to one file alone', () => {
  const src = join(__dirname, '../src')
  const files = readdirSync(src, { recursive: true, encoding: 'utf-8' }).filter((name) => /\.(ts|vue)$/.test(name))
  const knowing = files.filter((name) => /from '@mermaid-js/.test(readFileSync(join(src, name), 'utf-8')))
  expect(knowing.map((name) => name.replaceAll('\\', '/'))).toEqual(['diagrams/render.ts'])
})

describe('what a text becomes', () => {
  it.each([
    ['flowchart', 'flowchart LR\n  a[Source] --> b[(Lake)]', ['Source', 'Lake']],
    ['flowchart', 'graph TD\n  subgraph toft\n  a[Console] --> b[Dispatcher]\n  end', ['toft', 'Console', 'Dispatcher']],
    ['sequence diagram', 'sequenceDiagram\n  Console->>Handler: asks', ['Console', 'Handler', 'asks']],
    ['ER diagram', 'erDiagram\n  ORDER ||--o{ LINE : has', ['ORDER', 'LINE', 'has']],
    ['state diagram', 'stateDiagram-v2\n  [*] --> running', ['running']],
  ])('a %s', async (kind, text, words) => {
    const drawn = await picture(text)
    expect(drawn.kind).toBe(kind)
    for (const word of words) expect(drawn.svg).toContain(word)
    expect([drawn.width > 50, drawn.height > 30, drawn.said]).toEqual([true, true, []])
  })

  it('is drawn for both looks at once, each as large as the other, in colours of its own', async () => {
    for (const text of ['flowchart LR\n a[One] --> b', 'sequenceDiagram\n A->>B: asks\n Note over A: here', 'erDiagram\n A ||--o{ B : has', 'stateDiagram-v2\n [*] --> a']) {
      const drawn = await picture(text)
      const dark = decodeURIComponent(drawn.dark?.split(',')[1] ?? '')
      expect(dark).not.toBe(drawn.svg)
      const [size, other] = [drawn.svg, dark].map((svg) => /viewBox="[^"]+"/.exec(svg)?.[0])
      expect([other, dark.includes('<svg')]).toEqual([size, true])
      expect(elements(dark).map((one) => one.split(' ')[0])).toEqual(elements(drawn.svg).map((one) => one.split(' ')[0]))
    }
  })

  const FLOW = 'flowchart LR\n a[One] -->|yes| b{Two}\n a -.-> c[(Three)]\n subgraph s [G]\n d ==> e\n end\n a --x c'
  const TALK = `sequenceDiagram\n autonumber\n actor U as Owner\n participant P\n U->>+P: run\n loop each\n P->>P: self\n end\n alt good\n P-->>U: done\n else bad\n P--x-U: no\n end
 par a\n P->>U: x\n and b\n P->>U: y\n end\n critical c\n P->>U: z\n option o\n P->>U: y\n end\n break when\n P->>U: q\n end\n Note over U,P: n\n create participant Z\n P->>Z: made\n destroy Z\n Z->>P: gone`
  const PARTS = 'erDiagram\n C ||--o{ O : places\n C {\n int id PK\n string e UK "a"\n }\n O }|..|{ L : x'
  const STATES = 'stateDiagram-v2\n [*] --> A\n A --> R: asked\n state R {\n [*] --> X\n X --> Y\n --\n P --> Q\n }\n state f <<fork>>\n A --> f\n state c <<choice>>\n f --> c\n R --> [*]\n note right of A: a note'
  it.each([
    ['a flowchart', FLOW], ['a sequence diagram', TALK], ['an ER diagram', PARTS], ['a state diagram', STATES],
    ['a group that has a name and no colour', 'sequenceDiagram\n box The two\n participant A\n participant B\n end\n box transparent\n participant C\n end\n A->>B: x'],
    ['settings that say no colour', `%%{init: {'fontSize': '20px', 'themeVariables': {'fontSize': '20px'}, 'flowchart': {'curve': 'linear'}}}%%\n${FLOW}`],
    ['a width of a line', `${FLOW}\n style a stroke-width:4px`],
    ['a colour that nothing has', `${FLOW}\n classDef hot color:red`],
    ['words that look like a colour', 'flowchart LR\n a["it says fill=#quot;#fff#quot; and color:#000"] --> b'],
  ])('is dark in the dark when it brings no colours: %s', async (_what, text) => {
    expect((await picture(text)).dark).toMatch(/^data:image/)
  })
  // who wrote them chose them for a light ground: its other half would be Mermaid's, and light too in the dark
  it.each([
    ...['default', 'forest', 'base', 'neutral', 'dark'].flatMap((theme) => [FLOW, TALK, PARTS, STATES].map((text, n) => [`the theme ${theme}, ${n + 1}`, `%%{init: {'theme': '${theme}'}}%%\n${text}`])),
    ['the theme of its front matter', `---\nconfig:\n  theme: forest\n---\n${FLOW}`],
    ['a value of the theme', `%%{init: {'themeVariables': {'lineColor': '#000000'}}}%%\n${FLOW}`],
    ['a value of the theme that is a word', `%%{init: {'themeVariables': {'signalTextColor': 'black'}}}%%\n${TALK}`],
    ['a value of the theme as numbers', `---\nconfig:\n  themeVariables:\n    noteBkgColor: rgb(255, 250, 200)\n---\n${TALK}`],
    ['the text of a box', `${FLOW}\n style a color:#7f0000`], ['a class', `${FLOW}\n classDef hot color:red\n class a hot`],
    ['the class of a box as it is written', `${FLOW}\n e:::hot\n classDef hot fill:#fff3e0,stroke:#e65100,color:#b71c1c`],
    ['each box', `${FLOW}\n classDef default fill:#eee`], ['a group', `${FLOW}\n style s fill:#fee`],
    ['a line', `${FLOW}\n linkStyle 0 stroke:#000`], ['the text of a line', `${FLOW}\n linkStyle 0 color:darkred`],
    ['the edge of a box', `${FLOW}\n style a stroke:#aa0011`],
    ['a block of messages', `${TALK}\n rect rgb(200, 220, 255)\n P->>U: in it\n end`], ['a pale one', `${TALK}\n rect rgba(200, 220, 255, .5)\n P->>U: in it\n end`],
    ['a group of who talks', 'sequenceDiagram\n box lightyellow The two\n participant A\n participant B\n end\n A->>B: x'],
    ['a table', `${PARTS}\n style C fill:#fcc`], ['a state', `${STATES}\n classDef hot fill:#fcc\n class A hot`],
  ])('stays light in the dark, as a picture does, when it brings colours of its own: %s', async (_what, text) => {
    expect((await picture(text)).dark).toBeNull()
  })

  const EVIL = 'https://evil.example'
  it.each([
    ['a link', `click b href "${EVIL}/x" "tip" _blank`, 'Links and clicks do nothing here: it is a picture.'],
    ['a script as a link', 'click a "javascript:alert(1)"', 'Links and clicks do nothing here: it is a picture.'],
    ['a call', 'click a call alert(1)', 'Links and clicks do nothing here: it is a picture.'],
    ['a script', 'c["<script>alert(1)</script>"]', 'HTML in a label is shown as it is written.'],
    ['a picture that fails', 'c["<img src=x onerror=alert(1)>"]', 'HTML in a label is shown as it is written.'],
    ['another page', `c["<iframe src=${EVIL}></iframe>"]`, 'HTML in a label is shown as it is written.'],
    ['a picture of another host', `c@{ img: "${EVIL}/p.png", label: "x", h: 60 }`, 'A picture in it is at another address, which is not asked for.'],
    ['a picture of its own', 'c@{ img: "data:image/png;base64,iVBORw0KGgo=", label: "x", h: 60 }', 'A picture in it is not drawn here.'],
  ])('%s in it does nothing, and that is said', async (_what, line, said) => {
    const drawn = await picture(`flowchart LR\n a-->b\n ${line}`)
    const all = elements(drawn.svg)
    expect(all.length).toBeGreaterThan(5)
    expect(all.filter((one) => /^(script|image|img|iframe|foreignObject|style|use|object|embed)\b/i.test(one))).toEqual([])
    expect(all.filter((one) => /\son\w+=|javascript:/i.test(one))).toEqual([])
    expect(all.filter((one) => !one.startsWith('a ') && one.includes('evil'))).toEqual([]) // a link in an img is no link
    expect(drawn.said).toEqual([said])
    const dark = elements(decodeURIComponent(drawn.dark?.split(',')[1] ?? ''))
    expect(dark.filter((one) => /^(script|image|img|iframe|foreignObject|style|use|object|embed)\b|\son\w+=|javascript:/i.test(one) || (!one.startsWith('a ') && one.includes('evil')))).toEqual([])
  })
  it('its own settings loosen nothing and bring no styles', async () => {
    const init = `%%{init: {'securityLevel':'loose','themeCSS':'* {fill:url(${EVIL}/a)}','themeVariables':{'primaryColor':'url(${EVIL}/b)'}}}%%`
    const drawn = await picture(`${init}\nflowchart LR\n a-->b\n click a "javascript:alert(1)"`)
    expect(drawn.svg).not.toMatch(/evil|javascript|<style/)
    expect(drawn.said).toContain('Some of its settings do nothing here.')
    const plain = await picture('flowchart LR\n a-->b') // and those of one are not kept for the next
    expect([plain.svg.includes('evil'), plain.said]).toEqual([false, []])
  })
  it.each([
    ['another layout', '---\nconfig:\n  layout: elk\n---\nflowchart LR\n a-->b', 'Some of its settings do nothing here.'],
    ['another look', '---\nconfig:\n  look: handDrawn\n---\nflowchart LR\n a-->b', 'Some of its settings do nothing here.'],
    ['an icon', 'flowchart LR\n a@{ icon: "fa:user", label: "x" }\n a-->b', 'Icons are not drawn here.'],
    ['an icon in a label', 'flowchart LR\n a[fa:fa-user x]-->b', 'Icons are not drawn here.'],
    ['a formula', 'sequenceDiagram\n participant a\n a->>b: $$x$$', 'Formulas are shown as they are written.'],
    ['a style of nothing', 'flowchart LR\n a-->b\n style c fill:#f00', 'Some of its colours and styles do nothing here.'],
    ['a state that is only named', 'stateDiagram-v2\n a --> b\n state x', 'Something in it is not drawn as it is written.'],
  ])('%s is said in our words, once', async (_what, text, said) => expect((await picture(text)).said).toEqual([said]))
  it('no more than three things are said of one', async () => {
    const text = '---\nconfig:\n  layout: elk\n---\nflowchart LR\n a@{ icon: "fa:user", label: "x" }\n a-->b["<i>y</i>"]\n style c fill:#f00\n click b "https://evil.example"'
    expect((await picture(text)).said.length).toBe(3)
  })
  it('whatever Mermaid warns of is said in our words: its own tell a programmer what to install', () => {
    const packages = join(__dirname, '../node_modules/@mermaid-js')
    const codes = new Set(readdirSync(packages, { recursive: true, encoding: 'utf-8' }).filter((name) => /\bdist\b.*\.js$/.test(name)).flatMap((name) => {
      const code = readFileSync(join(packages, name), 'utf-8')
      return [...code.matchAll(/(?:\bcode: (?:\w+ \? '\w+' : )?|\.warn(?:ing)?\()'([A-Z_]+)'/g)].map((found) => found[1] as string)
    }))
    expect(codes.size).toBeGreaterThan(50)
    const by = new Map<string, string[]>()
    for (const code of [...codes, 'ELK_NOT_INSTALLED', 'A_LATER_ONE'].sort()) {
      const said = inOurWords(code)
      by.set(said, [...by.get(said) ?? [], code])
    }
    // a code that is new in a later Mermaid shows here: does what is said of it fit?
    expect(Object.fromEntries(by)).toMatchInlineSnapshot(`
      {
        "Formulas are shown as they are written.": [
          "MATH_NOT_RENDERED",
          "SEQUENCE_MATH",
        ],
        "HTML in a label is shown as it is written.": [
          "HTML_NOT_RENDERED",
        ],
        "Icons are not drawn here.": [
          "ICON_NOT_RENDERED",
          "ICON_PACKS_UNSUPPORTED",
          "ICON_UNAVAILABLE",
        ],
        "Links and clicks do nothing here: it is a picture.": [
          "CALLBACK_IGNORED",
          "LINK_NOT_DRAWN",
          "LINK_TARGET_DROPPED",
          "URL_REFUSED",
        ],
        "Some of its Markdown is shown as it is written.": [
          "MARKDOWN_NOT_READ",
        ],
        "Some of its colours and styles do nothing here.": [
          "CLASS_NOT_APPLIED",
          "STYLE_PROPERTY_DROPPED",
          "STYLE_UNKNOWN_NODE",
          "STYLE_VALUE_DROPPED",
        ],
        "Some of its settings do nothing here.": [
          "CONFIG_REMOVED_KEY",
          "CONFIG_SECURE_KEY",
          "CONFIG_UNKNOWN_KEY",
          "CONFIG_UNSAFE_VALUE",
          "CURVE_UNKNOWN",
          "DIRECTIVE_UNSAFE_KEY",
          "ELK_ALGORITHM_IGNORED",
          "ELK_NOT_INSTALLED",
          "EMBED_CONFIG_IGNORED",
          "FLOWCHART_CONFIG_IGNORED",
          "FRONT_MATTER_CONFIG",
          "FRONT_MATTER_IGNORED",
          "FRONT_MATTER_NOT_A_MAPPING",
          "LAYOUT_PIN_IGNORED",
          "LAYOUT_PORT_IGNORED",
          "LAYOUT_UNKNOWN",
          "LOOK_REMOVED",
          "PIN_INVALID",
          "PIN_UNKNOWN_NODE",
          "PLUGIN_SKIPPED",
          "SCALE_IGNORED",
          "SECURITY_LEVEL",
          "THEME_UNAVAILABLE",
          "THEME_VARIABLE_DROPPED",
          "YAML_UNSAFE_KEY",
        ],
        "Something in it is not drawn as it is written.": [
          "ASCII_DROPPED",
          "ASCII_ROUTE",
          "ASCII_SHAPE",
          "ASCII_TOO_WIDE",
          "A_LATER_ONE",
          "EDGE_DATA_DROPPED",
          "EMBED_DEPTH",
          "EMBED_NO_TYPE",
          "EMBED_UNAVAILABLE",
          "EMPTY_REGION",
          "FLOATING_NOTE",
          "IGNORED_IN_COMPOSITE",
          "INLINE_LIMIT",
          "LIMIT",
          "NESTED_LINK",
          "PLACEHOLDER",
          "SEMANTIC",
          "SEQUENCE_AFTER_DESTROY",
          "SEQUENCE_MENU_DATA",
          "SEQUENCE_PARTICIPANT_TYPE",
          "SEQUENCE_UNKNOWN_PARTICIPANT",
          "STATE_NOT_DRAWN",
          "SWIMLANE_LANES_NOT_DRAWN",
          "SWIMLANE_NESTED_LANE",
          "SWIMLANE_SHARED_NODE",
          "UNCLOSED_DIRECTIVE",
        ],
      }
    `)
  })
  it('letters that no picture may hold are left out of it', async () => {
    const { svg } = await picture('flowchart LR\n a["x\u0001\u0000y \ud800 z é 🙂 &amp; ]]>"]-->b')
    expect(svg).toContain('🙂')
    expect(svg).not.toMatch(/[\0-\x08]/)
    expect(new DOMParser().parseFromString(svg, 'text/xml').querySelector('parsererror')).toBeNull()
  })

  it.each([
    ['nothing', ' \n', { fault: 'Nothing is written in it yet.' }],
    ['another kind', 'gantt\n title x', { fault: expect.stringMatching(/^Its first line has to be flowchart LR, .* kept as text\.$/) }],
    ['no diagram', 'hello', { fault: expect.stringMatching(/^Its first line has to be/) }],
    ['a fault, with its line', 'flowchart LR\n  a[One --> b', { fault: expect.stringContaining('no closing'), line: 2 }],
    ['very long', `flowchart LR\n a[${'x'.repeat(60_000)}]`, { fault: expect.stringMatching(/^It is too large to draw here: split it into several\. .*50000\.$/) }],
    ['very deep', `flowchart LR\n${'subgraph s\n'.repeat(200)}a-->b\n${'end\n'.repeat(200)}`, { fault: expect.stringMatching(/^It is too large to draw here/) }],
  ])('%s is said as what it is', async (_what, text, fault) => expect(await render(text)).toEqual(fault))
})

/** The worker, in this very process: it answers when it is told to, or as `render` does. */
class FakeWorker {
  static all: FakeWorker[] = []
  static answers = true
  static starts = true
  onmessage: ((event: { data: unknown }) => void) | null = null
  onerror: ((event: { preventDefault: () => void }) => void) | null = null
  asked: { id: number; text: string }[] = []
  ended = false
  constructor() {
    FakeWorker.all.push(this)
    if (FakeWorker.starts) queueMicrotask(() => this.say({ ready: true }))
  }
  say(data: unknown): void { if (!this.ended) this.onmessage?.({ data }) }
  postMessage(asked: { id: number; text: string }): void {
    this.asked.push(asked)
    if (FakeWorker.answers) void render(asked.text).then((drawn) => this.say({ id: asked.id, drawn }))
  }
  terminate(): void { this.ended = true }
}
const last = () => FakeWorker.all.at(-1) as FakeWorker
const some = (n: number) => `flowchart LR\n a${n} --> b${n}`
let drawing: typeof import('../src/diagrams/draw')
let editing: typeof import('../src/editor/editor')
beforeEach(async () => {
  FakeWorker.all = []
  FakeWorker.answers = FakeWorker.starts = true
  vi.stubGlobal('Worker', FakeWorker)
  vi.resetModules()
  drawing = await import('../src/diagrams/draw') // each has a worker and drawn ones of its own
  editing = await import('../src/editor/editor')
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

describe('drawing', () => {
  const forever = new AbortController().signal
  it('is done by one worker, one after the other, and once for each text', async () => {
    const all = await Promise.all([drawing.draw(some(1), forever), drawing.draw(some(2), forever), drawing.draw(some(1), forever)])
    expect(all.map((one) => 'src' in one)).toEqual([true, true, true])
    expect(all[2]).toBe(all[0])
    expect([FakeWorker.all.length, last().asked.map(({ text }) => text)]).toEqual([1, [some(1), some(2)]])
    expect(drawing.drawnBefore(some(2))).toBe(all[1])
    expect(drawing.drawnBefore(some(3))).toBeUndefined()
  })
  it('of what takes too long is ended, with the worker, and the next is drawn by a new one', async () => {
    vi.useFakeTimers()
    FakeWorker.answers = false
    const [slow, next] = [drawing.draw(some(1), forever), drawing.draw(some(2), forever)]
    await vi.advanceTimersByTimeAsync(3999)
    expect([last().ended, last().asked.length]).toEqual([false, 1])
    FakeWorker.answers = true
    await vi.advanceTimersByTimeAsync(1)
    expect(await slow).toEqual({ passing: true, fault: 'It took over 4 seconds to draw. It is tried again when you type or reload the page; if it stays so, split it into several. Its text is kept.' })
    expect(await next).toMatchObject({ kind: 'flowchart' })
    expect(FakeWorker.all.map(({ ended }) => ended)).toEqual([true, false])
    expect(drawing.drawnBefore(some(1))).toBeUndefined() // the computer may only have been busy
    expect(await drawing.draw(some(1), forever)).toMatchObject({ kind: 'flowchart' })
    expect(FakeWorker.all.length).toBe(2)
  })
  it('that never begins, as the worker’s file does not come, ends after a while for all that wait', async () => {
    vi.useFakeTimers()
    FakeWorker.starts = false
    const all = [drawing.draw(some(1), forever), drawing.draw(some(2), forever)]
    await vi.advanceTimersByTimeAsync(9999)
    expect(last().ended).toBe(false)
    await vi.advanceTimersByTimeAsync(1)
    expect(await Promise.all(all)).toEqual([1, 2].map(() => ({ passing: true, fault: expect.stringMatching(/could not be loaded/) as string })))
    expect(FakeWorker.all.map(({ ended }) => ended)).toEqual([true])
    FakeWorker.starts = true
    expect(await drawing.draw(some(1), forever)).toMatchObject({ kind: 'flowchart' })
    await vi.advanceTimersByTimeAsync(20_000)
    expect(last().ended).toBe(false) // the limit of its start is gone with the start
  })
  it('that nobody waits for any more is not begun, and one that was begun says nothing', async () => {
    FakeWorker.answers = false
    const [first, second] = [new AbortController(), new AbortController()]
    const said: string[] = []
    void drawing.draw(some(1), first.signal).then(() => said.push('one'))
    void drawing.draw(some(2), second.signal).then(() => said.push('two'))
    const third = drawing.draw(some(3), forever)
    await vi.waitFor(() => expect(last().asked.length).toBe(1))
    first.abort(); second.abort()
    FakeWorker.answers = true
    last().say({ id: last().asked[0]?.id, drawn: { fault: 'late' } satisfies Drawn })
    expect(await third).toMatchObject({ kind: 'flowchart' })
    expect([said, last().asked.map(({ text }) => text)]).toEqual([[], [some(1), some(3)]])
  })
  it('keeps the last sixty, and takes no answer for another one’s', async () => {
    FakeWorker.answers = false
    const first = drawing.draw(some(0), forever)
    await vi.waitFor(() => expect(last().asked.length).toBe(1))
    last().say({ id: (last().asked[0]?.id ?? 0) + 7, drawn: { fault: 'of another' } satisfies Drawn })
    last().say({ id: last().asked[0]?.id, drawn: { fault: 'its own' } satisfies Drawn })
    expect(await first).toEqual({ fault: 'its own' })
    FakeWorker.answers = true
    await Promise.all(Array.from({ length: 60 }, (_, n) => drawing.draw(some(n + 1), forever)))
    expect([0, 1, 60].map((n) => !!drawing.drawnBefore(some(n)))).toEqual([false, true, true])
  })
  it('that could not be loaded says how to go on, and is tried again the next time', async () => {
    FakeWorker.starts = false
    const none = drawing.draw(some(1), forever)
    last().onerror?.({ preventDefault: () => undefined })
    expect(await none).toMatchObject({ fault: expect.stringMatching(/could not be loaded\. It is tried again when you type/) })
    FakeWorker.starts = true
    expect(await drawing.draw(some(1), forever)).toMatchObject({ kind: 'flowchart' })
  })
  it('that a fault inside Mermaid broke is that diagram’s alone', async () => {
    FakeWorker.answers = false
    const broken = drawing.draw(some(1), forever)
    await vi.waitFor(() => expect(last().asked.length).toBe(1))
    FakeWorker.answers = true
    last().onerror?.({ preventDefault: () => undefined })
    expect(await broken).toEqual({ fault: 'Mermaid could not draw it. Its text is kept.' })
    expect(await drawing.draw(some(2), forever)).toMatchObject({ kind: 'flowchart' })
  })
  it('for a minute of nothing ends the worker', async () => {
    vi.useFakeTimers()
    await drawing.draw(some(1), forever)
    await vi.advanceTimersByTimeAsync(59_000)
    expect(last().ended).toBe(false)
    await vi.advanceTimersByTimeAsync(1000)
    expect(last().ended).toBe(true)
  })
})

describe('in a text', () => {
  let editor: Editor | undefined
  let typed = 0
  function opened(text: string): EditorView {
    typed = 0
    const box = document.body.appendChild(document.createElement('div'))
    editor = editing.openEditor({ box, text, name: 'Text of Plan', readOnly: false, typed: () => { typed += 1 }, untaken: () => undefined, follow: () => undefined })
    return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  }
  afterEach(() => { editor?.close(); document.body.replaceChildren() })
  const fence = (text: string) => `\`\`\`mermaid\n${text}\n\`\`\``
  // the line above one is its text's last, whose signs are out of sight while the cursor is elsewhere
  const boxes = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-diagram')].map((box) => ({
    alt: box.querySelector('img')?.alt, old: box.querySelector('img')?.parentElement?.className === 'is-old', said: [...box.querySelectorAll('p')].map((p) => p.textContent),
    above: box.closest('.cm-line')?.firstChild?.textContent,
  }))
  const drawnIn = (view: EditorView, n = 1) => vi.waitFor(() => { expect(boxes(view).filter(({ said }) => !said.includes('Drawing it…')).length).toBe(n) }, 5000)

  it('each shows under its own lines as a picture with a name, and nothing else of the page changes', async () => {
    const text = `# Plan\n\n## The parts\n\n${fence(some(1))}\n\n\`\`\`sql\nSELECT 1\n\`\`\`\n\n${fence('erDiagram\n A ||--o{ B : has')}\nend`
    const view = opened(text)
    await drawnIn(view, 2)
    expect(boxes(view)).toEqual([
      { alt: 'The parts: a drawing of the flowchart that is written above', old: false, said: [], above: '' },
      { alt: 'The parts: a drawing of the ER diagram that is written above', old: false, said: [], above: '' },
    ])
    const image = view.contentDOM.querySelector('.cm-diagram img') as HTMLImageElement
    expect([image.src.startsWith('data:image/svg+xml;'), image.width > 50, image.style.minWidth]).toEqual([true, true, `${Math.round(image.width * 0.6)}px`])
    expect(view.contentDOM.querySelector('svg, a, script, iframe')).toBeNull()
    expect([view.state.doc.toString(), editor?.text(), typed]).toEqual([text, text, 0]) // the text is Mermaid's, as it was typed
  })
  it('each has the colours of the other look as soon as the page does, and none is drawn anew for it; what brings its own stays', async () => {
    const place = document.head.appendChild(Object.assign(document.createElement('meta'), { name: 'color-scheme', content: 'light' }))
    const { withLook } = await import('../src/look')
    const turn = (to: string) => withLook(() => Promise.resolve({ look: to } as Start))() // as the server says it
    await turn('light')
    const own = `${some(2)}\n style a color:#7f0000`
    const view = opened(`${fence(some(1))}\n\n${fence(own)}\n`)
    await drawnIn(view, 2)
    const all = () => [...view.contentDOM.querySelectorAll('.cm-diagram')].map((box) => [...box.querySelectorAll<HTMLImageElement>('img')].map(({ src, className, alt }) => [src, className, !!alt]))
    const [first, second] = [some(1), own].map((text) => drawing.drawnBefore(text) as Picture)
    const light = [[[first?.src, '', true]], [[second?.src, '', true]]]
    expect(all()).toEqual(light)
    await turn('dark')
    // the light one stays under the dark one: it is what paper shows, and what is copied or saved from it
    await vi.waitFor(() => { expect(all()).toEqual([[[first?.src, '', true], [first?.dark, 'is-dark', false]], [[second?.src, '', true]]]) })
    await turn('light')
    await vi.waitFor(() => { expect(all()).toEqual(light) })
    expect([last().asked.length, typed]).toEqual([2, 0])
    const told = vi.spyOn(view, 'dispatch')
    await turn('dark')
    expect(told).toHaveBeenCalled()
    editor?.close()
    told.mockClear()
    await turn('light')
    expect(told).not.toHaveBeenCalled() // one that is closed hears of no look
    place.remove()
  })
  it('one that is being typed keeps its last picture, with what is wrong under it', async () => {
    const view = opened(`${fence('flowchart LR\n a[One] --> b')}\n`)
    await drawnIn(view)
    const at = view.state.doc.toString().indexOf(']')
    view.dispatch({ changes: { from: at, to: at + 1 }, userEvent: 'delete' })
    await vi.waitFor(() => { expect(boxes(view)).toEqual([{
      alt: 'the last drawing of the flowchart that is written above', old: true, said: [expect.stringMatching(/^Line 2: .*no closing/)], above: '',
    }]) }, 5000)
    view.dispatch({ changes: { from: at, insert: ']' }, userEvent: 'input.type' })
    await vi.waitFor(() => { expect(boxes(view)[0]).toMatchObject({ old: false, said: [] }) }, 5000)
  })
  it('what a browser writes beside one is all that changes: no line break near it is lost', async () => {
    const text = `${fence(some(1))}\n\nend`
    const view = opened(text)
    await drawnIn(view)
    view.focus()
    view.dispatch({ selection: { anchor: view.state.doc.line(4).to } })
    const closing = [...view.contentDOM.querySelectorAll('.cm-line')].find((line) => /^```(?!mermaid)/.test(line.textContent ?? '')) as Element
    const words = document.createTreeWalker(closing, NodeFilter.SHOW_TEXT).nextNode() as Text
    for (const more of ['a', 'b']) { // as it does with a letter: into the page, where the editor finds it
      words.data += more
      await new Promise((ok) => { setTimeout(ok, 60) })
    }
    expect(view.state.doc.toString()).toBe(text.replace('\n\nend', 'ab\n\nend'))
  })
  it('one whose last line is made one with the next goes at once: it never stands in a line of words', async () => {
    const view = opened(`${fence(some(1))}\nafter`)
    await drawnIn(view)
    const { to } = view.state.doc.line(4)
    view.dispatch({ changes: { from: to, to: to + 1 }, userEvent: 'delete' })
    expect(boxes(view)).toEqual([])
  })
  it('is asked for once the typing pauses, with its long lines too, and what is typed over is not drawn', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    FakeWorker.answers = false
    const long = `flowchart LR\n a["${'x'.repeat(2000)}"] --> b`
    const view = opened(`${fence(long)}\n\n${fence(some(1))}`)
    await vi.advanceTimersByTimeAsync(0)
    expect(last().asked.map(({ text }) => text)).toEqual([long]) // the second waits for it
    const at = view.state.doc.length - '\n```'.length
    for (const letter of 'cd') {
      view.dispatch({ changes: { from: at, insert: letter }, userEvent: 'input.type' })
      await vi.advanceTimersByTimeAsync(300)
    }
    last().say({ id: last().asked[0]?.id, drawn: { fault: 'done' } satisfies Drawn })
    await vi.advanceTimersByTimeAsync(0)
    expect(last().asked.map(({ text }) => text)).toEqual([long, some(1)]) // as it was before the last pause
    for (const letter of 'ef') {
      view.dispatch({ changes: { from: at, insert: letter }, userEvent: 'input.type' })
      await vi.advanceTimersByTimeAsync(400)
    }
    last().say({ id: last().asked[1]?.id, drawn: { fault: 'done' } satisfies Drawn })
    await vi.advanceTimersByTimeAsync(0)
    expect(last().asked.map(({ text }) => text)).toEqual([long, some(1), `${some(1)}fedc`]) // and never the one with e
  })
  it('a fence that is not closed, or of another language, or gone, has none', async () => {
    const view = opened(`${fence(some(1))}\n\n    \`\`\`mermaid\n    ${some(2)}\n\n\`\`\`mermaid\n${some(3)}`)
    await drawnIn(view)
    view.dispatch({ changes: { from: 0, to: view.state.doc.line(5).from } })
    await vi.waitFor(() => { expect(boxes(view)).toEqual([]) }, 5000)
  })
  it('those past the first fifty are not drawn, which is said', async () => {
    const view = opened(Array.from({ length: 53 }, () => fence(some(1))).join('\n'))
    await vi.waitFor(() => { expect(last().asked.length).toBe(1) })
    view.dispatch({ selection: { anchor: view.state.doc.length }, scrollIntoView: true })
    await vi.waitFor(() => {
      const all = boxes(view).flatMap(({ said }) => said).filter((one) => one !== 'Drawing it…')
      expect(all).toEqual(['Only the first 50 diagrams of a document are drawn: 3 more follow.'])
    }, 5000)
  })
  it('a picture that the browser refuses leaves its text and a line that says so', async () => {
    const view = opened(fence(some(1)))
    await drawnIn(view)
    view.contentDOM.querySelector('.cm-diagram img')?.dispatchEvent(new Event('error'))
    expect(boxes(view)[0]).toMatchObject({ alt: undefined, said: ['The browser can’t show this drawing. Its text is kept.'] })
  })
  it('one that could not be drawn just now is tried again as the text changes, and not over and over', async () => {
    FakeWorker.starts = false
    const view = opened(`${fence(some(1))}\n\nend`)
    const refuse = async (n: number) => {
      await vi.waitFor(() => expect(FakeWorker.all.length).toBe(n))
      last().onerror?.({ preventDefault: () => undefined })
      await vi.waitFor(() => { expect(boxes(view)[0]?.said).toEqual([expect.stringMatching(/could not be loaded/)]) })
    }
    const letter = async () => {
      view.dispatch({ changes: { from: view.state.doc.length, insert: 'x' }, userEvent: 'input.type' })
      await new Promise((ok) => { setTimeout(ok, 450) })
    }
    await refuse(1)
    await new Promise((ok) => { setTimeout(ok, 450) })
    expect(FakeWorker.all.length).toBe(1) // nothing was typed
    await letter()
    expect(boxes(view)[0]?.said).toEqual([expect.stringMatching(/could not be loaded/)]) // until there is another answer
    await refuse(2)
    await letter()
    expect(FakeWorker.all.length).toBe(2) // it failed twice: not at each letter
    const at = view.state.doc.toString().indexOf('\n```\n')
    view.dispatch({ changes: { from: at, insert: 'z' }, userEvent: 'input.type' })
    await refuse(3)
    view.dispatch({ changes: { from: at, to: at + 1 }, userEvent: 'delete' })
    await refuse(4) // what is typed over is forgotten: this one is new
    await letter()
    await refuse(5)
    vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 10_000)
    FakeWorker.starts = true
    await letter()
    await vi.waitFor(() => { expect(boxes(view)[0]).toMatchObject({ old: false, said: [], alt: expect.stringContaining('a drawing of') as string }) }, 5000)
    vi.restoreAllMocks()
  })
  it.each([['mousedown', '.cm-diagram img'], ['click', '.cm-diagram > div']])('a %s on one (%s) puts the cursor behind its text, so what is typed next goes there', async (type, on) => {
    const text = `before\n\n${fence(some(1))}\nafter`
    const view = opened(text)
    await drawnIn(view)
    const goesOn = view.contentDOM.querySelector(on)?.dispatchEvent(new MouseEvent(type, { bubbles: true, composed: true, cancelable: true }))
    expect(goesOn).toBe(type === 'click') // so no selection begins on the picture
    expect(view.state.selection.main).toMatchObject({ from: text.length - '\nafter'.length, empty: true })
    expect(view.hasFocus).toBe(true)
  })
  it('one that is closed waits for no picture', async () => {
    FakeWorker.answers = false
    const view = opened(fence(some(1)))
    await vi.waitFor(() => expect(last().asked.length).toBe(1))
    editor?.close()
    last().say({ id: last().asked[0]?.id, drawn: await render(some(1)) })
    await Promise.resolve()
    expect(boxes(view)[0]?.said ?? ['Drawing it…']).toEqual(['Drawing it…'])
  })
})
