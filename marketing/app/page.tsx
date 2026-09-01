// Minimal placeholder home page (this prompt's whole scope) -- brand mark,
// one-line positioning statement, sign-in link. No hero copy, no page
// sections -- the full landing page copy/design pass is separate, deferred
// work. (The relocated demo-request page at /demo is real, more developed
// content, moved here from frontend/(marketing)/demo/ -- see app/demo/ --
// but nothing on this page links to it yet; wiring the two together is
// part of that deferred design pass, not this scaffold.)
export default function Home() {
  return (
    <main className="flex-1 flex flex-col items-center justify-center px-6 py-24 text-center">
      <span aria-hidden="true" className="font-display font-semibold text-5xl text-pine-900">
        §
      </span>
      <h1 className="font-display font-semibold text-3xl text-pine-950 mt-4">Meridian</h1>
      <p className="text-base text-muted mt-3 max-w-md">
        Engineering intelligence for building services.
      </p>
      <a
        href="https://app.meridian.engineer"
        className="mt-10 inline-block bg-pine-900 text-cream rounded-lg px-6 py-3 font-medium hover:bg-pine-800 transition-colors"
      >
        Sign in
      </a>
    </main>
  );
}
