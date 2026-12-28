import { queryOptions } from '@tanstack/react-query'

import { getHealth, listAgents, listCopyReviewRuns } from '@/lib/api'

export const healthQuery = queryOptions({
  queryKey: ['health'],
  queryFn: getHealth,
  refetchInterval: 15_000,
})

export const agentsQuery = queryOptions({
  queryKey: ['agents'],
  queryFn: listAgents,
})

export const runsQuery = queryOptions({
  queryKey: ['copy-review-runs'],
  queryFn: listCopyReviewRuns,
})
