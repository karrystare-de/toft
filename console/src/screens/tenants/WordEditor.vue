<script setup lang="ts">
// The words as text, one a line. What another page or a terminal did to the list meanwhile is
// said, and never overwritten unseen: the reader brings it into this text, or keeps this one.
import { computed, nextTick, onMounted, ref, useId, useTemplateRef } from 'vue'
import type { Failure } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import KeptHere from '../../components/KeptHere.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useForm } from '../../forms'
import { useOwnKeys } from '../../keys'
import { notActive } from '../../levels'
import { visible } from '../../text'
import type { Settings } from './shapes'
import { counted } from './tenants'
import { between, isShort, linesOf, merged, sameWords, wordsIn } from './words'

/** `save` saves a list made from `base`, and says so; what it gives is why it was not. */
const props = defineProps<{ level: string; settings: Settings; save: (words: string[], base: number) => Promise<Failure | null> }>()
const emit = defineEmits<{ cancel: []; same: [] }>()
useOwnKeys()
const id = useId()
const box = useTemplateRef('box')
onMounted(() => box.value?.focus())

/** A list as it is typed. While nothing is typed it says what is saved, whatever that is by then. */
const typedOf = ({ promote_words: words }: Settings) => words.join('\n')
const form = useForm({
  level: props.level, form: 'settings.words', name: `${visible(props.level)}’s word list`, begins: () => ({ text: typedOf(props.settings) }), typesOn: true, close: () => { emit('cancel') },
})
const { now } = form
const base = computed(() => wordsIn(form.was.text)) // the list this text began with
const words = computed(() => wordsIn(now.text))
const short = computed(() => words.value.filter(isShort))
const quoted = (list: readonly string[]) => list.map((word) => `“${visible(word)}”`).join(', ')

/** While it is saved, the change that comes is this one. */
const meanwhile = computed(() => (form.going || !form.newer.length ? null : between(base.value, props.settings.promote_words)))
async function goOn(text: string): Promise<void> {
  form.settle('text', false)
  now.text = text
  form.refused = null
  await nextTick()
  box.value?.focus()
}
const bringIn = () => goOn(merged(words.value, base.value, props.settings.promote_words).join('\n'))

const cannot = computed(() => {
  if (form.going) return 'It is being saved'
  if (meanwhile.value) return 'The list was changed meanwhile: say what to do with that first'
  return notActive(props.level)
})
/** The word a refusal names by its place: only this page may show which it is. */
const refusedWord = computed(() => {
  const place = form.refused?.code === 'INVALID_WORD' ? /^word (\d+) /.exec(form.refused.message)?.[1] : undefined
  return place ? { place, word: sent.value[Number(place) - 1] } : null
})
const sent = ref<string[]>([])
function saveIt(): void {
  if (form.going) return
  if (sameWords(words.value, base.value)) {
    form.forget()
    return emit('same')
  }
  const lines = sent.value = linesOf(now.text)
  void form.send(async () => await props.save(lines, props.settings.edit) ?? true, { what: `${visible(props.level)}'s word list`, done: 'saved' })
}
</script>

<template>
  <div class="stack" :class="{ wrong: form.refused }">
    <KeptHere :form="form" knows />
    <label :for="id" class="small muted">One word, name or code a line</label>
    <textarea
      :id="id" ref="box" v-model="now.text" class="mono" rows="8" autocomplete="one-time-code" form="nowhere" autocapitalize="none" autocorrect="off" spellcheck="false"
      placeholder="One a line, for example the short name of a system" :aria-invalid="!!form.refused" :aria-describedby="form.refused ? `${id}-wrong ${id}-help` : `${id}-help`"
    />
    <div v-if="meanwhile" class="warnings changed-meanwhile" role="alert">
      <b>{{ visible(level) }}’s list was changed since you began.</b>
      <span v-if="meanwhile.came.length"> Added: {{ quoted(meanwhile.came) }}.</span>
      <span v-if="meanwhile.went.length"> Taken out: {{ quoted(meanwhile.went) }}.</span>
      <div class="row">
        <KeyButton alike small @press="bringIn">Bring that into mine</KeyButton>
        <KeyButton alike small @press="goOn(now.text)">Keep only mine</KeyButton>
      </div>
    </div>
    <div v-else-if="form.refused" :id="`${id}-wrong`">
      <ErrorBox :issue="form.refused">
        <span v-if="refusedWord?.word" class="small">Word {{ refusedWord.place }} is <code>{{ visible(refusedWord.word) }}</code></span>
      </ErrorBox>
    </div>
    <p v-if="short.length" class="warn small">
      {{ quoted(short) }} {{ short.length === 1 ? 'is short: it is' : 'are short: they are' }} inside many other words, so expect findings that are none.
    </p>
    <div class="row apart">
      <span :id="`${id}-help`" class="small muted">{{ counted(words.length, 'word') }}. The list you save takes the place of the one there is.</span>
      <div class="row">
        <KeyButton act="cancel" @press="emit('cancel')">Cancel</KeyButton>
        <KeyButton act="doIt" look="main" :unavailable="cannot" @press="saveIt">Save the list</KeyButton>
      </div>
    </div>
  </div>
</template>
