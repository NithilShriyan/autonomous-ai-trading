import { useEffect, useState } from "react";
import AutoPanel from "./AutoPanel";
import AngelOnePanel from "./AngelOnePanel";
import Overview from "./Overview";
import Breakouts from "./Breakouts";
import StockPage from "./StockPage";
import StockSearch from "./StockSearch";

const PAGES = ["overview", "breakouts", "scanner", "strategies", "history", "broker"];
const currentPage = () => location.hash.startsWith("#stock/") ? location.hash.slice(1) : PAGES.find((p) => `#${p}` === location.hash) ?? "overview";

export default function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("token") ?? "");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [page, setPage] = useState(currentPage);
  useEffect(() => {
    const change = () => setPage(currentPage());
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);

  async function signIn(event: React.FormEvent) {
    event.preventDefault();
    const response = await fetch(`${import.meta.env.VITE_API_URL ?? ""}/api/auto/status`, {
      headers: { Authorization: `Bearer ${password}` },
    }).catch(() => null);
    if (!response?.ok) return setError(response?.status === 401 ? "Wrong password." : "Cannot reach the server.");
    sessionStorage.setItem("token", password);
    setToken(password);
  }

  if (!token)
    return (
      <main className="grid min-h-screen place-items-center bg-[#08120f] p-4 text-white">
        <form onSubmit={signIn} className="w-full max-w-sm space-y-4 rounded-2xl border border-emerald-900/60 bg-[#10201c] p-8">
          <h1 className="text-3xl font-semibold">Trading desk</h1>
          <label className="block text-sm text-slate-300">Password
            <input type="password" autoComplete="current-password" autoFocus value={password} onChange={(e) => setPassword(e.target.value)} className="mt-1 w-full rounded-lg border border-emerald-900 bg-black/30 p-3" />
          </label>
          <button className="w-full rounded-lg bg-amber-400 p-3 font-semibold text-black">Sign in</button>
          <p role="alert" className="text-sm text-red-300">{error}</p>
        </form>
      </main>
    );

  return (
    <div className="min-h-screen bg-[#08120f] text-white md:flex">
      <nav className="flex gap-1 overflow-x-auto border-b border-emerald-900/60 p-3 md:sticky md:top-0 md:h-screen md:w-52 md:flex-col md:border-r md:border-b-0">
        <b className="hidden p-3 text-xl md:block">Trading desk</b>
        {PAGES.map((p) => (
          <a key={p} href={`#${p}`} aria-current={p === page ? "page" : undefined} className={"rounded-lg px-3 py-2 capitalize " + (p === page ? "bg-amber-400 font-semibold text-black" : "text-slate-300")}>{p}</a>
        ))}
        <button onClick={() => { sessionStorage.removeItem("token"); setToken(""); }} className="px-3 py-2 text-left text-slate-400 md:mt-auto">Sign out</button>
      </nav>
      <main className="min-w-0 flex-1 p-4 md:p-6">
        <h1 className="mb-4 text-2xl font-semibold capitalize">{page.startsWith("stock/") ? decodeURIComponent(page.slice(6)) : page}</h1>
        <StockSearch token={token} />
        {page.startsWith("stock/") && <StockPage key={page} token={token} symbol={decodeURIComponent(page.slice(6))} />}
        {page === "overview" && <Overview token={token} />}
        {page === "breakouts" && <Breakouts token={token} />}
        <AutoPanel token={token} page={page} />
        <div hidden={page !== "broker"}><AngelOnePanel token={token} /></div>
      </main>
    </div>
  );
}
