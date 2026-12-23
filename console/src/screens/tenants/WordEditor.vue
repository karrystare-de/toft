<script setup lang="ts">
// The words as text, one a line. What another page or a terminal did to the list meanwhile is
// said, and never overwritten unseen: the reader brings it into this text, or keeps this one.
import { computed, nextTick, onMounted, ref, shallowRef, useId, useTemplateRef, watch } from 'vue'
import { type Failure, failureOf, inLevel, post } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOwnKeys } from '../../keys'
import { notActive } from '../../levels'
import { visible } from '../../text'
import type { Settings, WordsChanged } from './shapes'
import { counted } from './tenants'
import { between, isShort, linesOf, merged, sameWords, wordsIn } from './words'

const props = defineProps<{ level: string; settings: Settings }>()
const emit = defineEmits<{ cancel: []; same: []; saved: [WordsChanged]; stale: [] }>()
useOwnKeys()
const id = useId()
const box = useTemplateRef('box')
onMounted(() => box.value?.focus())

const base = shallowRef(props.settings) // the list this text began with
const draft = ref(base.value.promote_words.join('\n'))
const words = computed(() => wordsIn(draft.value))
const short = computed(() => words.value.filter(isShort))
const quoted = (list: readonly string[]) => list.map((word) => `“${visible(word)}”`).join(', ')

const meanwhile = computed(() =>
  props.settings.edit === base.value.edit ? null : between(base.value.promote_words, props.settings.promote_words))
watch(meanwhile, (found) => {
  // changed, and changed back
  if (found && !found.came.length && !found.went.length) base.value = props.settings
}, { immediate: true })
async function goOn(text: string): Promise<void> {
  draft.value = text
  base.value = props.settings
  refused.value = null
  await nextTick()
  box.value?.focus()
}
const bringIn = () => goOn(merged(words.value, base.value.promote_words, props.settings.promote_words).join('\n'))

const saving = ref(false)
const refused = shallowRef<Failure | null>(null)
const cannot = computed(() => {
  if (saving.value) return 'It is being saved'
  if (meanwhile.value) return 'The list was changed meanwhile: say what to do with that first'
  return notActive(props.level)
})
/** The word a refusal names by its place: only this page may show which it is. */
const refusedWord = computed(() => {
  const place = refused.value?.code === 'INVALID_WORD' ? /^word (\d+) /.exec(refused.value.message)?.[1] : undefined
  return place ? { place, word: sent[Number(place) - 1] } : null
})
let sent: string[] = []
async function save(): Promise<void> {
  if (saving.value) return
  if (sameWords(words.value, base.value.promote_words)) return emit('same')
  saving.value = true
  refused.value = null
  sent = linesOf(draft.value)
  try {
    emit('saved', await post<WordsChanged>(inLevel(props.level, 'settings', 'words'), { words: sent, base: base.value.edit }))
  } catch (error) {
    refused.value = failureOf(error)
    if (refused.value.code === 'CHANGED_SINCE') emit('stale')
    saving.value = false // once it is saved, this goes: a second press saves nothing again
  }
}
</script>

<template>
  <div class="stack" :class="{ wrong: refused }">
    <label :for="id" class="small muted">One word, name or code a line</label>
    <textarea
      :id="id" ref="box" v-model="draft" class="mono" rows="8" autocomplete="one-time-code" autocapitalize="none" autocorrect="off" spellcheck="false"
      placeholder="One a line, for example the short name of a system" :aria-invalid="!!refused" :aria-describedby="`${id}-help`"
    />
    <div v-if="meanwhile" class="warnings changed-meanwhile" role="alert">
      <b>{{ visible(level) }}’s list was changed since you began.</b>
      <span v-if="meanwhile.came.length"> Added: {{ quoted(meanwhile.came) }}.</span>
      <span v-if="meanwhile.went.length"> Taken out: {{ quoted(meanwhile.went) }}.</span>
      <div class="row">
        <KeyButton alike small @press="bringIn">Bring that into mine</KeyButton>
        <KeyButton alike small @press="goOn(draft)">Keep only mine</KeyButton>
      </div>
    </div>
    <div v-else-if="refused" class="stack">
      <ErrorBox :issue="refused" />
      <span v-if="refusedWord?.word" class="small">Word {{ refusedWord.place }} is <code>{{ visible(refusedWord.word) }}</code></span>
    </div>
    <p v-if="short.length" class="warn small">
      {{ quoted(short) }} {{ short.length === 1 ? 'is short: it is' : 'are short: they are' }} inside many other words, so expect findings that are none.
    </p>
    <div class="row apart">
      <span :id="`${id}-help`" class="small muted">{{ counted(words.length, 'word') }}. The list you save takes the place of the one there is.</span>
      <div class="row">
        <KeyButton keys="Escape" @press="emit('cancel')">Cancel</KeyButton>
        <KeyButton keys="Ctrl+Enter" look="main" :unavailable="cannot" @press="save">Save the list</KeyButton>
      </div>
    </div>
  </div>
</template>
