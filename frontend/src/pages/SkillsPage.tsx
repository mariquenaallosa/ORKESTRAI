import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { getSkill, listAgentProfiles, listSkills } from '@/lib/api'

function SkillDetail({ skillId }: { skillId: string }) {
  const skill = useQuery({ queryKey: ['skill', skillId], queryFn: () => getSkill(skillId) })
  if (skill.isPending) {
    return <p className="text-sm text-muted-foreground">Loading…</p>
  }
  if (skill.error) {
    return <p className="text-sm text-destructive">{skill.error.message}</p>
  }
  return (
    <section aria-label={`${skill.data.name} instructions`} className="flex flex-col gap-2">
      <code className="text-xs text-muted-foreground">{skill.data.path}</code>
      {/* Skill text is shown as plain text, never rendered as HTML. */}
      <pre className="whitespace-pre-wrap rounded-md bg-muted p-3 text-sm">
        {skill.data.instructions}
      </pre>
    </section>
  )
}

export function SkillsPage() {
  const catalog = useQuery({ queryKey: ['skills'], queryFn: listSkills })
  const profiles = useQuery({ queryKey: ['agent-profiles'], queryFn: listAgentProfiles })
  const [selected, setSelected] = useState<string | null>(null)

  function assignedTo(skillId: string): string[] {
    return (profiles.data ?? [])
      .filter((profile) => profile.skills.includes(skillId))
      .map((profile) => profile.id)
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Skills</h1>
      {catalog.isPending && <p className="text-muted-foreground">Loading…</p>}
      {catalog.error && <p className="text-destructive">{catalog.error.message}</p>}
      {catalog.data?.issues.length ? (
        <Card>
          <CardHeader>
            <CardTitle>Invalid skills</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-1 text-sm">
              {catalog.data.issues.map((issue) => (
                <li key={issue.id}>
                  <code>{issue.id}</code>: {issue.error}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}
      {catalog.data?.skills.length === 0 && (
        <p className="text-muted-foreground">No skills found.</p>
      )}
      {catalog.data?.skills.map((skill) => (
        <Card key={skill.id}>
          <CardHeader>
            <CardTitle>{skill.name}</CardTitle>
          </CardHeader>
          <CardContent className="flex flex-col gap-3">
            <p className="text-sm">{skill.description}</p>
            <p className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              Assigned to:
              {assignedTo(skill.id).length === 0
                ? ' no agents'
                : assignedTo(skill.id).map((agent) => (
                    <Badge key={agent} variant="outline">
                      {agent}
                    </Badge>
                  ))}
            </p>
            <Button
              variant="outline"
              size="sm"
              className="self-start"
              aria-expanded={selected === skill.id}
              onClick={() => setSelected(selected === skill.id ? null : skill.id)}
            >
              {selected === skill.id ? 'Hide instructions' : 'Show instructions'}
            </Button>
            {selected === skill.id && <SkillDetail skillId={skill.id} />}
          </CardContent>
        </Card>
      ))}
    </div>
  )
}
