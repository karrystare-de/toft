<script setup lang="ts">
// The note of a table, to read and to edit. What is typed is kept until it is saved or left, also
// while the note is changed elsewhere: that is said, and never written over unseen.
import { computed, nextTick, onBeforeUnmount, shallowRef, useTemplateRef, watch } from 'vue'
import { Failure, failureOf, inLevel, type Issue, post } from '../../api'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { changed, tell, tellFailure } from '../../notices'
import { visible } from '../../text'
import TextForm from '../artifacts/TextForm.vue'
import { draftOf, keepDraft } from './notes'

const props = defineProps<{
  level: string; table: string; note: string | null
  /** Why it can't be changed here. */
  fixed: string | null
}>()
/** What the note is now, for the page to show at once; undefined: it is to be asked for. */
const emit = defineEmits<{ now: [note?: string | null] }>()
const draft = computed(() => (props.fixed ? undefined : draftOf(props.level, props.table)))
const theirs = computed(() => props.note ?? '')
/** Whether the note is another than the one the edit began from. */
const meanwhile = computed(() => !!draft.value && draft.value.was !== theirs.value)
const button = useTemplateRef('button')
watch(() => !!draft.value, (open) => { if (!open) void nextTick(() => button.value?.focus()) })
let left = false
onBeforeUnmount(() => { left = true })

const edit = () => keepDraft(props.level, props.table, { text: theirs.value, was: theirs.value })
function typed(text: string): void {
  refused.value = null
  if (draft.value) keepDraft(props.level, props.table, { ...draft.value, text })
}
function cancel(): void {
  const [was, level, table] = [draft.value, props.level, props.table]
  keepDraft(level, table, null)
  if (!was || was.text.trim() === was.was) return
  changed(`Discarded the edit of the note of ${visible(table)}`, { level, back: async () => {
    if (draftOf(level, table)) throw new Failure({ code: 'EDITED_SINCE', message: 'the note is edited again', hint: 'Discard that edit first, or go on with it.' })
    keepDraft(level, table, was)
  } })
}

const { alone } = useOneAtATime()
const refused = shallowRef<Issue | null>(null)
/** Keep what is typed, in the place of the note `was`. */
const save = (was: string) => alone(async () => {
  const [level, table, text] = [props.level, props.table, draft.value?.text ?? '']
  const put = async (note: string, before: string) =>
    (await post<{ note: string | null }>(inLevel(level, 'lakes', 'table', table, 'note'), { note, was: before })).note ?? ''
  refused.value = null
  if (text.trim() === was) {
    keepDraft(level, table, null)
    tell('Nothing changed: the note says so already.')
    return
  }
  try {
    const kept = await put(text, was)
    // what was typed while it was saved is an edit of what was
    const since = draftOf(level, table)
    keepDraft(level, table, since && since.text !== text ? { text: since.text, was: kept } : null)
    changed(kept ? `Kept the note of ${visible(table)} (dataset.annotate).` : `Cleared the note of ${visible(table)} (dataset.annotate).`, { level, back: async () => {
      try { emit('now', await put(was, kept) || null) } catch (error) { emit('now'); throw error }
    } })
    emit('now', kept || null)
  } catch (error) {
    const why = failureOf(error)
    if (left) tellFailure({ ...why, message: `The note of ${visible(table)} was not kept: ${why.message}` })
    else refused.value = why
    emit('now')
  }
})
function press(): void {
  if (meanwhile.value) tell('The note was changed since you began', { hint: 'Read it first, or save yours over it.' })
  else void save(draft.value?.was ?? '')
}
</script>

<template>
  <div v-if="draft" class="stack note-edit">
    <div v-if="meanwhile" class="row changed-since" role="alert">
      <span class="grow"><b>The note was changed since you began.</b> {{ note ? `It says now: ${visible(note)}` : 'It is empty now.' }}</span>
      <KeyButton keys="Alt+Y" @press="save(theirs)">Save mine over it</KeyButton>
    </div>
    <TextForm label="Note" :text="draft.text" :maxlength="4000" @typed="typed" @save="press" @cancel="cancel">What the table is, and what to know before using it. An empty note clears it.</TextForm>
    <ErrorBox v-if="refused" :issue="refused" />
  </div>
  <p v-else>
    <span v-if="note" class="described">{{ visible(note) }}</span>
    <span v-else class="muted">No note yet{{ fixed ? '' : ': say what the table is and what to know before using it' }}.</span>
    <KeyButton ref="button" class="after" keys="Alt+W" small :unavailable="fixed" @press="edit">{{ note ? 'Edit the note' : 'Write one' }}</KeyButton>
  </p>
</template>
