// Generic renderer for a calculator result dict. Calculator output shapes
// vary (flat metrics, nested "intermediates", lists of warnings/skipped
// zones) so this renders recursively rather than hardcoding per-calculator
// layouts -- the backend is the single source of truth for what a result
// contains, this just displays whatever comes back.

function formatKey(key: string): string {
  return key
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

function ValueNode({ value }: { value: unknown }) {
  if (value === null || value === undefined) {
    return <span className="text-muted">—</span>;
  }
  if (typeof value === "boolean") {
    return <span>{value ? "Yes" : "No"}</span>;
  }
  if (typeof value === "number") {
    return <span className="font-mono">{Number.isInteger(value) ? value : value.toFixed(3)}</span>;
  }
  if (typeof value === "string") {
    return <span>{value}</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="text-muted">none</span>;
    return (
      <ul className="list-disc list-inside">
        {value.map((v, i) => (
          <li key={i}>
            <ValueNode value={v} />
          </li>
        ))}
      </ul>
    );
  }
  if (typeof value === "object") {
    return <DictTable obj={value as Record<string, unknown>} />;
  }
  return <span>{String(value)}</span>;
}

function DictTable({ obj }: { obj: Record<string, unknown> }) {
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 text-sm">
      {Object.entries(obj).map(([key, value]) => (
        <div key={key} className="contents">
          <dt className="text-muted">{formatKey(key)}</dt>
          <dd>
            {key === "clause_ref" ? (
              <span className="clause-ref">{String(value)}</span>
            ) : (
              <ValueNode value={value} />
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export default function ResultDisplay({ result }: { result: Record<string, unknown> }) {
  return (
    <div className="border border-border rounded-lg bg-bone px-4 py-4">
      <DictTable obj={result} />
    </div>
  );
}
