<script setup lang="ts">
// What a screen that was opened as it was left hides (`asleft.ts`), over the page itself: a list with a
// filter of last week looks like all there is. It stands until its reader has changed each of those
// filters, or taken it off, and says once what it was left with and is gone by now.
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { clearedOn, type Gone, goneOn, leftOf, names, pickedOn } from '../asleft'
import KeyButton from '../components/KeyButton.vue'
import { keepsAt, saidOf } from '../keeps'
import { cameTo } from '../looking'

const route = useRoute()
const router = useRouter()
const at = computed(() => keepsAt(route.path))
const asked = ref(false)
const calledSo = (id: string): string => names.get(id) ?? (id === 'none' ? 'none' : asked.value ? 'picked' : '…')
const on = computed(() => {
  if (!at.value || !route.fullPath) return []
  const { level, keeps } = at.value
  const { left } = cameTo(router) // another with each step
  return Object.keys(keeps.hides).filter((filter) => left.includes(filter)).flatMap((filter) => {
    const value = route.query[filter]
    const said = typeof value === 'string' && value ? saidOf(keeps, filter, value, level, calledSo) : null
    return said?.value ? [{ filter, ...said }] : [] // else it takes nothing away
  })
})
watch(() => on.value.some(({ value }) => value === '…'), async (unnamed) => {
  if (!unnamed || !at.value) return
  await leftOf(at.value.level, at.value.screen) // the page was reloaded
  asked.value = true
}, { immediate: true })

const went = goneOn(router)
const gone = computed(() => went.value.flatMap(({ filter, value, name, why }: Gone) => {
  if (!at.value) return []
  const said = saidOf(at.value.keeps, filter, value, at.value.level, () => name ?? '')
  const thing = `${said.name} ${said.value}`.trim()
  const because = why === 'lapsed' ? 'this screen has no such filter any more' : why === 'archived' ? 'it is archived' : name === null ? 'it is gone' : 'nothing here has it any more'
  return [`${thing} is left out: ${because}.`]
}))

function showAll(): void {
  const all = Object.fromEntries(Object.entries(route.query).map(([name, value]) => [name, String(value)]))
  const cleared = clearedOn(route.path, Object.keys(all))
  const query = Object.fromEntries(Object.entries(all).filter(([name]) => !cleared.includes(name)))
  const step = pickedOn(router, Object.fromEntries(cleared.map((name) => [name, ''])), query)
  void router.push({ path: route.path, query, state: { typed: {}, ...step }, force: true })
}
</script>

<template>
  <div v-if="on.length || gone.length" class="as-left" role="status">
    <span v-for="said in gone" :key="said">{{ said }}</span>
    <template v-if="on.length">
      <span class="grow">Opened as you left it: <template v-for="({ filter, name, value }, n) in on" :key="filter">{{ n ? ' · ' : '' }}{{ name }} <b>{{ value }}</b></template></span>
      <KeyButton alike small @press="showAll">Show all of them</KeyButton>
    </template>
  </div>
</template>
