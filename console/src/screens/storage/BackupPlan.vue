<script setup lang="ts">
// What an operation on backups would do, from a dry run of it that is made as this shows: the form
// below it comes once that is there to be read (`ready`), and not when there is nothing to do.
import { onMounted, shallowRef } from 'vue'
import { type Failure, failureOf, type Issue } from '../../api'
import ErrorBox from '../../components/ErrorBox.vue'
import WarningList from '../../components/WarningList.vue'
import { visible } from '../../text'
import type { Values } from '../search/form'
import { DRY_RUN } from '../search/form'
import { make } from '../search/started'
import { type Plan, planOf } from './backups'

const props = defineProps<{ level: string; operation: string; params: Values }>()
const emit = defineEmits<{ ready: [] }>()
const plan = shallowRef<Plan | null>(null)
const warnings = shallowRef<Issue[]>([])
const failure = shallowRef<Failure | null>(null)
onMounted(async () => {
  try {
    const { report, warnings: said } = await make(props.level, props.operation, { ...props.params, [DRY_RUN]: true })
    plan.value = planOf(props.operation, report ?? {})
    warnings.value = said
    if (plan.value?.some) emit('ready')
  } catch (error) {
    failure.value = failureOf(error)
  }
})
</script>

<template>
  <section class="plan" aria-label="What it would do" :aria-busy="!plan && !failure">
    <template v-if="plan">
      <span class="pill is-dry_run">dry run</span>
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
