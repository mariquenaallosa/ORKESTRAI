import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Upload } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { formatSize } from '@/features/clients/values'
import { ASSET_KINDS, type AssetKind, listAssets, uploadAsset } from '@/lib/api'

// Mirrors the backend allowlist so the file picker suggests valid files.
const ACCEPT: Record<AssetKind, string> = {
  logos: '.png,.svg,.jpg,.jpeg,.webp',
  fonts: '.ttf,.otf,.woff,.woff2',
  photos: '.jpg,.jpeg,.png,.webp',
  videos: '.mp4,.mov,.webm',
  audio: '.mp3,.wav,.m4a,.flac',
}

export function ClientAssets({ clientId }: { clientId: string }) {
  const queryClient = useQueryClient()
  const assets = useQuery({
    queryKey: ['assets', clientId],
    queryFn: () => listAssets(clientId),
  })
  const [kind, setKind] = useState<AssetKind>('logos')
  const [file, setFile] = useState<File | null>(null)
  const upload = useMutation({
    mutationFn: (selected: File) => uploadAsset(clientId, kind, selected),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['assets', clientId] }),
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (file) {
      upload.mutate(file)
    }
  }

  return (
    <section aria-label="Assets" className="flex flex-col gap-3">
      <h2 className="text-sm font-medium">Assets</h2>
      {assets.isPending && <p className="text-sm text-muted-foreground">Loading…</p>}
      {assets.error && <p className="text-sm text-destructive">{assets.error.message}</p>}
      {assets.data?.length === 0 && <p className="text-sm text-muted-foreground">No assets yet.</p>}
      {assets.data && assets.data.length > 0 && (
        <table className="text-sm">
          <thead className="text-left text-muted-foreground">
            <tr>
              <th className="font-normal">Kind</th>
              <th className="font-normal">File</th>
              <th className="text-right font-normal">Size</th>
            </tr>
          </thead>
          <tbody>
            {assets.data.map((asset) => (
              <tr key={`${asset.kind}/${asset.name}`}>
                <td className="pr-4">{asset.kind}</td>
                <td className="pr-4 font-mono">{asset.name}</td>
                <td className="text-right tabular-nums">{formatSize(asset.size)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
        <label htmlFor="asset-kind" className="sr-only">
          Asset kind
        </label>
        <select
          id="asset-kind"
          value={kind}
          onChange={(event) => setKind(event.target.value as AssetKind)}
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm"
        >
          {ASSET_KINDS.map((option) => (
            <option key={option} value={option}>
              {option}
            </option>
          ))}
        </select>
        <label htmlFor="asset-file" className="sr-only">
          Asset file
        </label>
        <Input
          id="asset-file"
          type="file"
          accept={ACCEPT[kind]}
          onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          className="w-auto"
        />
        <Button type="submit" variant="outline" disabled={!file || upload.isPending}>
          <Upload aria-hidden />
          Upload
        </Button>
      </form>
      <p className="text-xs text-muted-foreground">
        Uploads never replace an existing file. Use only media whose rights are verified.
      </p>
      {upload.data && <p className="text-sm">Uploaded {upload.data.name}.</p>}
      {upload.error && (
        <p role="alert" className="text-sm text-destructive">
          {upload.error.message}
        </p>
      )}
    </section>
  )
}
