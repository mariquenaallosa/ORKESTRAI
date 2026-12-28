import { useMutation } from '@tanstack/react-query'
import { Save } from 'lucide-react'
import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { type BrandColors, type Client, createClient, updateClient } from '@/lib/api'

const COLOR_NAMES: (keyof BrandColors)[] = [
  'background',
  'surface',
  'primary',
  'accent',
  'text',
  'muted',
]

const LIST_FIELDS = [
  ['activity', 'Activity'],
  ['tone', 'Tone'],
  ['audience', 'Audience'],
  ['fonts', 'Fonts'],
  ['slogans', 'Slogans'],
  ['forbidden_slogans', 'Forbidden slogans'],
  ['restrictions', 'Restrictions'],
] as const

type ListField = (typeof LIST_FIELDS)[number][0]

/** One list item per line; blank lines are dropped. */
function toLines(text: string): string[] {
  return text
    .split('\n')
    .map((line) => line.trim())
    .filter((line) => line !== '')
}

function socialToText(client: Client): string {
  return client.social.map(({ network, handle }) => `${network}: ${handle}`).join('\n')
}

function textToSocial(text: string): Client['social'] {
  return toLines(text).map((line) => {
    const separator = line.indexOf(':')
    return separator === -1
      ? { network: line, handle: '' }
      : {
          network: line.slice(0, separator).trim(),
          handle: line.slice(separator + 1).trim(),
        }
  })
}

function titleCase(name: string): string {
  return name.charAt(0).toUpperCase() + name.slice(1)
}

type ClientFormProps = {
  client: Client
  isNew: boolean
  onSaved: (client: Client) => void
}

export function ClientForm({ client, isNew, onSaved }: ClientFormProps) {
  const [id, setId] = useState(client.id)
  const [name, setName] = useState(client.name)
  const [colors, setColors] = useState(client.colors)
  const [lists, setLists] = useState<Record<ListField, string>>(
    () =>
      Object.fromEntries(LIST_FIELDS.map(([field]) => [field, client[field].join('\n')])) as Record<
        ListField,
        string
      >,
  )
  const [social, setSocial] = useState(() => socialToText(client))
  const [brand, setBrand] = useState(client.brand)
  const save = useMutation({
    mutationFn: (draft: Client) => (isNew ? createClient(draft) : updateClient(draft)),
    onSuccess: onSaved,
  })

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    save.mutate({
      ...client,
      id,
      name,
      colors,
      ...(Object.fromEntries(
        LIST_FIELDS.map(([field]) => [field, toLines(lists[field])]),
      ) as Record<ListField, string[]>),
      social: textToSocial(social),
      brand,
    })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <div className="flex flex-col gap-1">
          <label htmlFor="client-id" className="text-sm font-medium">
            Client id
          </label>
          <Input
            id="client-id"
            value={id}
            disabled={!isNew}
            onChange={(event) => setId(event.target.value)}
            placeholder="lowercase-with-dashes"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="client-name" className="text-sm font-medium">
            Name
          </label>
          <Input id="client-name" value={name} onChange={(event) => setName(event.target.value)} />
        </div>
      </div>
      <fieldset className="grid grid-cols-2 gap-3 sm:grid-cols-3">
        <legend className="mb-1 text-sm font-medium">Colors</legend>
        {COLOR_NAMES.map((color) => (
          <div key={color} className="flex items-center gap-2">
            <span
              aria-hidden
              className="size-5 shrink-0 rounded border"
              style={{ background: colors[color] }}
            />
            <label htmlFor={`color-${color}`} className="sr-only">
              {titleCase(color)} color
            </label>
            <Input
              id={`color-${color}`}
              value={colors[color]}
              onChange={(event) => setColors({ ...colors, [color]: event.target.value })}
              className="font-mono"
            />
            <span className="text-xs text-muted-foreground">{color}</span>
          </div>
        ))}
      </fieldset>
      <p className="text-xs text-muted-foreground">Lists take one item per line.</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {LIST_FIELDS.map(([field, label]) => (
          <div key={field} className="flex flex-col gap-1">
            <label htmlFor={`client-${field}`} className="text-sm font-medium">
              {label}
            </label>
            <Textarea
              id={`client-${field}`}
              value={lists[field]}
              onChange={(event) => setLists({ ...lists, [field]: event.target.value })}
            />
          </div>
        ))}
        <div className="flex flex-col gap-1">
          <label htmlFor="client-social" className="text-sm font-medium">
            Social accounts
          </label>
          <Textarea
            id="client-social"
            value={social}
            onChange={(event) => setSocial(event.target.value)}
            placeholder="network: handle"
          />
        </div>
      </div>
      <label htmlFor="client-brand" className="text-sm font-medium">
        Brand guide
      </label>
      <Textarea
        id="client-brand"
        value={brand}
        onChange={(event) => setBrand(event.target.value)}
        className="min-h-32 font-mono"
      />
      {save.error && (
        <p role="alert" className="text-sm text-destructive">
          {save.error.message}
        </p>
      )}
      <Button type="submit" className="self-start" disabled={save.isPending}>
        <Save aria-hidden />
        {isNew ? 'Create client' : 'Save profile'}
      </Button>
    </form>
  )
}
