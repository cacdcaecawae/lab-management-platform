export type Probe = { started_at: string; model: string; latency_ms: number; status: string }
export type AIHealth = {
  revision: number
  configured: boolean
  model: string
  interval: number
  as_of: string
  next_at: string | null
  late: boolean
  samples: Probe[]
  manual: Probe | null
}

const labels: Record<string, string> = {
  ok: '正常', unset: '未配置', unauthorized: '密钥无效或权限不足', limited: '限流或额度不足',
  certificate: '证书校验失败', unreachable: '无法连接网关', timeout: '响应超时', invalid: '地址或响应无效',
  upstream: '网关或上游错误', rejected: '请求被拒绝', not_found: '接口或模型不存在',
  pool: '账号组不存在或未覆盖所选供应商', empty: '没有可用模型', incomplete: '回答中断', no_text: '未返回文字',
}

export const resultLabel = (status: string) => labels[status] ?? '检测异常'
export const latency = (ms: number) => ms < 1000 ? ms + ' ms' : (ms / 1000).toFixed(2) + ' 秒'
