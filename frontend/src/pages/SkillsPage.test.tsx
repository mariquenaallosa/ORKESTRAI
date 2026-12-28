import { screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { describe, expect, it } from 'vitest'

import { fakeBackend, json } from '@/test/fake-backend'
import { renderApp } from '@/test/render'

describe('SkillsPage', () => {
  it('lists skills with their agents, shows invalid skills, and inspects instructions', async () => {
    fakeBackend(({ url }) => {
      if (url === '/api/skills') {
        return json({
          skills: [
            {
              id: 'copywriting',
              name: 'copywriting',
              description: 'Write short marketing copy.',
              path: 'skills/copywriting/SKILL.md',
            },
          ],
          issues: [{ id: 'broken', error: 'SKILL.md must start with YAML front matter.' }],
        })
      }
      if (url === '/api/agent-profiles') {
        return json([
          {
            id: 'copywriter',
            name: 'Copywriter',
            role: 'Writes.',
            skills: ['copywriting'],
            tools: ['text_stats'],
            permissions: { analyze_text: true },
          },
        ])
      }
      if (url === '/api/skills/copywriting') {
        return json({
          id: 'copywriting',
          name: 'copywriting',
          description: 'Write short marketing copy.',
          path: 'skills/copywriting/SKILL.md',
          instructions: '# Copywriting\n\n<b>Follow the brief.</b>',
        })
      }
    })
    const user = userEvent.setup()
    renderApp('/skills')

    expect(await screen.findByText('Write short marketing copy.')).toBeInTheDocument()
    expect(await screen.findByText('copywriter')).toBeInTheDocument()
    expect(screen.getByText(/must start with YAML front matter/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Show instructions' }))

    const instructions = await screen.findByRole('region', {
      name: 'copywriting instructions',
    })
    // Markup inside a skill stays visible text instead of becoming HTML.
    expect(within(instructions).getByText(/<b>Follow the brief.<\/b>/)).toBeInTheDocument()
    expect(instructions.querySelector('b')).toBeNull()
  })
})
