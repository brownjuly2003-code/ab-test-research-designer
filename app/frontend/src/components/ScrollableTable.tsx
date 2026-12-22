import type { ReactNode } from "react";

// WebKit needs an explicit tab stop. Skip it when every column fits.
function watchOverflow(grid: HTMLDivElement | null) {
  if (!grid) return;
  const scrollColumn = (event: KeyboardEvent) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const cell = grid.querySelector("td");
    if (!cell) return;
    // Native arrow distances can snap back to the same column. Consume the key
    // even at either edge so the wizard does not switch steps.
    event.preventDefault();
    grid.scrollLeft += event.key === "ArrowRight" ? cell.offsetWidth : -cell.offsetWidth;
  };
  const observer = new ResizeObserver(() => {
    const scrollable = grid.scrollWidth > grid.clientWidth;
    grid.tabIndex = scrollable ? 0 : -1;
    grid.onkeydown = scrollable ? scrollColumn : null;
  });
  observer.observe(grid);
  observer.observe(grid.firstElementChild!);
  return () => {
    observer.disconnect();
    grid.onkeydown = null;
  };
}

export default function ScrollableTable({ className, label, columns, children }: {
  className: string;
  label: string;
  columns: string[];
  children: ReactNode;
}) {
  return (
    <div className={className} role="group" aria-label={label} ref={watchOverflow}>
      <table>
        <thead>
          <tr>{columns.map((label, index) => <th key={index} scope="col">{label}</th>)}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  );
}
