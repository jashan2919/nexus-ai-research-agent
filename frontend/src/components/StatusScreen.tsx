import { Link } from "react-router";
import { Logo } from "./Logo";

export function StatusScreen({ code, title, detail }: { code: string; title: string; detail?: string }) {
  return (
    <div className="ledger flex min-h-full flex-col items-center justify-center gap-6 px-6 text-center">
      <Logo />
      <div>
        <p className="font-mono text-[12px] tracking-[0.3em] text-ember">{code}</p>
        <h1 className="mt-3 font-serif text-[34px] text-paper">{title}</h1>
        {detail && <p className="mt-2 max-w-lg font-mono text-[12px] text-paper-mute">{detail}</p>}
      </div>
      <Link to="/app" className="text-[13px] text-paper-dim underline decoration-paper-faint underline-offset-4 hover:text-paper">
        Back to the workspace
      </Link>
    </div>
  );
}
