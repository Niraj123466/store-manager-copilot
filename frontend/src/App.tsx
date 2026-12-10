import { useEffect, useState } from "react";
import {
  type ActionDecisionResponse,
  approveAction,
  fetchHealth,
  rejectAction,
  sendChatMessageStream,
} from "./api/client";
import { ActionPreviewCard } from "./components/ActionPreviewCard";
import { ChatThread, type ChatTurn } from "./components/ChatThread";
import { ReferenceBadge } from "./components/ReferenceBadge";

export default function App() {
  const [sessionId] = useState("mgr-session-1");
  const [storeId, setStoreId] = useState("STORE-001");
  const [referenceDate, setReferenceDate] = useState("2026-12-04");
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [decisions, setDecisions] = useState<Record<string, ActionDecisionResponse>>({});
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  useEffect(() => {
    fetchHealth()
      .then((h) => {
        setStoreId(h.store_id);
        setReferenceDate(h.reference_date);
      })
      .catch(() => {});
  }, []);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = input.trim();
    if (!trimmed || busy) return;
    setInput("");
    setActionError(null);
    setBusy(true);
    const assistantId = `a-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      { id: `u-${Date.now()}`, role: "user", content: trimmed },
      { id: assistantId, role: "assistant", content: "" },
    ]);
    try {
      const resp = await sendChatMessageStream(sessionId, trimmed, (delta) => {
        setTurns((prev) =>
          prev.map((t) => (t.id === assistantId ? { ...t, content: t.content + delta } : t)),
        );
      });
      setReferenceDate(resp.reference_date);
      setTurns((prev) =>
        prev.map((t) =>
          t.id === assistantId
            ? {
                ...t,
                content: resp.reply || t.content,
                agentUsed: resp.agent_used,
                pendingAction: resp.pending_action,
              }
            : t,
        ),
      );
    } catch (err) {
      setTurns((prev) =>
        prev.map((t) =>
          t.id === assistantId ? { ...t, content: `Error: ${(err as Error).message}` } : t,
        ),
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleApprove(actionId: string) {
    setActionError(null);
    setBusy(true);
    try {
      const res = await approveAction(actionId);
      setDecisions((prev) => ({ ...prev, [actionId]: res }));
    } catch (err) {
      setActionError((err as Error).message || "Failed to approve action");
    } finally {
      setBusy(false);
    }
  }

  async function handleReject(actionId: string) {
    setActionError(null);
    setBusy(true);
    try {
      const res = await rejectAction(actionId);
      setDecisions((prev) => ({ ...prev, [actionId]: res }));
    } catch (err) {
      setActionError((err as Error).message || "Failed to reject action");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="app-shell">
      <header className="header">
        <h1>Store Manager Copilot</h1>
        <ReferenceBadge storeId={storeId} referenceDate={referenceDate} />
      </header>
      {actionError ? (
        <div role="alert" className="error-banner" data-testid="action-error-banner">
          {actionError}
        </div>
      ) : null}
      <ChatThread
        turns={turns}
        renderPreview={(preview) => (
          <ActionPreviewCard
            preview={preview}
            decision={decisions[preview.action_id]}
            busy={busy}
            onApprove={handleApprove}
            onReject={handleReject}
          />
        )}
      />
      <form className="chat-form" onSubmit={handleSubmit}>
        <input
          className="chat-input"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Ask about sales, stock, deliveries, or request an action..."
        />
        <button className="btn-send" type="submit" disabled={busy}>
          Send
        </button>
      </form>
    </main>
  );
}

