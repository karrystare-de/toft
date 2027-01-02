<script setup lang="ts">
// Screen 31, Promote: pick what you wrote, see what a dry run finds in it, and confirm the copies.
// The three are one page at one address, so back and forward go between them.
import { computed, onBeforeUnmount, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { pageIn } from '../../levels'
import { failedFrom, NAMES_NOTHING, nextAct, tell, tellFailure } from '../../notices'
import { many as counted, visible } from '../../text'
import DryRun from './DryRun.vue'
import PromoteAcross from './PromoteAcross.vue'
import PromotedPage from './PromotedPage.vue'
import PromoteList from './PromoteList.vue'
import { promoteOf } from './store'

type Step = 'list' | 'scan' | 'done'
const props = defineProps<{ level: string }>()
const route = useRoute()
const router = useRouter()
const promote = promoteOf(props.level)
const { work, running, failure, done } = promote

const asked = computed(() => String(route.query.step ?? 'list'))
const step = computed<Step>(() => {
  const begun = work.value.picked.length > 0 && (!!work.value.scan || !!running.value || !!failure.value)
  if (asked.value === 'scan' && begun) return 'scan'
  // once all is copied there is no dry run any more
  return asked.value !== 'list' && done.value ? 'done' : 'list'
})
// so does the address: after a reload there is nothing of either
watch(() => asked.value !== step.value, (other) => { if (other) go(step.value, 'replace') }, { immediate: true })

function go(to: Step, how: 'push' | 'replace' = 'push'): void {
  const others = Object.entries(route.query).filter(([name]) => name !== 'step')
  void router[how]({ query: Object.fromEntries(to === 'list' ? others : [...others, ['step', to]]) })
}
function scan(): void {
  const going = promote.scan()
  if (step.value !== 'scan') go('scan')
  void going
}

let left = false
onBeforeUnmount(() => { left = true })
async function confirm(): Promise<void> {
  const made = await promote.confirm()
  if (!left) {
    if (made) go('done', 'replace') // back goes to the list, not to what was copied
    return
  }
  // nobody waits for it on its page any more
  const runId = made?.runId
  const act = runId ? nextAct('Open the run', () => router.push(pageIn(props.level, 'runs', runId))) : undefined
  const failed = made?.failure ?? failure.value
  if (failed) tellFailure(failed, act, failedFrom(props.level, 'not all was promoted.'))
  else if (made) tell(`Promoted ${counted(made.rows.length, 'thing')} from ${visible(props.level)} to Personal`, { act, on: NAMES_NOTHING })
}
</script>

<template>
  <PromoteAcross v-if="level === 'personal'" :level="level" />
  <DryRun v-else-if="step === 'scan'" :promote="promote" @others="go('list')" @scan="scan" @confirm="confirm" />
  <PromotedPage v-else-if="step === 'done' && done" :level="level" :done="done" :left="work.picked.length" @more="go('list')" @rest="scan" />
  <PromoteList v-else :promote="promote" @scan="scan" />
</template>
