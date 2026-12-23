<script setup lang="ts">
// Every tenant, active and archived, and personal: make one, archive one that is finished, and
// bring it back. Global shows the same, and changes nothing.
import { nextTick, ref, shallowRef, useTemplateRef } from 'vue'
import { RouterLink, useRouter } from 'vue-router'
import KeyButton from '../../components/KeyButton.vue'
import { focusIfLost } from '../../focus'
import { pageIn, withQuery } from '../../levels'
import { changed } from '../../notices'
import ArchiveBox from './ArchiveBox.vue'
import NewTenant from './NewTenant.vue'
import type { Changed, Tenant } from './shapes'
import { openRun, useArchiving, useGroups, useTenants } from './tenants'
import TenantTable from './TenantTable.vue'

const props = defineProps<{ level?: string }>()
const router = useRouter()
const { tenants, now, failure } = useTenants()
const { active, archived, mine, line } = useGroups(() => tenants.value)
const { archive, bringBack, making } = useArchiving(now)

const asking = shallowRef<Tenant | null>(null)
const box = useTemplateRef('box')
/** The row of a tenant that was archived or brought back is in another table, and the button that
 * did it is gone. */
async function follow({ name }: Tenant, done: Promise<unknown>): Promise<void> {
  await done
  await nextTick()
  const row = [...box.value?.querySelectorAll<HTMLElement>('[data-tenant]') ?? []].find((one) => one.dataset.tenant === name)
  focusIfLost(row?.querySelector('a'))
}
function archiveIt(tenant: Tenant): void {
  asking.value = null
  void follow(tenant, archive(tenant))
}

const adding = ref(false)
async function made(tenant: Changed): Promise<void> {
  adding.value = false
  await now()
  await router.push(withQuery(pageIn(props.level ?? null, 'tenants', tenant.name), { new: 'yes' }))
  changed(`Made ${tenant.name}. It has a place in the level switcher now`, undefined, openRun(router, tenant.name, tenant.run_id))
}
</script>

<template>
  <section ref="box" class="page">
    <div class="row">
      <div class="grow">
        <h1>Tenants and settings</h1>
        <div class="muted">{{ tenants ? line : failure ? 'The tenants can’t be shown now.' : 'Asking for the tenants…' }}</div>
      </div>
      <KeyButton v-if="level" keys="Alt+N" look="main" @press="adding = true">New tenant</KeyButton>
    </div>
    <div v-if="!level" class="form-row">
      <span class="grow"><b>Global is read-only.</b> Make, archive or bring back a tenant from Personal.</span>
      <RouterLink class="button" :to="pageIn('personal', 'tenants')">Open in Personal</RouterLink>
    </div>
    <NewTenant v-if="adding" :tenants="tenants ?? []" @made="made" @cancel="adding = false" />
    <ArchiveBox v-if="asking" :tenant="asking" @keep="asking = null" @act="archiveIt(asking)" />
    <template v-if="tenants">
      <section class="group" aria-label="Active">
        <div class="row tight"><h2>Active</h2><span class="muted small">Open for work</span></div>
        <TenantTable v-if="active.length" :level="level" of="Tenant" :tenants="active" :making="making" @archive="asking = $event" />
        <p v-else class="none">No active tenant. Make one, or bring back one that is archived.</p>
      </section>
      <section class="group" aria-label="Archived">
        <div class="row tight"><h2>Archived</h2><span class="muted small">Finished: everything can be read, nothing can be changed</span></div>
        <TenantTable v-if="archived.length" :level="level" of="Tenant" :tenants="archived" :making="making" @back="follow($event, bringBack($event))" />
        <p v-else class="none">Nothing archived. When the work for a tenant is done, archive it: it stays readable, and can be brought back.</p>
      </section>
      <section v-if="mine.length" class="group" aria-label="Your own level">
        <div class="row tight"><h2>Your own level</h2><span class="muted small">Never archived</span></div>
        <TenantTable :level="level" of="Level" :tenants="mine" :making="making" />
      </section>
      <section class="card" aria-label="The global schedule">
        <div class="row">
          <span class="grow">
            <b>In the global schedule a tenant is always busy-only.</b> Global shows when a tenant’s entry is
            and how long it lasts, never what it is. Personal’s entries show in full. There is no
            setting that changes this.
          </span>
          <RouterLink class="button small" :to="pageIn(null)">See the global schedule</RouterLink>
        </div>
      </section>
      <p class="muted small">Reading this page records no run.</p>
    </template>
  </section>
</template>
