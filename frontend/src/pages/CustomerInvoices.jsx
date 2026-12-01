import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowUpRight, FileText, Link2 } from "lucide-react";
import { claimCustomerInvoice, listCustomerInvoices } from "../services/api";

const money = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
}).format(Number(value || 0));

function getShareToken(value) {
  const input = value.trim();
  const urlMatch = input.match(/(?:^|\/)shared\/([A-Za-z0-9_-]{32,128})(?:[/?#]|$)/);
  if (urlMatch) return urlMatch[1];
  return /^[A-Za-z0-9_-]{32,128}$/.test(input) ? input : "";
}

function CustomerInvoices() {
  const [invoices, setInvoices] = useState([]);
  const [shareLink, setShareLink] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    const loadInvoices = async () => {
      try {
        const result = await listCustomerInvoices();
        if (active) setInvoices(result);
      } catch (requestError) {
        if (active) setError(requestError.message);
      } finally {
        if (active) setLoading(false);
      }
    };
    loadInvoices();
    return () => {
      active = false;
    };
  }, []);

  const connectInvoice = async (event) => {
    event.preventDefault();
    setError("");
    setNotice("");
    const shareToken = getShareToken(shareLink);
    if (!shareToken) {
      setError("Enter a valid shared-invoice link or token.");
      return;
    }

    setBusy(true);
    try {
      await claimCustomerInvoice(shareToken);
      setShareLink("");
      setNotice("Invoice linked to your account.");
      setInvoices(await listCustomerInvoices());
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-5 sm:p-8">
      <header>
        <p className="text-sm font-medium text-blue-700 dark:text-blue-400">Customer account</p>
        <h1 className="mt-1 text-2xl font-semibold text-slate-900 dark:text-slate-100">Bills shared with you</h1>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">
          Connect a seller’s link using the same email address shown on the invoice. The share link is required to add a bill.
        </p>
      </header>

      <form onSubmit={connectInvoice} className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-white p-4 dark:border-slate-700 dark:bg-slate-900 sm:flex-row">
        <label className="sr-only" htmlFor="shared-invoice-link">Shared invoice link or token</label>
        <input
          id="shared-invoice-link"
          value={shareLink}
          onChange={(event) => setShareLink(event.target.value)}
          placeholder="Paste the shared invoice link or token"
          className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
        />
        <button disabled={busy} className="inline-flex items-center justify-center gap-2 rounded-md bg-blue-700 px-4 py-2 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50">
          <Link2 size={16} /> {busy ? "Connecting…" : "Connect invoice"}
        </button>
      </form>

      {error && <p role="alert" className="rounded-md bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-md bg-green-50 p-3 text-sm text-green-700">{notice}</p>}

      <section className="overflow-hidden rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
        <div className="border-b border-slate-100 p-4 dark:border-slate-800">
          <h2 className="font-semibold text-slate-900 dark:text-slate-100">Connected invoices</h2>
        </div>
        {loading ? (
          <p className="p-6 text-sm text-slate-500">Loading invoices…</p>
        ) : invoices.length === 0 ? (
          <div className="p-8 text-center">
            <FileText className="mx-auto text-slate-400" size={24} />
            <p className="mt-3 text-sm text-slate-600 dark:text-slate-300">No invoices connected yet.</p>
            <p className="mt-1 text-xs text-slate-500">Ask the seller to share the bill to the email address on this account.</p>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {invoices.map((invoice) => (
              <li key={invoice.id} className="flex flex-wrap items-center justify-between gap-4 p-4">
                <div>
                  <p className="font-medium text-slate-900 dark:text-slate-100">{invoice.invoice_number}</p>
                  <p className="mt-1 text-sm text-slate-500">{invoice.seller_name} · {invoice.invoice_date}</p>
                  <p className="mt-1 text-sm font-semibold text-slate-700 dark:text-slate-200">{money(invoice.grand_total)}</p>
                </div>
                <Link
                  to={`/shared/${encodeURIComponent(invoice.share_token)}`}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
                >
                  Review bill <ArrowUpRight size={15} />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </section>
    </main>
  );
}

export default CustomerInvoices;
