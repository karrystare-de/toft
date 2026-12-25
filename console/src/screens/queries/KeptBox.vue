<script setup lang="ts" generic="T extends { sql: string }">
// What keeps a text that was typed from being kept, and what can be done: another one was typed
// elsewhere meanwhile, and its writer says which goes on; or the server did not take it.
import { computed, ref } from 'vue'
import { useOneAtATime } from '../../changes'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import { followLost } from '../../focus'
import { attempt, changed } from '../../notices'
import { visible } from '../../text'
import { startedAt } from '../../time'
import { inPage } from '../../undos'
import type { Keeper } from './keeper'

const props = defineProps<{
  keeper: Keeper<T>
  /** Of what the text is, to begin a sentence with: `This query`. */
  what: string
  /** The same in a notice, which is read elsewhere: its name. */
  name: string
  /** Whose SQL it is, where the text does not say so itself. */
  engine?: string
  /** Why nothing of it can be changed here. */
  fixed?: string | null
}>()
/** What had the focus here is gone, as one was chosen or the text is kept now. */
const emit = defineEmits<{ gone: [] }>()
const state = computed(() => props.keeper.state)
const calledElsewhere = computed(() => {
  const text = state.value.other?.text
  return text && 'name' in text && typeof text.name === 'string' ? text.name : ''
})

const writtenFor = computed(() => {
  const text = state.value.other?.text
  return text && 'engine' in text && typeof text.engine === 'string' ? text.engine : props.engine ?? ''
})

const { alone, making } = useOneAtATime()
const choose = (which: 'mine' | 'other') => alone(async () => {
  const { keeper, name } = props
  let gone: T | null = null
  if (!await attempt(async () => { gone = await (which === 'mine' ? keeper.takeMine() : keeper.takeOther()) })) return
  const [back, now] = [gone as T | null, keeper.state.text]
  changed(
    which === 'mine' ? `Your text of ${name} goes on, in place of the other one` : `The other text of ${name} goes on, in place of yours`,
    back ? inPage(keeper.level, () => keeper.back(back, now)) : undefined,
  )
})
followLost(() => [state.value.other, state.value.phase], () => ({ focus: () => emit('gone') }))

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
      <b>{{ what }} was typed on elsewhere too, {{ startedAt(state.other.at) }}.</b>
      The other text<template v-if="calledElsewhere">, of <span class="mono">{{ visible(calledElsewhere) }}</span>,</template> is its draft.
      Yours is on this page only until you say which one goes on.
    </p>
    <SqlEditor :model-value="state.other.text.sql" label="The text that was typed elsewhere" :engine="writtenFor" read-only />
    <div class="row">
      <KeyButton keys="Alt+Y" look="main" :unavailable="fixed || making" @press="choose('mine')">Go on with mine</KeyButton>
      <KeyButton keys="Alt+G" :unavailable="fixed || making" @press="choose('other')">Go on with the other</KeyButton>
    </div>
  </div>
  <div v-else-if="state.phase === 'failing' && state.failure" class="unkept">
    <ErrorBox :issue="state.failure" />
    <p v-if="state.isPartly">The rest is kept. What is left out is on this page only: it is kept once there is no password in it.</p>
    <p v-else-if="state.text">What you typed is on this page only. It is sent again {{ state.stuck ? 'once you change it' : 'by itself until it is kept' }}.</p>
    <p v-else>You typed the text back to what is saved, but the draft of before is there still{{ state.stuck ? '' : '. It goes by itself in a moment' }}.</p>
    <div class="row"><KeyButton keys="Alt+K" :unavailable="fixed || (trying ? 'It is being sent' : null)" @press="again">Send it now</KeyButton></div>
  </div>
</template>
