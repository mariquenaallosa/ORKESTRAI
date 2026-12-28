import { type FormEvent, useState } from 'react'

import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { productionFiles } from '@/features/creative/productions'
import {
  PUBLISHERS,
  type PostInput,
  type PublisherId,
  type ReelRunSummary,
  type SocialAccount,
  type SocialPost,
} from '@/lib/api'

import { fromLocalInput, toLocalInput } from './dates'

export const TEXT_MAX_LENGTH = 2200
const SELECT = 'h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm'
const LABEL = 'text-sm font-medium'

type PostFormProps = {
  clientId: string
  accounts: SocialAccount[]
  productions: ReelRunSummary[]
  post: SocialPost | null
  defaultTime: string
  saving: boolean
  onSave: (input: PostInput) => void
  onClose: () => void
}

function accountKey(account: { network: string; handle: string }): string {
  return `${account.network}\n${account.handle}`
}

/** Create or edit a post. Saving an approved post sends it back for approval. */
export function PostForm({
  clientId,
  accounts,
  productions,
  post,
  defaultTime,
  saving,
  onSave,
  onClose,
}: PostFormProps) {
  const [account, setAccount] = useState(
    post
      ? accountKey({ network: post.network, handle: post.account })
      : accounts[0]
        ? accountKey(accounts[0])
        : '',
  )
  const [text, setText] = useState(post?.text ?? '')
  const [time, setTime] = useState(post ? toLocalInput(post.scheduled_at) : defaultTime)
  const [runId, setRunId] = useState(post?.run_id ?? '')
  const [mediaFile, setMediaFile] = useState(post?.media_file ?? '')
  const [publisher, setPublisher] = useState<PublisherId>(
    (post?.publisher as PublisherId | undefined) ?? 'simulated',
  )
  const run = productions.find((production) => production.run_id === runId)
  const files = run ? productionFiles(run.formats).map((files) => files.video) : []

  function chooseRun(value: string) {
    setRunId(value)
    const chosen = productions.find((production) => production.run_id === value)
    setMediaFile(chosen ? productionFiles(chosen.formats)[0].video : '')
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const [network, handle] = account.split('\n')
    onSave({
      client_id: clientId,
      network,
      account: handle,
      text,
      run_id: runId || null,
      media_file: runId ? mediaFile : null,
      scheduled_at: fromLocalInput(time),
      publisher,
    })
  }

  return (
    <form onSubmit={submit} className="flex flex-col gap-3" aria-label="Post">
      <label htmlFor="post-account" className={LABEL}>
        Account
      </label>
      <select
        id="post-account"
        value={account}
        onChange={(event) => setAccount(event.target.value)}
        className={SELECT}
      >
        {accounts.map((option) => (
          <option key={accountKey(option)} value={accountKey(option)}>
            {option.network} · {option.handle}
          </option>
        ))}
      </select>
      <label htmlFor="post-text" className={LABEL}>
        Text
      </label>
      <Textarea
        id="post-text"
        value={text}
        maxLength={TEXT_MAX_LENGTH}
        required
        rows={5}
        onChange={(event) => setText(event.target.value)}
      />
      <p className="text-xs text-muted-foreground">
        {[...text].length} / {TEXT_MAX_LENGTH}
      </p>
      <label htmlFor="post-time" className={LABEL}>
        Date and time
      </label>
      <input
        id="post-time"
        type="datetime-local"
        required
        value={time}
        onChange={(event) => setTime(event.target.value)}
        className={SELECT}
      />
      <label htmlFor="post-production" className={LABEL}>
        Production
      </label>
      <select
        id="post-production"
        value={runId}
        onChange={(event) => chooseRun(event.target.value)}
        className={SELECT}
      >
        <option value="">No video</option>
        {productions.map((production) => (
          <option key={production.run_id} value={production.run_id}>
            {production.title || production.run_id}
          </option>
        ))}
      </select>
      {run && files.length > 1 && (
        <>
          <label htmlFor="post-file" className={LABEL}>
            Video
          </label>
          <select
            id="post-file"
            value={mediaFile}
            onChange={(event) => setMediaFile(event.target.value)}
            className={SELECT}
          >
            {files.map((file) => (
              <option key={file} value={file}>
                {file}
              </option>
            ))}
          </select>
        </>
      )}
      <label htmlFor="post-publisher" className={LABEL}>
        Publisher
      </label>
      <select
        id="post-publisher"
        value={publisher}
        onChange={(event) => setPublisher(event.target.value as PublisherId)}
        className={SELECT}
      >
        {PUBLISHERS.map((option) => (
          <option key={option} value={option}>
            {option === 'simulated' ? 'Simulated (never leaves this machine)' : option}
          </option>
        ))}
      </select>
      {post?.status === 'approved' && (
        <p className="text-sm text-muted-foreground">
          Saving changes sends this post back for approval.
        </p>
      )}
      <div className="flex gap-2">
        <Button type="submit" disabled={saving}>
          {post ? 'Save changes' : 'Create draft'}
        </Button>
        <Button type="button" variant="outline" onClick={onClose}>
          Close
        </Button>
      </div>
    </form>
  )
}
