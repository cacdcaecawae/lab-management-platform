import { api } from './client'

// One AI client on one computer that acts as the member (backend agent_access).
export interface AgentConnection {
  id: number
  client: string
  computer: string
  created_at: string
  seen_at: string
  expires_at: string
}

export const agentApi = {
  connections: () => api.get<AgentConnection[]>('/api/agent/connections/'),
  disconnect: (id: number) => api.delete(`/api/agent/connections/${id}/`),
  newCode: (password: string, code?: string) => api.post<{ code: string }>('/api/agent/code/', { password, code }),
}
