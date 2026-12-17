<script setup lang="ts">
import { computed, reactive, ref, toRaw, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Connection, Delete, RefreshLeft } from '@element-plus/icons-vue'
import { ApiError } from '@/api/client'
import IconButton from '@/components/IconButton.vue'
import PageToolbar from '@/components/PageToolbar.vue'
import { useUnsavedGuard } from '@/composables/useUnsavedGuard'
import { showActionError } from '@/utils/errors'
import { systemApi, type AIService, type GatewayChecks, type GatewayWrite } from '../api'
import { latency, resultLabel } from '@/utils/aiStatus'

const props = defineProps<{ panel: AIService }>()
const emit = defineEmits<{ saved: [data: AIService]; cancel: []; reload: [] }>()
const { interval, monitor_model: monitored, ...options } = structuredClone(toRaw(props.panel.options))
const fresh = !props.panel.managed && !props.panel.has_admin_key && !props.panel.has_web_key
const draft = reactive<GatewayWrite>({ ...options, unified: !!options.unified || fresh, revision: props.panel.revision, web_key: '', admin_key: '' })
const original = JSON.stringify(draft)
const dirty = computed(() => JSON.stringify(draft) !== original)
useUnsavedGuard(draft, () => true)
const local = computed(() => draft.url === props.panel.local_url)
const pending = ref<'check' | 'save'>()
const checks = ref<GatewayChecks>()
const conflict = ref(false)
const keys = [
  { field: 'admin_key', name: '网关管理密钥', has: props.panel.has_admin_key, changed: props.panel.new_admin_url, result: 'admin' },
  { field: 'web_key', name: '网页调用密钥', has: props.panel.has_web_key, changed: props.panel.new_web_url, result: 'web' },
] as const
const shared = computed(() => !!draft.unified)
const modelOptions = computed(() => shared.value ? checks.value?.admin.models : checks.value?.web.models)
const scopes = [
  { field: 'web_groups', name: '网页 AI' },
  { field: 'codex_groups', name: '本地 Codex' },
  { field: 'handoff_groups', name: '手机接续' },
] as const
const groups = computed(() => props.panel.groups.filter(g => draft.codex_groups.includes(g.id)))
const changed = computed(() => draft.url !== options.url)
const needKey = computed(() => keys.some(k => k.has && (k.changed || changed.value) && draft[k.field] === ''))
const stopping = computed(() => interval && (changed.value || draft.web_key !== '' || !draft.models.includes(monitored)))
const hasKey = computed(() => keys.some(k => draft[k.field] || (draft[k.field] === '' && k.has)))
const pools = computed(() => checks.value?.admin.pools ?? [])
const checkedScope = ref('')
const scope = () => JSON.stringify([draft.pool, draft.codex_models])

watch(() => [shared.value, draft.models, draft.web_groups], () => {
  if (shared.value) {
    draft.codex_models = [...draft.models]
    draft.codex_groups = [...draft.web_groups]
  }
}, { immediate: true, deep: true })
function unify() {
  draft.models = draft.codex_models.length ? draft.codex_models : draft.models.filter(m => m.includes('/'))
  draft.web_groups = draft.web_groups.filter(g => draft.codex_groups.includes(g))
  draft.unified = true
  checks.value = undefined
}
watch(() => draft.url, () => {
  // A pasted key belongs to the address that was visible at the time.
  draft.web_key = draft.admin_key = ''
}, { flush: 'sync' })
watch(() => [draft.url, draft.web_key, draft.admin_key], () => { checks.value = undefined })
watch(groups, value => {
  draft.handoff_groups = draft.handoff_groups.filter(id => value.some(g => g.id === id))
})

function setLocation(same: boolean) {
  if (same === local.value) return
  draft.url = same ? props.panel.local_url : (options.url === props.panel.local_url ? '' : options.url)
}

async function discard(reload: boolean) {
  if (dirty.value && !await ElMessageBox.confirm('放弃尚未保存的连接设置？', '放弃修改', {
    confirmButtonText: '放弃', cancelButtonText: '继续编辑',
  }).then(() => true, () => false)) return
  if (reload) emit('reload')
  else emit('cancel')
}

