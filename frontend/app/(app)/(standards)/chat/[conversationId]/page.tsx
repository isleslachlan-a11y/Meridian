"use client";

import { useParams } from "next/navigation";
import Chat from "@/components/Chat";

// Loads a past conversation selected from QueryHistoryPanel.tsx. Client
// component + useParams(), matching the existing dynamic-route convention
// in this app (see workspace/[projectId]/page.tsx) rather than the async
// server-component params API.
//
// key={conversationId} (Mode Control, Phase 6): without it, navigating
// between two different /chat/[id] URLs re-uses this exact <Chat> instance
// -- Next.js's App Router does not remount a page component just because
// its own dynamic segment changed. That silently carried BOTH the
// composer's mode selection AND the internal conversationId state (seeded
// from the prop only on first mount, per React's useState rules) over from
// the previous conversation into the next -- mode violating "does not
// carry across conversations" and conversationId going stale enough that a
// message sent right after switching could have been attached to the
// WRONG conversation. Mirrors the exact same fix already applied to
// WorkspaceConversation (see workspace/[projectId]/page.tsx's own
// key={project.id}) for the identical class of problem.
export default function ConversationPage() {
  const { conversationId } = useParams<{ conversationId: string }>();
  return <Chat key={conversationId} initialConversationId={conversationId} />;
}
