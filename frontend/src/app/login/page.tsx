import type { Metadata } from "next";
import { Suspense } from "react";
import { BrandMark } from "@/components/brand-mark";
import { LoginForm } from "./login-form";

export const metadata: Metadata = { title: "Kirish" };

/** Two rows of sockets, lit from left to right once: the switch coming up. */
function PoweringUp() {
  return (
    <div className="chassis w-fit max-w-full overflow-hidden rounded-md p-3" aria-hidden="true">
      <div className="flex gap-1.5">
        {Array.from({ length: 12 }, (_, c) => (
          <div key={c} className={`flex flex-col gap-1.5 ${c === 6 ? "ml-2.5" : ""}`}>
            {[0, 1].map((r) => (
              <span key={r} className={`port block ${r === 0 ? "top" : ""}`} data-state="down">
                <span className="led led-boot" style={{ animationDelay: `${300 + c * 90 + r * 45}ms` }} />
              </span>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export default function LoginPage() {
  return (
    <main className="grid min-h-dvh grid-cols-[minmax(0,1fr)] grid-rows-[auto_1fr] lg:grid-cols-[1.1fr_1fr] lg:grid-rows-1">
      <section className="flex flex-col gap-6 bg-petrol-800 px-6 py-6 text-white lg:p-12">
        <div className="flex items-center gap-2.5">
          <BrandMark className="h-8 w-8" />
          <span className="wide text-lg font-semibold">NAC Console</span>
        </div>
        <div className="space-y-8 lg:my-auto">
          <PoweringUp />
          <div className="hidden max-w-md lg:block">
            <h2 className="wide text-3xl font-semibold leading-tight">Tarmoqqa kim ulanganini va qaysi port ishlayotganini ko&apos;ring</h2>
            <p className="mt-4 text-petrol-100">
              Huawei, Cisco va TP-Link switch&apos;larini bitta joydan boshqaring. Port yoki switch uzilsa, bir necha soniyada shu yerda ko&apos;rinadi.
            </p>
          </div>
        </div>
        <p className="hidden text-sm text-petrol-200 lg:block">Barcha amallar audit jurnaliga yoziladi.</p>
      </section>
      <section className="flex items-start justify-center bg-white px-6 py-10 lg:items-center">
        <Suspense>
          <LoginForm />
        </Suspense>
      </section>
    </main>
  );
}
