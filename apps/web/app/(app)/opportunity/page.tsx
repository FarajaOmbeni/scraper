import type { Metadata } from "next";
import { Suspense } from "react";

import { EvidencePage } from "@/components/evidence/evidence-page";

export const metadata: Metadata = { title: "Evidence file — SokoScope" };

export default function Page() {
  return (
    <Suspense>
      <EvidencePage />
    </Suspense>
  );
}
