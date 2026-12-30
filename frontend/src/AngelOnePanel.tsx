import { useEffect, useState } from "react";

import {
  tradingApi,
  type AngelOneProfile,
  type AngelOneStatus,
} from "./services/api";

export default function AngelOnePanel() {
  const [status, setStatus] = useState<AngelOneStatus | null>(null);
  const [profile, setProfile] = useState<AngelOneProfile | null>(null);
  const [adminToken, setAdminToken] = useState("");
  const [clientCode, setClientCode] = useState("");
  const [pin, setPin] = useState("");
  const [totp, setTotp] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");

  async function refreshStatus(): Promise<void> {
    try {
      setStatus(await tradingApi.angelOneStatus());
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Unable to read SmartAPI status."
      );
    }
  }

  useEffect(() => {
    let active = true;
    tradingApi
      .angelOneStatus()
      .then((result) => {
        if (active) setStatus(result);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Unable to read SmartAPI status."
          );
        }
      });
    return () => {
      active = false;
    };
  }, []);

  async function connect(): Promise<void> {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await tradingApi.connectAngelOne(adminToken, {
        client_code: clientCode.trim(),
        pin,
        totp,
      });
      setPin("");
      setTotp("");
      setMessage("Angel One account connected for read-only account access.");
      await refreshStatus();
    } catch (err) {
      setPin("");
      setTotp("");
      setError(err instanceof Error ? err.message : "SmartAPI login failed.");
    } finally {
      setBusy(false);
    }
  }

  async function loadProfile(): Promise<void> {
    setBusy(true);
    setError("");
    try {
      setProfile(await tradingApi.angelOneProfile(adminToken));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load profile.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnect(): Promise<void> {
    setBusy(true);
    setError("");
    setProfile(null);
    try {
      await tradingApi.disconnectAngelOne(adminToken);
      setMessage("SmartAPI session token cleared from this server process.");
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to disconnect.");
    } finally {
      setBusy(false);
    }
  }

  const inputClass =
    "mt-2 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-white";

  return (
    <section className="space-y-6">
      <div className="rounded-xl border border-slate-800 bg-slate-900 p-6">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <h3 className="text-xl font-semibold">Angel One SmartAPI</h3>
            <p className="mt-2 max-w-3xl text-sm text-slate-400">
              Read-only account connection. Your PIN and one-time TOTP are sent
              to the backend only for login, are not saved in browser storage,
              and are cleared from the form after the request.
            </p>
          </div>
          <span className="rounded-full border border-amber-700 bg-amber-950 px-3 py-1 text-sm text-amber-200">
            {status?.connected ? "CONNECTED" : "NOT CONNECTED"}
          </span>
        </div>

        <label className="mt-5 block text-sm text-slate-300">
          App admin token
          <input
            className={inputClass}
            type="password"
            autoComplete="off"
            value={adminToken}
            onChange={(event) => setAdminToken(event.target.value)}
            placeholder="Enter APP_ADMIN_TOKEN"
          />
        </label>
        <label className="mt-4 block text-sm text-slate-300">
          Angel One client code
          <input
            className={inputClass}
            autoComplete="off"
            value={clientCode}
            onChange={(event) => setClientCode(event.target.value)}
          />
        </label>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <label className="text-sm text-slate-300">
            Trading PIN
            <input
              className={inputClass}
              type="password"
              autoComplete="new-password"
              value={pin}
              onChange={(event) => setPin(event.target.value)}
            />
          </label>
          <label className="text-sm text-slate-300">
            Current 6-digit TOTP
            <input
              className={inputClass}
              type="password"
              inputMode="numeric"
              autoComplete="one-time-code"
              maxLength={6}
              value={totp}
              onChange={(event) =>
                setTotp(event.target.value.replace(/\D/g, "").slice(0, 6))
              }
            />
          </label>
        </div>
        <div className="mt-5 flex flex-wrap gap-3">
          <button
            type="button"
            disabled={
              busy ||
              !status?.configured ||
              !adminToken.trim() ||
              !clientCode.trim() ||
              !pin ||
              totp.length !== 6
            }
            onClick={() => void connect()}
            className="rounded-lg bg-cyan-600 px-4 py-2 font-medium hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Connect SmartAPI
          </button>
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !status?.connected}
            onClick={() => void loadProfile()}
            className="rounded-lg bg-slate-700 px-4 py-2 hover:bg-slate-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Check account
          </button>
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !status?.connected}
            onClick={() => void disconnect()}
            className="rounded-lg border border-slate-600 px-4 py-2 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Disconnect
          </button>
        </div>

        {!status?.configured && (
          <p className="mt-4 text-sm text-amber-300">
            Configure ANGELONE_API_KEY and the registered client local IP,
            public IP, and MAC address in the server environment.
          </p>
        )}
        {profile && (
          <div className="mt-5 rounded-lg border border-slate-700 p-4 text-sm">
            <p>Connected client code: {profile.client_code}</p>
            <p className="mt-1">Enabled exchanges: {profile.exchanges.join(", ")}</p>
          </div>
        )}
        <div className="mt-5 rounded-lg border border-amber-800 bg-amber-950/40 p-4 text-sm text-amber-100">
          Trading is unavailable through this connector. No Angel One orders
          are created or cancelled; live execution remains disabled.
        </div>
      </div>

      {(message || error) && (
        <div
          role={error ? "alert" : "status"}
          className={`rounded-lg border p-4 ${
            error
              ? "border-red-700 bg-red-950 text-red-200"
              : "border-green-700 bg-green-950 text-green-200"
          }`}
        >
          {error || message}
        </div>
      )}
    </section>
  );
}
