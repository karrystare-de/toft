<script setup lang="ts">
// The views of the level over its list, the ready-made ones and those saved: apply one, save what
// the list shows now, pin one for Ctrl+K, or delete it.
import { computed, nextTick, ref, shallowRef, toRef, useTemplateRef } from 'vue'
import { get, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import { useKept } from '../../visits'
import NameForm from './NameForm.vue'
import { useReady } from './ready'
import type { ArtifactCount, Saved, View } from './shapes'
import { type Filters, filtersOf, shows, viewOf } from './views'

const props = defineProps<{ level: string; filters: Filters; whole: ArtifactCount[] }>()
/** Every filter of the list, as a view that is pressed has it: its reader picks them all at once. */
const emit = defineEmits<{ pick: [filters: Filters] }>()
const ready = useReady(props.level, toRef(props, 'whole'))
const saved = shallowRef<Saved>({ views: [], pins: [], recent: [] })
useKept('views', saved)
const ask = (signal?: AbortSignal) => get<Saved>(inLevel(props.level, 'views'), { counted: true }, signal)
const { now } = usePoll<Saved>({ ask, got: (answer) => { saved.value = answer }, every: () => 30_000 })

const views = computed(() => [...saved.value.views].sort((a, b) => Number(b.pinned) - Number(a.pinned) || a.name.localeCompare(b.name)))
const open = computed(() => views.value.find((view) => shows(props.filters, view, props.level)))
const apply = (view: View) => emit('pick', filtersOf(view, props.level))

/** Do a change of a view, and say it: true when it was done. */
async function change(what: string, body: object, said: string): Promise<boolean> {
  let answer: Told = {}
  if (!await attempt(async () => (answer = await post<Told>(inLevel(props.level, 'views', what), body)))) return false
  changed(`${said} (artifacts.views).`, takenBack(answer, now))
  return true
}

const { alone, making } = useOneAtATime()
const naming = ref(false)
const saveButton = useTemplateRef('saveButton')
async function done(): Promise<void> {
  naming.value = false
  await nextTick()
  saveButton.value?.focus()
}
async function saveNow(name: string): Promise<void> {
  const before = (await ask().catch(() => saved.value)).views.find((view) => view.name === name)
  const { filter, columns, sort } = viewOf(props.filters)
  if (!await change('save', { name, filter, columns, sort }, `Saved the view ${name}${before ? ' again' : ''}`)) return
  await done()
  await now()
}
async function remove(view: View): Promise<void> {
  if (!await change('delete', { name: view.name }, `Deleted the view ${view.name}`)) return
  await now()
  await nextTick()
  // the button that did it went with the view, and the focus with it
  if (document.activeElement === document.body) saveButton.value?.focus()
}
async function togglePin(view: View): Promise<void> {
  const [what, said] = view.pinned ? ['unpin', 'Unpinned'] : ['pin', 'Pinned']
  if (await change(what, { name: view.name }, `${said} the view ${view.name}`)) await now()
}
const pinned = (view: View) => alone(() => togglePin(view))
const deleted = (view: View) => alone(() => remove(view))
</script>

<template>
  <div class="row tight" role="group" aria-label="Views">
    <span class="muted small">Views</span>
    <KeyButton v-for="{ view, artifacts } in ready" :key="view.name" class="ready" alike look="chip" :current="shows(filters, view, level)" @press="apply(view)">
      {{ view.name }} <span v-if="artifacts !== null" class="count">{{ artifacts }}</span>
    </KeyButton>
    <KeyButton v-for="view in views" :key="view.name" alike look="chip" :current="view === open" :data-del="view === open || undefined" @press="apply(view)">
      <span class="chip-name">{{ visible(view.name) }}</span><span v-if="view.pinned" class="hidden">pinned</span>
      <span class="count">{{ view.artifacts ?? '?' }}</span>
    </KeyButton>
    <NameForm v-if="naming" label="The view’s name" does="Save view" @save="(name) => alone(() => saveNow(name))" @cancel="done" />
    <KeyButton v-else ref="saveButton" act="saveView" look="chip" @press="naming = true"><ShapeIcon shape="plus" />Save current view</KeyButton>
    <span v-if="open && !naming" class="row tight" data-del>
      <KeyButton act="pin" look="chip" :unavailable="making" @press="pinned(open)">{{ open.pinned ? 'Unpin' : 'Pin' }} {{ visible(open.name) }}</KeyButton>
      <KeyButton act="remove" look="chip" :unavailable="making" @press="deleted(open)">Delete it</KeyButton>
    </span>
  </div>
</template>
