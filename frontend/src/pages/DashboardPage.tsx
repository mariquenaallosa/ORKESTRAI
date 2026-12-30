import { useQuery } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { Link } from 'react-router'

import { RunStatusBadge } from '@/components/RunStatusBadge'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { agentsQuery, healthQuery, runsQuery } from '@/features/dashboard/queries'

function QueryState({
  isPending,
  error,
  isEmpty,
  emptyText,
  children,
}: {
  isPending: boolean
  error: Error | null
  isEmpty: boolean
  emptyText: string
  children: ReactNode
}) {
  if (isPending) {
    return <p className="text-muted-foreground">Loading…</p>
  }
  if (error) {
    return <p className="text-destructive">{error.message}</p>
  }
  if (isEmpty) {
    return <p className="text-muted-foreground">{emptyText}</p>
  }
  return children
}

export function DashboardPage() {
  const health = useQuery(healthQuery)
  const agents = useQuery(agentsQuery)
  const runs = useQuery(runsQuery)
  const finishedRuns = runs.data ?? []

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Dashboard</h1>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle>Backend</CardTitle>
          </CardHeader>
          <CardContent>
            {health.isPending ? (
              <p className="text-muted-foreground">Checking…</p>
            ) : health.data?.status === 'ok' ? (
              <Badge>online</Badge>
            ) : (
              <Badge variant="destructive">offline</Badge>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader>
            <CardTitle>Agents</CardTitle>
          </CardHeader>
          <CardContent>
            <QueryState
              isPending={agents.isPending}
              error={agents.error}
              isEmpty={agents.data?.length === 0}
              emptyText="No agents are registered."
            >
              <ul className="flex flex-col gap-2">
                {agents.data?.map((agent) => (
                  <li key={agent.id} className="flex items-center justify-between">
                    <span className="font-medium">{agent.id}</span>
                    <Badge variant="outline">{agent.provider}</Badge>
                  </li>
                ))}
              </ul>
            </QueryState>
          </CardContent>
        </Card>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>Finished copy-review runs</CardTitle>
        </CardHeader>
        <CardContent>
          <QueryState
            isPending={runs.isPending}
            error={runs.error}
            isEmpty={finishedRuns.length === 0}
            emptyText="No finished runs yet."
          >
            <ul className="flex flex-col gap-2">
              {finishedRuns.map((run) => (
                <li key={run.run_id} className="flex items-center justify-between gap-4">
                  <code className="truncate text-xs">{run.run_id}</code>
                  <span className="flex items-center gap-2">
                    <Badge variant="outline">{run.provider}</Badge>
                    <RunStatusBadge status={run.status} />
                    {run.status === 'interrupted' && (
                      <Link
                        to={`/control?run=${encodeURIComponent(run.run_id)}`}
                        className="text-xs underline"
                      >
                        Open to resume
                      </Link>
                    )}
                  </span>
                </li>
              ))}
            </ul>
          </QueryState>
        </CardContent>
      </Card>
    </div>
  )
}
