// What the console says of designs (src/toft/console/screens/designs.py). A design is a document:
// its text, its versions and its links are as those of any (`../documents/shapes.ts`).

/** The stages a design goes through, in their order. */
export const STAGES = ['captured', 'researching', 'designed', 'building', 'validated', 'reusable', 'in_use', 'archived'] as const
export const ARCHIVED = 'archived'
/** Those that usually mean that the checklist is done, and the one that something is built in. */
export const CHECKED = ['validated', 'reusable', 'in_use']
export const BUILDING = 'building'
/** Whether `to` is a later stage than `from`: a move to it says first what is still open. One that
 * has none stands at the first; to put a thing away is no step ahead, and nor is to take it back. */
export const isAhead = (stages: readonly string[], from: string | null | undefined, to: string): boolean =>
  to !== ARCHIVED && from !== ARCHIVED && stages.indexOf(to) > Math.max(stages.indexOf(from ?? ''), 0)

/** The warnings of a move ahead that this page says before it is made. */
export const STILL_OPEN = ['QUESTIONS_OPEN', 'CHECKLIST_OPEN']

/** What a project can be, as storage has it. */
export const PROJECT_KINDS = ['library', 'component', 'prototype', 'experiment', 'benchmark', 'script'] as const

/** A design in the library. */
export interface Line {
  id: string
  title: string
  template: string
  stage: string
  /** The projects that implement it. */
  projects: string[]
  /** Those it belongs to, but for the ones put away; null when they can't be read. */
  initiatives: { id: string; name: string }[] | null
  /** The version agreed on, when that was kept, and how many versions came since. */
  baseline: number | null
  baseline_saved_at: string | null
  since: number | null
  /** How many lines of its review checklist are ticked, and how many there are. */
  ticked: number
  lines: number
  version: number
  status: string
  updated: string
  level: string
}
export interface Counts {
  /** How many are listed, before the list was cut. */
  found: number
  /** How many designed ones have a line that is not ticked. */
  open: number
  /** By stage, whichever stages are asked for. */
  counts: { stage: string; designs: number }[]
}
export interface Library extends Counts {
  designs: Line[]
  /** The projects that implement a design, whichever one is asked for. */
  projects: { name: string; level: string; designs: number }[]
}

/** What a new document starts from; a design has five to pick from. */
export interface Template {
  name: string
  kind: string
  about: string
  /** The text of one that starts from it. */
  text: string
  sections: { title: string; about: string }[]
  diagrams: string[]
  checklist: { topic: string; text: string }[]
}
export interface Templates { templates: Template[] }
export const ofDesigns = ({ templates }: Templates): Template[] => templates.filter(({ kind }) => kind === 'design')

export interface ChecklistLine {
  line: number
  topic: string
  text: string
  ticked_at: string | null
  /** Whether it was added to this design, and is no line of the template. */
  own: boolean
}
/** What a design has beside its text. */
export interface Design {
  id: string
  title: string
  template: string
  stage: string
  latest: number
  /** The edit of its text that `questions` are of. */
  edit: number
  draft: boolean
  baseline: number | null
  baseline_name: string | null
  baseline_saved_at: string | null
  baseline_at: string | null
  since: number | null
  ticked: number
  lines: number
  checklist: ChecklistLine[]
  sections: { title: string; about: string }[]
  /** The unticked lines under its “Open questions”; no two say the same. */
  questions: Question[]
  /** What a project of it is called and is, when nobody says otherwise. */
  project_name: string | null
  project_kind: string | null
  /** The start of a project from it that stopped halfway: what of it is there, and whether it was
   * being taken back (`back`), which a new one does first. */
  unfinished_start: { project: string; run_id: string; back: boolean; made: string[] } | null
  /** The documents and tasks of personal's that are linked to a tenant's design. */
  personal: { id: string; type: string; title: string }[]
  read_only: boolean
}
export interface Question { line: number; text: string }
/** What starting a project says that it made. */
export interface ProjectMade {
  undo?: string | null
  project: string
  stage: string | null
  stage_was: string | null
  tasks: { line: number; title: string; id: string }[]
}

export const many = (n: number, what: string): string => `${n.toLocaleString('en')} ${what}${n === 1 ? '' : 's'}`
/** `api` as `an api design`. */
export const aOf = (template: string): string => `${/^[aeiou]/.test(template) ? 'an' : 'a'} ${template}`
export const allOf = ({ counts }: Counts): number =>
  counts.reduce((sum, { stage, designs }) => (stage === ARCHIVED ? sum : sum + designs), 0)
/** A checklist as `docs.new` takes one. */
export const asTasks = (lines: readonly ChecklistLine[], isTicked: (line: ChecklistLine) => boolean): string =>
  byTopic(lines).map(([topic, its]) => `## ${topic}\n${its.map((one) => `- [${isTicked(one) ? 'x' : ' '}] ${one.text}\n`).join('')}`).join('')
/** The topics of a checklist with their lines, in its order. */
export function byTopic<One extends { topic: string }>(lines: readonly One[]): [topic: string, lines: One[]][] {
  const topics = new Map<string, One[]>()
  for (const line of lines) topics.set(line.topic, [...topics.get(line.topic) ?? [], line])
  return [...topics]
}
