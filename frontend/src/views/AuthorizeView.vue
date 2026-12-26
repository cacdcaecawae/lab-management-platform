<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { agentApi } from '@/api/agent'
import { ApiError } from '@/api/client'
import { useAuthStore } from '@/stores/auth'
import { errorMessage } from '@/utils/errors'
import icon from '@/assets/phase-icon.png'

// An AI client opened the browser here. The answer goes back to it on this computer.
const auth = useAuthStore()
const route = useRoute()
const query = route.fullPath.slice(route.path.length)
const FINAL: Record<number, string> = { 400: '这次请求不完整或已失效，请在客户端重新登录', 404: '「MCP 服务」没有开放' }
const client = ref('')
const failure = ref('')
const again = ref(false) // the same request may work another time
const busy = ref<'load' | 'allow' | 'cancel'>()
const done = ref('')
// What its tools write, in the features that are open (backend agent_access/tools).
const does = computed(() => Object.entries({
  reports: auth.isAdvisor ? '写周报评语、催交' : '交周报', equipment: '约设备、取消预约', projects: '建任务、改任务、指派任务', meetings: '完成组会行动项', research: '存实验草稿',
}).filter(([key]) => auth.user?.modules?.includes(key)).map(([, text]) => text).join('、'))

async function run<T>(what: NonNullable<typeof busy.value>, call: Promise<T>): Promise<T | undefined> {
  busy.value = what
  failure.value = ''
  try {
    return await call
  } catch (e) {
    const final = e instanceof ApiError && FINAL[e.status]
    failure.value = final || errorMessage(e)
    again.value = !final
  } finally {
    busy.value = undefined
  }
}
async function load() {
  client.value = (await run('load', agentApi.asked(query)))?.client ?? ''
}
async function decide(allow: boolean) {
  const found = await run(allow ? 'allow' : 'cancel', agentApi.decide(query, allow))
  if (!found) return
  done.value = allow ? '已授权' : '已取消' // stays on the screen when the address opens a program, as Cursor's does
  location.assign(found.redirect)
}
onMounted(load)
</script>

<template>
  <div class="auth-page">
    <div v-loading="busy === 'load'" class="auth-panel">
      <img class="auth-logo" :src="icon" alt="" />
      <template v-if="client">
        <h2>{{ client }} 想使用你的 Phase</h2>
        <p class="auth-sub">{{ auth.user?.name || auth.user?.username }}<template v-if="auth.user?.group"> · {{ auth.user.group.name }}</template></p>
        <dl>
          <div><dt>能查</dt><dd>按你的权限查询平台内容，结果会发给 {{ client }} 所用的模型公司</dd></div>
          <div v-if="does"><dt>能做</dt><dd>{{ does }}</dd></div>
          <div><dt>不能</dt><dd>审批、删除、改权限</dd></div>
        </dl>
      </template>
      <h2 v-else>MCP 服务</h2>
      <el-alert v-if="failure" type="error" :title="failure" :closable="false" class="auth-alert" />
      <p v-if="done" class="done" role="status">{{ done }}，请回到 {{ client }}</p>
      <div v-else-if="client" class="answer">
        <el-button size="large" :loading="busy === 'cancel'" :disabled="!!busy" @click="decide(false)">取消</el-button>
        <el-button size="large" type="primary" :loading="busy === 'allow'" :disabled="!!busy" @click="decide(true)">授权</el-button>
      </div>
      <el-button v-else-if="again" class="auth-submit" size="large" @click="load">重试</el-button>
    </div>
  </div>
</template>

<style scoped>
.auth-panel h2 { overflow-wrap: anywhere; }
dl { display: grid; gap: 12px; margin: 0 0 24px; }
dl > div { display: grid; grid-template-columns: 40px minmax(0, 1fr); }
dt { color: var(--lab-text-3); }
dd { margin: 0; line-height: 1.6; }
.done { margin: 0; font-weight: 600; text-align: center; }
.answer { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
.answer .el-button { margin: 0; }
</style>