async function submit(action: 'check' | 'save') {
  if (pending.value || conflict.value || needKey.value || !draft.url) return
  if (action === 'save') {
    const warnings = []
    if (shared.value && !options.unified && !fresh) {
      warnings.push('切换后网页和电脑共用成员额度。原授权和设备密钥会停用，需管理员或导师确认每人的金额后重新开通。原有对话和网关用量保留。')
    }
    if (props.panel.has_web_key && (draft.web_key !== '' || changed.value)) {
      warnings.push('更换调用密钥或地址后，将清除原有检测记录。')
    }
    if (changed.value && (props.panel.has_web_key || props.panel.has_admin_key)) {
      warnings.push('保存后，新的请求将转到新网关。请先核对该网关的使用额度，并停用旧网关的密钥。')
    }
    if (props.panel.has_admin_key && (changed.value || draft.pool !== options.pool
        || JSON.stringify(draft.codex_models) !== JSON.stringify(options.codex_models))) {
      warnings.push('原有手机连接和配置包将失效，成员需要刷新本地密钥。')
    }
    if (stopping.value) warnings.push('持续检测会停止，需要重新开启。')
    if (warnings.length && !await ElMessageBox.confirm(warnings.join(''), '确认保存', {
      type: 'warning', confirmButtonText: '保存', cancelButtonText: '取消',
    }).then(() => true, () => false)) return
  }
  pending.value = action
  try {
    if (action === 'check') {
      checks.value = undefined
      checkedScope.value = scope()
      const result = await systemApi.checkAI(draft)
      checks.value = result
      if (!draft.models.length && modelOptions.value?.length === 1) draft.models = [...modelOptions.value]
      if (!shared.value && !draft.codex_models.length && result.admin.models.length === 1) draft.codex_models = [...result.admin.models]
    } else {
      emit('saved', await systemApi.saveAI(draft))
      ElMessage.success('已保存 AI 服务设置')
    }
  } catch (e) {
    if (e instanceof ApiError && e.status === 409) conflict.value = true
    else showActionError(e)
  } finally {
    pending.value = undefined
  }
}
</script>

<template>
  <PageToolbar :foldable="false">
    <h2>{{ panel.managed ? '连接设置' : '连接 Magpie' }}</h2>
    <el-button v-if="!shared" :disabled="!!pending" @click="unify">改用统一额度</el-button>
    <template #actions>
      <el-button v-if="panel.managed" :disabled="!!pending" @click="discard(false)">取消</el-button>
      <el-button type="primary" :loading="pending === 'save'"
        :disabled="!!pending || conflict || needKey || !draft.url || (panel.managed ? !dirty : !hasKey)"
        @click="submit('save')">保存</el-button>
    </template>
  </PageToolbar>
  <el-alert v-if="conflict" type="warning" :closable="false" title="设置已由其他运维修改">
    <el-button link type="primary" @click="discard(true)">重新加载</el-button>
  </el-alert>
  <el-alert v-if="!panel.managed && (panel.has_web_key || panel.has_admin_key)" :closable="false" type="info"
    title="当前沿用部署配置，保存后以本页为准。" />
  <el-form class="gateway" label-position="top" :disabled="!!pending" @submit.prevent>
    <div class="location">
      <el-radio-group :model-value="local" aria-label="部署位置" @change="setLocation($event === true)">
        <el-radio-button :value="true">同一服务器</el-radio-button>
        <el-radio-button :value="false">其他服务器</el-radio-button>
      </el-radio-group>
      <code v-if="local">{{ panel.local_url }}</code>
      <el-input v-else v-model.trim="draft.url" aria-label="网关地址" placeholder="公网 IP 或域名，可附端口" />
    </div>
    <details>
      <summary>如何连接两个服务</summary>
      <template v-if="local">
        <p>让 Magpie 加入 Phase 的专用 Docker 网络，别名设为 magpie。两个容器各自启动后，在服务器执行下面的命令，替换尖括号内的名称。</p>
        <code>docker network connect --alias magpie &lt;Phase 项目名&gt;_ai_gateway &lt;Magpie 容器名&gt;</code>
        <p>重建 Magpie 容器后需重新连接。长期使用可把该网络写进 Magpie 的 Compose 配置。</p>
      </template>
      <p v-else>使用 HTTPS，证书需匹配所填域名或公网 IP。系统自动补上 /v1。请在网关防火墙只允许 Phase 服务器访问。</p>
      <p v-if="shared">在 Magpie 创建允许 Phase 管理网关的密钥。开启定时检测时，再填一把普通调用密钥。</p>
      <p v-else>网页使用普通调用密钥，本地 Codex 使用管理密钥。</p>
    </details>
    <div class="form-grid">
      <component :is="shared && k.field === 'web_key' ? 'details' : 'div'" v-for="k in keys" :key="k.field"
        :open="k.has && (changed || k.changed) || undefined">
        <summary v-if="shared && k.field === 'web_key'">健康检测{{ k.has ? '（已配置）' : '（可选）' }}</summary>
        <el-form-item :label="shared && k.field === 'web_key' ? '检测密钥' : k.name">
          <div class="key">
            <el-input type="password" autocomplete="new-password" :aria-label="shared && k.field === 'web_key' ? '检测密钥' : k.name"
              :model-value="draft[k.field] ?? ''" :disabled="draft[k.field] === null"
              :placeholder="draft[k.field] === null ? '保存后清除' : k.has && !k.changed && !changed ? '已配置，留空保留' : '粘贴 Magpie 密钥'"
              @update:model-value="draft[k.field] = $event" />
            <IconButton v-if="k.field === 'admin_key'" label="检查连接" :icon="Connection" :loading="pending === 'check'"
              :disabled="!hasKey || needKey || !draft.url || conflict || !!pending" @click="submit('check')" />
            <IconButton v-if="k.has" :icon="draft[k.field] === null ? RefreshLeft : Delete"
              :label="draft[k.field] === null ? '撤销清除' : '清除密钥'"
              @click="draft[k.field] = draft[k.field] === null ? '' : null" />
          </div>
          <span v-if="checks && checks[k.result].status !== 'unset'" class="check" role="status"
            :class="{ good: checks[k.result].status === 'ok' }">
            {{ resultLabel(checks[k.result].status) }} · {{ checks[k.result].models.length }} 个模型 · {{ latency(checks[k.result].latency_ms ?? 0) }}
          </span>
        </el-form-item>
      </component>
    </div>
    <el-alert v-if="needKey" type="warning" :closable="false" title="地址已变更，请重新输入或清除已有密钥。" />
    <h3>{{ shared ? '开放范围' : '模型与账号组' }}</h3>
    <div class="form-grid">
      <el-form-item :label="shared ? '可用模型' : '网页模型'">
        <el-select v-model="draft.models" :aria-label="shared ? '可用模型' : '网页模型'" multiple filterable allow-create default-first-option
          placeholder="检查后选择，第一项为默认模型">
          <el-option v-for="model in modelOptions" :key="model" :value="model" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="!shared" label="本地 Codex 模型">
        <el-select v-model="draft.codex_models" multiple filterable allow-create default-first-option
          placeholder="选择或输入 供应商/模型">
          <el-option v-for="model in checks?.admin.models" :key="model" :value="model" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="shared" label="课题组">
        <el-select v-model="draft.web_groups" aria-label="课题组" multiple filterable placeholder="暂不开放">
          <el-option v-for="g in panel.groups" :key="g.id" :value="g.id" :label="g.name" />
        </el-select>
      </el-form-item>
    </div>
    <details :open="!shared || !!draft.pool || draft.handoff_groups.length > 0">
      <summary>账号组、联网搜索与手机接续</summary>
      <div class="form-grid">
        <el-form-item label="网页联网搜索">
          <el-switch v-model="draft.search" aria-label="网页联网搜索" />
        </el-form-item>
        <el-form-item :label="shared ? '账号组' : '本地 Codex 账号组'">
          <el-select v-model="draft.pool" filterable allow-create default-first-option clearable value-on-clear="" placeholder="不限制账号组">
            <el-option v-for="p in pools" :key="p.id" :value="p.id" :label="p.name" />
          </el-select>
          <span v-if="checks && draft.pool && checkedScope !== scope()">请重新检查账号组与模型是否匹配。</span>
        </el-form-item>
      </div>
      <div class="form-grid" :class="{ scopes: !shared }">
        <el-form-item v-for="s in shared ? scopes.slice(2) : scopes" :key="s.field" :label="s.name">
          <el-select v-model="draft[s.field]" multiple filterable :disabled="s.field === 'handoff_groups' && !groups.length"
            :placeholder="s.field === 'handoff_groups' && !groups.length ? '先开放本地 Codex' : '暂不开放'">
            <el-option v-for="g in (s.field === 'handoff_groups' ? groups : panel.groups)" :key="g.id" :value="g.id" :label="g.name" />
          </el-select>
        </el-form-item>
      </div>
    </details>
  </el-form>
