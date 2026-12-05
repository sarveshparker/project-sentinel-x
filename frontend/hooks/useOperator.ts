"use client";

import { useSyncExternalStore } from "react";
import { getOperator, subscribeOperator } from "@/lib/operator";

export function useOperator() {
  return useSyncExternalStore(subscribeOperator, getOperator, () => null);
}
