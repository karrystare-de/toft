// What the one that is sorted is called, when it is due and its tags: what its title says until its
// reader says something else. A note that is to be a task is read as a task's line is, by the day it was
// captured (`inbox.read`), as `inbox.sort` reads it when it files it.
import { computed, type ComputedRef, ref, watch } from 'vue'
import { inLevel, post } from '../../api'
import { shortDay } from '../../days'
import { visible } from '../../text'
import { midnight } from '../../time'
import { useReading } from '../tasks/reading'
import type { LineRead, Read } from '../tasks/tasks'
import type { Capture } from './shapes'
import { canBeOther, type Pick } from './sorting'

const DAY = /^\d{4}-\d\d-\d\d$/
export const tagsIn = (text: string): string[] => text.split(',').map((tag) => tag.trim().replace(/^#/, '')).filter(Boolean)

/** `one`: the one that is sorted, none for several; `pick`: what is picked for it. */
export function useWords(level: () => string, one: ComputedRef<Capture | undefined>, pick: () => Pick) {
  const isDocument = computed(() => !!one.value && canBeOther(one.value))
  const isTask = computed(() => isDocument.value && pick().as === 'task')
  const { read, said, again, forget } = useReading<LineRead>(() => one.value?.name ?? '', ref([]), (text) => (
    isTask.value && one.value
      ? post<LineRead>(inLevel(level(), 'inbox', 'line'), { text, kind: 'task', read_on: midnight(new Date(one.value.captured)) })
      : null))
  watch([() => one.value?.id, isTask], () => {
    forget() // what it says is of the one before
    void again()
  }, { immediate: true })
  const of = (what: Read['what']) => read.value.filter((each) => each.what === what).map(({ value }) => value)

  const title = computed(() => pick().title ?? (isTask.value && said.value?.title ? said.value.title : one.value?.name ?? ''))
  const due = computed(() => pick().due ?? of('day')[0] ?? 'none')
  const tags = computed(() => {
    const known = new Map([...tagsIn(one.value?.tags ?? ''), ...isTask.value ? of('tag') : []].map((tag) => [tag.toLowerCase(), tag]))
    return pick().tags ?? [...known.values()]
  })
  /** The day that was read, which comes a moment after the rest. */
  const readDay = computed(() => of('day')[0])
  /** What it is filed with, in words. */
  const ending = computed(() => [
    isTask.value && due.value !== 'none' && `due ${DAY.test(due.value) ? shortDay(due.value, midnight()) : visible(due.value)}`,
    isTask.value && of('priority')[0] && of('priority')[0] !== 'normal' && `of ${of('priority')[0]} priority`,
    one.value && tags.value.length > 0 && `with ${tags.value.map((tag) => `#${visible(tag)}`).join(' ')}`,
  ].filter((words) => typeof words === 'string'))
  return { isDocument, isTask, title, due, tags, readDay, ending }
}
