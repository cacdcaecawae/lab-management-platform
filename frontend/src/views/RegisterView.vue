<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import { ApiError } from '@/api/client'
import { authApi } from '@/api/auth'
import icon from '@/assets/phase-icon.png'
import type { Identity } from '@/api/types'
import { identitiesOf } from '@/utils/format'

// The code in the group's link decides which group the application goes to.
const code = String(useRoute().query.code ?? '')
const form = reactive({
  username: '', name: '', identity: '' as Identity | '', enrollment_year: null as number | null, email: '', email_code: '',
  password: '', confirm: '',
})
const identities = identitiesOf('student') // an application is always a student's
const errors = ref<string[]>([])
const loading = ref(false)
const done = ref(false)
const paused = ref(false)
// The address and its code show what is wrong under the field (the applicant is there, on a phone with the keyboard
// up, when asking for the code); everything else stays in the list above the button. `field`: where an error that
// names no field belongs.
const FIELDS = ['email', 'email_code']
const under = ref<Record<string, string>>({})
function report(e: unknown, offline: string, field = '') {
  if (e instanceof ApiError && e.body.code === 'module_disabled') {
    paused.value = true
    form.password = form.confirm = form.email_code = ''
    clearInterval(timer)
    return
  }
  const said = e instanceof ApiError ? (e.body.errors ?? { [field]: e.message }) : { [field]: offline }
  const texts = Object.entries(said).map(([key, text]) => [key, [text].flat().join('；')] as const)
  under.value = Object.fromEntries(texts.filter(([key]) => FIELDS.includes(key)))
  errors.value = texts.filter(([key]) => !FIELDS.includes(key)).map(([, text]) => text)
}

// While the site's mail is on, the address is checked with a mailed code before the application goes in. The server
// says so when the page opens; if that could not be read, its refusal of an application without a code does.
const verify = ref(false)
const sending = ref(false)
const wait = ref(0) // seconds until another code can be asked for (the server holds an address for a minute)
let timer = 0
// Only a plausible address can ask for a code; the server checks it properly.
const addressed = computed(() => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(form.email.trim()))
onMounted(async () => {
  if (!code) return
  try {
    const status = await authApi.registration()
    if (status.open === false) paused.value = true
    verify.value = status.verify_email
  } catch {
    // the submit will tell
  }
})
onBeforeUnmount(() => clearInterval(timer))
// The hold is the address's: a mistyped one, corrected, can be sent its code at once.
watch(() => form.email, () => {
  clearInterval(timer)
  wait.value = 0
})

async function sendCode() {
  if (sending.value || wait.value || loading.value) return
  errors.value = []
  under.value = {}
  sending.value = true
  try {
    await authApi.csrf()
    await authApi.emailCode({ code, email: form.email })
    ElMessage.success('验证码已发到这个邮箱，10 分钟内有效')
    wait.value = 60
    timer = window.setInterval(() => {
      if (--wait.value <= 0) clearInterval(timer)
    }, 1000)
  } catch (e) {
    report(e, '验证码还未发出，请检查网络后重试', 'email')
  } finally {
    sending.value = false
  }
}

async function submit() {
  if (loading.value || done.value) return
  errors.value = []
  under.value = {}
  if (form.password !== form.confirm) {
    errors.value = ['两次输入的密码不一致']
    return
  }
  const { confirm: _, email_code, ...body } = form
  let sent = false
  loading.value = true
  try {
    await authApi.csrf()
    sent = true
    await authApi.register({ code, ...body, ...(verify.value ? { email_code } : {}) })
    form.password = form.confirm = ''
    done.value = true
  } catch (e) {
    if (e instanceof ApiError && e.body.errors?.email_code) verify.value = true
    report(e, sent ? '没有收到申请结果，请先尝试登录或联系管理员核对，避免重复申请' : '申请还未发出，请检查网络后重试')
  } finally {
    loading.value = false
  }
}
</script>

<template>
  <div class="auth-page">
    <div class="auth-panel">
      <img class="auth-logo" :src="icon" alt="" />
      <h2>学生注册</h2>
      <template v-if="done">
        <p class="auth-sub">已提交，等待课题组管理员审核。审核通过后，用学号和刚才设的密码登录。</p>
        <router-link :to="{ name: 'login' }">返回登录</router-link>
      </template>
      <template v-else-if="paused">
        <p class="auth-sub">自助注册已暂停</p>
        <router-link :to="{ name: 'login' }">返回登录</router-link>
      </template>
      <template v-else-if="!code">
        <p class="auth-sub">注册要用课题组管理员发的注册链接打开，请向管理员索取。</p>
        <router-link :to="{ name: 'login' }">返回登录</router-link>
      </template>
      <el-form v-else label-position="top" size="large" :disabled="loading" @submit.prevent="submit">
        <el-form-item label="学号（登录名）" required>
          <el-input v-model="form.username" autocomplete="username" />
        </el-form-item>
        <el-form-item label="姓名" required><el-input v-model="form.name" autocomplete="name" /></el-form-item>
        <el-form-item label="邮箱" :required="verify" :error="under.email">
          <!-- held while its code is being sent: the code and the minute's hold are that address's -->
          <el-input v-model="form.email" autocomplete="email" :disabled="sending">
            <template v-if="verify" #append>
              <el-button class="auth-code" :loading="sending" :disabled="!addressed || !!wait" @click="sendCode">{{ wait ? `${wait} 秒后可重发` : '发送验证码' }}</el-button>
            </template>
          </el-input>
        </el-form-item>
        <el-form-item v-if="verify" label="邮箱验证码" required :error="under.email_code">
          <el-input v-model="form.email_code" inputmode="numeric" maxlength="6" autocomplete="one-time-code" />
        </el-form-item>
        <el-form-item label="密码" required>
          <el-input v-model="form.password" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <el-form-item label="确认密码" required>
          <el-input v-model="form.confirm" type="password" show-password autocomplete="new-password" />
        </el-form-item>
        <div class="form-grid">
          <el-form-item label="身份">
            <el-select v-model="form.identity" placeholder="未填" clearable value-on-clear="">
              <el-option v-for="(label, value) in identities" :key="value" :label="label" :value="value" />
            </el-select>
          </el-form-item>
          <el-form-item label="入学年份">
            <el-input-number v-model="form.enrollment_year" :min="1950" :max="2100" :controls="false" placeholder="如 2024" />
          </el-form-item>
        </div>
        <el-alert v-for="msg in errors" :key="msg" :title="msg" type="error" :closable="false" class="auth-alert" />
        <el-button type="primary" native-type="submit" :loading="loading" class="auth-submit">提交申请</el-button>
      </el-form>
    </div>
  </div>
</template>
