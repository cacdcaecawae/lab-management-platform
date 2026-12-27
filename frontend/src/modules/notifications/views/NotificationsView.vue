<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { useNav } from '@/layouts/nav'
import { useAuthStore } from '@/stores/auth'
import { useRouter } from 'vue-router'
import { notificationsApi, type SiteNotification } from '@/api/notifications'
import { usePagedList } from '@/composables/usePagedList'
import { useNotificationsStore } from '@/stores/notifications'
import { showError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import PageToolbar from '@/components/PageToolbar.vue'
import { Finished } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const router = useRouter()
const store = useNotificationsStore()
// the sidebar's groups (backend core/notification_views.py MODULE_PATHS)
const auth = useAuthStore()
const { modules } = useNav()
const channels = computed(() => Object.fromEntries(modules.value
  .filter(m => ['projects', 'research', 'reporting', 'lab', 'money', 'members'].includes(m.key))
  .map(m => [m.key === 'reporting' ? 'reports' : m.key, m.label])))
const filters = reactive({ unread: '' as 1 | '', module: '' })
const readLabel = computed(() => filters.module ? `将“${channels.value[filters.module]}”全部标为已读` : '全部标为已读')
const emptyText = computed(() => filters.unread ? '暂无未读通知' : filters.module ? '没有符合条件的通知' : '暂无通知')
const busy = ref(false)
const { items, count, page, pageSize, loading, load } = usePagedList(notificationsApi.list, filters)
watch(() => auth.user?.modules, () => {
  if (!auth.showModule('notifications')) return
  if (filters.module && !channels.value[filters.module]) filters.module = ''
  else if (page.value !== 1) page.value = 1
  else void load()
})

async function open(item: SiteNotification) {
  if (busy.value) return
  busy.value = true
  try {
    if (!item.read_at) await notificationsApi.read(item.id)
    void store.refresh()
    // Stored notifications contain only the project path, including those sent before this fix.
    const assigned = item.title === '有任务分配给你' && /^\/projects\/\d+$/.test(item.link)
    await router.push(assigned ? { path: item.link, query: { tab: 'tasks' } } : item.link)
  } catch (err) {
    showError(err)
  } finally {
    busy.value = false
  }
}

async function markRead(item: SiteNotification) {
  if (busy.value) return
  busy.value = true
  try {
    Object.assign(item, await notificationsApi.read(item.id))
    void store.refresh()
    if (filters.unread) {
      // The last result on the last page just disappeared. DRF returns 404 for that page.
      if (page.value > 1 && items.value.length === 1) page.value--
      else await load()
    }
  } catch (err) {
    showError(err)
  } finally {
    busy.value = false
  }
}

async function readAll() {
  if (busy.value) return
  busy.value = true
  try {
    await notificationsApi.readAll(filters.module)
    void store.refresh()
    if (page.value === 1) await load()
    else page.value = 1
  } catch (err) {
    showError(err)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <el-card v-loading="loading" class="card">
    <PageToolbar :foldable="false">
      <el-select v-if="Object.keys(channels).length" v-model="filters.module" class="module-filter" placeholder="全部模块" aria-label="模块" :disabled="busy" clearable>
        <el-option v-for="(label, key) in channels" :key="key" :label="label" :value="key" />
      </el-select>
      <el-checkbox v-model="filters.unread" :true-value="1" false-value="" :disabled="busy">仅未读</el-checkbox>
      <template #actions>
        <IconButton :icon="Finished" :label="readLabel" :disabled="busy || loading || !count" @click="readAll" />
      </template>
    </PageToolbar>
    <el-empty v-if="!items.length" :description="emptyText" />
    <ul v-else class="notifications">
      <li v-for="item in items" :key="item.id">
        <div class="summary">
          <el-button link type="primary" class="title" :disabled="busy" @click="open(item)">{{ item.title }}</el-button>
          <el-tag v-if="!item.read_at" class="status-tag" type="primary" disable-transitions>未读</el-tag>
        </div>
        <p v-if="item.body" class="pre">{{ item.body }}</p>
        <time :datetime="item.created_at">{{ formatTime(item.created_at) }}</time>
        <el-button v-if="!item.read_at" link class="mark" :disabled="busy" @click="markRead(item)">标为已读</el-button>
      </li>
    </ul>
    <el-pagination v-if="count > pageSize" v-model:current-page="page" class="pager" layout="prev, pager, next" :disabled="busy" :page-size="pageSize" :total="count" />
  </el-card>
</template>

<style scoped>
.notifications { list-style: none; margin: 0; padding: 0; }
.notifications li {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto auto;
  align-items: center;
  gap: 4px 16px;
  padding: 12px 0;
}
.notifications li + li { border-top: 1px solid var(--lab-border); }
.summary { display: flex; align-items: center; gap: 8px; }
.title { white-space: normal; text-align: left; overflow-wrap: anywhere; }
.notifications p { grid-column: 1; grid-row: 2; color: var(--lab-text-2); }
.notifications time { grid-row: 1; grid-column: 2; color: var(--lab-text-3); }
.mark { grid-row: 1; grid-column: 3; }
@media (max-width: 768px) {
  .module-filter { flex: 1; min-width: 120px; }
  .notifications li { grid-template-columns: minmax(0, 1fr) auto; gap: 8px; }
  .summary, .notifications p { grid-column: 1 / -1; }
  .notifications time { grid-row: 3; grid-column: 1; }
  .mark { grid-row: 3; grid-column: 2; min-height: 32px; }
}
</style>
