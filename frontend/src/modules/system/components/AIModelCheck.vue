<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessageBox } from 'element-plus'
import { Aim, Check, Close, QuestionFilled, User } from '@element-plus/icons-vue'
import { errorMessage, showActionError } from '@/utils/errors'
import { formatTime } from '@/utils/format'
import { systemApi, type CheckAccount, type ModelCheck, type ModelCheckPanel } from '../api'

const WORDS = { same: '一致', diff: '不一致', unsure: '无法判断' }
const TONES = { same: 'success', diff: 'danger', unsure: 'warning' } as const
const MARKS = { same: Check, diff: Close, unsure: QuestionFilled }
const ERRORS: Record<string, string> = {
  flagged: '提问被 OpenAI 拒绝', limited: '限流或额度不足', timeout: '响应超时', interrupted: '核验中断',
  unauthorized: '检测密钥无效', not_found: '账号或模型不可用', trace: '分析出错',
}

const panel = ref<ModelCheckPanel>()
const failure = ref('')
const starting = ref(false)
const picked = ref<Record<string, string>>({})
const shown = ref<CheckAccount>()
const open = ref(false)
const past = ref<number>() // the record clicked in the dialog, none: the latest

const accounts = computed(() => [...panel.value?.accounts ?? []].sort((a, b) => +b.on - +a.on))
const checks = computed(() => panel.value?.checks ?? [])
const busy = computed(() => starting.value || checks.value.some(c => c.status === 'running'))
const bare = (model: string) => model.slice(model.indexOf('/') + 1)
const chosen = (a: CheckAccount) => picked.value[a.id] ?? a.models[0]!
const log = (a: CheckAccount) => checks.value.filter(c => c.account === a.id)
const history = (a: CheckAccount) => log(a).filter(c => c.model === chosen(a))
const latest = (a: CheckAccount) => history(a)[0]
const running = (a: CheckAccount) => log(a).find(c => c.status === 'running')
const time = (c: ModelCheck) => formatTime(c.started_at).slice(5)
// Several sign-ins differ only in the end of the name: 账号 ···1022, the full address on hover.
const short = (name: string) => '账号 ···' + (name.split('@')[0] ?? '').slice(-4)
const word = (c: ModelCheck) => c.verdict ? WORDS[c.verdict] : c.status === 'failed' ? '未完成' : '核验中'
const tone = (c: ModelCheck) => c.verdict ? TONES[c.verdict] : 'info'
const shownResult = computed(() => shown.value
  && (log(shown.value).find(c => c.id === past.value) ?? history(shown.value).find(c => c.verdict)))

let timer = 0
let active = true
async function poll() {
  window.clearTimeout(timer)
  if (!active || !busy.value) return
  timer = window.setTimeout(async () => {
    const before = checks.value.find(c => c.status === 'running')
    try {
      const next = await systemApi.modelCheckProgress()
      if (!active || !panel.value) return
      panel.value = { ...panel.value, checks: next.checks }
      const done = next.checks.find(c => c.id === before?.id)
      const account = accounts.value.find(a => a.id === done?.account)
      if (done?.verdict && account && !open.value) show(account, done.model)
    } catch { /* a missed poll is asked again */ }
    void poll()
  }, 2000)
}
async function load() {
  failure.value = ''
  try {
    panel.value = await systemApi.modelChecks()
    void poll()
  } catch (e) {
    failure.value = errorMessage(e)
  }
}
onMounted(load)
onBeforeUnmount(() => { active = false; window.clearTimeout(timer) })

function show(account: CheckAccount, model = chosen(account)) {
  picked.value[account.id] = model
  past.value = undefined
  shown.value = account
  open.value = true
}
async function start(account: CheckAccount) {
  if (busy.value || panel.value?.revision == null) return
  const model = chosen(account)
  if (!await ElMessageBox.confirm(`用${short(account.name)} 测试 ${bare(model)}，提问 3 次，消耗该账号的额度。`, '模型核验', {
    confirmButtonText: '开始核验', cancelButtonText: '取消',
  }).then(() => true, () => false)) return
  starting.value = true
  try {
    const next = await systemApi.startModelCheck({ revision: panel.value.revision, account: account.id, model, confirm: true })
    panel.value = { ...panel.value, checks: next.checks }
  } catch (e) {
    showActionError(e)
    await load()
  } finally {
    starting.value = false
    void poll()
  }
}
</script>

