import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { ClientAssets } from '@/features/clients/ClientAssets'
import { ClientForm } from '@/features/clients/ClientForm'
import { NEW_CLIENT } from '@/features/clients/values'
import { type Client, getClient, listClients } from '@/lib/api'

// Not a valid client id, so it never collides with a real client.
const NEW = ':new'

function ClientDetail({
  clientId,
  onSaved,
}: {
  clientId: string
  onSaved: (client: Client) => void
}) {
  const client = useQuery({
    queryKey: ['client', clientId],
    queryFn: () => getClient(clientId),
  })
  if (client.isPending) {
    return <p className="text-sm text-muted-foreground">Loading…</p>
  }
  if (client.error) {
    return <p className="text-sm text-destructive">{client.error.message}</p>
  }
  return (
    <div className="flex flex-col gap-6">
      <ClientForm key={clientId} client={client.data} isNew={false} onSaved={onSaved} />
      <ClientAssets clientId={clientId} />
    </div>
  )
}

export function ClientsPage() {
  const queryClient = useQueryClient()
  const clients = useQuery({ queryKey: ['clients'], queryFn: listClients })
  const [chosen, setChosen] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const selected = chosen ?? clients.data?.clients[0]?.id ?? null

  function choose(clientId: string) {
    setChosen(clientId)
    setNotice(null)
  }

  function saved(client: Client) {
    queryClient.setQueryData(['client', client.id], client)
    void queryClient.invalidateQueries({ queryKey: ['clients'] })
    setChosen(client.id)
    setNotice('Profile saved.')
  }

  return (
    <div className="flex flex-col gap-6">
      <h1 className="text-xl font-semibold">Clients</h1>
      {clients.isPending && <p className="text-muted-foreground">Loading…</p>}
      {clients.error && <p className="text-destructive">{clients.error.message}</p>}
      {clients.data?.issues.length ? (
        <Card>
          <CardHeader>
            <CardTitle>Invalid clients</CardTitle>
          </CardHeader>
          <CardContent>
            <ul className="flex flex-col gap-1 text-sm">
              {clients.data.issues.map((issue) => (
                <li key={issue.client}>
                  <code>{issue.client}</code>: {issue.message}
                </li>
              ))}
            </ul>
          </CardContent>
        </Card>
      ) : null}
      <div className="flex flex-wrap gap-2">
        {clients.data?.clients.map((client) => (
          <Button
            key={client.id}
            variant={client.id === selected ? 'default' : 'outline'}
            onClick={() => choose(client.id)}
          >
            {client.name}
          </Button>
        ))}
        <Button variant={selected === NEW ? 'default' : 'ghost'} onClick={() => choose(NEW)}>
          <Plus aria-hidden />
          New client
        </Button>
      </div>
      {notice && <p className="text-sm">{notice}</p>}
      {selected === NEW ? (
        <Card>
          <CardHeader>
            <CardTitle>New client</CardTitle>
          </CardHeader>
          <CardContent>
            <ClientForm client={NEW_CLIENT} isNew onSaved={saved} />
          </CardContent>
        </Card>
      ) : (
        selected && (
          <Card>
            <CardHeader>
              <CardTitle>Profile</CardTitle>
            </CardHeader>
            <CardContent>
              <ClientDetail clientId={selected} onSaved={saved} />
            </CardContent>
          </Card>
        )
      )}
    </div>
  )
}
