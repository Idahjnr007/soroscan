import { act, renderHook } from "@testing-library/react";
import {
  ANIMATION_TIMINGS,
  AnimationManager,
  getAnimationClasses,
  getAnimationStyles,
  STATUS_BADGE_STYLES,
  useStatusAnimation,
} from "../status-animations";

class MockIntersectionObserver implements IntersectionObserver {
  static instances: MockIntersectionObserver[] = [];

  readonly root: Element | Document | null = null;
  readonly rootMargin: string;
  readonly thresholds: ReadonlyArray<number>;
  observe = jest.fn();
  unobserve = jest.fn();
  disconnect = jest.fn();
  takeRecords = jest.fn((): IntersectionObserverEntry[] => []);

  constructor(
    private readonly callback: IntersectionObserverCallback,
    options: IntersectionObserverInit = {}
  ) {
    this.rootMargin = options.rootMargin ?? "0px";
    const threshold = options.threshold ?? 0;
    this.thresholds = Array.isArray(threshold) ? threshold : [threshold];
    MockIntersectionObserver.instances.push(this);
  }

  trigger(target: Element, isIntersecting: boolean) {
    const entry: IntersectionObserverEntry = {
      boundingClientRect: target.getBoundingClientRect(),
      intersectionRatio: isIntersecting ? 1 : 0,
      intersectionRect: target.getBoundingClientRect(),
      isIntersecting,
      rootBounds: null,
      target,
      time: 0,
    };

    this.callback([entry], this);
  }
}

function setReducedMotion(matches: boolean) {
  Object.defineProperty(window, "matchMedia", {
    configurable: true,
    writable: true,
    value: jest.fn().mockImplementation((query: string) => ({
      matches: query === "(prefers-reduced-motion: reduce)" && matches,
      media: query,
      onchange: null,
      addListener: jest.fn(),
      removeListener: jest.fn(),
      addEventListener: jest.fn(),
      removeEventListener: jest.fn(),
      dispatchEvent: jest.fn(),
    })),
  });
}

