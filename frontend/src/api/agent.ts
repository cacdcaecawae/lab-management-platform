import { api } from './client'

// One AI client that the member let act as them (backend agent_access).
export interface AgentConnection {
  id: string
  client: string
  system: string // Windows, '' when the browser did not say
  created_at: string
  seen_at: string
}

export const agentApi = {
  connections: () => api.get<AgentConnection[]>('/api/agent/connections/'),
  disconnect: (id: string) => api.delete(`/api/agent/connections/${id}/`),
  // query: what the client sent the browser with, "?client_id=…". The answer is where the browser goes with it.
  asked: (query: string) => api.get<{ client: string }>('/api/agent/authorize/' + query),
  decide: (query: string, allow: boolean) => api.post<{ redirect: string }>('/api/agent/authorize/' + query, { allow }),
}

// A skill the group shares: how a thing is done here, written for an AI (backend agent_access/skills.py).
export interface SkillRow {
  id: number
  name: string
  description: string
  version: number
  files: number
  updated_at: string
  author: string
}
export interface SkillFile { name: string; size: number }
export interface SkillVersion { number: number; description: string; created_at: string; author: string }
export interface Skill extends Omit<SkillRow, 'files'> {
  text: string
  files: SkillFile[]
  versions: SkillVersion[]
}
export interface SkillContent {
  name?: string // only for a new one
  description: string
  text: string
  file?: Blob // left out: the files of the version before stay
}

function form(content: SkillContent) {
  const data = new FormData()
  for (const key of ['name', 'description', 'text'] as const) if (content[key] !== undefined) data.append(key, content[key])
  if (content.file) data.append('file', content.file, 'files.zip')
  return data
}
// group: only ops name one; everybody else gets their own.
const skills = (group?: number) => group ? `/api/system/groups/${group}/skills/` : '/api/agent/skills/'
export const skillsApi = {
  list: (group?: number) => api.get<SkillRow[]>(skills(group)),
  get: (id: number, group?: number) => api.get<Skill>(`${skills(group)}${id}/`),
  create: (content: SkillContent, group?: number) => api.post<Skill>(skills(group), form(content)),
  update: (id: number, content: SkillContent, group?: number) => api.post<Skill>(`${skills(group)}${id}/versions/`, form(content)),
  restore: (id: number, number: number, group?: number) => api.post<Skill>(`${skills(group)}${id}/versions/`, { restore: number }),
  remove: (id: number, group?: number) => api.delete(`${skills(group)}${id}/`),
}
