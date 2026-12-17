<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { bookingsApi, equipmentApi } from '../api'
import { docsApi } from '@/modules/knowledge/api'
import type { Booking, Doc, EquipmentDetail } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { CONDITION_LABELS, DOC_CATEGORY_LABELS, formatPeriod, formatTime } from '@/utils/format'
import { errorMessage, showError } from '@/utils/errors'
import StatusTag from '@/components/StatusTag.vue'
import HistoryDrawer from '@/components/HistoryDrawer.vue'
import EquipmentFormDialog from '../components/EquipmentFormDialog.vue'
import PageHeader from '@/components/PageHeader.vue'
import { Clock, Edit, Printer } from '@element-plus/icons-vue'
import IconButton from '@/components/IconButton.vue'

const auth = useAuthStore()
const route = useRoute()
const router = useRouter()
const id = Number(route.params.id)
const equipment = ref<EquipmentDetail | null>(null)
const loadError = ref('') // replaces the page; 404 reads 记录不存在或无权查看
const editing = ref(false)
const historyOpen = ref(false)

const docs = ref<Doc[]>([])
// Scanned at the bench: my booking of this device that is under way or ended lately without a usage report.
const toReport = ref<Booking | null>(null)
const latestPhotoUsage = computed(() => equipment.value?.recent_usage.find((u) => u.report?.photo_url) ?? null)

async function load() {
  try {
    equipment.value = await equipmentApi.get(id)
  } catch (e) {
    loadError.value = errorMessage(e)
    return
  }
  bookingsApi.page({ equipment: id, mine: 1, reportable: 1, page_size: 1 }).then(
    (page) => (toReport.value = page.results[0] ?? null),
    () => undefined, // only a shortcut: the bookings page still has it
  )
}
watch(() => equipment.value && auth.showModule('knowledge'), async enabled => {
  if (!enabled) return
  try {
    // the device's SDKs, manuals, procedures... from the knowledge base (shortcut: the latest 20)
    docs.value = (await docsApi.list({ equipment: id })).results
  } catch (e) {
    showError(e) // the device is still shown, without its 资料
  }
})

load()
</script>

