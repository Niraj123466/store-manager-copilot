import React from "react";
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

function renderInline(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={idx}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function renderFormattedText(content: string): React.ReactNode {
  if (!content) return <span className="typing-indicator">Thinking...</span>;

  // Normalize inline `* **...` bullets onto separate lines so list items render cleanly.
  const normalized = content.replace(/([:.!?])\s+\*\s+(\*\*)/g, "$1\n- $2");
  const lines = normalized.split(/\r?\n/);

  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];

  const flushList = (keyPrefix: number) => {
    if (listItems.length === 0) return;
    blocks.push(
      <ul key={`ul-${keyPrefix}`} className="md-list">
        {listItems.map((item, idx) => (
          <li key={idx}>{renderInline(item)}</li>
        ))}
      </ul>,
    );
    listItems = [];
  };

  lines.forEach((rawLine, idx) => {
    const line = rawLine.trim();
    const bulletMatch = line.match(/^(?:[-*]|\d+\.)\s+(.+)$/);
    if (bulletMatch) {
      listItems.push(bulletMatch[1]);
    } else if (!line) {
      flushList(idx);
    } else {
      flushList(idx);
      blocks.push(
        <p key={`p-${idx}`} className="md-p">
          {renderInline(line)}
        </p>,
      );
    }
  });
  flushList(lines.length);

  return <>{blocks}</>;
}

export function ChatThread({ turns, renderPreview }: ChatThreadProps) {
  return (
    <div className="chat-thread" data-testid="chat-thread">
      {turns.map((t) => (
        <div key={t.id} className={`msg ${t.role === "user" ? "msg-user" : "msg-assistant"}`}>
          <div className="msg-body">
            {t.role === "assistant" ? renderFormattedText(t.content) : t.content}
          </div>
          {t.pendingAction ? renderPreview(t.pendingAction) : null}
        </div>
      ))}
    </div>
  );
}
