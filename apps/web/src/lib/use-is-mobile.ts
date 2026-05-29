"use client";
import { useEffect, useState } from "react";

/**
 * Tracks a max-width media query (default: the Tailwind `sm` breakpoint).
 * Returns false during SSR and the first client render, then settles after mount,
 * so callers must tolerate a single post-hydration update.
 */
export function useIsMobile(maxWidth = 640): boolean {
  const [isMobile, setIsMobile] = useState(false);
  useEffect(() => {
    const mql = window.matchMedia(`(max-width: ${maxWidth}px)`);
    const update = () => setIsMobile(mql.matches);
    update();
    mql.addEventListener("change", update);
    return () => mql.removeEventListener("change", update);
  }, [maxWidth]);
  return isMobile;
}
