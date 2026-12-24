/** The brand mark: two frames that overlap. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" className={className} aria-hidden>
      <rect
        x="2"
        y="6"
        width="13"
        height="13"
        rx="2.5"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        opacity=".55"
      />
      <rect x="9" y="3" width="13" height="13" rx="2.5" fill="none" stroke="currentColor" strokeWidth="2" />
      <rect x="9" y="6" width="6" height="10" fill="currentColor" />
    </svg>
  );
}
