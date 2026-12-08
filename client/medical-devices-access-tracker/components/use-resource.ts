"use client";
import { useEffect, useState } from "react";
import { fetchJSON } from "@/lib/api";

export function useResource<T>(url: string) {
  const [result, setResult] = useState<{ url: string; data?: T; error?: string }>({ url: "" });
  useEffect(() => {
    const controller = new AbortController();
    fetchJSON<T>(url, controller.signal).then(
      data => setResult({ url, data }),
      error => { if (!controller.signal.aborted) setResult({ url, error: error.message }); },
    );
    return () => controller.abort();
  }, [url]);
  return { data: result.data, error: result.url === url ? result.error : undefined, busy: result.url !== url };
}
