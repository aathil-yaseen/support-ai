import { BookOpen, Gauge, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";

import { Brand } from "@/components/brand";
import { AiOrb } from "@/components/brand/ai-orb";
import { NeuralField } from "@/components/brand/neural-field";

// What the product actually does today; nothing here is a promise of future work.
const FEATURES = [
  { icon: Sparkles, text: "AI triage, summaries and cited reply drafts" },
  { icon: BookOpen, text: "Answers grounded in your own help articles" },
  { icon: Gauge, text: "Service-level targets, live queues and analytics" },
  { icon: ShieldCheck, text: "Per-workspace data isolation and a full audit log" },
];

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-svh lg:grid-cols-[minmax(0,1.05fr)_minmax(0,1fr)]">
      {/* Cinematic side: decorative, hidden on small screens */}
      <aside className="relative hidden overflow-hidden bg-[#0b1424] text-[#e6eef8] lg:flex lg:flex-col lg:justify-between lg:p-12">
        <div className="absolute inset-0 bg-[radial-gradient(50rem_30rem_at_70%_30%,rgb(37_99_235/0.35),transparent_60%),radial-gradient(30rem_20rem_at_10%_90%,rgb(56_189_248/0.18),transparent_60%)]" />
        <NeuralField tone="dark" className="opacity-80" />
        <Link href="/" aria-label="SupportAI home" className="relative w-fit text-white">
          <Brand className="text-lg" />
        </Link>
        <div className="relative space-y-10">
          <div className="[animation:float-y_7s_ease-in-out_infinite]">
            <AiOrb size={132} />
          </div>
          <div className="max-w-md space-y-4">
            <h2 className="text-[34px] leading-[1.1] font-semibold tracking-[-0.025em] text-white">
              Support that thinks with your team.
            </h2>
            <p className="text-[15px] leading-relaxed text-[#94a3b8]">
              One workspace for every customer conversation, with an AI copilot that reads, sorts
              and drafts while people stay in charge.
            </p>
          </div>
          <ul className="grid max-w-md gap-3">
            {FEATURES.map(({ icon: Icon, text }, i) => (
              <li
                key={text}
                className="flex animate-in items-center gap-3 rounded-xl border border-white/10 bg-white/[0.04] px-3.5 py-2.5 text-sm text-[#cbd8ea] backdrop-blur fill-mode-both duration-500 fade-in-0 slide-in-from-left-2"
                style={{ animationDelay: `${150 + i * 90}ms` }}
              >
                <span className="flex size-7 items-center justify-center rounded-lg bg-[image:var(--ai-gradient)] text-white">
                  <Icon className="size-3.5" aria-hidden />
                </span>
                {text}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative text-xs text-[#94a3b8]">
          AI features run on OpenAI models when the server has an OpenAI key.
        </p>
      </aside>

      {/* Form side */}
      <div className="ambient flex flex-col items-center justify-center gap-8 p-6 sm:p-10">
        <Link href="/" aria-label="SupportAI home" className="lg:hidden">
          <Brand className="text-lg" />
        </Link>
        <main className="w-full max-w-sm animate-in duration-500 fade-in-0 slide-in-from-bottom-2">
          {children}
        </main>
        <p className="text-xs text-muted-foreground">
          <Link href="/privacy" className="hover:underline">
            Privacy
          </Link>
          {" · "}
          <Link href="/terms" className="hover:underline">
            Terms
          </Link>
          {" · "}
          <Link href="/data-deletion" className="hover:underline">
            Data deletion
          </Link>
        </p>
      </div>
    </div>
  );
}
