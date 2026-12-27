// What Mermaid makes of a diagram's text: a picture, or why there is none. This is the only file
// that knows Mermaid. It runs in a worker of its own (`worker.ts`), which is loaded with the first
// diagram that shows, and it never sees the page.
import { sequence } from '@mermaid-js/diagram-sequence'
import { er } from '@mermaid-js/diagram-er'
import { flowchart } from '@mermaid-js/diagram-flowchart'
import { state } from '@mermaid-js/diagram-state'
import { createMermaid, MermaidError } from '@mermaid-js/mermaid-base'

export interface Picture {
  /** The address of the picture, which holds all of it: `data:`. It is the one for the light look, and for paper. */
  src: string
  /** That of the same for the dark one; null when it brings colours of its own, and stays light there too. */
  dark: string | null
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
  /** Whether it is no fault of the text, so it may be drawn when it is tried again. */
  passing?: true
}
export type Drawn = Picture | Fault

const KINDS: Record<string, string> = {
  'flowchart-v2': 'flowchart', sequence: 'sequence diagram', er: 'ER diagram', stateDiagram: 'state diagram',
}
type Draws = ReturnType<typeof createMermaid>['render'] extends (id: string, text: string) => infer Answer ? (text: string) => Answer : never
type Svg = Awaited<ReturnType<Draws>>
const DO_NOTHING = 'Links and clicks do nothing here: it is a picture.'
/** What Mermaid's warnings mean here, by the beginning of their codes. Its own words tell a
 * programmer what to install, so none of them is shown, also of a code that is not known here. */
const WARNINGS: [codes: RegExp, said: string][] = [
  [/^(CALLBACK|URL|LINK|NESTED_LINK)_/, DO_NOTHING],
  [/^(CONFIG|LOOK|THEME|LAYOUT|ELK|CURVE|PIN|SCALE|SECURITY|PLUGIN|FRONT_MATTER|DIRECTIVE|YAML)_|_CONFIG_/, 'Some of its settings do nothing here.'],
  [/^(STYLE|CLASS)_/, 'Some of its colours and styles do nothing here.'],
  [/^ICON_/, 'Icons are not drawn here.'],
  [/^HTML_/, 'HTML in a label is shown as it is written.'],
  [/^MARKDOWN_/, 'Some of its Markdown is shown as it is written.'],
  [/^(MATH|SEQUENCE_MATH)/, 'Formulas are shown as they are written.'],
]
export const inOurWords = (code: string): string =>
  WARNINGS.find(([codes]) => codes.test(code))?.[1] ?? 'Something in it is not drawn as it is written.'
const MOST_SAID = 3 // of one diagram
/** What no XML may hold, half of a character too: a picture with one in it would not show at all. */
const NOT_XML = /[\0-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]|\p{Surrogate}/gu
/** A picture in the picture. No browser asks for one of those in an `img`; it is taken out all the
 * same, so that its picture opened by itself asks for none. */
const PICTURE = /<image\b[^>]*>/g

/** The colours that a drawing says: its theme's, each once and by its name, and one that stands on a thing itself.
 * That of the marks at a line's end is white in both themes, and is no one's choice. */
const COLOUR = /(?:var\(--mermaid-(?!font|\w*Width,|erMarkerFill,)\w+,|\b(?:fill|stroke|color)=")(?!var\(|color\(|none|transparent)[^")]+/g
const coloursIn = (drawn: string): string[] => drawn.replace(/>[^<]+/g, '>').match(COLOUR) ?? []
/** Whether its text brings colours of its own, by a theme, a class, a style or a block: these are the same in both
 * looks. They were chosen for a light ground, with what Mermaid put beside them there. So it is left as it is, a
 * picture like others: in the dark the half that is Mermaid's would turn, and its words be gone on the other half. */
const bringsColours = (one: string, other: string): boolean => {
  const its = new Set(coloursIn(other))
  return coloursIn(one).some((colour) => its.has(colour))
}

/** Mermaid's quiet theme and its counterpart in the dark: both lay a diagram out alike, so nothing moves
 * when the look changes. */
const [light, dark] = (['neutral', 'classic-dark'] as const).map((theme) => {
  const mermaid = createMermaid()
  const ready = mermaid.registerPlugins([flowchart, sequence, er, state])
  mermaid.initialize({ securityLevel: 'strict', theme, fontFamily: 'Arial, Helvetica, sans-serif' })
  return async (text: string) => { await ready; return mermaid.render('diagram', text) }
}) as [Draws, Draws]

export async function render(text: string): Promise<Drawn> {
  if (!text.trim()) return { fault: 'Nothing is written in it yet.' }
  try {
    // at once in both looks: the second takes a few milliseconds, and paper is light under a dark page
    const [{ svg, width, height, diagramType, warnings }, other] = await Promise.all([light, dark].map((draws) => draws(text.replace(NOT_XML, ' ')))) as [Svg, Svg]
    const said = new Set(warnings.map(({ code }) => inOurWords(code)))
    const addressOf = (drawn: string) => {
      const own = drawn.replace(PICTURE, (its) => {
        said.add(/href="data:/.test(its) ? 'A picture in it is not drawn here.' : 'A picture in it is at another address, which is not asked for.')
        return ''
      })
      if (own.includes('<a ')) said.add(DO_NOTHING)
      return `data:image/svg+xml;charset=utf-8,${encodeURIComponent(own)}`
    }
    return {
      src: addressOf(svg),
      dark: bringsColours(svg, other.svg) ? null : addressOf(other.svg),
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
  if (!(error instanceof MermaidError) || error.code === 'INTERNAL' || error.code === 'NOT_LOADED') return { fault: 'Mermaid could not draw it, which is no fault of the text. It is kept as it is.' }
  const { code, line, shortMessage } = error
  if (code === 'UNSUPPORTED_DIAGRAM') {
    return { fault: 'Its first line has to be flowchart LR, sequenceDiagram, erDiagram or stateDiagram-v2 to be drawn here. It is kept as text.' }
  }
  if (code === 'LIMIT') return { fault: `It is too large to draw here: split it into several. ${shortMessage.split('. ')[0]?.replace(/\.$/, '')}.` }
  return { fault: shortMessage, line }
}
