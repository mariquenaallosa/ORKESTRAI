import type { Caption } from '@/lib/api'

const LINE = /^(\d+(?:\.\d+)?)\s*-\s*(\d+(?:\.\d+)?)\s+(.+)$/

/** One caption per line, like `0-2.5 Hello`; ` | ` starts a second line of text. */
export function parseCaptionLines(text: string): { captions: Caption[]; error: string | null } {
  const captions: Caption[] = []
  const lines = text.split('\n')
  for (const [index, raw] of lines.entries()) {
    const line = raw.trim()
    if (line === '') {
      continue
    }
    const match = LINE.exec(line)
    if (match === null) {
      return {
        captions: [],
        error: `Line ${index + 1}: write start-end text, like 0-2.5 Hello.`,
      }
    }
    captions.push({
      start: Number(match[1]),
      end: Number(match[2]),
      text: match[3].split(' | ').join('\n'),
    })
  }
  return { captions, error: null }
}

export function formatCaptionLines(captions: Caption[]): string {
  return captions
    .map((caption) => `${caption.start}-${caption.end} ${caption.text.split('\n').join(' | ')}`)
    .join('\n')
}
