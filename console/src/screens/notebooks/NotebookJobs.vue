<script setup lang="ts">
// Beside JupyterLab: the session of the notebook in front with its jobs, as they run, and the
// level's other open sessions. Asking for it records nothing.
import { computed, onBeforeUnmount, onMounted, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import { get, inLevel, post } from '../../api'
import KeyButton from '../../components/KeyButton.vue'
import TimeOf from '../../components/TimeOf.vue'
import { followLost } from '../../focus'
import { labelOf, pageIn } from '../../levels'
import { attempt, changed } from '../../notices'
import { usePoll } from '../../poll'
import { fileName, number, visible } from '../../text'
import { leftUntil } from '../../time'
import { takenBack, type Told } from '../../undos'
import { openedBy } from '../runs/filters'
import FinishBox from '../runs/FinishBox.vue'
import type { Session } from '../runs/shapes'
import StartedFrom from '../runs/StartedFrom.vue'
import JobCard from './JobCard.vue'
import type { Beside } from './shapes'

const props = defineProps<{ level: string; notebook: string | null }>()
const name = computed(() => visible(labelOf(props.level)))
const file = computed(() => props.notebook && visible(fileName(props.notebook)))

const said = shallowRef<{ of: string | null; now: Beside } | null>(null)
const beside = computed(() => said.value?.now)
/** Whether what is known is of the notebook in front. */
const known = computed(() => !!said.value && said.value.of === props.notebook)
const session = computed(() => (known.value ? beside.value?.session : null) ?? null)
const jobs = computed(() => (known.value ? beside.value?.jobs : null) ?? [])
const running = computed(() => jobs.value.filter(({ status }) => status === 'running'))
const { now: ask } = usePoll({
  ask: async (signal) => {
    const of = props.notebook
    return { of, now: await get<Beside>(inLevel(props.level, 'notebooks', 'beside'), { notebook: of }, signal) }
  },
  got: (answer) => { said.value = answer },
  every: () => (running.value.length ? 2000 : 5000),
  key: () => props.notebook,
})

const now = ref(Date.now())
let clock: number | undefined
onMounted(() => { clock = window.setInterval(() => { now.value = Date.now() }, 1000) })
onBeforeUnmount(() => clearInterval(clock))

const finishing = shallowRef<Session | null>(null)
async function finish(): Promise<void> {
  const one = finishing.value
  finishing.value = null
  if (!one) return
  let answer: Told = {}
  if (await attempt(async () => (answer = await post<Told>(inLevel(props.level, 'sessions', one.token, 'finish'))))) changed(`Finished the session of ${whose(one)}.`, takenBack(props.level, answer))
  await ask()
}
const whose = (one: Session) => visible(one.notebook ? fileName(one.notebook) : openedBy(one.opened_by))
const box = useTemplateRef('box')
const focus = () => { box.value?.focus({ preventScroll: true }) }
followLost(() => [jobs.value, session.value], () => box.value)
defineExpose({ focus })
</script>

<template>
  <div class="beside-lab">
    <section ref="box" class="card" tabindex="-1" aria-label="Jobs of this notebook">
      <div class="row tight"><h2 class="grow">Jobs</h2><span class="muted small under" :title="visible(notebook ?? '')">{{ file ?? 'no notebook open' }}</span></div>
      <template v-if="session">
        <dl class="of-session">
          <dt>Session</dt><dd class="mono">{{ visible(session.token.length > 10 ? `…${session.token.slice(-6)}` : session.token) }}</dd>
          <dt>Tenant</dt><dd>{{ visible(session.tenant ?? '–') }}</dd>
          <dt>Environment</dt><dd>{{ visible(session.environment ?? '–') }}</dd>
          <dt>Last call</dt><dd><TimeOf :at="session.last_call_at" /></dd>
          <dt>Expires</dt><dd><template v-if="session.expired">expired </template><TimeOf :at="session.expires_at" /><template v-if="!session.expired && leftUntil(session.expires_at)">, {{ leftUntil(session.expires_at) }}</template></dd>
        </dl>
        <JobCard v-for="job in jobs" :key="job.run_id" :level="level" :job="job" :now="now" :keyed="job === running[0]" @changed="ask" />
        <p v-if="beside?.more" class="muted small">These are its {{ jobs.length }} newest. The others are in Runs and jobs.</p>
        <p v-if="!jobs.length" class="muted">No jobs yet. A cell that calls a runtime operation starts one, and it shows here live.</p>
        <div class="row"><KeyButton alike small @press="finishing = session">Finish session now</KeyButton></div>
      </template>
      <p v-else-if="!known" class="muted">Asking for its session…</p>
      <p v-else-if="!notebook" class="muted">Open a notebook: its session and jobs show here.</p>
      <p v-else class="muted">{{ file }} has no session yet. Its first <code>toft.init()</code> opens one, and its jobs show here live.</p>
    </section>
    <section class="card" :aria-label="`Other open sessions in ${name}`">
      <h2>Other open sessions in {{ name }}</h2>
      <div v-for="one in beside?.others" :key="one.token" class="row tight other-session">
        <span><StartedFrom :of="one" /></span>
        <span class="muted small">{{ visible(one.environment ?? 'no environment') }}<template v-if="one.notebook"> · {{ visible(openedBy(one.opened_by)) }}</template><template v-if="one.jobs.length"> · {{ one.jobs.length }} running</template></span>
      </div>
      <p v-if="beside?.more_others" class="muted small">And {{ number(beside.more_others) }} more.</p>
      <p v-if="!beside?.others.length" class="muted">{{ beside ? 'None.' : 'Asking…' }}</p>
      <RouterLink class="small" :to="pageIn(level, 'sessions')">All sessions and jobs in Runs and jobs</RouterLink>
    </section>
    <FinishBox v-if="finishing" :of="whose(finishing)" :jobs="finishing.jobs.length" @keep="finishing = null" @act="finish" />
  </div>
</template>
