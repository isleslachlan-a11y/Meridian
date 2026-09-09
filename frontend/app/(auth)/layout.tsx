// Minimal shell for auth pages -- no (app) header, just a centered card.
export default function AuthLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-surface px-4">
      <div className="w-full max-w-sm">{children}</div>
    </div>
  )
}
