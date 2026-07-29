import { useState, useRef, useEffect, useCallback } from "react";
import {
  Send,
  Sparkles,
  AlertCircle,
  Loader2,
  BrainCircuit,
  Square,
} from "lucide-react";
import type { ChatMessage as ChatMessageType } from "@/hooks/use-chat";
import { motion, AnimatePresence } from "framer-motion";
import { useSession } from "@/hooks/use-session";
import {
  useChatHistory,
  useSendChat,
  useStreamChat,
  useSuggestions,
} from "@/hooks/use-chat";
import { Sidebar } from "@/components/Sidebar";
import { ChatMessage } from "@/components/ChatMessage";
import { useAuth } from "@/hooks/use-auth";
import { UserSidebar } from "@/components/UserSidebar";
import { LogIn, LogOut, Mail, Lock, Eye, EyeOff } from "lucide-react";
import { useToast } from "@/hooks/use-toast";

/* ── Floating particle field ─────────────────────────────────────────── */
interface Particle {
  id: number;
  left: number;
  delay: number;
  duration: number;
  size: number;
  opacity: number;
}

function ParticleField() {
  const [particles, setParticles] = useState<Particle[]>([]);

  useEffect(() => {
    setParticles(
      Array.from({ length: 22 }, (_, i) => ({
        id: i,
        left: Math.random() * 100,
        delay: Math.random() * 12,
        duration: 14 + Math.random() * 16,
        size: 2 + Math.random() * 3,
        opacity: 0.08 + Math.random() * 0.12,
      })),
    );
  }, []);

  return (
    <div
      className="absolute inset-0 pointer-events-none overflow-hidden z-0"
      aria-hidden
    >
      {particles.map((p) => (
        <div
          key={p.id}
          className="absolute bottom-0 rounded-full"
          style={{
            left: `${p.left}%`,
            width: p.size,
            height: p.size,
            opacity: p.opacity,
            background:
              p.id % 3 === 0
                ? "#4b8ef0"
                : p.id % 3 === 1
                  ? "#9b79e0"
                  : "#67e8f9",
            animation: `particle-rise ${p.duration}s linear ${p.delay}s infinite`,
          }}
        />
      ))}
    </div>
  );
}

/* ── Typing indicator ────────────────────────────────────────────────── */
const THINKING_MESSAGES = [
  "Zensark agent is Searching…",
  "Zensark agent is thinking…",
  "Zensark agent is typing…",
  "Reading documents…",
];

function TypingIndicator() {
  const [msgIndex, setMsgIndex] = useState(0);

  useEffect(() => {
    const interval = setInterval(() => {
      setMsgIndex((prev) => (prev + 1) % THINKING_MESSAGES.length);
    }, 2000);
    return () => clearInterval(interval);
  }, []);

  return (
    <motion.div
      initial={{ opacity: 0, y: 8 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.95 }}
      className="flex justify-start"
    >
      <div
        className="flex items-center gap-3 px-4 py-3 rounded-2xl rounded-tl-md"
        style={{
          background: "rgba(255,255,255,0.04)",
          border: "1px solid rgba(255,255,255,0.08)",
        }}
      >
        <div
          className="w-6 h-6 rounded-full overflow-hidden flex-shrink-0 flex items-center justify-center"
          style={{
            background: "rgba(75,142,240,0.15)",
            border: "1px solid rgba(75,142,240,0.25)",
          }}
        >
          <img src="/images/Z.jpeg" alt="" className="w-4 object-contain" />
        </div>
        <div className="flex items-center gap-1.5">
          <span className="dot" />
          <span className="dot" />
          <span className="dot" />
        </div>
        <span className="text-[12px] text-muted-foreground font-medium">
          {THINKING_MESSAGES[msgIndex]}
        </span>
      </div>
    </motion.div>
  );
}

