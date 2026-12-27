<script setup lang="ts">
// What left this level's box and is not captured yet (`underway.ts`): what becomes of each, and
// for one that needs its reader, what they can do with it.
import KeyButton from '../../components/KeyButton.vue'
import SaidWords from '../../components/SaidWords.vue'
import { humanSize } from '../../size'
import { visible } from '../../text'
import { discard, go, type Sent, isTaken, isUnderWay, putBack } from './underway'

defineProps<{ those: readonly Sent[] }>()
/** One of them is in the box again. */
const emit = defineEmits<{ back: [] }>()
const LONGEST = 80 // characters of it that show
function begins({ body, file }: Sent): string {
  const [line = ''] = body.text.split('\n')
  const words = file && !line ? file.name : line
  return words.length > LONGEST || !file && words !== body.text ? `${words.slice(0, LONGEST)}…` : words
}
const SAYS: Record<Sent['state'], string> = {
  waits: 'On its way:', sent: 'On its way:', again: 'Not captured yet:', refused: 'Not captured:', left: 'From a page that was closed, and not captured:', aside: 'Was left here, and is not captured:', over: '',
}
/** How it stands with one. Whether it is captured, nobody can tell when the answer got lost. */
function says({ state, why }: Sent): string {
  return why?.unsure && (state === 'again' || state === 'refused') ? SAYS[state].replace('Not', 'Maybe not') : SAYS[state]
}
const isFull = (one: Sent) => (isTaken(one.from) ? 'Something else is typed there: capture that first, or empty the box' : null)
function back(one: Sent): void {
  if (putBack(one)) emit('back')
}
</script>

<template>
  <div v-for="one in those" :key="one.id" class="stack capture-sent" :class="{ 'is-stuck': !isUnderWay(one) }">
    <p class="small" role="status">
      <b>{{ says(one) }}</b> “{{ visible(begins(one)) }}”<template v-if="one.file && one.gone">, {{ humanSize(one.gone) }} of {{ humanSize(one.file.file.size) }} sent</template>.
      <span v-if="one.why" class="muted"><SaidWords :text="one.why.message" />. {{ one.state === 'again' ? 'It is sent again until it is there.' : '' }} <SaidWords v-if="one.why.hint" :text="one.why.hint" /></span>
    </p>
    <div v-if="!isUnderWay(one)" class="row tight">
      <KeyButton alike small @press="go(one, one.why?.code === 'COPY_NOT_CONFIRMED')">{{ one.why?.code === 'COPY_NOT_CONFIRMED' ? 'Keep it all the same' : 'Capture it' }}</KeyButton>
      <KeyButton alike small :unavailable="isFull(one)" @press="back(one)">Put it in the box</KeyButton>
      <KeyButton alike small @press="discard(one)">Discard</KeyButton>
    </div>
  </div>
</template>
