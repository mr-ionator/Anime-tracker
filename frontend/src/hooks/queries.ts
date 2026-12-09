import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, type EntryPatch } from "../api/client";
import type { Status } from "../api/types";

export function useMe() {
  return useQuery({
    queryKey: ["me"],
    queryFn: async () => {
      try {
        return await api.me();
      } catch (e) {
        if (e instanceof ApiError && e.status === 401) return null;
        throw e;
      }
    },
    staleTime: Infinity,
  });
}

export function useLists() {
  return useQuery({ queryKey: ["lists"], queryFn: api.lists });
}

/** Invalidate everything that depends on library state. */
export function useInvalidateLibrary() {
  const qc = useQueryClient();
  return () => {
    for (const key of ["library", "lists", "home", "explore-search", "explore-sections", "anime", "stats", "activity", "recs"]) {
      qc.invalidateQueries({ queryKey: [key] });
    }
  };
}

export function useAddEntry() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: (b: { anime_id: number; status: Status; list_ids?: number[] }) => api.addEntry(b),
    onSuccess: invalidate,
  });
}

export function useUpdateEntry() {
  const invalidate = useInvalidateLibrary();
  return useMutation({
    mutationFn: ({ id, ...b }: EntryPatch & { id: number }) => api.updateEntry(id, b),
    onSuccess: invalidate,
  });
}

export function useIncrement() {
  const invalidate = useInvalidateLibrary();
  return useMutation({ mutationFn: (id: number) => api.increment(id), onSuccess: invalidate });
}

export function useDeleteEntry() {
  const invalidate = useInvalidateLibrary();
  return useMutation({ mutationFn: (id: number) => api.deleteEntry(id), onSuccess: invalidate });
}

export function useCreateList() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ name, color }: { name: string; color: string }) => api.createList(name, color),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["lists"] }),
  });
}
