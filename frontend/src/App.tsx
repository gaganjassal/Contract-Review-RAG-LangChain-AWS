import { lazy, Suspense } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { authEnabled, signOut } from "./auth";
import { Chat } from "./pages/Chat";
import { Compare } from "./pages/Compare";
import { Library } from "./pages/Library";
import { Viewer } from "./pages/Viewer";
import { useMe } from "./useMe";

// The charts library is only used on the Evaluation screen: load it with that screen.
const Eval = lazy(() => import("./pages/Eval").then((m) => ({ default: m.Eval })));

export function App() {
  const { me, canEdit } = useMe();
  return (
    <div className="shell">
      <header className="topbar">
        <span className="brand">ContractReview</span>
        <nav>
          <NavLink to="/library">Library</NavLink>
          <NavLink to="/chat">Chat</NavLink>
          <NavLink to="/compare">Compare</NavLink>
          <NavLink to="/eval">Evaluation</NavLink>
        </nav>
        {authEnabled() && me && (
          <span className="user small">
            {me.email}
            {canEdit && <span className="badge"> editor</span>}{" "}
            <button type="button" className="link" onClick={() => void signOut()}>
              Sign out
            </button>
          </span>
        )}
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/library" replace />} />
          <Route path="/library" element={<Library />} />
          <Route path="/documents/:id" element={<Viewer />} />
          <Route path="/chat" element={<Chat />} />
          <Route path="/compare" element={<Compare />} />
          <Route
            path="/eval"
            element={
              <Suspense fallback={<p className="muted">Loading…</p>}>
                <Eval />
              </Suspense>
            }
          />
        </Routes>
      </main>
    </div>
  );
}
