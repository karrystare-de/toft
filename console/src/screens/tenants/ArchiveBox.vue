<script setup lang="ts">
// Asks before a tenant is archived, and says what comes of what still runs in it, and of its
// secrets. It can be brought back, but what a job wanted to write meanwhile is not kept.
import { computed, ref } from 'vue'
import { get, inLevel } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import { countOf, type Counts } from '../../counts'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { Tenant } from './shapes'
import { calledOf, counted } from './tenants'

const props = defineProps<{ tenant: Tenant }>()
const emit = defineEmits<{ keep: []; act: [] }>()
const name = computed(() => visible(props.tenant.name))
const running = ref<number | null>(null)
const { failure } = usePoll<Counts>({
  ask: (signal) => get(inLevel(props.tenant.name, 'runs', 'counts'), { status: 'running' }, signal),
  got: ({ counts }) => { running.value = countOf(counts, 'total') },
  every: () => 5000,
  own: 'all',
})
const still = computed(() => {
  if (failure.value) return `${name.value} does not say what still runs in it: ${visible(failure.value.message)}.`
  if (running.value === null) return `Asking what still runs in ${name.value}…`
  if (!running.value) return `Nothing is running in ${name.value}.`
  return `${counted(running.value, 'run')} ${running.value === 1 ? 'is' : 'are'} still going in ${name.value}, to the end. ` +
    'A job that ends after its session has closed can’t keep what it made: wait for one you need.'
})
</script>

<template>
  <ConfirmBox over danger :title="`Archive ${visible(calledOf(tenant))}?`" keep="Keep it active" :act="`Archive ${name}`" @keep="emit('keep')" @act="emit('act')">
    <p>
      Nothing in {{ name }} can be changed any more: no run that writes, no new document, no task. All of
      it stays and can be read, and you can bring {{ name }} back at any time.
    </p>
    <p aria-live="polite">{{ still }}</p>
    <p>
      Its secrets stay in the OS keyring. If you are done with them for good, archive its profiles in
      the vault first. You can still promote from it later.
    </p>
  </ConfirmBox>
</template>
