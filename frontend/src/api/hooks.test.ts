import { renderHook, waitFor } from "@testing-library/react";
import { useEffect } from "react";
import { describe, expect, it } from "vitest";
import { useApi, type ApiState } from "./hooks";
import type { ApiResult } from "./client";

describe("useApi", () => {
  it("resolves to a backendError instead of hanging in loading forever if the fetcher rejects", async () => {
    const { result } = renderHook(() => useApi(() => Promise.reject(new Error("boom")), []));

    await waitFor(() => expect(result.current.loading).toBe(false));
    expect(result.current).toMatchObject({ loading: false, kind: "backendError" });
  });

  // `phase-8-round2` (D3). The cancellation flag only prevents a STALE
  // setState; it cannot un-display data that was already committed. Because
  // the `loading` reset used to live in the effect — which runs after the
  // commit — a change of input produced one committed render pairing the NEW
  // resource id with the PREVIOUS resource's data. That frame is what a user
  // sees during rapid navigation between two detail pages.
  //
  // The probe records COMMITTED renders only (an effect never runs for a
  // render React discarded), so it observes what could actually be painted
  // rather than intermediate render passes.
  it("never commits one resource's data under another resource's id", async () => {
    const observed: { id: string; state: ApiState<string> }[] = [];

    const { rerender } = renderHook(
      ({ id }: { id: string }) => {
        const state = useApi(
          () => Promise.resolve<ApiResult<string>>({ kind: "ok", data: id }),
          [id],
        );
        useEffect(() => {
          observed.push({ id, state });
        });
        return state;
      },
      { initialProps: { id: "resource-a" } },
    );

    await waitFor(() =>
      expect(observed.some((entry) => !entry.state.loading && entry.id === "resource-a")).toBe(true),
    );

    rerender({ id: "resource-b" });

    await waitFor(() =>
      expect(observed.some((entry) => !entry.state.loading && entry.id === "resource-b")).toBe(true),
    );

    // The invariant: every committed non-loading `ok` state carries the data
    // of the id it was rendered under.
    for (const entry of observed) {
      if (!entry.state.loading && entry.state.kind === "ok") {
        expect(entry.state.data).toBe(entry.id);
      }
    }
  });

  it("returns to loading as soon as its inputs change", async () => {
    const observed: ApiState<string>[] = [];

    const { rerender } = renderHook(
      ({ id }: { id: string }) => {
        const state = useApi(
          () => Promise.resolve<ApiResult<string>>({ kind: "ok", data: id }),
          [id],
        );
        useEffect(() => {
          observed.push(state);
        });
        return state;
      },
      { initialProps: { id: "resource-a" } },
    );

    await waitFor(() => expect(observed.at(-1)?.loading).toBe(false));
    const committedBeforeChange = observed.length;

    rerender({ id: "resource-b" });

    // The FIRST commit after the input change must already be `loading`.
    expect(observed[committedBeforeChange]?.loading).toBe(true);
    await waitFor(() => expect(observed.at(-1)?.loading).toBe(false));
  });

  it("does not re-fetch or reset when the dependency values are unchanged", async () => {
    let calls = 0;

    const { rerender, result } = renderHook(
      ({ id }: { id: string }) => {
        return useApi(() => {
          calls += 1;
          return Promise.resolve<ApiResult<string>>({ kind: "ok", data: id });
        }, [id]);
      },
      { initialProps: { id: "resource-a" } },
    );

    await waitFor(() => expect(result.current.loading).toBe(false));
    // A fresh `deps` ARRAY with identical values every render must not count
    // as a change — otherwise the in-render reset would loop forever.
    rerender({ id: "resource-a" });
    rerender({ id: "resource-a" });

    expect(calls).toBe(1);
    expect(result.current).toMatchObject({ loading: false, kind: "ok", data: "resource-a" });
  });
});
