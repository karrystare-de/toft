<script setup lang="ts">
// Two texts were written at once: both are versions already, and the reader says which goes on.
import { nextTick, ref } from 'vue'
import ErrorBox from '../../components/ErrorBox.vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOneAtATime } from '../../changes'
import { attempt, tell } from '../../notices'
import CompareBox from './CompareBox.vue'
import type { Keeper } from './keeper'
import type { Aside } from './shapes'

/** `toText` puts the cursor in the text: a call, as this box is gone by then, and tells nothing. */
const props = defineProps<{ keeper: Keeper; apart: Aside; toText: () => void }>()
const { alone, making } = useOneAtATime()
const comparing = ref(false)
const choose = (which: 'mine' | 'theirs') => alone(async () => {
  const { apart: { mine, theirs }, toText } = props
  if (!await attempt(which === 'mine' ? props.keeper.takeMine : props.keeper.takeTheirs)) return
  tell(which === 'mine'
    ? `The document goes on with your text (docs.save). The other one stays its version ${theirs}.`
    : `The document goes on with the other text. Yours stays its version ${mine}.`)
  await nextTick()
  if (document.activeElement === document.body) toText() // the button that had the focus is gone
})
</script>

<template>
  <div class="unkept" role="alert">
    <p>
      <b>This document was changed elsewhere while you typed.</b>
      {{ keeper.state.failure ? 'Your text of before is' : 'Nothing is lost: your text is' }} version {{ apart.mine }}, and the document holds the other one, version {{ apart.theirs }}.
      <template v-if="!keeper.state.failure">What you type on is kept the same way. </template>Which one goes on?
    </p>
    <template v-if="keeper.state.failure">
      <ErrorBox :issue="keeper.state.failure" />
      <p>What you typed since is on this page only, and is sent again {{ keeper.state.stuck ? 'once you change it' : 'by itself until it is kept' }}.</p>
    </template>
    <div class="row">
      <KeyButton keys="Alt+S" @press="comparing = true">Compare the two</KeyButton>
      <KeyButton keys="Alt+Y" look="main" :unavailable="making" @press="choose('mine')">Go on with mine</KeyButton>
      <KeyButton keys="Alt+N" :unavailable="making" @press="choose('theirs')">Go on with the other</KeyButton>
    </div>
    <CompareBox
      v-if="comparing" :id="keeper.id" :level="keeper.level" :a="apart.mine" :b="apart.theirs"
      :title="`From yours (version ${apart.mine}) to the other (version ${apart.theirs})`" @close="comparing = false"
    />
  </div>
</template>
