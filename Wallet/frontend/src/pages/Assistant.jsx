import { useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router";
import { api, walletPath } from "../api.js";

// Questions the customer can click to start
const SUGGESTIONS = [
  "What is the daily payment limit on my EUR account?",
  "How much can I top up with a card at once?",
  "How long is a QR payment code valid?",
  "Does it cost anything to send money to another bank?",
  "What interest does a savings account pay?",
  "I lost my phone. What should I do?",
];

// "... 2,000.00 EUR [1]." -> text with small source badges instead of [1]
function AnswerText({ text }) {
  const parts = text.split(/(\[\d+\])/g);
  return (
    <p className="chat-text">
      {parts.map((part, i) =>
        /^\[\d+\]$/.test(part) ? (
          <span key={i} className="cite">{part.slice(1, -1)}</span>
        ) : (
          part
        )
      )}
    </p>
  );
}

function Sources({ sources }) {
  const cited = sources.filter((s) => s.cited);
  const shown = cited.length ? cited : sources;
  return (
    <details className="sources">
      <summary>
        {cited.length ? `Sources (${cited.length})` : `Retrieved documents (${sources.length})`}
      </summary>
      <ul>
        {shown.map((s) => (
          <li key={s.number}>
            <span className="cite">{s.number}</span>
            <strong>{s.document}</strong>
            {s.section && <> &rsaquo; {s.section}</>}
            <span className="muted"> · relevance {s.relevance.toFixed(2)}</span>
            <div className="muted source-excerpt">{s.excerpt}</div>
          </li>
        ))}
      </ul>
    </details>
  );
}

export default function Assistant() {
  const [params] = useSearchParams();
  const walletId = params.get("wallet");

  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState([]);   // {role: "user" | "assistant", ...}
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [model, setModel] = useState(null);
  const endRef = useRef(null);

  // show which model answers, and warn early if Ollama is not ready
  useEffect(() => {
    api("GET", "/assistant/status")
      .then((status) => {
        setModel(status.llmModel);
        if (!status.ollamaRunning) {
          setError("Ollama is not running on this computer. Start the Ollama app, then ask your question.");
        } else {
          const missing = Object.entries(status.modelsInstalled).filter(([, ok]) => !ok).map(([name]) => name);
          if (missing.length) setError(`Model not installed. Run: ${missing.map((m) => `ollama pull ${m}`).join(" and ")}`);
        }
      })
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, loading]);

  async function ask(text) {
    const q = text.trim();
    if (!q || loading) return;
    setQuestion("");
    setError(null);
    setMessages((m) => [...m, { role: "user", text: q }]);
    setLoading(true);
    try {
      const answer = await api("POST", "/assistant/ask", { question: q });
      setMessages((m) => [...m, { role: "assistant", text: answer.answer, sources: answer.sources,
                                  seconds: answer.durationMs / 1000 }]);
    } catch (e) {
      setError(e.message);
      setMessages((m) => m.slice(0, -1));   // take the question back, so it can be sent again
      setQuestion(q);
    } finally {
      setLoading(false);
    }
  }

  function onKeyDown(e) {
    // Enter sends, Shift+Enter makes a new line
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      ask(question);
    }
  }

  return (
    <>
      <div className="page-header">
        <Link className="back" to={walletId ? walletPath("/dashboard", walletId) : "/"}>
          &larr; {walletId ? "Back to the dashboard" : "Back"}
        </Link>
        <h1>Ask FinNova</h1>
        <p className="muted">
          Questions about our fees, limits, payments and security. The answers come only from
          FinNova's policy documents{model ? `, written by ${model} running on this computer` : ""}.
        </p>
      </div>

      {messages.length === 0 && (
        <div className="card">
          <h2>Try a question</h2>
          <div className="chips">
            {SUGGESTIONS.map((s) => (
              <button key={s} type="button" className="chip" onClick={() => ask(s)} disabled={loading}>
                {s}
              </button>
            ))}
          </div>
        </div>
      )}

      <div className="chat">
        {messages.map((m, i) =>
          m.role === "user" ? (
            <div key={i} className="bubble user">{m.text}</div>
          ) : (
            <div key={i} className="bubble assistant">
              <AnswerText text={m.text} />
              {m.sources?.length > 0 && <Sources sources={m.sources} />}
              <div className="muted chat-meta">{m.seconds.toFixed(1)} s</div>
            </div>
          )
        )}
        {loading && (
          <div className="bubble assistant thinking">
            <span className="dot" /><span className="dot" /><span className="dot" />
            <span className="muted">Searching the policies and writing an answer...</span>
          </div>
        )}
        <div ref={endRef} />
      </div>

      {error && <div className="message error">{error}</div>}

      <form
        className="chat-form card"
        onSubmit={(e) => {
          e.preventDefault();
          ask(question);
        }}
      >
        <textarea
          rows={2}
          maxLength={500}
          placeholder="Ask about limits, fees, top-ups, QR payments..."
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={onKeyDown}
          aria-label="Your question"
        />
        <button className="primary" type="submit" disabled={loading || !question.trim()}>
          {loading ? "Thinking..." : "Ask"}
        </button>
      </form>
      <p className="muted">
        The assistant can make mistakes. It never needs your password, PIN or card number.
      </p>
    </>
  );
}
