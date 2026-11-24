import { useNavigate } from "react-router-dom";

import { clauseKey } from "../api";
import type { Citation } from "../types";

/** Clicking a citation opens the contract at the cited clause. */
export function useOpenCitation() {
  const navigate = useNavigate();
  return (c: Citation) =>
    navigate(`/documents/${encodeURIComponent(c.contract_id)}?clause=${clauseKey(c.clause_heading)}`);
}