describe("status animation utilities", () => {
  beforeEach(() => {
    MockIntersectionObserver.instances = [];
    window.IntersectionObserver = MockIntersectionObserver;
    setReducedMotion(false);
  });

  afterEach(() => {
    jest.restoreAllMocks();
  });

  describe("getAnimationClasses", () => {
    it("returns no classes for static status", () => {
      expect(getAnimationClasses("static", "urgent", "notification", "lg")).toBe("");
    });

    it.each([
      ["normal", "status-pulse-healthy"],
      ["subtle", "status-pulse-healthy-subtle"],
      ["urgent", "status-pulse-healthy-urgent"],
    ] as const)("uses the %s intensity class", (intensity, expected) => {
      expect(getAnimationClasses("healthy", intensity)).toBe(expected);
    });

    it("appends size and context classes", () => {
      expect(getAnimationClasses("processing", "normal", "dashboard", "sm"))
        .toBe("status-pulse-processing status-dot-sm dashboard");
    });
  });

  describe("getAnimationStyles", () => {
    it("returns no styles for static status", () => {
      expect(getAnimationStyles("static", "urgent", 900)).toEqual({});
    });

    it("uses the configured duration for the selected intensity", () => {
      expect(getAnimationStyles("degraded", "subtle")).toEqual({
        "--animation-duration": `${ANIMATION_TIMINGS.degraded.subtle}ms`,
        animationDuration: `${ANIMATION_TIMINGS.degraded.subtle}ms`,
      });
    });

    it("allows a custom duration to override the configured duration", () => {
      expect(getAnimationStyles("heartbeat", "normal", 4500)).toEqual({
        "--animation-duration": "4500ms",
        animationDuration: "4500ms",
      });
    });

    it("respects a custom duration of zero", () => {
      expect(getAnimationStyles("heartbeat", "normal", 0)).toEqual({
        "--animation-duration": "0ms",
        animationDuration: "0ms",
      });
    });
  });

  describe("AnimationManager", () => {
    it("detects the user's reduced-motion preference", () => {
      setReducedMotion(true);

      expect(AnimationManager.shouldReduceMotion()).toBe(true);
      expect(window.matchMedia).toHaveBeenCalledWith(
        "(prefers-reduced-motion: reduce)"
      );
    });

    it("pauses offscreen animations, resumes visible ones, and observes only once", () => {
      const element = document.createElement("div");

      AnimationManager.observeElement(element);
      AnimationManager.observeElement(element);

      expect(MockIntersectionObserver.instances).toHaveLength(1);
      const [observer] = MockIntersectionObserver.instances;
      expect(observer.observe).toHaveBeenCalledTimes(1);
      expect(observer.observe).toHaveBeenCalledWith(element);

      observer.trigger(element, false);
      expect(element.dataset.visible).toBe("false");
      expect(element.style.animationPlayState).toBe("paused");

      observer.trigger(element, true);
      expect(element.dataset.visible).toBe("true");
      expect(element.style.animationPlayState).toBe("running");

      AnimationManager.unobserveElement(element);
      expect(observer.unobserve).toHaveBeenCalledWith(element);
      expect(observer.disconnect).toHaveBeenCalledTimes(1);
    });

    it("sets and clears the global animation play state", () => {
      AnimationManager.pauseAllAnimations();
      expect(document.documentElement.style.getPropertyValue(
        "--global-animation-play-state"
      )).toBe("paused");

      AnimationManager.resumeAllAnimations();
      expect(document.documentElement.style.getPropertyValue(
        "--global-animation-play-state"
      )).toBe("running");
    });
  });

  describe("useStatusAnimation", () => {
    it("pauses, resumes, and toggles animation classes and styles", () => {
      const { result } = renderHook(() => useStatusAnimation("healthy"));

      expect(result.current.animationClasses).toBe("status-pulse-healthy");
      expect(result.current.animationStyles).toEqual({
        "--animation-duration": `${ANIMATION_TIMINGS.healthy.normal}ms`,
        animationDuration: `${ANIMATION_TIMINGS.healthy.normal}ms`,
      });
      expect(result.current.badgeClasses).toBe(STATUS_BADGE_STYLES.healthy);

      act(() => result.current.pauseAnimation());
      expect(result.current.isPaused).toBe(true);
      expect(result.current.animationClasses).toBe("");
      expect(result.current.animationStyles).toEqual({});

      act(() => result.current.resumeAnimation());
      expect(result.current.isPaused).toBe(false);
      expect(result.current.animationClasses).toBe("status-pulse-healthy");

      act(() => result.current.toggleAnimation());
      expect(result.current.isPaused).toBe(true);
      expect(result.current.animationClasses).toBe("");

      act(() => result.current.toggleAnimation());
      expect(result.current.isPaused).toBe(false);
      expect(result.current.animationClasses).toBe("status-pulse-healthy");
    });

    it("honors explicit intensity with and without context", () => {
      const noContextHook = renderHook(() =>
        useStatusAnimation("healthy", "urgent")
      );
      expect(noContextHook.result.current.animationClasses)
        .toBe("status-pulse-healthy-urgent");

      const contextHook = renderHook(() =>
        useStatusAnimation("healthy", "urgent", "contract-list")
      );
      expect(contextHook.result.current.animationClasses)
        .toBe("status-pulse-healthy-urgent contract-list");
      expect(contextHook.result.current.animationStyles).toEqual({
        "--animation-duration": `${ANIMATION_TIMINGS.healthy.urgent}ms`,
        animationDuration: `${ANIMATION_TIMINGS.healthy.urgent}ms`,
      });

      const contextDefaultHook = renderHook(() =>
        useStatusAnimation("healthy", undefined, "contract-list")
      );
      expect(contextDefaultHook.result.current.animationClasses)
        .toBe("status-pulse-healthy-subtle contract-list");

      setReducedMotion(true);
      const reducedMotionHook = renderHook(() =>
        useStatusAnimation("healthy", "urgent", "contract-list")
      );

      expect(reducedMotionHook.result.current.animationClasses).toBe("");
      expect(reducedMotionHook.result.current.animationStyles).toEqual({});
    });

    it("does not expose the unused isVisible property", () => {
      const { result } = renderHook(() => useStatusAnimation("healthy"));

      expect(result.current).not.toHaveProperty("isVisible");
    });
  });
});
