<script setup lang="ts">
// toft was updated while this page was open: what to do, and whether what was typed here is kept.
import { computed } from 'vue'
import { isOlder } from '../api'
import { someFail } from '../sending'
import { unsavedNow } from '../unsaved'

const isOnlyHere = computed(() => someFail() || unsavedNow.size > 0)
</script>

<template>
  <p v-if="isOlder" class="note" role="alert">
    <b>toft was updated: reload this page (<kbd>F5</kbd>)<template v-if="isOnlyHere">, but copy first what you typed that is not kept</template>.</b>
    {{ isOnlyHere ? 'A box says so where you typed it, or below.' : 'Every draft is kept; a form that has none starts anew.' }}
    Until then some of it may not work any more.
  </p>
</template>
