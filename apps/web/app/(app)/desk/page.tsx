import type { Metadata } from "next";
import { Suspense } from "react";

import { DeskPage } from "@/components/desk/desk-page";

export const metadata: Metadata = { title: "Research desk — SokoScope" };

export default function Page() {
  return (
    <Suspense>
      <DeskPage />
    </Suspense>
  );
}
