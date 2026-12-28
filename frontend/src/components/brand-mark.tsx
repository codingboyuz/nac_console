/** An RJ45 socket with its link LED lit: the thing this console watches. */
export function BrandMark({ className = "h-7 w-7" }: { className?: string }) {
  return (
    <svg viewBox="0 0 28 28" className={className} aria-hidden="true">
      <path d="M3 4h22v20h-6v-3h-2v3h-6v-3H9v3H3z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
      <rect x="9" y="9" width="10" height="4.5" rx="1" fill="#3ddc84" />
    </svg>
  );
}
