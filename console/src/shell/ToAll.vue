<script setup lang="ts">
// The way to all levels: the name toft, at the top of the menu, and its sign alone in the header while the menu
// is not there. It does what its key does (`TopBar.vue`).
import { useRouter } from 'vue-router'
import { ACTS } from '../acts'
import KeyHint from '../components/KeyHint.vue'
import { openLevel } from '../goto'
import { ariaKeys } from '../keys'
import { pageIn } from '../levels'
import { byClick } from '../links'

/** `level`: the one that the page is in; null at Global. */
const props = defineProps<{ level: string | null; inHeader?: boolean }>()
const router = useRouter()
const go = byClick(() => openLevel(router, null, props.level))
</script>

<template>
  <a :href="pageIn(null)" :class="inHeader ? 'button icon to-all' : 'brand-link'" aria-label="toft, all levels" :aria-keyshortcuts="ariaKeys(ACTS.global)" :aria-current="level === null || undefined" @click="go">
    <svg viewBox="0 0 24 24" aria-hidden="true">
      <rect x="2" y="2" width="20" height="20" rx="6" /><path d="M7 9h10M7 13h6M7 17h8" />
    </svg>
    <template v-if="!inHeader"><b>toft</b><span class="muted">{{ level === null ? 'all levels' : 'console' }}</span></template>
    <span class="tip">All levels <KeyHint act="global" /></span>
  </a>
</template>
