export async function api(path, body, signal) {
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
