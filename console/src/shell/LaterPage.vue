<script setup lang="ts">
// Where a screen that is not built yet will be.
import { RouterLink, useRouter } from 'vue-router'
import KeyButton from '../components/KeyButton.vue'
import { pageIn } from '../levels'
import { FIRST, type Screen } from '../screens'

defineProps<{ level: string; screen: Screen }>()
const router = useRouter()
</script>

<template>
  <section class="middle">
    <div class="card roomy">
      <div class="muted">Screen {{ screen.number }}</div>
      <h1>{{ screen.label }}</h1>
      <p>This screen is not built yet.</p>
      <p class="muted">What it is for: {{ screen.about }}</p>
      <div class="row">
        <KeyButton keys="Alt+B" @press="router.back()">Back</KeyButton>
        <RouterLink :to="pageIn(level, FIRST.path)">{{ FIRST.label }}</RouterLink>
      </div>
    </div>
  </section>
</template>
