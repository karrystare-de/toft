<script setup lang="ts">
// The look of the console (`look.ts`), at the foot of the menu. No key of its own: Ctrl+K has it too.
import KeyButton from '../components/KeyButton.vue'
import { look, LOOKS, pick } from '../look'
</script>

<template>
  <div class="look-switch">
    <span id="look-name" class="look-name">Look, for all levels</span>
    <div class="look" role="group" aria-labelledby="look-name">
      <KeyButton v-for="one in LOOKS" :key="one.look" alike look="segment" :current="one.look === look" @press="pick(one.look)">{{ one.label }}</KeyButton>
    </div>
  </div>
</template>
