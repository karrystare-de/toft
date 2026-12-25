<script setup lang="ts">
// Screen 28, its second tab: the open sessions of a level.
import { computed, shallowRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import EmptyState from '../../components/EmptyState.vue'
import KeyButton from '../../components/KeyButton.vue'
import { labelOf, pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { fileName, visible } from '../../text'
import { startedAt, until, wholeMoment } from '../../time'
import { takenBack, type Told } from '../../undos'
import { useKept } from '../../visits'
import { openedBy } from './filters'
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
    changed(`Finished the session of ${whose(one)}.`, takenBack(answer))
  }
  await now()
}
</script>

<template>
  <section class="page">
    <div><h1>Runs and jobs</h1><div class="muted">The sessions open in {{ name }}.</div></div>
    <RunsTabs :level="level" :sessions="sessions?.length ?? null" />
    <template v-if="sessions?.length">
      <div class="scroll">
        <table class="sessions">
          <thead>
            <tr>
              <th scope="col">Session</th><th scope="col">Notebook or script</th><th scope="col">Tenant</th>
              <th scope="col">Environment</th><th scope="col">Jobs</th><th scope="col">Last call</th>
              <th scope="col">Expires</th><th scope="col"><span class="hidden">Action</span></th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="one in sessions" :key="one.token">
              <td><span class="mono" :title="visible(one.token)">{{ short(one.token) }}</span><div class="muted under">opened {{ startedAt(one.opened_at) }}</div></td>
              <td><template v-if="one.current">this console</template><StartedFrom v-else :of="one" /><div v-if="one.notebook" class="muted under">{{ visible(openedBy(one.opened_by)) }}</div></td>
              <td>{{ visible(one.tenant ?? '–') }}</td>
              <td>{{ visible(one.environment ?? '–') }}</td>
              <td>
                <div v-for="job in one.jobs" :key="job.run_id">
                  <RouterLink class="mono" :to="pageIn(level, 'runs', job.run_id)">{{ visible(job.operation) }}</RouterLink>
                </div>
                <span v-if="!one.jobs.length" class="muted">none running</span>
              </td>
              <td :title="wholeMoment(one.last_call_at)">{{ startedAt(one.last_call_at) }}</td>
              <td><span class="pill" :class="one.expired ? 'is-expired' : 'is-quiet'" :title="wholeMoment(one.expires_at)">{{ one.expired ? 'expired' : until(one.expires_at) }}</span></td>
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
    <ConfirmBox v-if="asked" over :title="`Finish the session of ${whose(asked)}?`" keep="Keep it open" act="Finish now" @keep="asked = null" @act="finish">
      <ul>
        <li>Only a session whose process is gone is finished. One that still runs is left as it is: close it there.</li>
        <li>{{ asked.jobs.length ? 'Its running jobs go on, and this console holds them.' : 'It has no running job.' }}</li>
        <li>Its temp scopes are cleared, and the runs it left end as interrupted.</li>
        <li>It can't be resumed afterwards: the next <code>toft.init()</code> there opens a new one.</li>
      </ul>
    </ConfirmBox>
  </section>
</template>
