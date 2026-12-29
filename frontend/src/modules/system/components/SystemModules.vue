<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Collection, MagicStick, OfficeBuilding, Refresh, Setting } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { errorMessage, showActionError } from '@/utils/errors'
import { systemApi, type ModulePanel } from '../api'

const sections = [
  { label: 'AI 与周报', icon: MagicStick, keys: ['ai', 'codex', 'handoff', 'agent', 'reports'] },
  { label: '科研协作', icon: Collection, keys: ['meetings', 'projects', 'research', 'achievements'] },
  { label: '实验室', icon: OfficeBuilding, keys: ['equipment', 'specimens', 'inventory', 'procurement'] },
  { label: '资料与日常', icon: Setting, keys: ['knowledge', 'workbench', 'notifications', 'members'] },
]
const panel = ref<ModulePanel>()
const draft = ref<string[] | null>(null)
const busy = ref(false)
const failure = ref('')
const conflict = ref(false)
const selected = computed(() => draft.value ?? panel.value?.defaults ?? [])
const dirty = computed(() => !!panel.value && JSON.stringify(draft.value) !== JSON.stringify(panel.value.enabled))
useUnsavedGuard({}, () => true, () => dirty.value)
const groups = computed(() => sections.map(s => ({
  ...s, items: panel.value?.modules.filter(m => s.keys.includes(m.key)) ?? [],
})))

function fill(data: ModulePanel) {
  panel.value = data
  draft.value = data.enabled
  conflict.value = false
}

async function load() {
  if (busy.value) return
  if (dirty.value && !await ElMessageBox.confirm('将放弃本页尚未保存的选择。', '重新加载', {
    confirmButtonText: '重新加载', cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  busy.value = true
  failure.value = ''
  try {
    fill(await systemApi.modules())
  } catch (e) {
    failure.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
onMounted(load)

const disabled = (key: string) => busy.value || (key === 'handoff' && !selected.value.includes('codex'))
function toggle(key: string, on = !selected.value.includes(key)) {
  if (disabled(key)) return
  const keys = new Set(selected.value)
  if (on) keys.add(key)
  else keys.delete(key)
  if (!keys.has('codex')) keys.delete('handoff')
  draft.value = [...keys].sort()
}

function pilot() {
  draft.value = panel.value!.modules.filter(m => ['ai', 'reports'].includes(m.key)
    || (m.configured && ['codex', 'handoff'].includes(m.key))).map(m => m.key).sort()
}

async function save() {
  if (!panel.value || busy.value || !dirty.value || conflict.value) return
  const before = panel.value.enabled ?? panel.value.defaults
  const closing = (key: string) => before.includes(key) && !selected.value.includes(key)
  const effects = []
  if (!selected.value.length) effects.push('成员将只能使用个人账号功能。')
  if (closing('codex')) effects.push('本地密钥将暂停使用。')
  if (closing('handoff')) effects.push('已授权的设备会断开，再次使用需要从助手重新授权。')
  if (closing('members')) effects.push('课题组的自助注册和审核将暂停。')
  if (effects.length && !await ElMessageBox.confirm(effects.join(''), '确认调整全站功能', {
    type: 'warning', confirmButtonText: '确认保存', cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  busy.value = true
  try {
    fill(await systemApi.saveModules({ enabled: draft.value, revision: panel.value.revision }))
    ElMessage.success('已保存，全站生效')
  } catch (e) {
    if (e instanceof ApiError && e.body.code === 'modules_changed') conflict.value = true
    else showActionError(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section v-loading="busy" aria-label="功能管理" class="modules">
    <PageToolbar :foldable="false">
      <h2>全站开放范围</h2>
      <span v-if="panel" role="status">{{ dirty ? '未保存' : draft === null ? (panel.compact_default ? '部署默认（精简菜单）' : '部署默认') : '自定义' }} · 已选 {{ selected.length }}/{{ panel.modules.length }}</span>
      <template #actions>
        <IconButton label="重新加载" :icon="Refresh" :disabled="busy" @click="load" />
        <el-button type="primary" :disabled="!dirty || busy || conflict" @click="save">保存</el-button>
      </template>
    </PageToolbar>
    <el-alert v-if="failure" :closable="false" type="error" :title="failure" />
    <el-alert v-if="conflict" :closable="false" type="warning" title="其他运维已修改开放范围，请重新加载后再保存。" />
    <template v-if="panel">
      <div class="presets">
        <el-button :disabled="busy" @click="pilot">只开 AI 和周报</el-button>
        <el-button :disabled="busy" @click="draft = panel.modules.map(m => m.key).sort()">全选</el-button>
        <el-button :disabled="busy || draft === null" @click="draft = null">恢复部署默认</el-button>
      </div>
      <div class="groups">
        <section v-for="group in groups" :key="group.label" :aria-label="group.label">
          <h3><el-icon><component :is="group.icon" /></el-icon>{{ group.label }}</h3>
          <div class="choices">
            <div v-for="item in group.items" :key="item.key" class="choice">
              <label :for="'feature-' + item.key" @click.prevent="toggle(item.key)">{{ item.label }}</label>
              <span v-if="item.key === 'handoff' && !selected.includes('codex')">需本地 Codex</span>
              <router-link v-else-if="!item.configured" :to="{ name: 'system-ai', query: { tab: 'settings' } }">待配置</router-link>
              <el-switch :id="'feature-' + item.key" :aria-label="item.label" :model-value="selected.includes(item.key)"
                :disabled="disabled(item.key)" @keydown.space.prevent="toggle(item.key)"
                @change="toggle(item.key, $event === true)" />
            </div>
          </div>
        </section>
      </div>
    </template>
  </section>
</template>

<style scoped>
.modules { min-height: 180px; }
.choice a { font-size: var(--el-font-size-small); }
h2 { margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
span, h3 { color: var(--lab-text-3); font-size: var(--el-font-size-small); }
.presets { display: flex; flex-wrap: wrap; gap: 8px; margin: 4px 0 22px; }
.presets .el-button { margin: 0; }
.groups { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 22px 28px; }
h3 { display: flex; align-items: center; gap: 6px; margin: 0 0 8px 4px; font-weight: 600; }
h3 .el-icon { font-size: var(--el-font-size-medium); }
.choices { padding: 0 16px; border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg); }
.choice { display: flex; align-items: center; gap: 8px; min-height: 48px; }
.choice + .choice { border-top: 1px solid var(--lab-border); }
.choice label { flex: 1; padding: 12px 0; cursor: pointer; }
.choice:has(input:disabled) label { cursor: default; }
@media (max-width: 900px) {
  .groups { grid-template-columns: 1fr; }
}
@media (max-width: 480px) {
  .presets { gap: 6px; }
  .presets .el-button { padding-inline: 10px; }
  .choices { padding: 0 12px; }
}
</style>
