// What a document's page has besides when it is a design: its baseline and its review checklist,
// and the changes of them. They are asked for apart from the text: a tick never waits for a text
// that is being kept, nor a text for a tick.
import { computed, ref, type ShallowRef, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { notAdded, useChanges } from '../../changes'
import { usePoll } from '../../poll'
import type { Keeper } from '../documents/keeper'
import type { Document } from '../documents/shapes'
import { asTasks, type ChecklistLine, type Design } from './shapes'

/** What a change of the baseline says. */
interface Marked { undo?: string | null; baseline: number; note?: string }

export type DesignActs = ReturnType<typeof useDesign>

export function useDesign(level: () => string, document: ShallowRef<Document | null>, keeper: ShallowRef<Keeper | null>) {
  const isDesign = computed(() => document.value?.kind === 'design')
  const id = () => document.value?.id ?? ''
  const design = shallowRef<Design | null>(null)
  const { now } = usePoll<Design | null>({
    ask: async (signal) => (isDesign.value ? await get<Design>(inLevel(level(), 'designs', id()), {}, signal) : null),
    got: (answer) => { design.value = answer },
    every: () => 10_000,
    // another version may come after the baseline, and another stage from another page
    key: () => (isDesign.value ? [document.value?.latest, document.value?.fields.stage].join(' ') : ''),
  })
  const { change, inTurn, making } = useChanges(level, now)

  /** What is asked of a line and not answered yet: it shows as it will be. */
  const asked = ref<Record<number, boolean>>({})
  const isTicked = ({ line, ticked_at }: ChecklistLine) => asked.value[line] ?? ticked_at !== null
  async function tick(one: ChecklistLine): Promise<void> {
    const { line, text } = one
    const on = !isTicked(one)
    asked.value = { ...asked.value, [line]: on }
    await inTurn(['designs', id(), 'tick'], { line, off: !on }, `${on ? 'Ticked' : 'Took the tick off'} “${text}” (docs.design_tick).`)
    if (asked.value[line] === on) asked.value = Object.fromEntries(Object.entries(asked.value).filter(([each]) => Number(each) !== line))
  }
  const add = (text: string, topic: string | null) => inTurn(
    ['designs', id(), 'lines', 'add'], { text, ...(topic ? { topic } : {}) }, `“${text}” is in this design’s checklist (docs.design_add_line).`,
    notAdded(level(), text),
  )
  const remove = ({ line, text }: ChecklistLine) => inTurn(
    ['designs', id(), 'lines', 'remove'], { line }, `Took “${text}” out of this design’s checklist (docs.design_remove_line).`,
  )
  /** Whether the text has something that is in no version: typed just now, or a draft. */
  const unversioned = computed(() => {
    const [now, state] = [document.value, keeper.value?.state]
    if (!now || !state) return false
    return state.phase !== 'kept' || (now.latest > state.latest ? now.draft : state.draft)
  })
  const latest = computed(() => Math.max(design.value?.latest ?? 0, keeper.value?.state.latest ?? 0))
  /** How many versions came after the baseline: they are numbered in turn, and none is ever dropped. */
  const since = computed(() => (design.value?.baseline ? latest.value - design.value.baseline : 0))
  const marking = (version: () => Promise<number>) => change<Marked>(
    ['designs', id(), 'baseline'], async () => ({ to_version: await version() }),
    ({ baseline, note }) => `Version ${baseline} is the baseline (docs.design_baseline).${note ? ` ${note.charAt(0).toUpperCase()}${note.slice(1)}.` : ''}`,
  )
  /** What the text is now was agreed on: what is in no version yet is made one first. */
  const markNow = () => marking(async () => {
    const saved = unversioned.value ? await keeper.value?.keepVersion() : null
    return saved?.version ?? latest.value
  })
  const mark = (version: number) => marking(async () => {
    await keeper.value?.again().catch(() => {}) // the server knows of a draft then, and says that it is no part of it
    return version
  })
  const unmark = () => change(['designs', id(), 'baseline'], { clear: true }, 'It has no baseline now (docs.design_baseline).')
  /** What a new design gets that goes on with this one's text. Its baseline is a version of this
   * one, and those stay here. */
  const asNew = () => design.value && {
    given: { template: design.value.template, checklist: asTasks(design.value.checklist, isTicked) },
    said: `Its template, its ticks and its own lines came along${design.value.baseline ? '; its baseline did not, as its versions stay with the old one' : ''}.`,
  }
  /** Whether a project is being started from it: over the page, from its button or from a stage. */
  const starting = ref(false)
  const startHere = (on = true) => { starting.value = on }
  /** Ask what it says now, with what was typed last. */
  async function fresh(): Promise<void> {
    await keeper.value?.flush()
    await now()
  }
  return { isDesign, design, making, isTicked, asNew, tick, add, remove, unversioned, latest, since, markNow, mark, unmark, starting, startHere, fresh }
}
