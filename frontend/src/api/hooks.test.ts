import { renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { useApi } from "./hooks";

describe("useApi", () => {
  it("resolves to a backendError instead of hanging in loading forever if the fetcher rejects", async () => {
    const { result } = renderHook(() => useApi(() => Promise.reject(new Error("boom")), []));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current).toMatchObject({ loading: false, kind: "backendError" });
  });
});
