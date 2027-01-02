<script setup lang="ts">
// What was typed for a query whose name another one has by now, as it was renamed or archived. It is
// that one's draft still: it goes on there, or is saved as a query of its own. The page shows the
// one that has the name, and a save of that has none of this text.
import { computed, ref, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import { useOneAtATime } from '../../changes'
import KeptLine from '../../components/KeptLine.vue'
import KeyButton from '../../components/KeyButton.vue'
import SqlEditor from '../../components/SqlEditor.vue'
import { pageIn } from '../../levels'
import { attempt, awayFrom, changed } from '../../notices'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import { inPage } from '../../undos'
import type { Left } from './keeper'
import SaveAs from './SaveAs.vue'
import type { Typed } from './shapes'

const props = defineProps<{ level: string; left: Left; fixed: string | null }>()
const state = computed(() => props.left.keeper.state)
const its = shallowRef<Typed | null>(null)
usePoll<{ typed: Typed }>({
  ask: (signal) => get(inLevel(props.level, 'queries', props.left.id, 'typed'), {}, signal),
  got: ({ typed }) => { its.value = typed },
  every: () => 10_000,
  key: () => props.left.id,
  own: 'all', // the text is here, and what the list of queries calls its query is all that is missing
})
const now = computed(() => (its.value?.status === 'active' && its.value.name !== props.left.name ? its.value.name : null))

const saving = ref(false)
const { alone, making } = useOneAtATime()
const discard = () => alone(async () => {
  const { keeper, name } = props.left
  let was: Awaited<ReturnType<typeof keeper.discard>> = null
  if (!await attempt(async () => { was = await keeper.discard() })) return
  const [back, since] = [was as typeof state.value.text, keeper.state.text]
  changed(`Discarded what you typed for the ${name} of before`, back ? inPage(props.level, 'what was typed was discarded', () => keeper.back(back, since)) : undefined, { on: awayFrom(props.level, 'what was typed was discarded.') })
})
</script>

<template>
  <div v-if="state.text" class="unkept" role="alert">
    <p>
      <b>{{ visible(left.name) }} is another query now.</b>
      The one you typed in
      <template v-if="now">is called <span class="mono">{{ visible(now) }}</span></template><template v-else>was renamed or archived</template>.
      Your text is not in what shows below. <KeptLine :state="state">A saved revision has this text.</KeptLine>
    </p>
    <SqlEditor :model-value="state.text.sql" label="What you typed for the query of before" :engine="left.engine" read-only />
    <div class="row">
      <RouterLink v-if="now" class="button" :to="pageIn(level, 'queries', now)">Go on with it in {{ visible(now) }}</RouterLink>
      <KeyButton act="add" look="main" :unavailable="fixed || making" @press="saving = true">Save it under a new name…</KeyButton>
      <KeyButton act="discard" :unavailable="fixed || making" @press="discard">Discard it</KeyButton>
    </div>
    <SaveAs v-if="saving" :level="level" :left="left" @cancel="saving = false" />
  </div>
</template>
