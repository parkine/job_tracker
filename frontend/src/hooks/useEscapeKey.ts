import { useEffect } from "react";

/**
 * Shared hook to close a modal/dialog when the user presses the Escape key.
 * Honors `disabled` (e.g., while saving/deleting) and respects events already
 * handled by nested popovers (such as ApplicationPicker).
 */
export function useEscapeKey(onEscape: () => void, disabled = false): void {
  useEffect(() => {
    if (disabled) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented) return;
      event.preventDefault();
      onEscape();
    };
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [onEscape, disabled]);
}
