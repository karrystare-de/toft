<script setup lang="ts" generic="T extends object, Its">
// What keeps a text that was typed from being kept, and what can be done: another one was typed
// elsewhere meanwhile, and its writer says which goes on; or the server did not take it.
import { computed, ref } from 'vue'
import { isOlder } from '../api'
import { useOneAtATime } from '../changes'
import { copyText } from '../copy'
import { followLost } from '../focus'
import { attempt, awayFrom, changed, tell } from '../notices'
import { visible } from '../text'
import type { Keeper } from '../typed'
import { inPage } from '../undos'
import ErrorBox from './ErrorBox.vue'
import KeyButton from './KeyButton.vue'
import TimeOf from './TimeOf.vue'

const props = defineProps<{
  keeper: Keeper<T, Its>
  /** Of what the text is, to begin a sentence with: `This query`. */
  what: string
  /** The same in a notice, which is read elsewhere: its name. */
  name: string
  /** Why nothing of it can be changed here. */
  fixed?: string | null
  /** It is one part of a page whose own buttons have the keys: Tab leads to these. */
  among?: boolean
}>()
/** What had the focus here is gone, as one was chosen or the text is kept now. */
const emit = defineEmits<{ gone: [] }>()
/** The text that was typed elsewhere. */
defineSlots<{ default: (other: { text: T }) => unknown }>()
const state = computed(() => props.keeper.state)
const calledElsewhere = computed(() => {
  const text = state.value.other?.text
  return text && 'name' in text && typeof text.name === 'string' ? text.name : ''
})

const { alone, making } = useOneAtATime()
const choose = (which: 'mine' | 'other') => alone(async () => {
  const { keeper, name } = props
  let gone: T | null = null
  if (!await attempt(async () => { gone = await (which === 'mine' ? keeper.takeMine() : keeper.takeOther()) })) return
  const [back, now] = [gone as T | null, keeper.state.text]
  changed(
    which === 'mine' ? `Your text of ${name} goes on, in place of the other one` : `The other text of ${name} goes on, in place of yours`,
    back ? inPage(keeper.level, 'of two texts that were typed, one was chosen', () => keeper.back(back, now)) : undefined, { on: awayFrom(keeper.level, 'of two texts that were typed, one was chosen.') },
  )
})
followLost(() => [state.value.other, state.value.phase], () => ({ focus: () => emit('gone') }))

async function copy(): Promise<void> {
  if (await attempt(() => copyText(props.keeper.plain(), 'it'))) tell(`Copied what you typed for ${props.name}.`, { on: awayFrom(props.keeper.level, 'what was typed was copied.') })
}
const trying = ref(false)
async function again(): Promise<void> {
  trying.value = true
  await props.keeper.again().catch(() => {}) // the box says why, as before
  trying.value = false
}
</script>

<template>
  <div v-if="state.other" class="unkept" role="alert">
    <p>
      <b>{{ what }} was typed on elsewhere too, <TimeOf :at="state.other.at" />.</b>
      The other text<template v-if="calledElsewhere">, of <span class="mono">{{ visible(calledElsewhere) }}</span>,</template> is its draft.
      Yours is on this page only until you say which one goes on.
    </p>
    <slot :text="state.other.text" />
    <div v-if="among" class="row">
      <KeyButton alike look="main" :unavailable="fixed || making" @press="choose('mine')">Go on with mine</KeyButton>
      <KeyButton alike :unavailable="fixed || making" @press="choose('other')">Go on with the other</KeyButton>
    </div>
    <div v-else class="row">
      <KeyButton act="mine" look="main" :unavailable="fixed || making" @press="choose('mine')">Go on with mine</KeyButton>
      <KeyButton act="other" :unavailable="fixed || making" @press="choose('other')">Go on with the other</KeyButton>
    </div>
  </div>
  <div v-else-if="state.phase === 'failing' && state.failure" class="unkept">
    <ErrorBox :issue="state.failure" />
    <p v-if="state.isPartly">The rest is kept. What is left out is on this page only: it is kept once there is no password in it.</p>
    <p v-else-if="state.text && isOlder">What you typed is on this page only: copy it before you reload the page.</p>
    <p v-else-if="state.text">What you typed is on this page only. It is sent again {{ state.stuck ? 'once you change it' : 'by itself until it is kept' }}.</p>
    <p v-else>You typed the text back to what is saved, but the draft of before is there still{{ state.stuck ? '' : '. It goes by itself in a moment' }}.</p>
    <div class="row"><KeyButton alike :unavailable="fixed || (trying ? 'It is being sent' : null)" @press="again">Send it now</KeyButton><KeyButton v-if="state.text" alike @press="copy">Copy it</KeyButton></div>
  </div>
</template>
