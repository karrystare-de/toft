<script setup lang="ts">
import { computed, useTemplateRef, watchEffect } from 'vue'
import { RouterLink, RouterView, useRoute } from 'vue-router'
import EmptyState from './components/EmptyState.vue'
import ErrorBox from './components/ErrorBox.vue'
import NoticeBar from './components/NoticeBar.vue'
import { firstLevel, labelOf, loadStart, start } from './levels'
import { usePoll } from './poll'
import { FIRST } from './screens'
import SideNav from './shell/SideNav.vue'
import TopBar from './shell/TopBar.vue'
import { visible } from './text'
import { title } from './title'

const route = useRoute()
const main = useTemplateRef('main')
const inGlobal = computed(() => route.path.startsWith('/global'))
/** The level this page is in; null in Global. */
const level = computed(() => {
  if (inGlobal.value) return null
  const named = route.params.level
  return typeof named === 'string' ? named : start.value && firstLevel(start.value)
})
const known = computed(
  () => inGlobal.value || !route.params.level || !!start.value?.levels.some((l) => l.name === level.value),
)

// tenants come and go while the console runs
const { failure, now } = usePoll({
  ask: loadStart,
  got: (answer) => { start.value = answer },
  every: () => 30_000,
})

watchEffect(() => {
  const of = title.value ?? (route.meta.title as string | undefined)
  document.title = [of, level.value && labelOf(level.value), 'toft']
    .filter((part) => typeof part === 'string').map((part) => visible(part)).join(' · ')
})
</script>

<template>
  <a class="skip" href="#main" @click.prevent="main?.focus()">Skip to the page</a>
  <SideNav :level="level" />
  <div class="beside">
    <TopBar v-if="start" :level="level" :known="known" />
    <main id="main" ref="main" tabindex="-1">
      <section v-if="failure" class="page"><ErrorBox :issue="failure" retry @retry="now" /></section>
      <template v-if="start">
        <!-- made anew for each level and page, so nothing of one stays for another -->
        <RouterView v-if="known" :key="route.path" />
        <section v-else class="page">
          <EmptyState :title="`There is no level ${visible(level ?? '')}`">
            <span>It may have been removed. Make a tenant with <code>toft tenant create NAME</code>, or open one of these:</span>
            <span class="row">
              <RouterLink v-for="one in start.levels" :key="one.name" :to="`/l/${encodeURIComponent(one.name)}/${FIRST.path}`">
                {{ visible(labelOf(one.name)) }}
              </RouterLink>
            </span>
          </EmptyState>
        </section>
      </template>
    </main>
  </div>
  <NoticeBar />
</template>
