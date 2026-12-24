// What Mermaid makes of a diagram's text: a picture, or why there is none. This is the only file
// that knows Mermaid. It runs in a worker of its own (`worker.ts`), which is loaded with the first
// diagram that shows, and it never sees the page.
import { sequence } from '@mermaid-js/diagram-sequence'
import { er } from '@mermaid-js/diagram-er'
import { flowchart } from '@mermaid-js/diagram-flowchart'
import { state } from '@mermaid-js/diagram-state'
import { createMermaid, MermaidError } from '@mermaid-js/mermaid-base'

export interface Picture {
  /** The address of the picture, which holds all of it: `data:`. */
  src: string
  width: number
  height: number
  /** What kind of diagram it is, in words. */
  kind: string
  /** What Mermaid says of the text besides: what it left out of the picture, say. */
  said: string[]
}
export interface Fault {
  /** Why it is not drawn. */
  fault: string
  /** The line of its text that this is about, from 1. */
  line?: number
}
export type Drawn = Picture | Fault

const KINDS: Record<string, string> = {
  'flowchart-v2': 'flowchart', sequence: 'sequence diagram', er: 'ER diagram', stateDiagram: 'state diagram',
}
const DO_NOTHING = 'Links and clicks do nothing here: it is a picture.'
const SETTINGS = 'Some of its settings do nothing here.'
const FORMULAS = 'Formulas are shown as they are written.'
/** What Mermaid's warnings mean here, in the console's words: its own tell a programmer what to install. */
const WARNINGS: Record<string, string> = {
  CALLBACK_IGNORED: DO_NOTHING, URL_REFUSED: DO_NOTHING, CONFIG_SECURE_KEY: SETTINGS, CONFIG_REMOVED_KEY: SETTINGS,
  HTML_NOT_RENDERED: 'HTML in a label is shown as it is written.', ICON_NOT_RENDERED: 'Icons are shown as they are written.',
  MATH_NOT_RENDERED: FORMULAS, SEQUENCE_MATH: FORMULAS,
}
const MOST_SAID = 3 // of one diagram
/** What no XML may hold, half of a character too: a picture with one in it would not show at all. */
const NOT_XML = /[\0-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]|\p{Surrogate}/gu
/** A picture in the picture, which is at an address of its own. No browser asks for one of those in
 * an `img`; it is taken out all the same, so that its picture opened by itself asks for none. */
const FROM_ELSEWHERE = /<image\b[^>]*>/g

const mermaid = createMermaid()
const ready = mermaid.registerPlugins([flowchart, sequence, er, state])
mermaid.initialize({ securityLevel: 'strict', theme: 'neutral', fontFamily: 'Arial, Helvetica, sans-serif' })

export async function render(text: string): Promise<Drawn> {
  if (!text.trim()) return { fault: 'Nothing is written in it yet.' }
  await ready
  try {
    const { svg, width, height, diagramType, warnings } = await mermaid.render('diagram', text.replace(NOT_XML, ' '))
    const said = new Set(warnings.map(({ code, message }) => WARNINGS[code] ?? message))
    const own = svg.replace(FROM_ELSEWHERE, () => { said.add('A picture in it is at another address, which is not asked for.'); return '' })
    if (own.includes('<a ')) said.add(DO_NOTHING)
    return {
      src: `data:image/svg+xml;charset=utf-8,${encodeURIComponent(own)}`,
      width: Math.ceil(width),
      height: Math.ceil(height),
      kind: KINDS[diagramType] ?? 'diagram',
      said: [...said].slice(0, MOST_SAID),
    }
  } catch (error) {
    return faultOf(error)
  }
}

function faultOf(error: unknown): Fault {
  if (!(error instanceof MermaidError)) return { fault: 'Mermaid could not draw it, which is no fault of the text. It is kept as it is.' }
  const { code, line, shortMessage } = error
  if (code === 'UNSUPPORTED_DIAGRAM') {
    return { fault: 'Its first line has to be flowchart LR, sequenceDiagram, erDiagram or stateDiagram-v2 to be drawn here. It is kept as text.' }
  }
  if (code === 'LIMIT') return { fault: `It is too large to draw here: split it into several. ${shortMessage.split('. ')[0]?.replace(/\.$/, '')}.` }
  return { fault: shortMessage, line }
}
