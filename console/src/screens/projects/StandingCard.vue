<script setup lang="ts">
// Where a project stands: how the last lint and test went, git, its Python and its packages.
import { computed } from 'vue'
import { RouterLink } from 'vue-router'
import type { Issue } from '../../api'
import WarningList from '../../components/WarningList.vue'
import { pageIn } from '../../levels'
import { visible } from '../../text'
import { ago, startedAt, wholeMoment } from '../../time'
import { many, number } from '../lakes/words'
import type { Project } from './shapes'
import { askedOf, gitOf } from './words'
import WentWord from './WentWord.vue'

const props = defineProps<{ level: string; project: Project; warnings: Issue[] }>()
const SHOWN = 6 // changed files
const lasts = computed(() => ([['Last lint', props.project.last.lint], ['Last test', props.project.last.test]] as const))
const changes = computed(() => props.project.git?.changes.slice(0, SHOWN) ?? [])
const packages = computed(() => {
  const { packages: found } = props.project
  if (found) return `${many(found.length, 'package')} from uv.lock`
  return props.warnings.some(({ code }) => code === 'NOT_LOCKED') ? 'no uv.lock yet: Lock again makes it' : 'its uv.lock can’t be read'
})
const rest = computed(() => (props.project.git?.changed ?? 0) - changes.value.length)
</script>

<template>
  <section class="card" aria-label="Status">
    <div class="row"><h2>Status</h2><span class="muted small">read from the project’s own files, and from run history</span></div>
    <div class="project-tiles">
      <div v-for="[label, went] in lasts" :key="label">
        <span class="choices-name bare">{{ label }}</span>
        <template v-if="went">
          <WentWord :went="went" />
          <span class="muted small" :title="wholeMoment(went.finished_at)">{{ ago(went.finished_at) }} · <RouterLink :to="pageIn(level, 'runs', went.run_id)">its run<span class="hidden"> ({{ label }})</span></RouterLink></span>
        </template>
        <span v-else class="muted">not run by toft</span>
      </div>
      <div>
        <span class="choices-name bare">Git</span>
        <span v-if="project.git" class="mono">{{ visible(gitOf(project.git)) }}</span>
        <span v-else class="muted">can’t be read</span>
      </div>
      <div>
        <span class="choices-name bare">Python</span>
        <span>{{ visible(project.python.pinned ?? 'not pinned') }}</span>
        <span class="muted small">{{ project.python.venv ? `its venv has ${visible(project.python.venv)}` : 'no venv yet: Sync makes it' }}</span>
        <span class="muted small">{{ packages }}</span>
      </div>
    </div>
    <ul v-if="changes.length" class="project-changes" aria-label="Changed files">
      <li v-for="change in changes" :key="change.path"><span class="muted">{{ change.what }}</span> <span class="mono">{{ visible(change.path) }}</span></li>
      <li v-if="rest > 0" class="muted">and {{ number(rest) }} more</li>
    </ul>
    <p class="small muted">
      <template v-if="project.git?.last">Last commit <span class="mono">{{ visible(project.git.last.id) }}</span> <span :title="wholeMoment(project.git.last.at)">{{ startedAt(project.git.last.at) }}</span>: {{ visible(project.git.last.subject) }}<br></template>
      <template v-if="project.port">Debug port <span class="mono">127.0.0.1:{{ project.port }}</span><br></template>
      <template v-if="project.outdated">
        Newer releases: {{ askedOf(project.outdated) }} (<RouterLink :to="pageIn(level, 'runs', project.outdated.run_id)">its run<span class="hidden"> (newer releases)</span></RouterLink>)
        <span v-for="one in project.outdated.packages.slice(0, SHOWN)" :key="one.name" class="project-newer"><span class="mono">{{ visible(one.name) }}</span> {{ visible(one.installed) }} → {{ visible(one.newest) }}</span>
        <span v-if="project.outdated.packages.length > SHOWN">and {{ number(project.outdated.packages.length - SHOWN) }} more</span>
      </template>
      <template v-else>Newer releases: never asked. More has <b>Show outdated packages</b>, which asks the index.</template>
      <template v-if="project.missing?.length"><br>It lacks parts of the template: {{ visible(project.missing.join(', ')) }}. <b>Update from template…</b> shows what it would add.</template>
    </p>
    <WarningList :warnings="warnings" />
  </section>
</template>
