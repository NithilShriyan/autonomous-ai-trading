import { useState } from "react";
import { api } from "./StockPage";

export default function StockSearch({ token }: { token: string }) {
  const [text, setText] = useState("");
  const [matches, setMatches] = useState<string[]>([]);
  const [message, setMessage] = useState("");

  async function search(event: React.FormEvent) {
    event.preventDefault();
    if (!text.trim()) return;
    setMessage("Searching…");
    try {
      const body = await api(token, `/api/angelone/instruments/search?search_text=${encodeURIComponent(text.trim())}`);
      const found: string[] = body.instruments.map((i: { tradingsymbol: string }) => i.tradingsymbol).filter((s: string) => s.endsWith("-EQ")).slice(0, 8);
      setMatches(found);
      setMessage(found.length ? "" : "No NSE stock matches.");
    } catch (problem) {
      setMatches([]);
      setMessage(String(problem));
    }
  }

  return (
    <form onSubmit={search} className="mb-4">
      <input aria-label="Search stocks" placeholder="Search NSE stocks, then press Enter" value={text} onChange={(e) => setText(e.target.value)} className="w-full max-w-md rounded-lg border border-emerald-900 bg-black/30 p-2" />
      <div className="mt-2 flex flex-wrap gap-2 text-sm">
        {matches.map((s) => <a key={s} href={`#stock/${encodeURIComponent(s)}`} onClick={() => setMatches([])} className="rounded border border-emerald-900 px-2 py-1">{s}</a>)}
        {message && <span role="status">{message}</span>}
      </div>
    </form>
  );
}
