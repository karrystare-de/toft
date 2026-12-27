<script setup lang="ts">
// The texts that ran last in the level, from run history: each once, with how its newest run went.
// One goes back to the box from here: Enter on its row does that, so the row has no link that Enter
// would open. They are asked for as the page opens or is shown again, and after a run.
import { shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import StatusPill from '../../components/StatusPill.vue'
import { useKey } from '../../keys'
import { pageIn } from '../../levels'
import { asItIs } from '../../looking'
import { usePoll } from '../../poll'
import { inRow } from '../../rows'
import { visible } from '../../text'
import { ago, wholeMoment } from '../../time'
import OnWhat from './OnWhat.vue'
import { runsKnown } from './rows'
import type { LastText } from './shapes'

const props = defineProps<{
  level: string
  /** Asked again when it is another one: how the page's own run goes. */
  after: string
}>()
const emit = defineEmits<{ put: [text: LastText] }>()
const texts = shallowRef<LastText[] | null>(null)
usePoll({
  ask: (signal) => get<{ texts: LastText[] }>(inLevel(props.level, 'scratch', 'ran'), {}, signal),
  got: (answer) => { texts.value = answer.texts },
  every: () => null,
  whenShown: true,
  key: () => `${runsKnown.value} ${props.after}`,
})
const putIt = inRow('open')
useKey(() => 'open', putIt.press, { enabled: putIt.enabled, does: () => 'Put it at the end of the box' })
/** All of a text on one line, as far as a cell can show it. */
const line = (sql: string) => visible(sql.slice(0, 500).replace(/\s+/g, ' ').trim())
</script>

<template>
  <section v-if="texts?.length" class="stack last-texts" aria-label="The last texts that ran">
    <div class="row">
      <h2 class="grow">The last texts that ran</h2>
      <span class="muted small">Enter puts one at the end of the box. <RouterLink :to="asItIs(pageIn(level, 'runs'))">Runs and jobs</RouterLink> has the rest.</span>
    </div>
    <div class="scroll">
      <table class="ran-texts">
        <thead><tr><th scope="col">Text</th><th scope="col">Ran on</th><th scope="col">When</th><th scope="col">How it ended</th></tr></thead>
        <tbody>
          <tr v-for="text in texts" :key="text.run_id" :data-row="text.run_id">
            <td>
              <KeyButton in-row="open" look="bare" :unavailable="text.whole ? null : 'A password was left out of it: type it anew'" @press="emit('put', text)"><span class="mono ran-line" :title="visible(text.sql.slice(0, 2000))">{{ line(text.sql) }}</span></KeyButton>
            </td>
            <td><template v-if="text.profile">{{ visible(text.profile) }}{{ ' ' }}</template><OnWhat :lakes="!text.profile" :environment="text.environment" :production="text.environment === 'prod'" /></td>
            <td :title="wholeMoment(text.started_at)">{{ ago(text.started_at) }}</td>
            <td><StatusPill :status="text.status" /></td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
  <p v-else-if="texts" class="muted small">The last texts that ran will stand here.</p>
</template>
