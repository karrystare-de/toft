<script setup lang="ts">
// The saved views of the level over its list: apply one, save what the list shows now, pin one for
// Ctrl+K, or delete it.
import { computed, nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { Failure, get, inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { useKept } from '../../visits'
import NameForm from './NameForm.vue'
import type { Saved, View } from './shapes'
import { type Filters, queryOf, shows, viewOf } from './views'

const props = defineProps<{ level: string; filters: Filters }>()
const router = useRouter()
const saved = shallowRef<Saved>({ views: [], pins: [], recent: [] })
useKept('views', saved)
const ask = (signal?: AbortSignal) => get<Saved>(inLevel(props.level, 'views'), { counted: true }, signal)
const { now } = usePoll<Saved>({ ask, got: (answer) => { saved.value = answer }, every: () => 30_000 })

const views = computed(() => [...saved.value.views].sort((a, b) => Number(b.pinned) - Number(a.pinned) || a.name.localeCompare(b.name)))
const open = computed(() => views.value.find((view) => shows(props.filters, view, props.level)))
const EVERY: View = { name: 'All', filter: { level: 'all' }, columns: [], sort: null, pinned: false }
const apply = (view: View) => void router.push({ path: pageIn(props.level, 'artifacts'), query: queryOf(view, props.level) })

const change = (what: string, body: object) => post(inLevel(props.level, 'views', what), body)
const save = async ({ name, filter, columns, sort, pinned }: View) => {
  await change('save', { name, filter, columns, sort })
  if (pinned) await change('pin', { name })
}
/** Take a change of a view back while the view is as the change left it (`left`; undefined for one
 * that is gone): a later change is not taken back with it. */
const undoing = (name: string, left: View | undefined, back: () => Promise<unknown>) => async () => {
  const there = (await ask()).views.find((view) => view.name === name)
  const said = (view: View | undefined) => JSON.stringify(view && [view.filter, view.columns, view.sort, view.pinned])
  if (said(there) !== said(left)) {
    throw new Failure({ code: 'CHANGED_SINCE', message: `the view ${name} was changed since`, hint: 'Change it yourself: what it was is in the notice only.' })
  }
  await back()
  await now()
}

const naming = ref(false)
const saveButton = useTemplateRef('saveButton')
async function done(): Promise<void> {
  naming.value = false
  await nextTick()
  saveButton.value?.focus()
}
async function saveNow(name: string): Promise<void> {
  const before = (await ask().catch(() => saved.value)).views.find((view) => view.name === name)
  const view: View = { name, pinned: before?.pinned ?? false, ...viewOf(props.filters) }
  if (!await attempt(() => change('save', { name, filter: view.filter, columns: view.columns, sort: view.sort }))) return
  changed(before ? `Saved the view ${name} again (artifacts.views).` : `Saved the view ${name} (artifacts.views).`,
    undoing(name, view, () => (before ? save(before) : change('delete', { name }))))
  await done()
  await now()
}
async function remove(view: View): Promise<void> {
  if (!await attempt(() => change('delete', { name: view.name }))) return
  changed(`Deleted the view ${view.name} (artifacts.views).`, undoing(view.name, undefined, () => save(view)))
  await now()
  await nextTick()
  // the button that did it went with the view, and the focus with it
  if (document.activeElement === document.body) saveButton.value?.focus()
}
async function togglePin(view: View): Promise<void> {
  const what = view.pinned ? 'unpin' : 'pin'
  if (!await attempt(() => change(what, { name: view.name }))) return
  changed(`${view.pinned ? 'Unpinned' : 'Pinned'} the view ${view.name} (artifacts.views).`,
    undoing(view.name, { ...view, pinned: !view.pinned }, () => change(view.pinned ? 'pin' : 'unpin', { name: view.name })))
  await now()
}
</script>

<template>
  <div class="row tight" role="group" aria-label="Saved views">
    <span class="muted small">Saved views</span>
    <KeyButton alike look="chip" :on="shows(filters, EVERY, level)" @press="apply(EVERY)">All</KeyButton>
    <KeyButton v-for="view in views" :key="view.name" alike look="chip" :on="view === open" @press="apply(view)">
      <span class="chip-name">{{ visible(view.name) }}</span><span v-if="view.pinned" class="hidden">pinned</span>
      <span class="count">{{ view.artifacts ?? '?' }}</span>
    </KeyButton>
    <NameForm v-if="naming" label="The view’s name" act="Save view" @save="saveNow" @cancel="done" />
    <KeyButton v-else ref="saveButton" keys="Alt+E" look="chip" @press="naming = true"><ShapeIcon shape="plus" />Save current view</KeyButton>
    <template v-if="open && !naming">
      <KeyButton keys="Alt+I" look="chip" @press="togglePin(open)">{{ open.pinned ? 'Unpin' : 'Pin' }} {{ visible(open.name) }}</KeyButton>
      <KeyButton keys="Alt+R" look="chip" @press="remove(open)">Delete it</KeyButton>
    </template>
  </div>
</template>
