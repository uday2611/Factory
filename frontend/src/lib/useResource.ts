import { useEffect, useState } from "react";
import { request } from "./api";

export type Resource<T> = { status: "loading" } | { status: "ready"; data: T } | { status: "error"; message: string };

export function useResource<T>(path: string | null, revision = 0, validate?: (value: unknown) => boolean) {
  const [result, setResult] = useState<Resource<T>>({ status: "loading" });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    setResult({ status: "loading" });
    const timeout = window.setTimeout(() => controller.abort("Request timed out. Try again."), 60_000);
    let active = true;
    request<T>(path, { signal: controller.signal }, validate)
      .then(data => { if (active) setResult({ status: "ready", data }); })
      .catch(error => { if (active) setResult({ status: "error", message: error instanceof Error ? error.message : "Unable to connect to the API." }); })
      .finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [path, revision, attempt, validate]);
  return { result, retry: () => setAttempt(previous => previous + 1) };
}