<template>
  <el-result v-if="loadError" icon="warning" :title="loadError">
    <template #extra><el-button @click="router.push({ name: 'equipment' })">返回设备台账</el-button></template>
  </el-result>
  <template v-else-if="equipment">
    <el-card class="card">
      <template #header>
        <PageHeader :back="{ name: 'equipment' }">
          <template #title><span class="code">{{ equipment.code }}</span> {{ equipment.name }}</template>
          <IconButton :icon="Clock" label="修改历史" @click="historyOpen = true" />
          <IconButton v-if="auth.isManager" :icon="Printer" label="打印标签" @click="router.push({ name: 'labels', query: { type: 'equipment', ids: String(equipment.id) } })" />
          <IconButton v-if="auth.isManager" :icon="Edit" label="编辑设备" @click="editing = true" />
          <el-button :type="toReport ? 'default' : 'primary'" @click="router.push({ name: 'bookings', query: { equipment: equipment.id } })">预约</el-button>
          <el-button v-if="toReport" type="primary" @click="router.push({ name: 'bookings', query: { booking: toReport.id } })">登记本次使用</el-button>
        </PageHeader>
      </template>
      <el-descriptions :column="2" border>
        <el-descriptions-item label="状态">
          <div class="actions">
            <StatusTag :status="equipment.status" />
            <el-tag v-if="equipment.in_use" class="status-tag" type="primary" disable-transitions>使用中</el-tag>
          </div>
        </el-descriptions-item>
        <el-descriptions-item label="型号">{{ equipment.model }}</el-descriptions-item>
        <el-descriptions-item label="类别">{{ equipment.category }}</el-descriptions-item>
        <el-descriptions-item label="存放位置">{{ equipment.location }}</el-descriptions-item>
        <el-descriptions-item label="保管人">{{ equipment.custodian?.name }}</el-descriptions-item>
        <el-descriptions-item label="购置日期">{{ equipment.purchase_date }}</el-descriptions-item>
        <el-descriptions-item label="下次校准日期">{{ equipment.calibration_due }}</el-descriptions-item>
        <el-descriptions-item label="更新时间">{{ formatTime(equipment.updated_at) }}</el-descriptions-item>
        <el-descriptions-item v-if="latestPhotoUsage?.report?.photo_url" label="最近使用实拍" :span="2">
          <div class="photo-clue">
            <el-image
              class="clue-thumb"
              :src="latestPhotoUsage.report.photo_url"
              :preview-src-list="[latestPhotoUsage.report.photo_url]"
              preview-teleported
              fit="cover"
              alt="最近使用实拍"
            />
            <div>
              <div>{{ latestPhotoUsage.user.name }} · {{ formatTime(latestPhotoUsage.report.reported_at) }}</div>
              <div v-if="latestPhotoUsage.report.description" class="muted">{{ latestPhotoUsage.report.description }}</div>
            </div>
          </div>
        </el-descriptions-item>
        <el-descriptions-item label="采购申请" :span="2">
          <!-- the request is private to its applicant and supervisors: others see the code only -->
          <RouterLink v-if="equipment.purchase && auth.isFinance && auth.showModule('purchases')" class="code" :to="{ name: 'purchase-detail', params: { id: equipment.purchase.id } }">
            {{ equipment.purchase.code }}
          </RouterLink>
          <span v-else class="code">{{ equipment.purchase?.code }}</span>
        </el-descriptions-item>
        <el-descriptions-item label="备注" :span="2"><pre class="pre">{{ equipment.notes }}</pre></el-descriptions-item>
      </el-descriptions>
    </el-card>

    <el-card v-if="auth.showModule('knowledge')" class="card">
      <template #header>
        <div class="actions">
          <span>资料</span>
          <span class="grow" />
          <el-button link type="primary" @click="router.push({ name: 'knowledge', query: { equipment: id } })">在知识库中查看</el-button>
        </div>
      </template>
      <ul v-if="docs.length" class="docs">
        <li v-for="d in docs" :key="d.id">
          <el-tag size="small" disable-transitions>{{ DOC_CATEGORY_LABELS[d.category] }}</el-tag>
          <RouterLink :to="{ name: 'knowledge', query: { equipment: id, doc: d.id } }" class="file-link">{{ d.title }}</RouterLink>
          <a v-if="d.latest" :href="d.latest.url" target="_blank" rel="noopener" class="file-link muted">{{ d.latest.name }}（第 {{ d.latest.number }} 版）</a>
        </li>
      </ul>
      <p v-else class="muted">知识库里还没有这台设备的资料</p>
    </el-card>

    <el-card class="card" header="最近使用记录">
      <el-table :data="equipment.recent_usage" empty-text="暂无使用记录">
        <el-table-column label="时间" min-width="170">
          <template #default="{ row }">{{ formatPeriod(row.start_at, row.end_at) }}</template>
        </el-table-column>
        <el-table-column label="使用人" min-width="80">
          <template #default="{ row }">{{ row.user.name }}</template>
        </el-table-column>
        <el-table-column label="项目" min-width="110">
          <template #default="{ row }">{{ row.project?.name }}</template>
        </el-table-column>
        <el-table-column prop="purpose" label="用途" min-width="120" show-overflow-tooltip />
        <el-table-column label="使用后状况" min-width="220">
          <template #default="{ row }">
            <span v-if="!row.report" class="muted">未登记</span>
            <div v-else class="report">
              <el-tag class="status-tag" :type="row.report.condition === 'abnormal' ? 'danger' : 'success'" disable-transitions>
                {{ CONDITION_LABELS[row.report.condition] }}
              </el-tag>
              <span v-if="row.report.description">{{ row.report.description }}</span>
              <el-image
                v-if="row.report.photo_url"
                class="row-thumb"
                :src="row.report.photo_url"
                :preview-src-list="[row.report.photo_url]"
                preview-teleported
                fit="cover"
                alt="使用照片"
              />
            </div>
          </template>
        </el-table-column>
      </el-table>
    </el-card>
    <EquipmentFormDialog v-model="editing" :equipment="equipment" @saved="load" @stale="load" />
    <HistoryDrawer v-model="historyOpen" :load="() => equipmentApi.history(id)" />
  </template>
</template>

<style scoped>
.report {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.muted {
  color: var(--el-text-color-secondary);
}
.grow {
  flex: 1;
}
.docs {
  margin: 0;
  padding: 0;
  list-style: none;
}
.docs li {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
  padding: 6px 0;
}
.photo-clue {
  display: flex;
  align-items: center;
  gap: 12px;
}
.clue-thumb {
  width: 72px;
  height: 72px;
  flex: none;
  border-radius: var(--lab-radius);
  border: 1px solid var(--lab-border);
  cursor: zoom-in;
}
.row-thumb {
  width: 36px;
  height: 36px;
  flex: none;
  border-radius: var(--el-border-radius-small);
  border: 1px solid var(--lab-border);
  cursor: zoom-in;
}
</style>
