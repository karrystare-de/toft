// What a document's page has besides when it is a design: its baseline and its review checklist,
// and the changes of them. They are asked for apart from the text: a tick never waits for a text
// that is being kept, nor a text for a tick.
import { computed, ref, type ShallowRef, shallowRef } from 'vue'
import { get, inLevel } from '../../api'
import { useChanges } from '../../changes'
import { usePoll } from '../../poll'
import type { Document } from '../documents/shapes'
import type { ChecklistLine, Design } from './shapes'

export type DesignActs = ReturnType<typeof useDesign>

export function useDesign(level: () => string, document: ShallowRef<Document | null>) {
  const isDesign = computed(() => document.value?.kind === 'design')
  const id = () => document.value?.id ?? ''
  const design = shallowRef<Design | null>(null)
  const { now } = usePoll<Design | null>({
    ask: async (signal) => (isDesign.value ? await get<Design>(inLevel(level(), 'designs', id()), {}, signal) : null),
    got: (answer) => { design.value = answer },
    every: () => (isDesign.value ? 10_000 : null),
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
  )
  const remove = ({ line, text }: ChecklistLine) => inTurn(
    ['designs', id(), 'lines', 'remove'], { line }, `Took “${text}” out of this design’s checklist (docs.design_remove_line).`,
  )
  const mark = (version: number) => change(['designs', id(), 'baseline'], { to_version: version }, `Version ${version} is the baseline (docs.design_baseline).`)
  const unmark = () => change(['designs', id(), 'baseline'], { clear: true }, 'It has no baseline now (docs.design_baseline).')
  return { isDesign, design, making, isTicked, tick, add, remove, mark, unmark }
}
