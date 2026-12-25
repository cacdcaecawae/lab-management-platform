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
