<script setup lang="ts">
// Whether a profile has a secret, and how long the one that was copied stays on the clipboard. The
// secret itself is nowhere here: the page never gets it.
import { computed } from 'vue'
import KeyButton from '../../components/KeyButton.vue'
import WarningList from '../../components/WarningList.vue'
import { ENDED, held } from './clipboard'
import { KEYS } from './keys'
import type { Profile } from './shapes'
import { visible } from '../../text'
import { SECRETS } from './words'

/** `what`: what a secret of its platform is, in words; null on one that needs none. */
const props = defineProps<{ level: string; one: Profile; what: string | null; fixed: string | null; making: string | null; cannotGive: string | null }>()
const emit = defineEmits<{ copy: []; give: [] }>()
const what = computed(() => visible(props.what ?? 'a secret'))
const said = computed(() => ({
  set: `It is ${what.value}, in the OS keyring. The console never gets it, so it can’t show it.`,
  not_set: `It has none yet. Give it ${what.value} if the system asks for one.`,
  gone: 'The profile says it has one, and the OS keyring has no entry for it. Give it again.',
  needs_none: 'A file on this machine needs no login.',
  deleted: 'Deleted from the OS keyring when the profile was archived.',
}[props.one.secret]))
const mine = computed(() => (held.value?.level === props.level && held.value.profile === props.one.name && !props.one.archived_at ? held.value : null))
</script>

<template>
  <section class="card" aria-label="Secret">
    <div class="row vault-head"><h2 class="grow">Secret</h2><span class="vault-secret" :class="SECRETS[one.secret].look">{{ SECRETS[one.secret].said }}</span></div>
    <p class="small">{{ said }}</p>
    <div v-if="mine" class="vault-clip">
      <template v-if="mine.state === 'on'">
        <!-- not a status: a screen reader would say each second of it; the notice said that it is there -->
        <span><b>On the clipboard for {{ mine.left }} s more.</b> Paste it where you need it. It stays out of clipboard history and cloud sync.</span>
        <progress :max="mine.of" :value="mine.left" aria-label="How long it stays on the clipboard" />
        <WarningList :warnings="mine.warnings ?? []" />
      </template>
      <span v-else>{{ ENDED[mine.state](visible(one.name)) }}.</span>
    </div>
    <div v-if="!fixed && !one.archived_at && one.secret !== 'needs_none'" class="row">
      <KeyButton v-if="one.secret === 'set'" :keys="KEYS.copy" :unavailable="making" @press="emit('copy')">Copy without showing</KeyButton>
      <KeyButton :keys="KEYS.secret" :unavailable="cannotGive" @press="emit('give')">{{ one.secret === 'set' ? 'Give a new one' : 'Give it one' }}</KeyButton>
    </div>
  </section>
</template>
