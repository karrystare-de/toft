<script setup lang="ts">
// A tenant's promote word list in the tenant's own level, the only place that shows the words.
// They are in the memory of this component alone: not kept for Back, nor in an address.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { useRouter } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post, warningsIn } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { changed, NAMES_NOTHING, tell } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { wholeMoment } from '../../time'
import { takenBack, type Told } from '../../undos'
import type { Settings, Tenant, WordsChanged } from './shapes'
import { counted, isActive, openRun } from './tenants'
import WordEditor from './WordEditor.vue'
import { wordsIn } from './words'

const props = defineProps<{ tenant: Tenant }>()
const emit = defineEmits<{ changed: [] }>()
const router = useRouter()
const { name } = props.tenant // the page is made anew for another
const settings = shallowRef<Settings | null>(null)
const editing = ref(false)
const { now, failure } = usePoll<Settings>({
  ask: (signal) => get(inLevel(name, 'settings'), {}, signal),
  got: (answer) => { settings.value = answer },
  every: () => 15_000,
})
async function again(): Promise<void> {
  emit('changed')
  await now()
}

const edit = () => { if (settings.value && isActive(props.tenant)) editing.value = true }
const editButton = useTemplateRef('editButton')
followLost(settings, () => editButton.value) // the one for the first words is not the one for more
async function close(): Promise<void> {
  editing.value = false
  await nextTick()
  editButton.value?.focus()
}
async function same(): Promise<void> {
  tell(`Nothing was changed in ${name}'s word list`, { on: NAMES_NOTHING })
  await close()
}
/** Save the list and say so, wherever the reader is by then: the editor, or this page, may have
 * been left meanwhile. Gives why it was not saved. */
async function save(words: string[], base: number): Promise<Failure | null> {
  let answer: WordsChanged & Told
  try {
    answer = await post<WordsChanged & Told>(inLevel(name, 'settings', 'words'), { words, base })
  } catch (error) {
    const failure = failureOf(error)
    if (failure.code === 'CHANGED_SINCE') await now()
    return failure
  }
  if (answer.changed) {
    // shown at once, so that nothing takes the list from before for a change by somebody else
    settings.value = { promote_words: wordsIn(words.join('\n')), changed_at: new Date().toISOString(), edit: answer.edit }
    const run = answer.undo
    // the page said which words are short before they were saved
    const warnings = warningsIn(answer).filter(({ code }) => code !== 'WORD_SHORT')
    changed(`Saved ${name}'s word list: ${counted(answer.word_count, 'word')}`, takenBack(name, answer, again), { act: run ? openRun(router, name, run) : undefined, warnings })
  } else tell(`Nothing was changed in ${name}'s word list`, { on: NAMES_NOTHING })
  void again()
  return null
}
</script>

<template>
  <div class="row">
    <h2>Promote word list</h2>
    <span v-if="settings" class="grow muted small" :title="settings.changed_at ? wholeMoment(settings.changed_at) : undefined">
      <template v-if="settings.changed_at">Saved <TimeOf :at="settings.changed_at" /></template><template v-else>Never set</template>
    </span>
    <KeyButton v-if="settings?.promote_words.length && isActive(tenant) && !editing" ref="editButton" act="edit" small @press="edit">Edit</KeyButton>
  </div>
  <p>
    What gives {{ visible(name) }} away: its companies, systems, hosts and codes. Promote looks for each in
    what you take to Personal, in any case, and inside longer words too.
  </p>
  <p v-if="!settings" class="muted">{{ failure ? 'The words can’t be shown now.' : 'Asking for the words…' }}</p>
  <WordEditor v-else-if="editing" :level="name" :settings="settings" :save="save" @cancel="close" @same="same" />
  <ul v-else-if="settings.promote_words.length" class="words" aria-label="Words">
    <li v-for="word in settings.promote_words" :key="word" class="chip mono">{{ visible(word) }}</li>
  </ul>
  <EmptyState v-else title="No words yet">
    <template v-if="isActive(tenant)">
      <span>Think of what you would not want a stranger to read: the short names of systems, project names, contract codes.</span>
      <KeyButton ref="editButton" act="edit" look="main" @press="edit">Add the first words</KeyButton>
    </template>
    <span v-else>It is archived. Bring it back to add some.</span>
  </EmptyState>
</template>
