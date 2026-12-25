<script setup lang="ts">
// Asks before a tenant is archived, and says what comes of what still runs in it, of the jobs
// that have ended and wait for a session, and of its secrets.
import { computed, ref } from 'vue'
import { get, inLevel } from '../../api'
import ConfirmBox from '../../components/ConfirmBox.vue'
import { usePoll } from '../../poll'
import { visible } from '../../text'
import type { GoesOn, Tenant } from './shapes'
import { calledOf, counted } from './tenants'

const props = defineProps<{ tenant: Tenant }>()
const emit = defineEmits<{ keep: []; act: [] }>()
const name = computed(() => visible(props.tenant.name))
const now = ref<GoesOn | null>(null)
const { failure } = usePoll<GoesOn>({
  ask: (signal) => get(inLevel(props.tenant.name, 'goes-on'), {}, signal),
  got: (answer) => { now.value = answer },
  every: () => 5000,
  own: 'all',
})
const still = computed(() => {
  if (failure.value) return `${name.value} does not say what still runs in it: ${visible(failure.value.message)}.`
  if (now.value === null) return `Asking what still runs in ${name.value}…`
  const { running, waiting } = now.value
  const said = []
  if (running) {
    said.push(`${counted(running, 'run')} ${running === 1 ? 'is' : 'are'} still going in ${name.value}, to the end. A job ` +
      `that ends after its session has closed waits, with what it made, until you bring ${name.value} back.`)
  }
  if (waiting) {
    said.push(`${counted(waiting, 'job')} ${waiting === 1 ? 'has' : 'have'} ended and ${waiting === 1 ? 'waits' : 'wait'} to be ` +
      `collected: ${waiting === 1 ? 'it stays as it is' : 'they stay as they are'} until you bring ${name.value} back.`)
  }
  return said.join(' ') || `Nothing is running in ${name.value}.`
})
</script>

<template>
  <ConfirmBox over danger :title="`Archive ${visible(calledOf(tenant))}?`" keep="Keep it active" :does="`Archive ${name}`" @keep="emit('keep')" @act="emit('act')">
    <p>
      Nothing in {{ name }} can be changed any more: no run that writes, no new document, no task. All of
      it stays and can be read, and you can bring {{ name }} back at any time. It keeps its number and its
      colour, and stands under “More” in the level switcher.
    </p>
    <p aria-live="polite">{{ still }}</p>
    <p>
      Its secrets stay in the OS keyring. If you are done with them for good, archive its profiles in
      the vault first. You can still promote from it later.
    </p>
  </ConfirmBox>
</template>
