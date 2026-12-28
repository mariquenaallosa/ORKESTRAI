import { useMutation, useQuery } from '@tanstack/react-query'
import { Clapperboard, Eye } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { formatCaptionLines, parseCaptionLines } from '@/features/creative/captions'
import {
  type ClientList,
  type FormatId,
  type ReelBrief,
  type TemplateId,
  RIGHTS_CONFIRMATION,
  getCreativeTemplates,
  listAssets,
  parseCaptionFile,
} from '@/lib/api'

export const TITLE_MAX_LENGTH = 60
export const SUBTITLE_MAX_LENGTH = 120
const TEXT_MAX_LENGTH = 200
const NAME_MAX_LENGTH = 60
const ROLE_MAX_LENGTH = 80
const CAMPAIGN_MAX_LENGTH = 60

const SELECT = 'h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm'
const LABEL = 'text-sm font-medium'

type ReelFormProps = {
  clients: ClientList['clients']
  rendering: boolean
  previewing: boolean
  onRender: (brief: ReelBrief) => void
  onPreview: (brief: ReelBrief, seconds: number) => void
}

/** Every choice of a production; it builds the brief the backend validates again. */
export function ReelForm({ clients, rendering, previewing, onRender, onPreview }: ReelFormProps) {
  const catalog = useQuery({ queryKey: ['creative-templates'], queryFn: getCreativeTemplates })
  const [chosenClient, setChosenClient] = useState<string | null>(null)
  const clientId = chosenClient ?? clients[0]?.id ?? ''
  const assets = useQuery({
    queryKey: ['assets', clientId],
    queryFn: () => listAssets(clientId),
    enabled: clientId !== '',
  })
  const [template, setTemplate] = useState<TemplateId>('BrandReel')
  const [title, setTitle] = useState('')
  const [subtitle, setSubtitle] = useState('')
  const [text, setText] = useState('')
  const [name, setName] = useState('')
  const [role, setRole] = useState('')
  const [formats, setFormats] = useState<FormatId[]>(['9x16'])
  const [fps, setFps] = useState(30)
  const [duration, setDuration] = useState(15)
  const [campaign, setCampaign] = useState('')
  const [logo, setLogo] = useState('')
  const [music, setMusic] = useState('')
  const [volume, setVolume] = useState(0.8)
  const [rights, setRights] = useState(false)
  const [captionText, setCaptionText] = useState('')
  const [previewSeconds, setPreviewSeconds] = useState(3)
  const upload = useMutation({
    mutationFn: parseCaptionFile,
    onSuccess: (result) => setCaptionText(formatCaptionLines(result.captions)),
  })

  const logos = assets.data?.filter((asset) => asset.kind === 'logos') ?? []
  const tracks = assets.data?.filter((asset) => asset.kind === 'audio') ?? []
  const fields = catalog.data?.templates.find((item) => item.id === template)?.fields ?? []
  const captions = parseCaptionLines(captionText)
  const ready =
    clientId !== '' &&
    title.trim() !== '' &&
    (template !== 'LowerThird' || name.trim() !== '') &&
    formats.length > 0 &&
    (music === '' || rights) &&
    captions.error === null

  function chooseClient(id: string) {
    // Assets belong to one client, so a new client clears the chosen ones.
    setChosenClient(id)
    setLogo('')
    setMusic('')
    setRights(false)
  }

  function toggleFormat(format: FormatId, checked: boolean) {
    const order = catalog.data?.formats.map((item) => item.id) ?? []
    setFormats((current) =>
      checked
        ? [...current, format].sort((a, b) => order.indexOf(a) - order.indexOf(b))
        : current.filter((item) => item !== format),
    )
  }

  function brief(): ReelBrief {
    return {
      client_id: clientId,
      title,
      template,
      ...(fields.includes('subtitle') && subtitle ? { subtitle } : {}),
      ...(fields.includes('text') && text ? { text } : {}),
      ...(fields.includes('name') ? { name } : {}),
      ...(fields.includes('role') && role ? { role } : {}),
      formats,
      fps,
      duration_seconds: duration,
      ...(campaign.trim() ? { campaign } : {}),
      ...(logo ? { logo } : {}),
      ...(captions.captions.length > 0 ? { captions: captions.captions } : {}),
      ...(music
        ? {
            music: {
              file: music,
              volume,
              fade_seconds: 1,
              rights_confirmation: RIGHTS_CONFIRMATION,
            },
          }
        : {}),
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    onRender(brief())
  }

  return (
    <form onSubmit={submit} className="grid gap-4 md:grid-cols-2">
      <div className="flex flex-col gap-3">
        <label htmlFor="reel-client" className={LABEL}>
          Client
        </label>
        <select
          id="reel-client"
          value={clientId}
          onChange={(event) => chooseClient(event.target.value)}
          className={SELECT}
        >
          {clients.map((client) => (
            <option key={client.id} value={client.id}>
              {client.name}
            </option>
          ))}
        </select>
        {clients.length === 0 && (
          <p className="text-sm text-muted-foreground">Create a client first.</p>
        )}
        <label htmlFor="reel-template" className={LABEL}>
          Template
        </label>
        <select
          id="reel-template"
          value={template}
          onChange={(event) => setTemplate(event.target.value as TemplateId)}
          className={SELECT}
        >
          {(catalog.data?.templates ?? []).map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
        <label htmlFor="reel-title" className={LABEL}>
          Title
        </label>
        <Input
          id="reel-title"
          value={title}
          maxLength={TITLE_MAX_LENGTH}
          onChange={(event) => setTitle(event.target.value)}
          placeholder="Summer Session"
        />
        {fields.includes('subtitle') && (
          <>
            <label htmlFor="reel-subtitle" className={LABEL}>
              Subtitle
            </label>
            <Input
              id="reel-subtitle"
              value={subtitle}
              maxLength={SUBTITLE_MAX_LENGTH}
              onChange={(event) => setSubtitle(event.target.value)}
              placeholder="Radio, streaming, and vinyl culture"
            />
          </>
        )}
        {fields.includes('text') && (
          <>
            <label htmlFor="reel-text" className={LABEL}>
              Text
            </label>
            <Input
              id="reel-text"
              value={text}
              maxLength={TEXT_MAX_LENGTH}
              onChange={(event) => setText(event.target.value)}
            />
          </>
        )}
        {fields.includes('name') && (
          <>
            <label htmlFor="reel-name" className={LABEL}>
              Name
            </label>
            <Input
              id="reel-name"
              value={name}
              maxLength={NAME_MAX_LENGTH}
              onChange={(event) => setName(event.target.value)}
            />
            <label htmlFor="reel-role" className={LABEL}>
              Role
            </label>
            <Input
              id="reel-role"
              value={role}
              maxLength={ROLE_MAX_LENGTH}
              onChange={(event) => setRole(event.target.value)}
            />
          </>
        )}
        <label htmlFor="reel-campaign" className={LABEL}>
          Campaign
        </label>
        <Input
          id="reel-campaign"
          value={campaign}
          maxLength={CAMPAIGN_MAX_LENGTH}
          onChange={(event) => setCampaign(event.target.value)}
          placeholder="Optional"
        />
      </div>

      <div className="flex flex-col gap-3">
        <fieldset className="flex flex-col gap-1">
          <legend className={LABEL}>Formats</legend>
          <div className="flex flex-wrap gap-3 text-sm">
            {(catalog.data?.formats ?? []).map((item) => (
              <label key={item.id} className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={formats.includes(item.id)}
                  onChange={(event) => toggleFormat(item.id, event.target.checked)}
                />
                {item.width}×{item.height}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="flex gap-3">
          <label className={`${LABEL} flex flex-col gap-1`}>
            Duration (s)
            <Input
              type="number"
              value={duration}
              min={catalog.data?.min_duration_seconds ?? 5}
              max={catalog.data?.max_duration_seconds ?? 60}
              onChange={(event) => setDuration(Number(event.target.value))}
              className="w-24"
            />
          </label>
          <label className={`${LABEL} flex flex-col gap-1`}>
            Frame rate
            <select
              value={fps}
              onChange={(event) => setFps(Number(event.target.value))}
              className={SELECT}
            >
              {(catalog.data?.frame_rates ?? [30]).map((rate) => (
                <option key={rate} value={rate}>
                  {rate} fps
                </option>
              ))}
            </select>
          </label>
        </div>
        <label htmlFor="reel-logo" className={LABEL}>
          Logo
        </label>
        <select
          id="reel-logo"
          value={logo}
          onChange={(event) => setLogo(event.target.value)}
          className={SELECT}
        >
          <option value="">No logo</option>
          {logos.map((asset) => (
            <option key={asset.name} value={asset.name}>
              {asset.name}
            </option>
          ))}
        </select>
        <label htmlFor="reel-music" className={LABEL}>
          Music
        </label>
        <select
          id="reel-music"
          value={music}
          onChange={(event) => {
            setMusic(event.target.value)
            setRights(false)
          }}
          className={SELECT}
        >
          <option value="">No music</option>
          {tracks.map((asset) => (
            <option key={asset.name} value={asset.name}>
              {asset.name}
            </option>
          ))}
        </select>
        {music && (
          <div className="flex flex-col gap-2 text-sm">
            <label className="flex items-center gap-2">
              Volume
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={volume}
                onChange={(event) => setVolume(Number(event.target.value))}
              />
              <span className="tabular-nums">{Math.round(volume * 100)}%</span>
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={rights}
                onChange={(event) => setRights(event.target.checked)}
              />
              {RIGHTS_CONFIRMATION}
            </label>
          </div>
        )}
        <label htmlFor="reel-captions" className={LABEL}>
          Captions
        </label>
        <Textarea
          id="reel-captions"
          value={captionText}
          onChange={(event) => setCaptionText(event.target.value)}
          placeholder={'0-2.5 First line\n2.5-5 Second line | wraps here'}
          rows={3}
        />
        <label className="flex items-center gap-2 text-sm">
          Load .srt
          <input
            type="file"
            accept=".srt"
            aria-label="Subtitle file"
            onChange={(event) => {
              const file = event.target.files?.[0]
              if (file) {
                upload.mutate(file)
              }
            }}
          />
        </label>
        {(captions.error ?? upload.error?.message) && (
          <p role="alert" className="text-sm text-destructive">
            {captions.error ?? upload.error?.message}
          </p>
        )}
      </div>

      <div className="flex flex-wrap items-end gap-3 md:col-span-2">
        <Button type="submit" disabled={rendering || !ready}>
          <Clapperboard aria-hidden />
          Render reel
        </Button>
        <label className={`${LABEL} flex flex-col gap-1`}>
          Preview at (s)
          <Input
            type="number"
            value={previewSeconds}
            min={0}
            step={0.5}
            onChange={(event) => setPreviewSeconds(Number(event.target.value))}
            className="w-24"
          />
        </label>
        <Button
          type="button"
          variant="outline"
          disabled={previewing || !ready}
          onClick={() => onPreview(brief(), previewSeconds)}
        >
          <Eye aria-hidden />
          Preview
        </Button>
      </div>
    </form>
  )
}
