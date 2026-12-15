export function Aurora() {
  return (
    <div aria-hidden className="pointer-events-none fixed inset-0 -z-10 overflow-hidden">
      <div className="aurora-blob animate-drift -top-40 -left-40 h-[38rem] w-[38rem] bg-violet-600/40" />
      <div className="aurora-blob animate-drift top-[20%] -right-40 h-[30rem] w-[30rem] bg-cyan-500/25 [animation-delay:-6s]" />
      <div className="aurora-blob animate-drift -bottom-40 left-[30%] h-[34rem] w-[34rem] bg-fuchsia-600/30 [animation-delay:-12s]" />
      <div className="stars absolute inset-0 opacity-60" />
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_at_top,transparent_0%,var(--color-base)_75%)]" />
    </div>
  );
}