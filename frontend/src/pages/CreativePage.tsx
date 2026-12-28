import { useMutation, useQuery } from '@tanstack/react-query'
import { useEffect } from 'react'

import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { ProductionList } from '@/features/creative/ProductionList'
import { ReelForm } from '@/features/creative/ReelForm'
import { ReelMonitor } from '@/features/creative/ReelMonitor'
import { type ReelBrief, listClients, previewFrame, startReelRun } from '@/lib/api'

export { SUBTITLE_MAX_LENGTH, TITLE_MAX_LENGTH } from '@/features/creative/ReelForm'

export function CreativePage() {
  const clients = useQuery({ queryKey: ['clients'], queryFn: listClients })
  const start = useMutation({ mutationFn: startReelRun })
  const preview = useMutation({
    mutationFn: async ({ brief, seconds }: { brief: ReelBrief; seconds: number }) =>
      URL.createObjectURL(await previewFrame({ brief, seconds })),
  })
  const previewUrl = preview.data
  // Release each preview image once a newer one replaces it.
  useEffect(() => {
    return () => {
      if (previewUrl) {
        URL.revokeObjectURL(previewUrl)
      }
    }
  }, [previewUrl])
  const run = start.data
  const clientList = clients.data?.clients ?? []
  const runClient = start.variables?.client_id ?? clientList[0]?.id ?? ''
  const listClient = preview.variables?.brief.client_id ?? runClient

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Creative</h1>
      <Card>
        <CardHeader>
          <CardTitle>New production</CardTitle>
          <CardDescription>
            Videos rendered locally with Remotion in the client's colors, with an optional logo,
            captions and music from the client's assets. Several formats render one after another in
            the same run.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          {clients.error && <p className="text-sm text-destructive">{clients.error.message}</p>}
          <ReelForm
            clients={clientList}
            rendering={start.isPending}
            previewing={preview.isPending}
            onRender={(brief) => start.mutate(brief)}
            onPreview={(brief, seconds) => preview.mutate({ brief, seconds })}
          />
          {start.error && (
            <p role="alert" className="text-sm text-destructive">
              {start.error.message}
            </p>
          )}
          {preview.error && (
            <p role="alert" className="text-sm text-destructive">
              {preview.error.message}
            </p>
          )}
          {preview.isPending && (
            <p className="text-sm text-muted-foreground">Rendering the preview frame…</p>
          )}
          {previewUrl && (
            <img
              src={previewUrl}
              alt="Preview frame"
              className="max-h-96 self-start rounded-md border"
            />
          )}
        </CardContent>
      </Card>
      {run && <ReelMonitor key={run.run_id} runId={run.run_id} clientId={runClient} />}
      {listClient && <ProductionList clientId={listClient} />}
    </div>
  )
}
