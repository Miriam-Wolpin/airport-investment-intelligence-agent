import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

const EXAMPLE_PROMPTS = [
  "Which airports in New England are strong candidates for terminal expansion?",
  "Compare LAX and Santa Ana airport congestion levels.",
  "What percentage of long-haul flights are out of Anchorage airport?",
  "What is the unmet flight demand in SFO airport and why?",
];

function Message({ message }) {
  return (
    <article className={`message message--${message.role}`}>
      <div className="message__label">
        {message.role === "user" ? "You" : "Intelligence agent"}
      </div>
      <div className="message__body">
        {message.role === "assistant" ? (
          <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
        ) : (
          <p>{message.content}</p>
        )}
      </div>
    </article>
  );
}

export default function App() {
  const [messages, setMessages] = useState([]);
  const [input, setInput] = useState("");
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState("");
  const [voiceError, setVoiceError] = useState("");
  const [isListening, setIsListening] = useState(false);
  const recognitionRef = useRef(null);
  const speechRecognitionSupported =
    typeof window !== "undefined" &&
    Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);

  useEffect(() => {
    if (!speechRecognitionSupported) return undefined;

    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    const recognition = new SpeechRecognition();
    recognition.lang = "en-US";
    recognition.interimResults = false;
    recognition.continuous = false;
    recognition.onresult = (event) => {
      const transcript = Array.from(event.results)
        .map((result) => result[0].transcript)
        .join(" ")
        .trim();
      if (transcript) {
        setInput((current) => `${current}${current.trim() ? " " : ""}${transcript}`);
      }
    };
    recognition.onerror = (event) => {
      if (event.error === "no-speech") return;

      setIsListening(false);
      setVoiceError(
        event.error === "not-allowed" || event.error === "service-not-allowed"
          ? "Microphone permission was not granted."
          : "Voice input could not recognize speech. Please try again.",
      );
    };
    recognition.onend = () => setIsListening(false);
    recognitionRef.current = recognition;

    return () => {
      recognition.onresult = null;
      recognition.onerror = null;
      recognition.onend = null;
      recognition.abort();
      recognitionRef.current = null;
    };
  }, [speechRecognitionSupported]);

  function toggleListening() {
    const recognition = recognitionRef.current;
    if (!recognition) return;

    if (isListening) {
      setIsListening(false);
      recognition.stop();
      return;
    }

    setVoiceError("");
    try {
      recognition.start();
      setIsListening(true);
    } catch {
      setIsListening(false);
      setVoiceError("Voice input could not start. Please try again.");
    }
  }

  async function sendMessage(text) {
    const message = text.trim();
    if (!message || isLoading) return;

    const history = messages
      .slice(-30)
      .map(({ role, content }) => ({ role, content }));
    setMessages((current) => [...current, { role: "user", content: message }]);
    setInput("");
    setError("");
    setIsLoading(true);

    try {
      const response = await fetch("/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ message, history }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || "The analysis service could not answer right now.");
      }
      setMessages((current) => [
        ...current,
        { role: "assistant", content: data.answer },
      ]);
    } catch (requestError) {
      setError(
        requestError instanceof Error
          ? requestError.message
          : "The analysis service could not answer right now.",
      );
    } finally {
      setIsLoading(false);
    }
  }

  function handleSubmit(event) {
    event.preventDefault();
    sendMessage(input);
  }

  return (
    <main className="app-shell">
      <header className="app-header">
        <div className="brand-mark" aria-hidden="true">AI</div>
        <div>
          <p className="eyebrow">Investment screening workspace</p>
          <h1>Airport Investment Intelligence</h1>
          <p className="subtitle">
            Explore deterministic demand, capacity, congestion, and opportunity metrics.
          </p>
        </div>
        <span className="status"><i /> Data-grounded agent</span>
      </header>

      <section className="workspace" aria-label="Airport intelligence chat">
        <div
          className={`conversation ${messages.length === 0 ? "conversation--welcome" : ""}`}
          aria-live="polite"
        >
          {messages.length === 0 ? (
            <div className="welcome">
              <div className="welcome__content">
                <span className="welcome__tag">Start an analysis</span>
                <h2>Where should airport infrastructure investment be explored?</h2>
                <p>
                  Ask about a specific airport, compare congestion pressure, or rank a region.
                  Scores are deterministic screening indicators—not expected ROI.
                </p>
              </div>
              <div className="examples">
                {EXAMPLE_PROMPTS.map((prompt, index) => (
                  <button
                    className="example-prompt"
                    disabled={isLoading}
                    key={prompt}
                    onClick={() => sendMessage(prompt)}
                    type="button"
                  >
                    <span>{String(index + 1).padStart(2, "0")}</span>
                    {prompt}
                  </button>
                ))}
              </div>
            </div>
          ) : (
            <div className="message-list">
              {messages.map((message, index) => (
                <Message key={`${message.role}-${index}`} message={message} />
              ))}
              {isLoading && (
                <div className="loading" role="status">
                  <span /><span /><span />
                  Analyzing aviation data…
                </div>
              )}
            </div>
          )}
        </div>

        <div className="composer-wrap">
          {error && <div className="error" role="alert">{error}</div>}
          {voiceError && <div className="voice-error" role="alert">{voiceError}</div>}
          <form className="composer" onSubmit={handleSubmit}>
            <label className="sr-only" htmlFor="chat-input">Ask about an airport</label>
            <textarea
              id="chat-input"
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey) {
                  event.preventDefault();
                  handleSubmit(event);
                }
              }}
              placeholder="Ask about airport demand, congestion, or expansion opportunity…"
              rows="2"
              value={input}
            />
            {speechRecognitionSupported && (
              <button
                aria-label={isListening ? "Stop voice input" : "Start voice input"}
                aria-pressed={isListening}
                className={`voice-button ${isListening ? "voice-button--active" : ""}`}
                disabled={isLoading}
                onClick={toggleListening}
                title={isListening ? "Stop listening" : "Dictate a question"}
                type="button"
              >
                <svg aria-hidden="true" viewBox="0 0 24 24">
                  <path d="M12 15a4 4 0 0 0 4-4V6a4 4 0 1 0-8 0v5a4 4 0 0 0 4 4Zm-7-4a1 1 0 0 1 2 0 5 5 0 0 0 10 0 1 1 0 1 1 2 0 7 7 0 0 1-6 6.92V21h3a1 1 0 1 1 0 2H8a1 1 0 1 1 0-2h3v-3.08A7 7 0 0 1 5 11Z" />
                </svg>
                {isListening && <span>Listening...</span>}
              </button>
            )}
            <button className="send-button" disabled={isLoading || !input.trim()} type="submit">
              {isLoading ? "Working…" : "Send"}
            </button>
          </form>
          <p className="disclaimer">
            Uses BTS aviation data and deterministic scoring. Congestion metrics are pressure proxies.
          </p>
        </div>
      </section>
    </main>
  );
}
