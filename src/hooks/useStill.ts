import { useEffect, useState } from "react";

/** True while the window is hidden or in the background, when animation is wasted work. */
export function useStill(): boolean {
  const [still, setStill] = useState(false);
  useEffect(() => {
    const check = () => setStill(document.hidden || !document.hasFocus());
    check();
    window.addEventListener("focus", check);
    window.addEventListener("blur", check);
    document.addEventListener("visibilitychange", check);
    return () => {
      window.removeEventListener("focus", check);
      window.removeEventListener("blur", check);
      document.removeEventListener("visibilitychange", check);
    };
  }, []);
  return still;
}
