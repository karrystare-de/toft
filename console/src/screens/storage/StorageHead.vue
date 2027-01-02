<script setup lang="ts">
// What the parts of screen 33 share: the level's storage and Doctor in one line, and the tabs.
import { computed, useTemplateRef } from 'vue'
import { RouterLink } from 'vue-router'
import PageTitle from '../../components/PageTitle.vue'
import TimedWords from '../../components/TimedWords.vue'
import { labelOf, notActive, pageIn } from '../../levels'
import { humanSize } from '../../size'
import { number, visible } from '../../text'
import { timed } from '../../time'
import { useBackups } from './backups'
import type { useLook } from './doctor'
import type { useScopes } from './scopes'

const props = defineProps<{
  level: string
  storage: ReturnType<typeof useScopes>
  doctor: ReturnType<typeof useLook>
  /** The page's own, of the page that lists them. */
  backups?: ReturnType<typeof useBackups>
}>()
const { found: backups } = props.backups ?? useBackups(props.level, true)
const name = computed(() => visible(labelOf(props.level)))
const scopes = computed(() => props.storage.found.value)
const line = computed(() => {
  const { look, going, found } = props.doctor
  const [n, theirs] = [scopes.value?.scopes.length, scopes.value?.personal.length]
  const said = n === undefined ? [] : [
    `${n} scope${n === 1 ? '' : 's'} in ${name.value}${theirs ? `, and ${theirs} of Personal to read` : ''}`,
    `${humanSize(props.storage.used.value ?? 0)} used${scopes.value?.left ? ' so far' : ''}`,
  ]
  if (going.value) said.push('Doctor is looking')
  else if (look.value) said.push(`Doctor found ${found.value || 'nothing'}, ${timed(look.value.at)}`)
  return said.join(' · ')
})
const heading = useTemplateRef('heading')
defineExpose({ focus: () => heading.value?.focus() })
</script>

<template>
  <div class="row">
    <div class="grow">
      <PageTitle ref="heading" tabindex="-1">Storage, Doctor and backups</PageTitle>
      <div class="muted"><TimedWords :text="line || `Asking for the scopes of ${name}…`" /></div>
    </div>
    <slot />
  </div>
  <div class="tabs">
    <RouterLink :to="pageIn(level, 'storage')">Scopes <span class="count">{{ scopes?.scopes.length ?? '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'storage', 'usage')">Usage <span class="count">{{ scopes ? humanSize(storage.used.value ?? 0) : '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'storage', 'doctor')">Doctor <span class="count">{{ doctor.found.value ?? '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'storage', 'backups')">Backups <span class="count">{{ backups?.backups.length ?? '' }}</span></RouterLink>
    <RouterLink :to="pageIn(level, 'storage', 'trash')">Trash <span class="count">{{ scopes ? number(scopes.trash.entries) : '' }}</span></RouterLink>
  </div>
  <div v-if="notActive(level)" class="personal-note">{{ notActive(level) }}</div>
</template>
