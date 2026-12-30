import { useEffect, useState } from "react";

import {
  tradingApi,
  type LiveOrderReview,
  type UpstoxFunds,
  type UpstoxStatus,
} from "./services/api";

export default function UpstoxPanel() {
  const [status, setStatus] = useState<UpstoxStatus | null>(null);
  const [adminToken, setAdminToken] = useState("");
  const [profileName, setProfileName] = useState("");
  const [funds, setFunds] = useState<UpstoxFunds | null>(null);
  const [orders, setOrders] = useState<LiveOrderReview[]>([]);
  const [review, setReview] = useState<LiveOrderReview | null>(null);
  const [symbol, setSymbol] = useState("");
  const [instrumentKey, setInstrumentKey] = useState("");
  const [side, setSide] = useState<"BUY" | "SELL">("BUY");
  const [quantity, setQuantity] = useState("1");
  const [limitPrice, setLimitPrice] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  async function refreshStatus(): Promise<void> {
    try {
      setStatus(await tradingApi.upstoxStatus());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to read Upstox status.");
    }
  }

  async function refreshOrders(): Promise<void> {
    if (!adminToken.trim()) return;
    try {
      setOrders(await tradingApi.upstoxOrders(adminToken));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load order history.");
    }
  }

  useEffect(() => {
    let active = true;
    tradingApi
      .upstoxStatus()
      .then((result) => {
        if (active) setStatus(result);
      })
      .catch((err: unknown) => {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Unable to read Upstox status."
          );
        }
      });

    return () => {
      active = false;
    };
  }, []);

  async function connectAccount(): Promise<void> {
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const result = await tradingApi.connectUpstox(adminToken);
      window.location.assign(result.authorization_url);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to start Upstox login.");
      setBusy(false);
    }
  }

  async function loadProfile(): Promise<void> {
    setError("");
    setBusy(true);
    try {
      const profile = await tradingApi.upstoxProfile(adminToken);
      setProfileName(profile.user_name ?? "Upstox account");
      await refreshOrders();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Upstox profile.");
    } finally {
      setBusy(false);
    }
  }

  async function loadFunds(): Promise<void> {
    setError("");
    setBusy(true);
    try {
      setFunds(await tradingApi.upstoxFunds(adminToken));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load Upstox funds.");
    } finally {
      setBusy(false);
    }
  }

  async function disconnectAccount(): Promise<void> {
    setError("");
    setBusy(true);
    try {
      await tradingApi.disconnectUpstox(adminToken);
      setProfileName("");
      setMessage("Upstox token cleared from this server process.");
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to disconnect Upstox.");
    } finally {
      setBusy(false);
    }
  }

  async function createReview(): Promise<void> {
    setError("");
    setMessage("");
    setReview(null);
    setBusy(true);
    try {
      const order = await tradingApi.previewUpstoxOrder(adminToken, {
        symbol,
        instrument_key: instrumentKey,
        side,
        quantity: Number(quantity),
        ...(limitPrice.trim() ? { limit_price: limitPrice.trim() } : {}),
      });
      setReview(order);
      await refreshOrders();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to preview order.");
    } finally {
      setBusy(false);
    }
  }

  async function placeReviewedOrder(): Promise<void> {
    if (!review) return;
    setError("");
    setMessage("");
    setBusy(true);
    try {
      const result = await tradingApi.placeReviewedUpstoxOrder(
        adminToken,
        review.approval_id
      );
      setReview(result);
      setMessage(`Order submitted to Upstox. Broker order ID: ${result.upstox_order_id}`);
      await refreshOrders();
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Order submission failed.");
      await refreshOrders();
    } finally {
      setBusy(false);
    }
  }

  async function cancelOrder(order: LiveOrderReview): Promise<void> {
    setError("");
    setBusy(true);
    const isBrokerOrder = order.status !== "PENDING_APPROVAL";
    try {
      const result = await tradingApi.cancelUpstoxOrderReview(
        adminToken,
        order.approval_id
      );
      if (review?.approval_id === order.approval_id) setReview(result);
      setOrders((current) =>
        current.map((item) =>
          item.approval_id === order.approval_id ? result : item
        )
      );
      setMessage(
        isBrokerOrder
          ? "Broker cancellation requested. Refresh the broker status to confirm the final order state."
          : "Order review cancelled; no broker order was sent."
      );
      await refreshOrders();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to cancel review.");
    } finally {
      setBusy(false);
    }
  }

  async function cancelReview(): Promise<void> {
    if (review) await cancelOrder(review);
  }

  async function refreshBrokerStatus(order: LiveOrderReview): Promise<void> {
    setError("");
    setBusy(true);
    try {
      const result = await tradingApi.refreshUpstoxOrderStatus(
        adminToken,
        order.approval_id
      );
      if (review?.approval_id === order.approval_id) setReview(result);
      setOrders((current) =>
        current.map((item) =>
          item.approval_id === order.approval_id ? result : item
        )
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to refresh broker status.");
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
            <h3 className="text-xl font-semibold">Upstox account</h3>
            <p className="mt-2 text-sm text-slate-400">
              Login uses Upstox OAuth. Credentials and access tokens are not displayed or saved in the browser.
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
            placeholder="Enter APP_ADMIN_TOKEN from your local .env"
          />
        </label>

        <div className="mt-4 flex flex-wrap gap-3">
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !status?.configured}
            onClick={() => void connectAccount()}
            className="rounded-lg bg-cyan-600 px-4 py-2 font-medium hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Connect Upstox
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
            onClick={() => void loadFunds()}
            className="rounded-lg bg-slate-700 px-4 py-2 hover:bg-slate-600 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Check available funds
          </button>
          <button
            type="button"
            disabled={busy || !adminToken.trim() || !status?.connected}
            onClick={() => void disconnectAccount()}
            className="rounded-lg border border-slate-600 px-4 py-2 hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-50"
          >
            Disconnect
          </button>
        </div>
        {profileName && <p className="mt-3 text-sm text-slate-300">Signed in as {profileName}</p>}
        {funds && (
          <div className="mt-4 rounded-lg border border-slate-700 p-4 text-sm">
            <p className="font-semibold">Real Upstox account funds</p>
            <p className="mt-2">
              Cash available to trade: ₹{funds.cash_available_to_trade}
            </p>
            <p>
              Pledged margin (not used by this paper bot): ₹
              {funds.pledge_available_to_trade}
            </p>
            <p className="mt-2 text-slate-400">
              Retrieved {new Date(funds.fetched_at).toLocaleString()}
            </p>
          </div>
        )}
        {!status?.configured && (
          <p className="mt-4 text-sm text-amber-300">
            Add the Upstox client ID, secret, and registered redirect URI to `.env`, then restart the API.
          </p>
        )}
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-6">
        <h3 className="text-xl font-semibold">Review a live NSE cash order</h3>
        <p className="mt-2 text-sm text-slate-400">
          Creates a short-lived review only. Submission is a separate action and is disabled unless the server has live orders explicitly enabled.
        </p>

        <div className="mt-5 grid gap-4 sm:grid-cols-2">
          <label className="text-sm text-slate-300">
            Trading symbol
            <input className={inputClass} value={symbol} onChange={(event) => setSymbol(event.target.value.toUpperCase())} placeholder="e.g. RELIANCE" />
          </label>
          <label className="text-sm text-slate-300">
            Upstox instrument key
            <input className={inputClass} value={instrumentKey} onChange={(event) => setInstrumentKey(event.target.value)} placeholder="e.g. NSE_EQ|INE002A01018" />
          </label>
          <label className="text-sm text-slate-300">
            Side
            <select className={inputClass} value={side} onChange={(event) => setSide(event.target.value as "BUY" | "SELL")}>
              <option value="BUY">BUY</option>
              <option value="SELL">SELL (held quantity only)</option>
            </select>
          </label>
          <label className="text-sm text-slate-300">
            Quantity
            <input className={inputClass} type="number" min="1" step="1" value={quantity} onChange={(event) => setQuantity(event.target.value)} />
          </label>
          <label className="text-sm text-slate-300 sm:col-span-2">
            Limit price (INR; leave blank to use the current last traded price)
            <input className={inputClass} type="number" min="0.05" step="0.05" value={limitPrice} onChange={(event) => setLimitPrice(event.target.value)} placeholder="Fetched from Upstox quote if blank" />
          </label>
        </div>

        <button
          type="button"
          disabled={busy || !status?.connected || !adminToken.trim()}
          onClick={() => void createReview()}
          className="mt-5 rounded-lg bg-cyan-600 px-4 py-2 font-medium hover:bg-cyan-500 disabled:cursor-not-allowed disabled:opacity-50"
        >
          Fetch quote and prepare review
        </button>

        {review && (
          <div className="mt-6 rounded-lg border border-amber-700 bg-amber-950/40 p-5">
            <h4 className="text-lg font-semibold text-amber-200">Review before placing</h4>
            <dl className="mt-4 grid gap-3 text-sm sm:grid-cols-2">
              <ReviewValue label="Side / symbol" value={`${review.side} ${review.symbol}`} />
              <ReviewValue label="Instrument" value={review.instrument_key} />
              <ReviewValue label="Order" value={`${review.quantity} × LIMIT @ ₹${review.limit_price} (DAY, intraday)`} />
              <ReviewValue label="Notional cap check" value={`₹${review.notional_value}`} />
              <ReviewValue label="Upstox last price" value={`₹${review.quote_price}`} />
              <ReviewValue label="Quote timestamp" value={new Date(review.quote_timestamp).toLocaleString()} />
              <ReviewValue label="Review expires" value={new Date(review.expires_at).toLocaleString()} />
              <ReviewValue label="Status" value={review.status} />
              {review.broker_status && <ReviewValue label="Upstox status" value={review.broker_status} />}
              {review.upstox_order_id && (
                <ReviewValue
                  label="Filled / pending"
                  value={`${review.filled_quantity} / ${review.pending_quantity}`}
                />
              )}
              {review.average_price && <ReviewValue label="Average fill price" value={`₹${review.average_price}`} />}
            </dl>

            {review.status === "PENDING_APPROVAL" && (
              <div className="mt-5 flex flex-wrap gap-3">
                <button
                  type="button"
                  disabled={busy || !status?.live_orders_enabled}
                  onClick={() => void placeReviewedOrder()}
                  className="rounded-lg bg-red-700 px-4 py-2 font-semibold text-white hover:bg-red-600 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  I reviewed this — place live order
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void cancelReview()}
                  className="rounded-lg border border-slate-600 px-4 py-2 hover:bg-slate-800 disabled:opacity-50"
                >
                  Cancel review
                </button>
              </div>
            )}
            {!status?.live_orders_enabled && review.status === "PENDING_APPROVAL" && (
              <p className="mt-4 text-sm text-amber-200">
                Live submission is disabled for this paper-only setup. Do not enable live order placement.
              </p>
            )}
            {review.status === "SUBMISSION_UNKNOWN" && (
              <p className="mt-4 text-sm text-red-200">
                Do not retry. Check Upstox order history for this order before doing anything else.
              </p>
            )}
          </div>
        )}
      </div>

      {(message || error) && (
        <div role={error ? "alert" : "status"} className={`rounded-lg border p-4 ${error ? "border-red-700 bg-red-950 text-red-200" : "border-green-700 bg-green-950 text-green-200"}`}>
          {error || message}
        </div>
      )}

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h3 className="text-xl font-semibold">Recent Upstox order reviews</h3>
          <button
            type="button"
            disabled={busy || !adminToken.trim()}
            onClick={() => void refreshOrders()}
            className="rounded-lg bg-slate-700 px-4 py-2 hover:bg-slate-600 disabled:opacity-50"
          >
            Refresh
          </button>
        </div>
        <div className="mt-4 space-y-3">
          {orders.length === 0 && <p className="text-sm text-slate-400">No reviews loaded.</p>}
          {orders.map((order) => (
            <div key={order.approval_id} className="rounded-lg border border-slate-800 p-4 text-sm">
              <p className="font-medium">{order.side} {order.symbol} — {order.quantity} @ ₹{order.limit_price}</p>
              <p className="mt-1 text-slate-400">Status: {order.status}{order.upstox_order_id ? ` · Broker ID: ${order.upstox_order_id}` : ""}</p>
              {order.upstox_order_id && (
                <p className="mt-1 text-slate-400">
                  Filled / pending: {order.filled_quantity} / {order.pending_quantity}
                  {order.average_price ? ` · Avg ₹${order.average_price}` : ""}
                  {order.broker_status ? ` · Upstox: ${order.broker_status}` : ""}
                </p>
              )}
              {order.error_code && <p className="mt-1 text-amber-300">{order.error_code}</p>}
              <div className="mt-3 flex gap-2">
                {order.upstox_order_id && !["FILLED", "CANCELLED", "REJECTED"].includes(order.status) && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void refreshBrokerStatus(order)}
                    className="rounded border border-slate-600 px-3 py-1 hover:bg-slate-800 disabled:opacity-50"
                  >
                    Refresh broker status
                  </button>
                )}
                {["SUBMITTED", "PARTIALLY_FILLED"].includes(order.status) && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void cancelOrder(order)}
                    className="rounded border border-red-700 px-3 py-1 text-red-200 hover:bg-red-950 disabled:opacity-50"
                  >
                    Cancel broker order
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function ReviewValue({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-slate-400">{label}</dt>
      <dd className="mt-1 break-all font-medium text-slate-100">{value}</dd>
    </div>
  );
}
