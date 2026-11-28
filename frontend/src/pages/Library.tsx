import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";

import { api } from "../api";
import { useMe } from "../useMe";

export function Library() {
  const qc = useQueryClient();
  const { canEdit } = useMe();
  const contracts = useQuery({ queryKey: ["contracts"], queryFn: api.contracts });
  const [filter, setFilter] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: api.upload,
    onSuccess: (r) => {
      setMessage(
        r.kind === "amendment"
          ? `${r.contract_id} amended to v${r.version}: ${r.changed_clauses.join(", ")}`
          : `${r.contract_id} uploaded as v${r.version}`,
      );
      qc.invalidateQueries({ queryKey: ["contracts"] });
      qc.invalidateQueries({ queryKey: ["contract", r.contract_id] });
      qc.invalidateQueries({ queryKey: ["clauses", r.contract_id] });
    },
    onError: (e: Error) => setMessage(e.message),
  });

  const remove = useMutation({
    mutationFn: api.remove,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["contracts"] }),
  });

  const rows = (contracts.data ?? []).filter((c) =>
    `${c.contract_id} ${c.vendor} ${c.doc_type}`.toLowerCase().includes(filter.toLowerCase()),
  );

  return (
    <>
      <h1>Contract library</h1>
      <p className="muted">
        Upload a contract (.md, .pdf, .docx) to create version 1. Upload an amendment to replace only
        the clauses it names; the old wording stays in the version history.
      </p>
      <div className="panel row">
        {!canEdit && (
          <span className="muted small">Only contract editors can upload or delete contracts.</span>
        )}
        <label className="btn primary" hidden={!canEdit}>
          {upload.isPending ? "Uploading…" : "Upload contract or amendment"}
          <input
            type="file"
            accept=".md,.markdown,.txt,.pdf,.docx"
            hidden
            data-testid="upload-input"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) upload.mutate(f);
              e.target.value = "";
            }}
          />
        </label>
        {message && <span role="status">{message}</span>}
        <span className="grow" />
        <input
          type="text"
          placeholder="Filter by ID, vendor or type"
          aria-label="Filter contracts"
          style={{ maxWidth: 280 }}
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        />
      </div>

      <h2>
        {rows.length} contract{rows.length === 1 ? "" : "s"}
      </h2>
      {contracts.isError && <p className="error">{(contracts.error as Error).message}</p>}
      <div className="panel" style={{ padding: 0, overflowX: "auto" }}>
        <table>
          <thead>
            <tr>
              <th>Contract</th>
              <th>Counterparty</th>
              <th>Type</th>
              <th>Effective</th>
              <th className="num">Version</th>
              <th className="num">Clauses</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {rows.map((c) => (
              <tr key={c.contract_id}>
                <td>
                  <Link to={`/documents/${c.contract_id}`}>{c.contract_id}</Link>
                  <div className="muted small">{c.title}</div>
                </td>
                <td>{c.vendor}</td>
                <td>
                  <span className="badge">{c.doc_type}</span>
                </td>
                <td>{c.effective_date ?? "—"}</td>
                <td className="num">
                  v{c.current_version}
                  {c.current_version > 1 && <span className="badge warn"> amended</span>}
                </td>
                <td className="num">{c.current_chunks}</td>
                <td>
                  <button
                    type="button"
                    className="btn small"
                    hidden={!canEdit}
                    onClick={() => {
                      if (confirm(`Delete ${c.contract_id} and all its versions?`)) {
                        remove.mutate(c.contract_id);
                      }
                    }}
                  >
                    Delete
                  </button>
                </td>
              </tr>
            ))}
            {!contracts.isLoading && rows.length === 0 && (
              <tr>
                <td colSpan={7} className="muted">
                  No contracts yet. Upload one, or run <code>backend/scripts/seed.py</code>.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
