import { useMutation } from "@tanstack/react-query";
import { Navigate, NavLink, Outlet, Route, Routes, useNavigate, useParams } from "react-router-dom";
import { client, unwrap, type Session } from "./api";
import { ApiKeys } from "./pages/ApiKeys";
import { Customers } from "./pages/Customers";
import { Invite } from "./pages/Invite";
import { Invoices } from "./pages/Invoices";
import { Ledger } from "./pages/Ledger";
import { Overview } from "./pages/Overview";
import { Pay } from "./pages/Pay";
import { Plans } from "./pages/Plans";
import { Revenue } from "./pages/Revenue";
import { Subscriptions } from "./pages/Subscriptions";
import { Team } from "./pages/Team";
import { Register, SignIn } from "./pages/Welcome";
import { useSession, useSetSession } from "./session";
import { ErrorNote } from "./ui";

export function App() {
  return (
    <Routes>
      <Route path="/pay/:token" element={<Pay />} />
      <Route path="/invite/:token" element={<Invite />} />
      <Route path="*" element={<SignedIn />} />
    </Routes>
  );
}

function SignedIn() {
  const session = useSession();
  if (session.isPending) return <p className="center muted">Loading…</p>;
  if (session.isError)
    return (
      <div className="center">
        <ErrorNote error={session.error} />
        <button onClick={() => session.refetch()}>Try again</button>
      </div>
    );
  if (!session.data.user)
    return (
      <Routes>
        {session.data.registration_open && <Route path="/register" element={<Register />} />}
        <Route path="*" element={<SignIn />} />
      </Routes>
    );
  const first = session.data.workspaces[0];
  if (!first) return <NoWorkspace session={session.data} />;
  return (
    <Routes>
      <Route path="/w/:slug" element={<Shell session={session.data} />}>
        <Route index element={<Overview />} />
        <Route path="revenue" element={<Revenue />} />
        <Route path="customers" element={<Customers />} />
        <Route path="subscriptions" element={<Subscriptions />} />
        <Route path="invoices" element={<Invoices />} />
        <Route path="plans" element={<Plans />} />
        <Route path="ledger" element={<Ledger />} />
        <Route path="team" element={<Team />} />
        <Route path="api-keys" element={<ApiKeys />} />
      </Route>
      <Route path="*" element={<Navigate to={`/w/${first.slug}`} replace />} />
    </Routes>
  );
}

function useSignOut(session: Session) {
  const setSession = useSetSession();
  return useMutation({
    mutationFn: () => unwrap(client.POST("/api/auth/sign-out/")),
    onSuccess: () => setSession({ ...session, user: null, workspaces: [], is_demo: false }),
  });
}

/** Someone removed from their only workspace still has an account. */
function NoWorkspace({ session }: { session: Session }) {
  const signOut = useSignOut(session);
  return (
    <div className="center stack">
      <p>{session.user?.email} does not belong to a workspace. Ask an owner to invite you.</p>
      <ErrorNote error={signOut.error} />
      <p>
        <button onClick={() => signOut.mutate()} disabled={signOut.isPending}>
          Sign out
        </button>
      </p>
    </div>
  );
}

function Shell({ session }: { session: Session }) {
  const { slug } = useParams();
  const navigate = useNavigate();
  const signOut = useSignOut(session);
  const workspace = session.workspaces.find((item) => item.slug === slug);
  if (!workspace) return <Navigate to="/" replace />;
  return (
    <div className="shell">
      <aside>
        <p className="brand">
          <img src="/icon.svg" alt="" width="28" height="28" /> Tidebill
        </p>
        {session.workspaces.length > 1 ? (
          <select aria-label="Workspace" value={slug} onChange={(e) => navigate(`/w/${e.target.value}`)}>
            {session.workspaces.map((item) => (
              <option key={item.slug} value={item.slug}>
                {item.name}
              </option>
            ))}
          </select>
        ) : (
          <p className="workspace">{workspace.name}</p>
        )}
        <nav aria-label="Main">
          <NavLink to={`/w/${slug}`} end>
            Overview
          </NavLink>
          <NavLink to={`/w/${slug}/revenue`}>Revenue</NavLink>
          <NavLink to={`/w/${slug}/customers`}>Customers</NavLink>
          <NavLink to={`/w/${slug}/subscriptions`}>Subscriptions</NavLink>
          <NavLink to={`/w/${slug}/invoices`}>Invoices</NavLink>
          <NavLink to={`/w/${slug}/plans`}>Plans</NavLink>
          <NavLink to={`/w/${slug}/ledger`}>Ledger</NavLink>
          <NavLink to={`/w/${slug}/team`}>Team</NavLink>
          {workspace.role === "owner" && <NavLink to={`/w/${slug}/api-keys`}>API keys</NavLink>}
        </nav>
        <div className="person">
          <span>
            {session.user?.name}
            <small>{workspace.role}</small>
          </span>
          <button onClick={() => signOut.mutate()} disabled={signOut.isPending}>
            Sign out
          </button>
        </div>
      </aside>
      <main key={slug}>
        {session.is_demo && (
          <p className="note">
            You are viewing a demo with made-up data. Everything is view only.{" "}
            <a href="https://github.com/seidumohammed/tidebill">See the code on GitHub</a>
          </p>
        )}
        <ErrorNote error={signOut.error} />
        <Outlet context={workspace} />
      </main>
    </div>
  );
}
