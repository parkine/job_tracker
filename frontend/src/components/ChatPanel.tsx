import { useRef, useState, type FormEvent } from "react";
import {
  Bot,
  Database,
  FileSearch,
  Mail,
  Send,
  Sparkles,
  User,
} from "lucide-react";
import type { ChatCitation, ChatHistoryMessage, ChatTurn } from "../types";
import { sendChatMessage } from "../api";

const STARTER_PROMPTS = [
  "Which assessment deadlines do I have coming up?",
  "What skills are required in my uploaded job descriptions?",
  "Summarize my application statuses and any items that need review.",
];

function CitationCard({ citation }: { citation: ChatCitation }) {
  const isJd = citation.source_type === "jd_pdf";
  const isEmail = citation.source_type === "email";

  return (
    <div className="rounded-lg border border-slate-200 bg-slate-50/90 p-2.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-1.5">
        <span className="inline-flex items-center gap-1 font-semibold text-indigo-700">
          {isJd ? (
            <FileSearch className="h-3.5 w-3.5" />
          ) : isEmail ? (
            <Mail className="h-3.5 w-3.5" />
          ) : (
            <Database className="h-3.5 w-3.5" />
          )}
          {citation.label}
        </span>

        <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
          {citation.company && <span>{citation.company}</span>}
          {citation.similarity !== null && (
            <span className="rounded bg-emerald-100 px-1.5 py-0.5 font-medium text-emerald-700">
              {Math.round(citation.similarity * 100)}% match
            </span>
          )}
        </div>
      </div>

      {citation.filename && (
        <div className="mt-0.5 truncate text-[11px] text-slate-500">{citation.filename}</div>
      )}
      <p className="mt-1 line-clamp-3 text-[11px] leading-relaxed text-slate-700">
        “{citation.snippet}”
      </p>
    </div>
  );
}

export function ChatPanel() {
  const [turns, setTurns] = useState<ChatTurn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const submitQuestion = async (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question || sending) return;

    setError(null);
    const userTurn: ChatTurn = {
      id: `user-${Date.now()}`,
      role: "user",
      content: question,
    };

    const history: ChatHistoryMessage[] = turns.slice(-10).map((t) => ({
      role: t.role,
      content: t.content,
    }));

    setTurns((prev) => [...prev, userTurn]);
    setInput("");
    setSending(true);

    try {
      const res = await sendChatMessage({ message: question, history });
      const assistantTurn: ChatTurn = {
        id: `assistant-${Date.now()}`,
        role: "assistant",
        content: res.answer,
        citations: res.citations,
        tools_used: res.tools_used,
        model_name: res.model_name,
        latency_ms: res.latency_ms,
      };
      setTurns((prev) => [...prev, assistantTurn]);
      setTimeout(() => bottomRef.current?.scrollIntoView({ behavior: "smooth" }), 50);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to get response from assistant.");
    } finally {
      setSending(false);
    }
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    void submitQuestion(input);
  };

  return (
    <aside className="flex h-[calc(100vh-8.5rem)] min-h-[540px] flex-col rounded-xl border border-slate-200 bg-white shadow-sm lg:sticky lg:top-6">
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3.5">
        <div className="flex items-center gap-2">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
            <Sparkles className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Hybrid SQL + RAG Assistant</h2>
            <p className="text-[11px] text-slate-500">
              Grounded answers backed by Postgres SQL &amp; pgvector citations
            </p>
          </div>
        </div>
      </div>

      <div className="flex-1 space-y-4 overflow-y-auto p-4">
        {turns.length === 0 ? (
          <div className="space-y-3 py-4">
            <p className="text-xs text-slate-600">
              Ask structured questions (dates, counts, salaries, deadlines) or unstructured
              questions about uploaded JD PDFs. Every claim is grounded in tool citations.
            </p>
            <div className="space-y-2">
              {STARTER_PROMPTS.map((prompt) => (
                <button
                  key={prompt}
                  type="button"
                  onClick={() => void submitQuestion(prompt)}
                  className="block w-full rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left text-xs text-slate-700 transition hover:border-indigo-300 hover:bg-indigo-50/60 hover:text-indigo-900"
                >
                  {prompt}
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((turn) => (
            <div key={turn.id} className="space-y-2">
              <div
                className={`flex items-start gap-2.5 ${
                  turn.role === "user" ? "flex-row-reverse" : ""
                }`}
              >
                <div
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
                    turn.role === "user"
                      ? "bg-slate-900 text-white"
                      : "bg-indigo-100 text-indigo-700"
                  }`}
                >
                  {turn.role === "user" ? (
                    <User className="h-3.5 w-3.5" />
                  ) : (
                    <Bot className="h-3.5 w-3.5" />
                  )}
                </div>

                <div
                  className={`max-w-[88%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                    turn.role === "user"
                      ? "bg-slate-900 text-white"
                      : "border border-slate-200 bg-white text-slate-800"
                  }`}
                >
                  <div className="whitespace-pre-wrap">{turn.content}</div>

                  {turn.role === "assistant" &&
                    ((turn.tools_used && turn.tools_used.length > 0) || turn.model_name) && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2 text-[10px] text-slate-500">
                        {turn.tools_used?.map((tool, i) => (
                          <span
                            key={`${tool}-${i}`}
                            className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 font-medium text-slate-600"
                          >
                            {tool === "query_applications_sql" ? (
                              <>
                                <Database className="h-2.5 w-2.5" />
                                SQL Tool
                              </>
                            ) : (
                              <>
                                <FileSearch className="h-2.5 w-2.5" />
                                Vector RAG
                              </>
                            )}
                          </span>
                        ))}
                        {turn.model_name && (
                          <span className="ml-auto text-slate-400">
                            {turn.model_name} · {Math.round(turn.latency_ms ?? 0)}ms
                          </span>
                        )}
                      </div>
                    )}
                </div>
              </div>

              {turn.role === "assistant" && turn.citations && turn.citations.length > 0 && (
                <div className="ml-9 space-y-1.5">
                  <div className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">
                    Grounded Sources ({turn.citations.length})
                  </div>
                  {turn.citations.map((cit, idx) => (
                    <CitationCard key={`${cit.label}-${idx}`} citation={cit} />
                  ))}
                </div>
              )}
            </div>
          ))
        )}

        {sending && (
          <div className="flex items-center gap-2 text-xs text-slate-500">
            <Bot className="h-4 w-4 animate-pulse text-indigo-600" />
            <span>Querying Postgres / pgvector and grounding citations...</span>
          </div>
        )}

        {error && (
          <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {error}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form onSubmit={handleSubmit} className="border-t border-slate-200 p-3">
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about deadlines, statuses, or JD skills..."
            className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500"
          />
          <button
            type="submit"
            disabled={sending || !input.trim()}
            className="inline-flex items-center justify-center rounded-lg bg-indigo-600 p-2 text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            aria-label="Send message"
          >
            <Send className="h-4 w-4" />
          </button>
        </div>
      </form>
    </aside>
  );
}
