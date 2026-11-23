import { NavLink, Navigate, Route, Routes } from "react-router-dom";

import { Chat } from "./pages/Chat";
import { Compare } from "./pages/Compare";
import { Eval } from "./pages/Eval";
import { Library } from "./pages/Library";
import { Viewer } from "./pages/Viewer";

export function App() {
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
      </header>
      <main>
        <Routes>
          <Route path="/" element={<Navigate to="/library" replace />} />
          <Route path="/library" element={<Library />} />
          <Route path="/documents/:id" element={<Viewer />} />
          <Route path="/chat" element={<Chat />} />
          <Route path="/compare" element={<Compare />} />
          <Route path="/eval" element={<Eval />} />
        </Routes>
      </main>
    </div>
  );
}
