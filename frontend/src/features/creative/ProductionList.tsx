import { useQuery } from '@tanstack/react-query'

import { RunStatusBadge } from '@/components/RunStatusBadge'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { productionFiles } from '@/features/creative/productions'
import { type ReelRunSummary, listReelRuns, reelFileUrl } from '@/lib/api'

const NO_CAMPAIGN = 'No campaign'

function byCampaign(runs: ReelRunSummary[]): [string, ReelRunSummary[]][] {
  const groups = new Map<string, ReelRunSummary[]>()
  for (const run of runs) {
    const campaign = run.campaign || NO_CAMPAIGN
    groups.set(campaign, [...(groups.get(campaign) ?? []), run])
  }
  // Named campaigns first, alphabetically; runs without one at the end.
  return [...groups.entries()].sort(([a], [b]) =>
    a === NO_CAMPAIGN ? 1 : b === NO_CAMPAIGN ? -1 : a.localeCompare(b),
  )
}

/** The client's finished productions, grouped by campaign. */
export function ProductionList({ clientId }: { clientId: string }) {
  const runs = useQuery({
    queryKey: ['reel-runs', clientId],
    queryFn: () => listReelRuns(clientId),
    enabled: clientId !== '',
  })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Productions</CardTitle>
        <CardDescription>Finished reels of this client, by campaign.</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {runs.error && <p className="text-sm text-destructive">{runs.error.message}</p>}
        {runs.data?.length === 0 && (
          <p className="text-sm text-muted-foreground">No productions yet.</p>
        )}
        {byCampaign(runs.data ?? []).map(([campaign, group]) => (
          <section key={campaign} aria-label={campaign} className="flex flex-col gap-2">
            <h2 className="text-sm font-medium">{campaign}</h2>
            <ul className="flex flex-col gap-1 text-sm">
              {group.map((run) => (
                <li key={run.run_id} className="flex flex-wrap items-center gap-3">
                  <span>{run.title || run.run_id}</span>
                  <RunStatusBadge status={run.status} />
                  {run.status === 'completed' &&
                    productionFiles(run.formats).map((files) => (
                      <a
                        key={files.video}
                        href={reelFileUrl(run.run_id, clientId, files.video)}
                        download
                        className="underline underline-offset-4"
                      >
                        {files.format ?? run.formats[0] ?? 'MP4'}
                      </a>
                    ))}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </CardContent>
    </Card>
  )
}
