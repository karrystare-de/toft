<script setup lang="ts">
// Screen 28, its second tab: the open sessions of a level.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import PageTitle from '../../components/PageTitle.vue'
import TimeOf from '../../components/TimeOf.vue'
import { labelOf, pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { fileName, visible } from '../../text'
import { leftUntil } from '../../time'
import { takenBack, type Told } from '../../undos'
import { useKept } from '../../visits'
import { openedBy } from './filters'
import FinishBox from './FinishBox.vue'
import RunsTabs from './RunsTabs.vue'
import type { Session } from './shapes'
import StartedFrom from './StartedFrom.vue'

const props = defineProps<{ level: string }>()
const name = computed(() => visible(labelOf(props.level)))
const sessions = shallowRef<Session[] | null>(null)
useKept('sessions', sessions)
const { failure, now } = usePoll<{ sessions: Session[] }>({
  ask: (signal) => get(inLevel(props.level, 'sessions'), {}, signal),
  got: (answer) => { sessions.value = answer.sessions },
  every: () => 5000,
})

const short = (token: string) => visible(token.length > 10 ? `…${token.slice(-6)}` : token)
const whose = (one: Session) => (one.current ? 'this console' : visible(one.notebook ? fileName(one.notebook) : openedBy(one.opened_by)))
const asked = shallowRef<Session | null>(null)
async function finish(): Promise<void> {
  const one = asked.value
  asked.value = null
  if (!one) return
  let answer: Told = {}
  if (await attempt(async () => (answer = await post<Told>(inLevel(props.level, 'sessions', one.token, 'finish'))))) {
    changed(`Finished the session of ${whose(one)}.`, takenBack(props.level, answer))
  }
  await now()
}
</script>

<template>
  <section class="page">
    <div><PageTitle>Runs and jobs</PageTitle><div class="muted">The sessions open in {{ name }}.</div></div>
    <RunsTabs :level="level" :sessions="sessions?.length ?? null" />
    <template v-if="sessions?.length">
      <div class="scroll">
        <table class="sessions" aria-label="Sessions">
          <thead>
            <tr>
              <th scope="col">Session</th><th scope="col">Notebook or script</th><th scope="col">Tenant</th>
              <th scope="col">Environment</th><th scope="col">Jobs</th><th scope="col">Last call</th>
              <th scope="col">Expires</th><th scope="col"><span class="hidden">Action</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="one in sessions" :key="one.token" :data-row="one.token">
              <td><span class="mono" :title="visible(one.token)">{{ short(one.token) }}</span><div class="muted under">opened <TimeOf :at="one.opened_at" /></div></td>
              <td><template v-if="one.current">this console</template><StartedFrom v-else :of="one" /><div v-if="one.notebook" class="muted under">{{ visible(openedBy(one.opened_by)) }}</div></td>
              <td>{{ visible(one.tenant ?? '–') }}</td>
              <td>{{ visible(one.environment ?? '–') }}</td>
              <td>
                <div v-for="job in one.jobs" :key="job.run_id">
                  <RouterLink class="mono" :to="pageIn(level, 'runs', job.run_id)">{{ visible(job.operation) }}</RouterLink>
                </div>
                <span v-if="!one.jobs.length" class="muted">none running</span>
              </td>
              <td><TimeOf :at="one.last_call_at" /></td>
              <td><span class="pill" :class="one.expired ? 'is-expired' : 'is-quiet'"><template v-if="one.expired">expired </template><TimeOf :at="one.expires_at" /></span><div v-if="!one.expired" class="muted under">{{ leftUntil(one.expires_at) }}</div></td>
              <td>
                <KeyButton alike small :unavailable="one.current ? 'It ends with the console: Ctrl-C where it runs' : null" @press="asked = one">
                  Finish now
                </KeyButton>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p class="muted small">
        A session expires after 12 hours without a call; a running job keeps it alive. Doctor, the
        console or the next <code>toft.init()</code> finishes an expired one. CLI commands open no
        session that stays.
      </p>
    </template>
    <EmptyState v-else-if="sessions" :title="`No open sessions in ${name}`">
      <span>A notebook opens one with <code>toft.init()</code>, a script with <code>with toft.init() as s:</code>.</span>
    </EmptyState>
    <p v-else-if="!failure" class="muted">Asking for the sessions of {{ name }}…</p>
    <FinishBox v-if="asked" :of="whose(asked)" :jobs="asked.jobs.length" @keep="asked = null" @act="finish" />
  </section>
</template>
