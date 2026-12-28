<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { Check, CircleClose, Close, Collection, Connection, Finished, Memo, Monitor, Notebook, Upload, View } from '@element-plus/icons-vue'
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
const done = ref<'已授权' | '已取消'>()
// Where the answer goes. The last one, as the server reads a repeated parameter.
const back = new URLSearchParams(query).getAll('redirect_uri').pop()?.match(/^[a-z]+:\/\/[^/]+/)?.[0]
// What its tools may do, in the features that are open (backend agent_access/tools).
const does = computed(() => [
  { key: 'agent', icon: View, name: '平台内容', access: '只读', text: '查看你在 Phase 里能看到的内容' },
  { key: 'projects', icon: Collection, name: '项目任务', access: '读写', text: '新建、修改和指派任务' },
  { key: 'research', icon: Memo, name: '实验记录', access: '读写', text: '保存你的草稿' },
  { key: 'reports', icon: Notebook, name: '周报', access: '读写', text: auth.isAdvisor ? '写评语，提醒没交的人' : '提交你的周报' },
  { key: 'meetings', icon: Finished, name: '组会行动项', access: '读写', text: '完成分给你的行动项' },
  { key: 'equipment', icon: Monitor, name: '设备预约', access: '读写', text: '预约设备，取消你的预约' },
].filter(d => auth.user?.modules?.includes(d.key)))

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
    <main v-loading="busy === 'load'">
      <div class="marks" aria-hidden="true">
        <template v-if="client">
          <span class="mark"><el-icon><Connection /></el-icon></span>
          <span class="link"><el-icon :class="{ no: done === '已取消' }"><Close v-if="done === '已取消'" /><Check v-else /></el-icon></span>
        </template>
        <span class="mark"><img :src="icon" alt="" /></span>
      </div>
      <div v-if="done" role="status">
        <h2>{{ done === '已授权' ? `已授权 ${client}` : '已取消授权' }}</h2>
        <p class="next">请回到 {{ client }}</p>
      </div>
      <h2 v-else>{{ client ? `授权 ${client}` : 'MCP 服务' }}</h2>
      <el-alert v-if="failure && !client" type="error" :title="failure" :closable="false" class="auth-alert" />
      <template v-if="client && !done">
        <section class="box">
          <div class="row who">
            <el-avatar :size="40" :src="auth.user?.avatar_url ?? undefined" aria-hidden="true">{{ name.slice(0, 1) }}</el-avatar>
            <div>
              <p><b>{{ client }}</b> 想访问你的 Phase 账号 <b>{{ name }}</b></p>
              <p class="sub">{{ [auth.user?.username, auth.user?.group?.name].filter(Boolean).join(' · ') }}</p>
            </div>
          </div>
          <ul>
            <li v-for="d in does" :key="d.key" class="row">
              <el-icon><component :is="d.icon" /></el-icon>
              <div>
                <p><b>{{ d.name }}</b>（{{ d.access }}）</p>
                <p class="sub">{{ d.text }}</p>
              </div>
            </li>
          </ul>
          <div class="answer">
            <el-alert v-if="failure" type="error" :title="failure" :closable="false" />
            <el-button size="large" :loading="busy === 'cancel'" :disabled="!!busy" @click="decide(false)">取消</el-button>
            <el-button size="large" type="primary" :loading="busy === 'allow'" :disabled="!!busy" @click="decide(true)">授权 {{ client }}</el-button>
            <p class="sub">授权后将跳转到<br /><b>{{ back }}</b></p>
          </div>
        </section>
        <div class="box facts">
          <p><el-icon><CircleClose /></el-icon><span><b>不能</b>审批、删除或改权限</span></p>
          <p><el-icon><Upload /></el-icon><span>内容会发给它所用的<b>模型公司</b></span></p>
        </div>
      </template>
      <el-button v-else-if="again && !done" class="retry" size="large" @click="load">重试</el-button>
    </main>
  </div>
</template>

<style scoped>
/* Laid out like GitHub's page (DESIGN.md): the title on a plain ground, one flat box, thin lines, 8px corners. */
.auth-page { align-items: flex-start; padding: 40px 16px; background: var(--lab-bg); }
main { width: 100%; max-width: 480px; overflow-wrap: anywhere; } /* the client names itself, up to 64 characters */
p { margin: 0; line-height: 1.5; }
b { font-weight: 600; }
.sub { color: var(--lab-text-3); font-size: var(--lab-caption); }
.marks { display: flex; align-items: center; justify-content: center; }
.mark { display: grid; place-items: center; width: 72px; height: 72px; border: 1px solid var(--lab-border); border-radius: 50%; background: var(--lab-bg-card); color: var(--lab-text-2); font-size: var(--lab-icon-lg); }
.mark img { width: 44px; height: 44px; }
.link { position: relative; width: 72px; border-top: 2px dashed var(--el-border-color); }
.link .el-icon { position: absolute; top: -13px; left: 24px; width: 24px; height: 24px; border-radius: 50%; background: var(--el-color-success); color: var(--lab-bg-card); }
.link .no { background: var(--lab-text-3); }
h2 { margin: 20px 0 24px; font-size: var(--lab-stat); font-weight: 400; line-height: 1.35; text-align: center; text-wrap: balance; }
.next { margin-top: -12px; color: var(--lab-text-3); text-align: center; }
.box { border: 1px solid var(--el-border-color-light); border-radius: var(--el-border-radius-small); background: var(--lab-bg-card); }
.row { display: grid; grid-template-columns: 40px minmax(0, 1fr); gap: 16px; align-items: center; }
.row > .el-icon { justify-self: center; color: var(--lab-text-3); font-size: var(--lab-title); }
.who { margin: 0 24px; padding: 20px 0; border-bottom: 1px solid var(--lab-border); }
ul { display: grid; gap: 16px; margin: 0; padding: 20px 24px; list-style: none; }
.answer { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; padding: 20px 24px; border-top: 1px solid var(--el-border-color-light); }
.answer :is(p, .el-alert) { grid-column: 1 / -1; }
.answer p { text-align: center; }
.answer b { color: var(--lab-text); }
.answer .el-button, .retry { min-width: 0; margin: 0; border-radius: var(--el-border-radius-small); }
.answer .el-button :deep(> span) { display: block; overflow: hidden; text-overflow: ellipsis; }
.retry { width: 100%; }
.facts { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px 16px; margin-top: 16px; padding: 16px 24px; background: none; color: var(--lab-text-3); font-size: var(--lab-caption); }
.facts p { display: flex; gap: 8px; }
.facts .el-icon { flex: none; margin-top: 2px; font-size: var(--lab-heading); }
</style>
