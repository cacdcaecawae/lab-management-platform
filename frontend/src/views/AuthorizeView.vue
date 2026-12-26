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
const name = computed(() => auth.user?.name || auth.user?.username || '')
const client = ref('')
const failure = ref('')
const again = ref(false) // the same request may work another time
const busy = ref<'load' | 'allow' | 'cancel'>()
const done = ref('')
// What its tools may do, in the features that are open (backend agent_access/tools).
const does = computed(() => ['查看你在 Phase 里能看到的内容', ...Object.entries({
  reports: auth.isAdvisor ? '写周报评语，提醒没交的人' : '提交你的周报',
  equipment: '预约设备，取消你的预约',
  projects: '新建、修改和指派任务',
  meetings: '完成你的组会行动项',
  research: '保存你的实验记录草稿',
}).filter(([key]) => auth.user?.modules?.includes(key)).map(([, text]) => text)])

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
      <div class="brand"><img :src="icon" alt="" />Phase</div>
      <div v-if="done" role="status">
        <h2>{{ done }}</h2>
        <p class="auth-sub">请回到 {{ client }}</p>
      </div>
      <template v-else-if="client">
        <h2>{{ client }} 想访问你的 Phase 账号</h2>
        <div class="account">
          <el-avatar :size="32" :src="auth.user?.avatar_url ?? undefined" aria-hidden="true">{{ name.slice(0, 1) }}</el-avatar>
          <div>
            <strong>{{ name }}</strong>
            <span>{{ [auth.user?.username, auth.user?.group?.name].filter(Boolean).join(' · ') }}</span>
          </div>
        </div>
        <p class="lead">这将允许 {{ client }}：</p>
        <ul>
          <li v-for="text in does" :key="text">{{ text }}</li>
        </ul>
        <p class="fine">不能审批、删除或改权限。查到的内容会发给 {{ client }} 所用的模型公司。</p>
      </template>
      <h2 v-else>MCP 服务</h2>
      <el-alert v-if="failure" type="error" :title="failure" :closable="false" class="auth-alert" />
      <div v-if="client && !done" class="answer">
        <el-button size="large" :loading="busy === 'cancel'" :disabled="!!busy" @click="decide(false)">取消</el-button>
        <el-button size="large" type="primary" :loading="busy === 'allow'" :disabled="!!busy" @click="decide(true)">授权</el-button>
      </div>
      <el-button v-else-if="again && !done" class="auth-submit" size="large" @click="load">重试</el-button>
    </div>
  </div>
</template>

<style scoped>
.auth-panel { max-width: 440px; overflow-wrap: anywhere; } /* the client names itself, up to 64 characters */
.brand { display: flex; align-items: center; gap: 8px; font-weight: 600; }
.brand img { width: 24px; height: 24px; }
.auth-panel h2 { margin-top: 24px; text-wrap: balance; word-break: keep-all; }
.auth-sub { margin-bottom: 0; }
.account { display: flex; align-items: center; gap: 12px; padding: 12px 0; border-block: 1px solid var(--lab-border); }
.account .el-avatar { flex: none; }
.account div { min-width: 0; }
.account div > * { display: block; line-height: 1.5; }
.account strong { font-weight: 600; }
.account div > span { color: var(--lab-text-3); font-size: var(--lab-caption); }
.lead { margin: 20px 0 4px; font-weight: 600; }
ul { margin: 0; padding: 0; list-style: none; }
li { padding: 10px 0; }
li + li { border-top: 1px solid var(--lab-border); }
.fine { margin: 10px 0 24px; color: var(--lab-text-3); font-size: var(--lab-caption); line-height: 1.6; }
.answer { display: flex; justify-content: flex-end; gap: 12px; }
.answer .el-button { min-width: 96px; margin: 0; }
</style>
