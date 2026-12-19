export type Health = { status: 'ok'; version: string; data_ready: boolean }

export async function checkHealth(signal: AbortSignal): Promise<Health> {
  const response = await fetch('/api/health', { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Health check failed')
  const data = await response.json()
  if (data?.status !== 'ok' || typeof data.version !== 'string' || typeof data.data_ready !== 'boolean') {
    throw new Error('Unexpected health response')
  }
  return data
}
