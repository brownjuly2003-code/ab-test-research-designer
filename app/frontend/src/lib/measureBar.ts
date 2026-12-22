// A change of language, font or viewport can wrap the toolbar or a notification.
export function measureBar(property: string) {
  return (bar: HTMLElement | null) => {
    if (!bar) return;
    const root = document.documentElement.style;
    const observer = new ResizeObserver(([entry]) => {
      root.setProperty(property, `${entry.borderBoxSize[0].blockSize}px`);
    });
    observer.observe(bar, { box: "border-box" });
    return () => {
      observer.disconnect();
      root.removeProperty(property);
    };
  };
}
