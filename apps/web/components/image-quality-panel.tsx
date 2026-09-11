import type { ImageQualityReport, ImageQualityStatus } from "@/lib/image-quality";

const VERDICT: Record<ImageQualityStatus, { eyebrow: string; title: string; description: string }> = {
  PASS: {
    eyebrow: "Ready after review",
    title: "Automated checks passed.",
    description: "Inspect the cutout once, then retain this listing image.",
  },
  WARNING: {
    eyebrow: "Review required",
    title: "One detail needs your eyes.",
    description: "The image can be retained after you confirm the flagged item is acceptable.",
  },
  REJECT: {
    eyebrow: "Use another original",
    title: "This image should not be retained.",
    description: "Fix the failed checks with a clearer, better-framed source photo.",
  },
};

const MARK: Record<ImageQualityStatus, string> = {
  PASS: "✓",
  WARNING: "!",
  REJECT: "×",
};

export function ImageQualityPanel({ report }: { report: ImageQualityReport }) {
  const verdict = VERDICT[report.status];
  return (
    <section className={`quality-panel quality-${report.status.toLowerCase()}`} aria-label="Automated image quality checks">
      <header className="quality-verdict">
        <span className="quality-verdict-mark" aria-hidden="true">{MARK[report.status]}</span>
        <div>
          <small>{verdict.eyebrow}</small>
          <strong>{verdict.title}</strong>
          <p>{verdict.description}</p>
        </div>
      </header>
      <ul className="quality-checks">
        {report.checks.map((item) => (
          <li className={`quality-check quality-${item.status.toLowerCase()}`} key={item.key}>
            <span aria-hidden="true">{MARK[item.status]}</span>
            <div><strong>{item.label}</strong><small>{item.summary}</small></div>
            <i>{item.metric}</i>
          </li>
        ))}
      </ul>
    </section>
  );
}
