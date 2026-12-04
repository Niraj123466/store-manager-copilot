import type { ActionPreview } from "../api/client";

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  agentUsed?: string;
  pendingAction?: ActionPreview | null;
}

interface ChatThreadProps {
  turns: ChatTurn[];
  renderPreview: (preview: ActionPreview) => React.ReactNode;
}

export function ChatThread({ turns, renderPreview }: ChatThreadProps) {
  return (
    <div className="chat-thread" data-testid="chat-thread">
      {turns.map((t) => (
        <div key={t.id} className={`msg ${t.role === "user" ? "msg-user" : "msg-assistant"}`}>
          <div>{t.content}</div>
          {t.pendingAction ? renderPreview(t.pendingAction) : null}
        </div>
      ))}
    </div>
  );
}

