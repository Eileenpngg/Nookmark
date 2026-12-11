// All calls to the backend go through here. The frontend holds no business logic.
const API_URL = import.meta.env.VITE_API_URL ?? 'http://localhost:8100'

export type Health = { status: string; database: string }

export async function getHealth(): Promise<Health> {
  const response = await fetch(`${API_URL}/health`)
  if (!response.ok) throw new Error(`API returned ${response.status}`)
  return response.json()
}
