<script setup lang="ts">
// The views of the level over a list that shows them, the ready-made ones and those saved: apply one, save
// what the list shows now, pin one for Ctrl+K, or delete it. Artifacts has them all, and the Knowledge home
// those of documents.
import { computed, nextTick, ref, useTemplateRef } from 'vue'
import { type Failure, inLevel, post } from '../../api'
import { useOneAtATime } from '../../changes'
import KeyButton from '../../components/KeyButton.vue'
import ShapeIcon from '../../components/ShapeIcon.vue'
import { useActOf } from '../../keys'
import { notActive } from '../../levels'
import { attempt, awayFrom, changed, tell } from '../../notices'
import { number, visible } from '../../text'
import { takenBack, type Told } from '../../undos'
import NameForm from './NameForm.vue'
import type { SavedOfLevel } from './saved'
import type { View } from './shapes'

const props = defineProps<{
  level: string; saved: SavedOfLevel
  /** Which list it stands over. */
  of: string
  /** Whether the list shows this view now, all of it and nothing else. */
  shows: (view: View) => boolean
  /** What the list shows now, as a view keeps it. */
  viewNow: () => Pick<View, 'filter' | 'columns' | 'sort'>
  /** Those that are no one's work, each with how many it shows (null until it is known). */
  ready?: readonly { view: View; artifacts: number | null }[]
  /** Which views this list can show; all, when it is left out. */
  takes?: (view: View) => boolean
  /** Why what it shows now can't be saved. */
  whyNot?: string | null
}>()
/** Its reader picks all that the view says at once. */
const emit = defineEmits<{ pick: [view: View] }>()
const { views: all, ask, now } = props.saved
const takes = (view: View) => props.takes?.(view) ?? true

const views = computed(() => all.value.filter(takes))
const open = computed(() => views.value.find((view) => props.shows(view)))

/** Do a change of a view, and say it: true when it was done. */
async function change(what: string, body: object, said: string, refused?: (why: Failure) => void): Promise<boolean> {
  let answer: Told = {}
  if (!await attempt(async () => (answer = await post<Told>(inLevel(props.level, 'views', what), body)), refused)) return false
  changed(`${said} (artifacts.views).`, takenBack(props.level, answer, now))
  return true
}

const { alone, making } = useOneAtATime()
/** Del is the open view's, unless rows are ticked: then it is theirs, wherever the focus is. */
const deletes = useActOf(() => 'remove')
const naming = ref(false)
const saveButton = useTemplateRef('saveButton')
async function done(): Promise<void> {
  naming.value = false
  await nextTick()
  saveButton.value?.focus()
}
async function saveNow(name: string, _: string, refused: (why: Failure) => void): Promise<boolean> {
  const its = name.normalize('NFC').trim() // as the level writes it
  const before = (await ask().then(({ views: there }) => there).catch(() => all.value)).find((view) => view.name === its)
  // its reader can't see here what would be lost
  if (before && !takes(before)) {
    tell(`Nothing was saved: Artifacts has a view ${its} already, of other things. Take another name.`, { on: awayFrom(props.level, 'no view was saved, as another one has its name.') })
    return false
  }
  if (!await change('save', { name, ...props.viewNow() }, `Saved the view ${name}${before ? ' again' : ''}`, refused)) return false
  void now()
  return true
}
async function remove(view: View): Promise<void> {
  if (!await change('delete', { name: view.name }, `Deleted the view ${view.name}`)) return
  await now()
  await nextTick()
  // the button that did it went with the view, and the focus with it
  if (document.activeElement === document.body) saveButton.value?.focus()
}
async function togglePin(view: View): Promise<void> {
  const [what, said] = view.pinned ? ['unpin', 'no longer'] : ['pin', 'now']
  if (await change(what, { name: view.name }, `The view ${view.name} is ${said} in Ctrl+K`)) await now()
}
const pinned = (view: View) => alone(() => togglePin(view))
const deleted = (view: View) => alone(() => remove(view))
</script>

<template>
  <div class="row tight" role="group" aria-label="Views">
    <span class="muted small">Views</span>
    <KeyButton v-for="{ view, artifacts } in ready" :key="view.name" class="ready" alike look="chip" :current="shows(view)" @press="emit('pick', view)">
      {{ view.name }} <span v-if="artifacts !== null" class="count">{{ number(artifacts) }}</span>
    </KeyButton>
    <KeyButton v-for="view in views" :key="view.name" alike look="chip" :current="view === open" :data-del="deletes && view === open || undefined" @press="emit('pick', view)">
      <span class="chip-name">{{ visible(view.name) }}</span> <span v-if="view.pinned" class="hidden">in Ctrl+K</span> <span class="count">{{ view.artifacts ?? '?' }}</span>
    </KeyButton>
    <NameForm v-if="naming" :level="level" form="artifacts.views" :of="of" called="a view’s name" label="The view’s name" does="Save view" :save="saveNow" @cancel="done" />
    <KeyButton v-else ref="saveButton" act="saveView" look="chip" :unavailable="notActive(level) ?? whyNot" @press="naming = true"><ShapeIcon shape="plus" />Save current view</KeyButton>
    <span v-if="open && !naming" class="row tight" :data-del="!!deletes || undefined">
      <!-- the pin beside the title is the page's, for the menu -->
      <KeyButton alike look="chip" :unavailable="making" @press="pinned(open)">{{ open.pinned ? `Take ${visible(open.name)} out of Ctrl+K` : `Keep ${visible(open.name)} in Ctrl+K` }}</KeyButton>
      <KeyButton act="remove" look="chip" :unavailable="making" @press="deleted(open)">Delete it</KeyButton>
    </span>
  </div>
</template>
