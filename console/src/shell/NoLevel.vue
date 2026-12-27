<script setup lang="ts">
// The page of a console that has no level yet, at every address: what a tenant is, and the form that makes the
// first one, with Personal. Its day opens then. `open` holds it while its form is, so that one that a terminal
// or another window makes meanwhile takes no typed name away.
import { onBeforeUnmount, onMounted, shallowRef } from 'vue'
import { get } from '../api'
import KeyButton from '../components/KeyButton.vue'
import TypedCommand from '../components/TypedCommand.vue'
import { copyText } from '../copy'
import { loadStart, start } from '../levels'
import { attempt, tell } from '../notices'
import { visible } from '../text'
import NewTenant from '../screens/tenants/NewTenant.vue'
import type { Coming, NewNames } from '../screens/tenants/shapes'
import { ofTenants, useNewTenant } from '../screens/tenants/tenants'

const open = defineModel<boolean>('open', { required: true })
const COMMAND = 'tenant create NAME'
const { adding, add, make } = useNewTenant(async () => { start.value = await loadStart().catch(() => start.value) })
const next = shallowRef<Coming | null>(null) // the form says it once it is known
onMounted(() => get<{ next: Coming | null }>(ofTenants()).then((said) => { next.value = said.next }, () => undefined))
function begin(): void {
  open.value = true
  add()
}
function leave(): void {
  adding.value = 0
  open.value = false
}
/** Also while its day is on its way: what stood here is nowhere by then. */
async function makeIt(given: NewNames) {
  const failure = await make(given)
  if (!adding.value) open.value = false
  return failure
}
onBeforeUnmount(() => { open.value = false })
async function copy(): Promise<void> {
  if (await attempt(() => copyText(`${start.value?.toft ?? 'toft'} ${COMMAND}`, 'the command'))) tell('Copied the command.')
}
</script>

<template>
  <section class="page">
    <h1>Welcome to toft</h1>
    <div class="card">
      <p><b>There is no level to open yet.</b></p>
      <p v-if="start?.held_to">
        <code>TOFT_TENANT</code> holds this console to {{ visible(start.held_to) }}, and there is no such tenant yet. Make it, or start the
        console without <code>TOFT_TENANT</code>.
      </p>
      <p>
        A tenant is a sealed level of its own for one employer: its work, data, logins, documents and tasks. Your own
        level, Personal, is made with the first one.
      </p>
      <div><KeyButton act="add" look="main" @press="begin">New tenant</KeyButton></div>
      <div class="row tight">
        <span class="muted small">Or in a terminal, and this page opens it by itself: <TypedCommand :command="COMMAND" /></span>
        <KeyButton alike small @press="copy">Copy<span class="hidden"> the command</span></KeyButton>
      </div>
    </div>
    <NewTenant v-if="adding" :key="adding" first :tenants="[]" :next="next" :make="makeIt" @cancel="leave" />
  </section>
</template>
