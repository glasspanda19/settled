export async function api(path, body, signal) {
  // A stalled read must not stop polling or leave the UI waiting forever.
  // Do not retry mutations, which may already have committed on the server.
  if (body === undefined && AbortSignal.timeout && AbortSignal.any) {
    const timeout = AbortSignal.timeout(12000);
    signal = signal ? AbortSignal.any([signal, timeout]) : timeout;
  }
  const response = await fetch(
    "/api/" + path,
    body === undefined
      ? { signal }
      : {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
          signal,
        },
  );
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const error = new Error(
      data?.error || "Could not reach Settled. Try again.",
    );
    error.status = response.status;
    throw error;
  }
  return data;
}
