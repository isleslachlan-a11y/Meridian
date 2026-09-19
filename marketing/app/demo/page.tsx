import { redirect } from "next/navigation";

// The content that used to live here now lives at the site root (see
// app/page.tsx) -- this route is kept only as a permanent redirect so any
// existing bookmarks/shared links to /demo keep working, rather than
// leaving two copies of the same page to drift out of sync.
export default function DemoPage() {
  redirect("/");
}
