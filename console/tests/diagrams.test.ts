// Mermaid's diagrams: what each text becomes (`render.ts`), who waits for it and how long
// (`draw.ts`), and how it shows under its lines (`editor/diagrams.ts`).
import { EditorView } from '@codemirror/view'
import { readFileSync, readdirSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Drawn, Picture } from '../src/diagrams/draw'
import { render } from '../src/diagrams/render'
import type { Editor } from '../src/editor/editor'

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

  const EVIL = 'https://evil.example'
  it.each([
    ['a link', `click b href "${EVIL}/x" "tip" _blank`, 'Links and clicks do nothing here: it is a picture.'],
    ['a script as a link', 'click a "javascript:alert(1)"', 'Links and clicks do nothing here: it is a picture.'],
    ['a call', 'click a call alert(1)', 'Links and clicks do nothing here: it is a picture.'],
    ['a script', 'c["<script>alert(1)</script>"]', 'HTML in a label is shown as it is written.'],
    ['a picture that fails', 'c["<img src=x onerror=alert(1)>"]', 'HTML in a label is shown as it is written.'],
    ['another page', `c["<iframe src=${EVIL}></iframe>"]`, 'HTML in a label is shown as it is written.'],
    ['a picture of another host', `c@{ img: "${EVIL}/p.png", label: "x", h: 60 }`, 'A picture in it is at another address, which is not asked for.'],
  ])('%s in it does nothing, and that is said', async (_what, line, said) => {
    const drawn = await picture(`flowchart LR\n a-->b\n ${line}`)
    const all = elements(drawn.svg)
    expect(all.length).toBeGreaterThan(5)
    expect(all.filter((one) => /^(script|image|img|iframe|foreignObject|style|use|object|embed)\b/i.test(one))).toEqual([])
    expect(all.filter((one) => /\son\w+=|javascript:/i.test(one))).toEqual([])
    expect(all.filter((one) => !one.startsWith('a ') && one.includes('evil'))).toEqual([]) // a link in an img is no link
    expect(drawn.said).toEqual([said])
  })
  it('its own settings loosen nothing and bring no styles', async () => {
    const init = `%%{init: {'securityLevel':'loose','themeCSS':'* {fill:url(${EVIL}/a)}','themeVariables':{'primaryColor':'url(${EVIL}/b)'}}}%%`
    const drawn = await picture(`${init}\nflowchart LR\n a-->b\n click a "javascript:alert(1)"`)
    expect(drawn.svg).not.toMatch(/evil|javascript|<style/)
    expect(drawn.said).toContain('Some of its settings do nothing here.')
    const plain = await picture('flowchart LR\n a-->b') // and those of one are not kept for the next
    expect([plain.svg.includes('evil'), plain.said]).toEqual([false, []])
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
    expect(await slow).toEqual({ fault: 'It takes over 4 seconds to draw, so it is not drawn: split it into several. Its text is kept.' })
    expect(await next).toMatchObject({ kind: 'flowchart' })
    expect(FakeWorker.all.map(({ ended }) => ended)).toEqual([true, false])
    expect(await drawing.draw(some(1), forever)).toMatchObject({ fault: expect.stringContaining('4 seconds') }) // it is not tried again
    expect(FakeWorker.all.length).toBe(2)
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
  it('that could not be loaded says how to go on, and is tried again the next time', async () => {
    FakeWorker.starts = false
    const none = drawing.draw(some(1), forever)
    last().onerror?.({ preventDefault: () => undefined })
    expect(await none).toMatchObject({ fault: expect.stringMatching(/could not be loaded\. Reload the page/) })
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
    editor = editing.openEditor({ box, text, name: 'Text of Plan', readOnly: false, typed: () => { typed += 1 }, follow: () => undefined })
    return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  }
  afterEach(() => { editor?.close(); document.body.replaceChildren() })
  const fence = (text: string) => `\`\`\`mermaid\n${text}\n\`\`\``
  const boxes = (view: EditorView) => [...view.contentDOM.querySelectorAll('.cm-diagram')].map((box) => ({
    alt: box.querySelector('img')?.alt, old: box.querySelector('img')?.className === 'is-old', said: [...box.querySelectorAll('p')].map((p) => p.textContent),
    above: box.closest('.cm-line')?.firstChild?.textContent,
  }))
  const drawnIn = (view: EditorView, n = 1) => vi.waitFor(() => { expect(boxes(view).filter(({ said }) => !said.includes('Drawing it…')).length).toBe(n) }, 5000)

  it('each shows under its own lines as a picture with a name, and nothing else of the page changes', async () => {
    const text = `# Plan\n\n## The parts\n\n${fence(some(1))}\n\n\`\`\`sql\nSELECT 1\n\`\`\`\n\n${fence('erDiagram\n A ||--o{ B : has')}\nend`
    const view = opened(text)
    await drawnIn(view, 2)
    expect(boxes(view)).toEqual([
      { alt: 'The parts: a drawing of the flowchart that is written above', old: false, said: [], above: '```' },
      { alt: 'The parts: a drawing of the ER diagram that is written above', old: false, said: [], above: '```' },
    ])
    const image = view.contentDOM.querySelector('.cm-diagram img') as HTMLImageElement
    expect([image.src.startsWith('data:image/svg+xml;'), image.width > 50, image.style.minWidth]).toEqual([true, true, `${Math.round(image.width * 0.6)}px`])
    expect(view.contentDOM.querySelector('svg, a, script, iframe')).toBeNull()
    expect([view.state.doc.toString(), editor?.text(), typed]).toEqual([text, text, 0]) // the text is Mermaid's, as it was typed
  })
  it('one that is being typed keeps its last picture, with what is wrong under it', async () => {
    const view = opened(`${fence('flowchart LR\n a[One] --> b')}\n`)
    await drawnIn(view)
    const at = view.state.doc.toString().indexOf(']')
    view.dispatch({ changes: { from: at, to: at + 1 }, userEvent: 'delete' })
    await vi.waitFor(() => { expect(boxes(view)).toEqual([{
      alt: 'the last drawing of the flowchart that is written above', old: true, said: [expect.stringMatching(/^Line 2: .*no closing/)], above: '```',
    }]) }, 5000)
    view.dispatch({ changes: { from: at, insert: ']' }, userEvent: 'input.type' })
    await vi.waitFor(() => { expect(boxes(view)[0]).toMatchObject({ old: false, said: [] }) }, 5000)
  })
  it('what a browser writes beside one is all that changes: no line break near it is lost', async () => {
    const text = `${fence(some(1))}\n\nend`
    const view = opened(text)
    await drawnIn(view)
    view.focus()
    const closing = [...view.contentDOM.querySelectorAll('.cm-line')].find((line) => /^```(?!mermaid)/.test(line.textContent ?? '')) as Element
    const words = document.createTreeWalker(closing, NodeFilter.SHOW_TEXT).nextNode() as Text
    for (const more of ['a', 'b']) { // as it does with a letter: into the page, where the editor finds it
      words.data += more
      await new Promise((ok) => { setTimeout(ok, 60) })
    }
    expect(view.state.doc.toString()).toBe(text.replace('\n\nend', 'ab\n\nend'))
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