/* ── Suggestion chip ─────────────────────────────────────────────────── */
function SuggestionChip({
  text,
  onClick,
}: {
  text: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="suggestion-card text-foreground/75 hover:text-foreground group"
    >
      <span className="text-primary/50 group-hover:text-primary/80 mr-2 transition-colors">
        →
      </span>
      {text}
    </button>
  );
}

/* ── Sign-in gate ─────────────────────────────────────────────────────── */
const AUTH_ERROR_MESSAGES: Record<string, string> = {
  access_denied: "Sign-in was cancelled. Try again when you're ready.",
  state_mismatch: "That sign-in link expired. Please try again.",
  missing_code: "Sign-in didn't complete. Please try again.",
  zoho_error: "Zoho couldn't complete sign-in right now. Please try again shortly.",
};

type CredentialMode = "login" | "claim";

function EmailSignInForm({
  internalLoginEnabled,
  loginInternal,
  claimInternal,
}: {
  internalLoginEnabled: boolean;
  loginInternal: (email: string, password: string) => Promise<{ ok: boolean; error?: string }>;
  claimInternal: (email: string, password: string) => Promise<{ ok: boolean; error?: string }>;
}) {
  const [mode, setMode] = useState<CredentialMode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (!internalLoginEnabled) return null;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!email.trim() || !password || submitting) return;
    setSubmitting(true);
    setError(null);

    const result = mode === "login"
      ? await loginInternal(email.trim(), password)
      : await claimInternal(email.trim(), password);

    setSubmitting(false);
    if (!result.ok) setError(result.error ?? "Something went wrong. Please try again.");
    // On success the auth-me query invalidation (inside useAuth) flips
    // isAuthenticated, which unmounts this form via the parent's redirect.
  };

  return (
    <div className="mt-5 text-left">
      <div className="flex items-center gap-3 mb-4">
        <div className="h-px flex-1" style={{ background: "rgba(255,255,255,0.09)" }} />
        <span className="text-[11px] text-muted-foreground uppercase tracking-wide">or</span>
        <div className="h-px flex-1" style={{ background: "rgba(255,255,255,0.09)" }} />
      </div>

      <form onSubmit={handleSubmit} className="space-y-2.5">
        <div className="relative">
          <Mail className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="you@zensark.com"
            autoComplete="username"
            className="w-full pl-9 pr-3 py-2.5 rounded-xl text-[13px] bg-transparent text-foreground placeholder:text-muted-foreground outline-none"
            style={{ background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.09)" }}
          />
        </div>

        <div className="relative">
          <Lock className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-muted-foreground" />
          <input
            type={showPassword ? "text" : "password"}
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder={mode === "claim" ? "Create a password (10+ characters)" : "Password"}
            autoComplete={mode === "claim" ? "new-password" : "current-password"}
            className="w-full pl-9 pr-9 py-2.5 rounded-xl text-[13px] bg-transparent text-foreground placeholder:text-muted-foreground outline-none"
            style={{ background: "rgba(255,255,255,0.03)", border: "1px solid rgba(255,255,255,0.09)" }}
          />
          <button
            type="button"
            onClick={() => setShowPassword((v) => !v)}
            className="absolute right-3 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground"
            tabIndex={-1}
            aria-label={showPassword ? "Hide password" : "Show password"}
          >
            {showPassword ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
          </button>
        </div>

        {error && (
          <div className="flex items-center gap-2 px-3 py-2 rounded-lg bg-destructive/8 border border-destructive/20">
            <AlertCircle className="w-3.5 h-3.5 text-destructive flex-shrink-0" />
            <p className="text-[12px] text-destructive">{error}</p>
          </div>
        )}

        <button
          type="submit"
          disabled={submitting || !email.trim() || !password}
          className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl text-[13px] font-semibold text-foreground transition-all duration-200 hover:bg-white/10 disabled:opacity-50 disabled:cursor-not-allowed"
          style={{ background: "rgba(255,255,255,0.06)", border: "1px solid rgba(255,255,255,0.12)" }}
        >
          {submitting && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
          {mode === "login" ? "Sign in with email" : "Create password & sign in"}
        </button>
      </form>

      <button
        type="button"
        onClick={() => {
          setMode((m) => (m === "login" ? "claim" : "login"));
          setError(null);
        }}
        className="w-full text-center mt-3 text-[12px] text-muted-foreground hover:text-foreground transition-colors"
      >
        {mode === "login"
          ? "First time here? Set up your password"
          : "Already set up your password? Sign in"}
      </button>
    </div>
  );
}

export function SignInGate({ onSignIn }: { onSignIn: () => void }) {
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const { internalLoginEnabled, loginInternal, claimInternal } = useAuth();

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const code = params.get("auth_error");
    if (code) {
      setErrorMsg(AUTH_ERROR_MESSAGES[code] ?? "Sign-in failed. Please try again.");
      params.delete("auth_error");
      const rest = params.toString();
      window.history.replaceState({}, "", window.location.pathname + (rest ? `?${rest}` : ""));
    }
  }, []);

  return (
    <div className="flex h-screen w-full items-center justify-center bg-background px-4">
      <motion.div
        initial={{ opacity: 0, y: 12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
        className="w-full max-w-sm rounded-2xl p-8 text-center"
        style={{
          background: "rgba(255,255,255,0.04)",
          border: "1px solid rgba(255,255,255,0.09)",
        }}
      >
        <img
          src="/images/zensark-logo.png"
          alt="Zensark"
          className="w-[160px] object-contain mx-auto mb-6"
        />
        <h1 className="text-lg font-display font-bold text-foreground mb-2">
          Sign in to continue
        </h1>
        <p className="text-sm text-muted-foreground mb-6 leading-relaxed">
          The Zensark AI Assistant is for Zensark employees. Sign in with your
          Zoho account to start chatting.
        </p>

        {errorMsg && (
          <div className="mb-4 flex items-center gap-2 px-3 py-2 rounded-lg text-left bg-destructive/8 border border-destructive/20">
            <AlertCircle className="w-3.5 h-3.5 text-destructive flex-shrink-0" />
            <p className="text-[12px] text-destructive">{errorMsg}</p>
          </div>
        )}

        <button
          onClick={onSignIn}
          className="w-full flex items-center justify-center gap-2 py-2.5 rounded-xl text-[13px] font-semibold text-white transition-all duration-200 hover:opacity-90"
          style={{
            background: "linear-gradient(135deg, #4b8ef0, #9b79e0)",
            boxShadow: "0 4px 15px rgba(75,142,240,0.3)",
          }}
        >
          <LogIn className="w-3.5 h-3.5" />
          Sign in with Zoho
        </button>

        <EmailSignInForm
          internalLoginEnabled={internalLoginEnabled}
          loginInternal={loginInternal}
          claimInternal={claimInternal}
        />
      </motion.div>
    </div>
  );
}

/* ── Main page ───────────────────────────────────────────────────────── */
export default function ChatPage() {
  const { toast } = useToast();
  const {
    user,
    isAuthenticated,
    isAdmin,
    isLoading: isAuthLoading,
    login,
    logout,
  } = useAuth();
  const {
    sessionId,
    sessions,
    isInitializing,
    initError,
    createNewSession,
    switchSession,
    deleteSession,
    updateSessionTitle,
  } = useSession(isAuthenticated);
  const [input, setInput] = useState("");
  const messagesEndRef = useRef<HTMLDivElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const composerRef = useRef<HTMLFormElement>(null);

  const {
    data: historyData,
    isLoading: isHistoryLoading,
    isError,
    refetch,
  } = useChatHistory(sessionId);

  const { data: suggestionsData } = useSuggestions(isAuthenticated);
  const suggestions = suggestionsData?.suggestions?.length
    ? suggestionsData.suggestions
    : [
        "What is the remote work policy?",
        "Summarize the IT security requirements",
        "Who do I contact for HR support?",
      ];

  const sendMutation = useSendChat();
  const streamMutation = useStreamChat();
  const messages = historyData?.history ?? [];

  const [optimisticMessages, setOptimisticMessages] = useState<
    ChatMessageType[]
  >([]);
  const [streamingContent, setStreamingContent] = useState<string>("");
  const abortControllerRef = useRef<AbortController | null>(null);

  // ── FIXED: isPending declared ONCE here, used everywhere below ────────
  const isLoading = isInitializing || isHistoryLoading;
  const isPending = streamMutation.isPending;

  // Clear optimistic messages and streaming content when new messages arrive
  useEffect(() => {
    if (!isPending) {
      setOptimisticMessages([]);
      setStreamingContent(""); // ← clear here, AFTER cache is updated
    }
  }, [isPending]);

  // Return focus to the input once a response finishes streaming, matching
  // ChatGPT/Claude/Perplexity-style behavior. The textarea is intentionally
  // `disabled` while isPending is true (so the user can't type mid-stream) —
  // browsers auto-blur a control the instant it becomes disabled, which is
  // the actual reason focus is lost today. Re-enabling it doesn't restore
  // focus on its own, so this effect does that explicitly, exactly when
  // isPending flips true→false (not on mount, not while still pending).
  //
  // "Did the user intentionally focus something else" is checked against
  // the whole composer (textarea + send/stop button), not just the
  // textarea: clicking Send with the mouse leaves the Send/Stop button
  // focused the whole time (React reuses that same <button> DOM node for
  // both states, so it's never disabled or unmounted) - that's residual
  // focus from sending, not the user clicking away, so it must still count
  // as "safe to redirect focus."
  const wasPendingRef = useRef(false);
  useEffect(() => {
    const justFinished = wasPendingRef.current && !isPending;
    wasPendingRef.current = isPending;
    if (!justFinished || !sessionId) return;

    const active = document.activeElement;
    const insideComposer = !!composerRef.current?.contains(active);
    const userFocusedElsewhere = !!active && active !== document.body && !insideComposer;
    const modalOpen = document.querySelector('[role="dialog"]') !== null;
    if (userFocusedElsewhere || modalOpen) return;

    textareaRef.current?.focus();
  }, [isPending, sessionId]);

  const allMessages = [...messages, ...optimisticMessages];

  /* Auto-scroll */
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, isPending, streamingContent]);

  /* Auto-resize textarea */
  const resize = useCallback(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }, []);

  useEffect(() => {
    resize();
  }, [input, resize]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const q = input.trim();
    if (!q || !sessionId || isPending) return;

    // Show user message immediately
    setOptimisticMessages([{ role: "user", content: q }]);
    setStreamingContent("");
    setInput("");

    const controller = new AbortController();
    abortControllerRef.current = controller;

    // If this is the first message, update session title
    if (messages.length === 0 && sessionId) {
      updateSessionTitle(
        sessionId,
        q.slice(0, 30) + (q.length > 30 ? "..." : ""),
      );
    }

    try {
      await streamMutation.mutateAsync({
        question: q,
        sessionId,
        onToken: (token: string) => {
          setStreamingContent((prev) => prev + token);
        },
        signal: controller.signal,
      });
    } catch (err: unknown) {
      if (err instanceof Error && err.name === "AbortError") {
        setOptimisticMessages([]);
        setStreamingContent("");
        return;
      }
      setOptimisticMessages([]);
      setStreamingContent("");
      setInput(q);
      toast({
        title: "Couldn't send that message",
        description: err instanceof Error ? err.message : "Please try again.",
        variant: "destructive",
      });
    }
  };

  const handleStop = () => {
    abortControllerRef.current?.abort();
    streamMutation.reset();
    sendMutation.reset();
    setOptimisticMessages([]);
    setStreamingContent("");
  };
  const handleKey = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      handleSubmit(e);
    }
  };

  /* ── Render ────────────────────────────────────────────────────────── */
  if (isAuthLoading) {
    return (
      <div className="flex h-screen w-full items-center justify-center bg-background">
        <Loader2 className="w-7 h-7 animate-spin text-primary" />
      </div>
    );
  }

  if (!isAuthenticated) {
    return <SignInGate onSignIn={login} />;
  }

  return (
    <div className="flex h-screen w-full bg-background overflow-hidden">
      {isAdmin ? (
        <Sidebar sessionId={sessionId} />
      ) : (
        <UserSidebar
          sessionId={sessionId}
          sessions={sessions}
          onNewChat={createNewSession}
          onSelectSession={switchSession}
          onDeleteSession={deleteSession}
        />
      )}

      <main className="relative flex-1 flex flex-col h-full overflow-hidden">
        {/* Background particles + glow */}
        <ParticleField />

        {/* ── Background "Z" Logo ─────────────────────────────────────── */}
        <div className="absolute inset-0 flex items-center justify-center pointer-events-none z-0 overflow-hidden select-none">
          <div className="relative opacity-[0.12] transition-all duration-700 transform flex items-center justify-center">
            <svg
              className="w-auto h-[60vh] max-w-[80vw]"
              viewBox="0 0 200 200"
              fill="none"
              xmlns="http://www.w3.org/2000/svg"
              style={{ filter: "drop-shadow(0 0 40px rgba(0,71,255,0.3))" }}
            >
              {/* Top Curved Segment */}
              <path
                d="M25 75C25 35 65 20 100 20C135 20 175 35 175 75C175 80 170 85 165 85C140 85 130 75 100 75C70 75 60 85 35 85C30 85 25 80 25 75Z"
                fill="#0047FF"
              />
              {/* Middle Slanted Segment */}
              <path d="M170 80L45 155L30 135L155 60L170 80Z" fill="#00D1FF" />
              {/* Bottom Curved Segment */}
              <path
                d="M25 125C25 120 30 115 35 115C60 115 70 125 100 125C130 125 140 115 165 115C170 115 175 120 175 125C175 165 135 180 100 180C65 180 25 165 25 125Z"
                fill="#0047FF"
              />
            </svg>

            {/* Glass glow halo behind the extracted Z */}
            <div
              className="absolute inset-0 rounded-full blur-[180px] -z-10"
              style={{
                background:
                  "radial-gradient(circle, rgba(0,71,255,0.2) 0%, transparent 75%)",
                width: "120%",
                height: "120%",
                left: "-10%",
                top: "-10%",
              }}
            />
          </div>
        </div>

        <div
          className="absolute top-0 left-1/2 -translate-x-1/2 w-[900px] h-[300px] pointer-events-none z-0"
          style={{
            background:
              "radial-gradient(ellipse at 50% 0%, rgba(75,142,240,0.09) 0%, transparent 65%)",
            filter: "blur(40px)",
          }}
        />

        {/* ── Header ─────────────────────────────────────────────────── */}
        <header
          className="relative z-10 flex items-center justify-between px-6 py-4"
          style={{
            background: "rgba(5,9,18,0.6)",
            backdropFilter: "blur(20px)",
            WebkitBackdropFilter: "blur(20px)",
            borderBottom: "1px solid rgba(255,255,255,0.07)",
          }}
        >
          <div className="flex items-center gap-3">
            <div
              className="w-8 h-8 rounded-lg flex items-center justify-center flex-shrink-0"
              style={{
                background:
                  "linear-gradient(135deg, rgba(75,142,240,0.2), rgba(155,121,224,0.2))",
                border: "1px solid rgba(75,142,240,0.3)",
              }}
            >
              <BrainCircuit className="w-4 h-4 text-primary" />
            </div>
            <div>
              <h1 className="text-[15px] font-display font-bold leading-none tracking-tight text-foreground">
                Zensark Knowledge Chat
              </h1>
              <p className="text-[11px] text-muted-foreground mt-0.5">
                Ask anything about your company documents
              </p>
            </div>
          </div>

          <button
            onClick={() => logout()}
            className="hidden sm:flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[10px] font-medium text-muted-foreground/60 hover:text-destructive transition-all"
            style={{
              background: "rgba(255,255,255,0.04)",
              border: "1px solid rgba(255,255,255,0.07)",
            }}
            title={user?.email}
          >
            <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
            {isAdmin ? "Admin" : user?.name ?? "Employee"}
            <LogOut className="w-3 h-3 ml-0.5" />
          </button>
        </header>

        {/* ── Messages area ───────────────────────────────────────────── */}
        <div className="relative flex-1 overflow-y-auto z-10">
          <div className="max-w-3xl mx-auto px-4 py-6">
            {/* Loading state */}
            {isLoading && (
              <div className="h-64 flex flex-col items-center justify-center gap-3 text-muted-foreground">
                <Loader2 className="w-7 h-7 animate-spin text-primary" />
                <p className="text-sm">Connecting…</p>
              </div>
            )}

            {/* Error state */}
            {!isLoading && isError && (
              <div className="h-64 flex flex-col items-center justify-center gap-4">
                <div className="w-12 h-12 rounded-2xl flex items-center justify-center bg-destructive/8 border border-destructive/20">
                  <AlertCircle className="w-6 h-6 text-destructive" />
                </div>
                <p className="text-sm font-medium text-destructive">
                  Couldn't load this conversation right now.
                </p>
                <button
                  onClick={() => refetch()}
                  className="text-xs px-4 py-2 rounded-lg border border-border/50 text-muted-foreground hover:text-foreground hover:border-primary/40 transition-all"
                >
                  Retry
                </button>
              </div>
            )}

            {/* Empty / welcome state */}
            {!isLoading && !isError && messages.length === 0 && !isPending && (
              <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, ease: "easeOut" }}
                className="relative z-10 flex flex-col items-center justify-center min-h-[60vh] text-center px-4"
              >
                {/* Icon */}
                <div className="relative mb-8">
                  <div
                    className="absolute inset-0 rounded-3xl"
                    style={{
                      background: "rgba(75,142,240,0.12)",
                      filter: "blur(20px)",
                      transform: "scale(1.4)",
                    }}
                  />
                  <div
                    className="relative w-20 h-20 rounded-3xl flex items-center justify-center"
                    style={{
                      background:
                        "linear-gradient(135deg, rgba(75,142,240,0.18) 0%, rgba(155,121,224,0.18) 100%)",
                      border: "1px solid rgba(75,142,240,0.3)",
                      boxShadow: "0 0 0 0 rgba(75,142,240,0.3)",
                      animation: "pulse-ring 2.5s ease-in-out infinite",
                    }}
                  >
                    <Sparkles className="w-9 h-9 text-primary" />
                  </div>
                </div>

                <h2 className="text-3xl font-display font-bold mb-3 gradient-text">
                  How can I help you today?
                </h2>
                <p className="text-muted-foreground text-sm max-w-sm mb-10 leading-relaxed">
                  Powered by Zensark AI — ask questions about your uploaded
                  company documents and I'll find the answers for you.
                </p>

                <div className="flex flex-col gap-2.5 w-full max-w-md">
                  {suggestions.map((s, i) => (
                    <motion.div
                      key={i}
                      initial={{ opacity: 0, y: 10 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ delay: 0.15 + i * 0.08 }}
                    >
                      <SuggestionChip text={s} onClick={() => setInput(s)} />
                    </motion.div>
                  ))}
                </div>
              </motion.div>
            )}

            {/* Messages list */}
            {!isLoading && !isError && allMessages.length > 0 && (
              <div className="space-y-5">
                {allMessages.map((msg, i) => (
                  <ChatMessage key={i} message={msg} index={i} />
                ))}

                {/* Live streaming bubble — words appear here in real time */}
                {streamingContent && (
                  <div className="flex w-full gap-3 justify-start">
                    <div
                      className="relative px-5 py-4 rounded-2xl rounded-tl-md text-[15px] leading-relaxed max-w-[80%] md:max-w-[72%]"
                      style={{
                        background: "rgba(255,255,255,0.04)",
                        border: "1px solid rgba(255,255,255,0.09)",
                      }}
                    >
                      <div className="prose prose-invert max-w-none whitespace-pre-wrap">
                        {streamingContent}
                        <span className="inline-block w-2 h-4 bg-primary/70 ml-1 animate-pulse align-middle" />
                      </div>
                    </div>
                  </div>
                )}

                <div ref={messagesEndRef} className="h-2" />
              </div>
            )}

            {/* Typing indicator */}
            {!isLoading && !isError && (
              <AnimatePresence>
                {isPending && !streamingContent && (
                  <div className="max-w-3xl mx-auto px-4 mt-2">
                    <TypingIndicator />
                  </div>
                )}
              </AnimatePresence>
            )}
          </div>
        </div>

        {/* ── Input bar ───────────────────────────────────────────────── */}
        <div
          className="relative z-10 px-4 py-4"
          style={{
            background: "rgba(5,9,18,0.75)",
            backdropFilter: "blur(20px)",
            WebkitBackdropFilter: "blur(20px)",
            borderTop: "1px solid rgba(255,255,255,0.07)",
          }}
        >
          {!sessionId && !isInitializing && initError && (
            <div className="max-w-3xl mx-auto mb-3 flex items-center justify-between gap-3 px-3 py-2 rounded-lg bg-destructive/8 border border-destructive/20">
              <div className="flex items-center gap-2">
                <AlertCircle className="w-3.5 h-3.5 text-destructive flex-shrink-0" />
                <p className="text-[12px] text-destructive">{initError}</p>
              </div>
              <button
                type="button"
                onClick={() => createNewSession()}
                className="text-xs px-3 py-1 rounded-lg border border-border/50 text-muted-foreground hover:text-foreground hover:border-primary/40 transition-all flex-shrink-0"
              >
                Retry
              </button>
            </div>
          )}
          <form
            ref={composerRef}
            onSubmit={handleSubmit}
            className="max-w-3xl mx-auto flex items-end gap-3 rounded-2xl p-1.5 input-ring"
            style={{
              background: "rgba(255,255,255,0.04)",
              border: "1px solid rgba(255,255,255,0.1)",
            }}
          >
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                resize();
              }}
              onKeyDown={handleKey}
              placeholder="Ask a question about the documents…"
              rows={1}
              disabled={isPending || !sessionId}
              className="flex-1 resize-none bg-transparent border-none outline-none text-sm text-foreground placeholder:text-muted-foreground/50 py-2.5 px-3 leading-relaxed max-h-[140px]"
              style={{ fontFamily: "var(--font-sans)" }}
            />

            {isPending ? (
              <button
                type="button"
                onClick={handleStop}
                className="flex-shrink-0 w-9 h-9 mb-0.5 rounded-xl flex items-center justify-center transition-all duration-200 hover:scale-105"
                style={{
                  background: "linear-gradient(135deg, #ef4444, #dc2626)",
                  boxShadow: "0 0 12px rgba(239,68,68,0.4)",
                }}
                title="Stop generating"
              >
                <Square className="w-3.5 h-3.5 text-white fill-white" />
              </button>
            ) : (
              <button
                type="submit"
                disabled={!input.trim() || !sessionId}
                className="btn-glow flex-shrink-0 w-9 h-9 mb-0.5 rounded-xl flex items-center justify-center transition-all duration-200 disabled:opacity-30 disabled:cursor-not-allowed disabled:transform-none disabled:shadow-none"
                style={{
                  background: "linear-gradient(135deg, #4b8ef0, #9b79e0)",
                }}
              >
                <Send className="w-4 h-4 text-white" />
              </button>
            )}
          </form>

          <p className="text-center text-[10px] text-muted-foreground/40 mt-2">
            Zensark AI can make mistakes — Please double check responses
          </p>
        </div>
      </main>
    </div>
  );
}