</template>

<style scoped>
h2 { margin: 0; font-size: var(--el-font-size-large); font-weight: 600; }
h3 { margin: 8px 0 16px; padding-top: 20px; border-top: 1px solid var(--lab-border); font-size: var(--el-font-size-medium); font-weight: 600; }
.gateway { max-width: 960px; }
details, code, .check { font-size: var(--el-font-size-small); }
code { overflow-wrap: anywhere; }
p { margin: 8px 0; }
summary { width: fit-content; cursor: pointer; color: var(--el-color-primary); }
details { margin: 12px 0 20px; line-height: 1.6; }
.location, .key { display: flex; gap: 12px; align-items: center; }
.location { flex-wrap: wrap; }
.location { margin-top: 12px; }
.location .el-input { flex: 1 1 260px; }
.key { flex: 1; min-width: 0; }
.form-grid > details { margin: 4px 0; }
.form-grid > details > summary { margin-bottom: 12px; }
.key .el-input { min-width: 0; }
.check { overflow-wrap: anywhere; color: var(--el-color-warning); }
.check.good { color: var(--el-color-success); }
details .form-grid { margin-top: 16px; }
.form-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
.scopes { grid-template-columns: repeat(3, minmax(0, 1fr)); }
.form-grid > * { min-width: 0; }
@media (max-width: 900px) {
  .form-grid { grid-template-columns: 1fr; }
}
</style>
