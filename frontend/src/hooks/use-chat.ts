import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { API_BASE_URL, jsonHeaders } from "./use-api-config";

export interface SourceInfo {
  file: string;
  file_type?: string | null;
  page?: number | null;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
  sources?: SourceInfo[];
  retrieved_chunks?: number;
}

export interface HistoryResponse {
  session_id: string;
  history: ChatMessage[];
}

export function useChatHistory(sessionId: string | null) {
  return useQuery({
    queryKey: ["chat-history", sessionId],
    queryFn: async (): Promise<HistoryResponse> => {
      if (!sessionId) throw new Error("No session ID");
      const res = await fetch(`${API_BASE_URL}/history/${sessionId}`, {
        credentials: "include",
      });
      if (!res.ok) throw new Error("Failed to fetch history");
      return res.json();
    },
    enabled: !!sessionId,
    retry: 1,
  });
}

export function useSendChat() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      question,
      sessionId,
      signal,
    }: {
      question: string;
      sessionId: string;
      signal?: AbortSignal;
    }) => {
      const res = await fetch(`${API_BASE_URL}/chat`, {
        method: "POST",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify({ question, session_id: sessionId }),
        signal, // ← abort support
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || "Failed to send message");
      }

      const data = await res.json();
      return { ...data, _question: question, _sessionId: sessionId };
    },
    onSuccess: (data) => {
      const key = ["chat-history", data._sessionId];
      const prev = queryClient.getQueryData<HistoryResponse>(key);
      const existing = prev?.history ?? [];

      queryClient.setQueryData<HistoryResponse>(key, {
        session_id: data._sessionId,
        history: [
          ...existing,
          { role: "user" as const, content: data._question },
          {
            role: "assistant" as const,
            content: data.answer,
            sources: data.sources ?? [],
            retrieved_chunks: data.retrieved_chunks ?? 0,
          },
        ],
      });
    },
  });
}

export function useClearHistory() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (sessionId: string) => {
      const res = await fetch(`${API_BASE_URL}/clear/${sessionId}`, {
        method: "POST",
        credentials: "include",
      });
      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || "Failed to clear history");
      }
      return res.json();
    },
    onSuccess: (_, sessionId) => {
      queryClient.invalidateQueries({ queryKey: ["chat-history", sessionId] });
    },
  });
}

export function useSuggestions(enabled: boolean = true) {
  return useQuery({
    queryKey: ["suggestions"],
    queryFn: async (): Promise<{ suggestions: string[] }> => {
      const res = await fetch(`${API_BASE_URL}/suggestions`, {
        credentials: "include",
      });
      if (!res.ok) throw new Error("Failed to fetch suggestions");
      return res.json();
    },
    staleTime: 60000, // Cache for 1 minute
    enabled,
  });
}

export function useStreamChat() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async ({
      question,
      sessionId,
      onToken,
      signal,
    }: {
      question: string;
      sessionId: string;
      onToken: (token: string) => void;
      signal?: AbortSignal;
    }) => {
      const res = await fetch(`${API_BASE_URL}/chat/stream`, {
        method: "POST",
        headers: jsonHeaders,
        credentials: "include",
        body: JSON.stringify({ question, session_id: sessionId }),
        signal,
      });

      if (!res.ok) {
        const errorData = await res.json().catch(() => ({}));
        throw new Error(errorData.detail || "Failed to start the response stream.");
      }

      const reader = res.body!.getReader();
      const decoder = new TextDecoder();
      let sources: SourceInfo[] = [];
      let retrieved_chunks = 0;
      let fullAnswer = ""; // ← collect every token here
      let buffer = ""; // carries a line split across two chunk reads

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        // { stream: true } keeps a multi-byte UTF-8 character split across
        // chunk boundaries in the decoder's own internal buffer instead of
        // emitting a replacement character - without it, a token ending
        // mid-character would corrupt the next JSON.parse.
        buffer += decoder.decode(value, { stream: true });
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? ""; // last entry may be an incomplete line - hold it for the next chunk

        for (const line of lines) {
          if (!line.startsWith("data: ")) continue;
          let data: unknown;
          try {
            data = JSON.parse(line.slice(6));
          } catch {
            continue; // a malformed event shouldn't crash an otherwise-fine stream
          }
          if (!data || typeof data !== "object") continue;
          const event = data as { token?: string; done?: boolean; sources?: SourceInfo[]; retrieved_chunks?: number; error?: string };

          if (event.token) {
            fullAnswer += event.token; // ← accumulate
            onToken(event.token);
          }
          if (event.done) {
            sources = event.sources ?? [];
            retrieved_chunks = event.retrieved_chunks ?? 0;
          }
          if (event.error) throw new Error(event.error);
        }
      }

      return {
        sources,
        retrieved_chunks,
        fullAnswer, // ← return full answer to onSuccess
        _question: question,
        _sessionId: sessionId,
      };
    },

    // ← THIS is what was missing — saves messages to cache after stream ends
    onSuccess: (data) => {
      const key = ["chat-history", data._sessionId];
      const prev = queryClient.getQueryData<HistoryResponse>(key);
      const existing = prev?.history ?? [];

      queryClient.setQueryData<HistoryResponse>(key, {
        session_id: data._sessionId,
        history: [
          ...existing,
          {
            role: "user" as const,
            content: data._question,
          },
          {
            role: "assistant" as const,
            content: data.fullAnswer,
            sources: data.sources ?? [],
            retrieved_chunks: data.retrieved_chunks ?? 0,
          },
        ],
      });
    },
  });
}
