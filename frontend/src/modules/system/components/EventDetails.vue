<script setup lang="ts">
import { systemApi, type AdminEvent, type EventPage, type EventResult } from '../api'
import { usePagedList } from '@/composables/usePagedList'
import type { TagType } from '@/utils/format'

const props = defineProps<{
  row: AdminEvent
  outcomes: EventPage['outcomes']
  colors: Record<EventResult, TagType>
  when: Intl.DateTimeFormat
}>()
const batch = props.row.totals ? usePagedList(systemApi.events, { batch: props.row.batch }) : null
</script>

<template>
  <section class="details" :aria-label="batch ? '整批操作' : '操作详情'">
    <strong>{{ row.actor }} #{{ row.actor_id }}</strong>
    <span v-if="row.group_id"> · {{ row.group }} #{{ row.group_id }}</span>
    <div v-loading="batch?.loading.value">
      <div v-for="item in batch ? batch.items.value : [row]" :key="item.id" class="record">
        <div v-if="item.target_id" class="member">
          <b>{{ item.target || '成员' }} #{{ item.target_id }}</b>
          <template v-if="batch">
            <time>{{ when.format(new Date(item.at)) }}</time>
            <el-tag class="status-tag" :type="colors[item.outcome]">{{ outcomes[item.outcome] }}</el-tag>
          </template>
        </div>
        <div v-for="c in item.changes" :key="c.field" class="diff">
          <span>{{ c.field }}</span>
          <div><span v-if="c.old != null">{{ c.old }} → </span>{{ c.new ?? '已清除' }}</div>
        </div>
      </div>
    </div>
    <el-pagination v-if="batch" v-model:current-page="batch.page.value" :total="batch.count.value"
      :page-size="20" layout="total, prev, pager, next" hide-on-single-page />
  </section>
</template>

<style scoped>
.details { padding: 16px; background: var(--lab-bg-subtle); overflow-wrap: anywhere; }
.record { padding-top: 12px; }
.record + .record { border-top: 1px solid var(--lab-border); margin-top: 12px; }
.member { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
time { font-size: var(--lab-caption); color: var(--lab-text-3); }
.diff { display: grid; grid-template-columns: minmax(78px, 18%) 1fr; gap: 12px; padding-top: 6px; }
.diff span { color: var(--lab-text-3); }
</style>