<template>
  <section v-if="failure || panel?.configured" class="checks" aria-label="模型核验">
    <div class="line">
      <h3><el-icon><Aim /></el-icon>模型核验</h3>
      <span v-if="panel?.library" class="cap push">指纹库 {{ formatTime(panel.library).slice(5, 10) }}</span>
    </div>
    <p v-if="failure || !panel?.library || !panel.accounts" class="cap" role="status">
      {{ failure || (panel?.library ? '读不到网关账号' : '指纹库准备中') }}
      <el-button link type="primary" @click="load">重新加载</el-button>
    </p>
    <div class="grid">
      <article v-for="a in accounts" :key="a.id" class="account" :class="{ off: !a.on }">
        <span v-if="running(a)" class="run" :style="{ width: (running(a)!.answered + .5) / 3.5 * 100 + '%' }" />
        <div class="who">
          <span class="face"><el-icon><User /></el-icon></span>
          <div>
            <strong :title="a.name">{{ short(a.name) }}</strong>
            <span class="cap state">{{ a.on ? '使用中' : '已停用' }}</span>
          </div>
          <el-tag v-if="latest(a) && latest(a)!.status !== 'running'" class="status-tag push" :type="tone(latest(a)!)">{{ word(latest(a)!) }}</el-tag>
        </div>
        <div class="compare" :class="latest(a)?.verdict || 'none'">
          <div>
            <span class="cap">测试模型</span>
            <el-select :model-value="chosen(a)" :disabled="busy" :aria-label="short(a.name) + ' 测试模型'" @update:model-value="picked[a.id] = $event">
              <el-option v-for="m in a.models" :key="m" :value="m" :label="bare(m)" />
            </el-select>
          </div>
          <div>
            <span class="cap">实际像</span>
            <span class="real" role="status">
              <template v-if="!latest(a)">未核验</template>
              <template v-else-if="latest(a)!.status === 'running'">已回答 {{ latest(a)!.answered }} / 3</template>
              <template v-else-if="latest(a)!.status === 'failed'">{{ ERRORS[latest(a)!.error] ?? '回答中断' }}</template>
              <template v-else-if="latest(a)!.verdict === 'unsure'">无法判断</template>
              <template v-else>{{ latest(a)!.top[0]?.[0] }}<small>{{ latest(a)!.top[0]?.[1] }}%</small></template>
            </span>
          </div>
        </div>
        <div class="bottom">
          <button type="button" class="trail" :disabled="!history(a).some(c => c.verdict)" :aria-label="short(a.name) + ' 核验记录'" @click="show(a)">
            <span class="bars" aria-hidden="true"><i v-for="n in [4, 3, 2, 1, 0]" :key="n" :class="history(a)[n]?.verdict" /></span>
            <span class="cap">{{ latest(a) ? time(latest(a)!) : '暂无记录' }}</span>
          </button>
          <el-button type="primary" plain :loading="!!running(a)" :disabled="busy" @click="start(a)">{{ running(a) ? '核验中' : '核验' }}</el-button>
        </div>
      </article>
    </div>
  </section>

  <el-dialog v-model="open" :title="shown && short(shown.name)" width="min(440px, 94vw)" align-center>
    <template v-if="shown && shownResult?.verdict">
      <div class="hero">
        <span class="mark" :class="shownResult.verdict"><el-icon><component :is="MARKS[shownResult.verdict]" /></el-icon></span>
        <b>{{ WORDS[shownResult.verdict] }}</b>
        <span class="cap">测试模型 {{ bare(shownResult.model) }} · {{ time(shownResult) }}</span>
      </div>
      <div v-for="([name, percent], i) in shownResult.top" :key="name" class="candidate">
        <span>{{ name }}</span>
        <el-progress :percentage="percent" :show-text="false" :stroke-width="8" :class="i ? 'other' : shownResult.verdict" />
        <span>{{ percent }}%</span>
      </div>
      <div class="log">
        <button v-for="c in log(shown)" :key="c.id" type="button" :disabled="!c.verdict" :aria-pressed="c.id === shownResult.id" @click="past = c.id">
          <span class="cap">{{ time(c) }}</span><span>{{ bare(c.model) }}</span>
          <span>{{ c.top[0] ? c.top[0][1] + '%' : '' }}</span>
          <el-tag class="status-tag" :type="tone(c)">{{ word(c) }}</el-tag>
        </button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.checks { border-radius: var(--lab-radius-lg); background: var(--lab-bg-subtle); padding: 20px; margin-top: 16px; }
.line, h3, .who, .state, .bottom, .trail { display: flex; align-items: center; }
.line { flex-wrap: wrap; gap: 8px; }
h3 { gap: 8px; margin: 0; font-size: var(--el-font-size-medium); font-weight: 600; white-space: nowrap; }
h3 .el-icon { color: var(--el-color-primary); font-size: var(--el-font-size-large); }
p { margin: 12px 0 0; }
.cap { color: var(--lab-text-3); font-size: var(--lab-caption); }
.push { margin-left: auto; }

.grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(320px, 100%), 1fr)); gap: 16px; }
.grid:not(:empty) { margin-top: 16px; }
.account {
  position: relative; overflow: hidden; display: flex; flex-direction: column; gap: 16px; min-width: 0; padding: 18px;
  background: var(--lab-bg-card); border: 1px solid var(--lab-border); border-radius: var(--lab-radius-lg);
}
.who { gap: 12px; }
.who strong { display: block; white-space: nowrap; font-size: var(--el-font-size-medium); font-weight: 600; font-variant-numeric: tabular-nums; }
.face {
  flex: none; display: grid; place-items: center; width: 40px; height: 40px; border-radius: var(--lab-radius);
  font-size: var(--el-font-size-extra-large); color: var(--lab-selected-fg); background: var(--lab-selected-bg);
}
.off .face { color: var(--lab-text-3); background: var(--el-color-info-light-9); }
.state { gap: 6px; }
.state::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--el-color-success); }
.off .state::before { background: var(--el-color-info-light-5); }

