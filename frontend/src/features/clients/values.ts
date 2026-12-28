import type { Client } from '@/lib/api'

/** Starting values for a new client; the colors are placeholders to replace. */
export const NEW_CLIENT: Client = {
  id: '',
  name: '',
  activity: [],
  colors: {
    background: '#10141D',
    surface: '#1A2230',
    primary: '#8798FF',
    accent: '#61DAFB',
    text: '#E8EDF5',
    muted: '#94A3B8',
  },
  fonts: [],
  audience: [],
  tone: [],
  slogans: [],
  forbidden_slogans: [],
  restrictions: [],
  social: [],
  brand: '',
}

export function formatSize(bytes: number): string {
  if (bytes < 1024) {
    return `${bytes} B`
  }
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toFixed(1)} KB`
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
