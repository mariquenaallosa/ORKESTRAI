import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <Link to="/" className="text-sm underline underline-offset-4">
        Go to the dashboard
      </Link>
    </div>
  )
}