.compare { padding: 4px 14px; border-radius: var(--lab-radius); background: var(--lab-bg-subtle); }
.compare > div { display: flex; align-items: center; justify-content: space-between; gap: 12px; min-height: 44px; }
.compare > div > .cap { flex: none; }
.compare > div + div { border-top: 1px solid var(--lab-border); }
.compare .el-select { width: 170px; }
.compare :deep(.el-select__wrapper) { box-shadow: none; background: transparent; padding-right: 0; }
.compare :deep(.el-select__wrapper.is-focused) { box-shadow: 0 0 0 1px var(--el-color-primary) inset; }
.compare :deep(.el-select__selected-item) { text-align: right; font-weight: 600; color: var(--lab-text); }
.compare :deep(.el-select__caret) { color: var(--lab-link); }
.real { display: flex; align-items: baseline; gap: 8px; font-weight: 600; text-align: right; }
.real small { font-size: var(--lab-caption); font-weight: 400; }
.none .real { color: var(--lab-text-3); font-weight: 400; }
.same .real { color: var(--el-color-success); }
.diff .real { color: var(--el-color-danger); }
.unsure .real { color: var(--el-color-warning); }

.bottom { justify-content: space-between; gap: 12px; }
.trail { gap: 10px; margin: -4px -6px; padding: 4px 6px; border: 0; border-radius: var(--lab-radius); background: none; font: inherit; cursor: pointer; }
.trail:enabled:hover { background: var(--lab-bg-hover); }
.trail:disabled { cursor: default; }
.trail:focus-visible { outline: 2px solid var(--el-color-primary); }
.bars { display: flex; gap: 3px; }
.bars i { width: 6px; height: 18px; border-radius: 3px; background: var(--lab-border); }
.bars .same { background: var(--el-color-success-light-3); }
.bars .diff { background: var(--el-color-danger-light-3); }
.bars .unsure { background: var(--el-color-warning-light-5); }
.run { position: absolute; top: 0; left: 0; height: 3px; border-radius: 0 3px 3px 0; background: var(--el-color-primary); transition: width .6s; }

.hero { display: grid; justify-items: center; padding: 4px 0 20px; }
.hero b { font-size: var(--el-font-size-extra-large); }
.mark { display: grid; place-items: center; width: 52px; height: 52px; margin-bottom: 12px; border-radius: 50%; font-size: var(--lab-display); }
.mark.same { color: var(--el-color-success); background: var(--el-color-success-light-9); }
.mark.diff { color: var(--el-color-danger); background: var(--el-color-danger-light-9); }
.mark.unsure { color: var(--el-color-warning); background: var(--el-color-warning-light-9); }
.candidate { display: grid; grid-template-columns: 116px 1fr 44px; align-items: center; gap: 12px; margin-top: 12px; font-variant-numeric: tabular-nums; }
.candidate > :last-child { text-align: right; }
.el-progress.same { --el-color-primary: var(--el-color-success); }
.el-progress.diff { --el-color-primary: var(--el-color-danger); }
.el-progress.unsure { --el-color-primary: var(--el-color-warning); }
.el-progress.other { --el-color-primary: var(--el-color-info-light-5); }
.log { margin: 22px -8px 0; border-top: 1px solid var(--lab-border); max-height: 40vh; overflow-y: auto; }
.log button {
  display: grid; grid-template-columns: 96px 1fr auto 72px; column-gap: 4px; align-items: center; width: 100%; padding: 10px 8px;
  border: 0; border-bottom: 1px solid var(--el-border-color-lighter); background: none; font: inherit; color: inherit; text-align: left; cursor: pointer;
}
.log button[aria-pressed="false"]:enabled:hover { background: var(--lab-bg-hover); }
.log button:disabled { cursor: default; }
.log button:focus-visible { outline: 2px solid var(--el-color-primary); outline-offset: -2px; }
.log button[aria-pressed="true"] { background: var(--lab-selected-bg); }
.log button[aria-pressed="true"], .log button[aria-pressed="true"] .cap { color: var(--lab-selected-fg); }
.log .el-tag { justify-self: end; }
@media (max-width: 720px) { .checks { padding: 16px; } }
@media (max-width: 380px) {
  .checks { padding: 12px; }
  .account { padding: 14px 12px; }
  .who { gap: 8px; }
  .compare { padding: 4px 10px; }
  .compare .el-select { width: 148px; }
  .real { gap: 4px; white-space: nowrap; }
  .log button { grid-template-columns: 72px 1fr auto 72px; }
}
@media (prefers-reduced-motion: reduce) { .run { transition: none; } }
</style>
