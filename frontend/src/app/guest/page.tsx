import type { Metadata } from "next";
import { BrandMark } from "@/components/brand-mark";
import { GuestForm } from "./guest-form";

export const metadata: Metadata = { title: "Mehmon tarmog'i" };

export default function GuestPage() {
  return (
    <main className="flex min-h-dvh flex-col bg-white">
      <div className="flex items-center gap-2.5 bg-petrol-800 px-6 py-5 text-white">
        <BrandMark className="h-7 w-7" />
        <span className="wide text-lg font-semibold">Mehmon tarmog&apos;i</span>
      </div>
      <div className="mx-auto w-full max-w-sm px-6 py-10">
        <GuestForm />
      </div>
    </main>
  );
}
