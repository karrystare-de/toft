<script setup lang="ts">
// What an operation on backups would do, from a dry run of it that is made as this shows, and again
// for other `params`: the form below it comes once that is there to be read (`ready`), and not when
// there is nothing to do.
import { onMounted, ref, shallowRef, watch } from 'vue'
import { type Failure, failureOf, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import WarningList from '../../components/WarningList.vue'
import { visible } from '../../text'
import { DRY_RUN } from '../search/form'
import { make } from '../search/started'
import { type Plan, planOf } from './backups'

const props = defineProps<{ level: string; operation: string; params: Record<string, unknown> }>()
const emit = defineEmits<{ ready: [] }>()
const plan = shallowRef<Plan | null>(null)
const warnings = shallowRef<Issue[]>([])
const failure = shallowRef<Failure | null>(null)
const looking = ref(false)
let last = 0 // an answer to an earlier look, that comes late, is of other params
async function look(): Promise<void> {
  const mine = ++last
  looking.value = true
  let [now, said, why]: [Plan | null, Issue[], Failure | null] = [null, [], null]
  try {
    const { report, warnings: told } = await make(props.level, props.operation, { ...props.params, [DRY_RUN]: true })
    ;[now, said] = [planOf(props.operation, report ?? {}), told]
  } catch (error) {
    why = failureOf(error)
  }
  if (mine !== last) return
  ;[plan.value, warnings.value, failure.value, looking.value] = [now, said, why, false]
  if (now?.some) emit('ready')
}
onMounted(look)
watch(() => JSON.stringify(props.params), look)
</script>

<template>
  <section class="plan" aria-label="What it would do" :aria-busy="looking">
    <template v-if="plan">
      <span class="pill is-dry_run">dry run</span>
      <span v-if="looking" class="muted small" role="status">Seeing what it would do now…</span>
      <div class="plan-sides">
        <div v-for="[called, lines] in [plan.does, plan.leaves]" :key="called">
          <h3>{{ called }}</h3>
          <ul><li v-for="line in lines" :key="line">{{ visible(line) }}</li></ul>
        </div>
      </div>
      <WarningList :warnings="warnings" />
    </template>
    <ErrorBox v-else-if="failure" :issue="failure" />
    <p v-else class="muted" role="status">Seeing what it would do…</p>
  </section>
</template>
