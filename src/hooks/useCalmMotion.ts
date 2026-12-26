import { useEffect } from "react";

const FRAME = 50; // ms, so 20 frames a second

/**
 * Steps every endless animation by hand at 20 frames a second. Left alone, the browser
 * redraws them at the screen's full rate, which costs several times more for slow orbits.
 * Short, one-time animations still run at full speed. A `--pace` style speeds one up or down.
 */
export function useCalmMotion(still: boolean) {
  useEffect(() => {
    if (still) {
      // The stylesheet stops its own loops. Those started by code have to be stopped here.
      for (const animation of document.getAnimations()) {
        if (!(animation instanceof CSSAnimation) && animation.effect?.getComputedTiming().iterations === Infinity) animation.pause();
      }
      return;
    }
    let last = performance.now();
    const id = setInterval(() => {
      const now = performance.now();
      const passed = Math.min(now - last, 250);
      last = now;
      for (const animation of document.getAnimations()) {
        const effect = animation.effect;
        if (!(effect instanceof KeyframeEffect) || effect.getComputedTiming().iterations !== Infinity) continue;
        const paced = (effect.target as Element | null)?.matches(".mascot-spin, .task-orbit");
        const pace = paced ? parseFloat(getComputedStyle(effect.target!).getPropertyValue("--pace") || "1") : 1;
        if (animation.playState === "running") animation.pause();
        animation.currentTime = Number(animation.currentTime ?? 0) + passed * pace;
      }
    }, FRAME);
    return () => clearInterval(id);
  }, [still]);
}
