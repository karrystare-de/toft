<script setup lang="ts">
// Two texts were written at once: both are versions already, and the reader says which goes on.
import { ref } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import { useOneAtATime } from '../../changes'
import { attempt, tell } from '../../notices'
import CompareBox from './CompareBox.vue'
import type { Keeper } from './keeper'
import type { Aside } from './shapes'

const props = defineProps<{ keeper: Keeper; apart: Aside }>()
const { alone, making } = useOneAtATime()
const comparing = ref(false)
const choose = (which: 'mine' | 'theirs') => alone(async () => {
  const { mine, theirs } = props.apart
  if (!await attempt(which === 'mine' ? props.keeper.takeMine : props.keeper.takeTheirs)) return
  tell(which === 'mine'
    ? `The document goes on with your text (docs.save). The other one stays its version ${theirs}.`
    : `The document goes on with the other text. Yours stays its version ${mine}.`)
})
</script>

<template>
  <div class="unkept" role="alert">
    <p><b>This document was changed elsewhere while you typed.</b> Nothing is lost: your text is version {{ apart.mine }}, and the document holds the other one, version {{ apart.theirs }}. What you type on is kept the same way. Which one goes on?</p>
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
