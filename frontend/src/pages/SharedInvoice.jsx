import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { AlertCircle, CheckCircle2 } from "lucide-react";
import {
  getSharedInvoice,
  reportSharedDiscrepancy,
  verifySharedInvoice,
} from "../services/api";

const money = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 2,
}).format(Number(value || 0));

function SharedInvoice() {
  const { token } = useParams();
  const [invoice, setInvoice] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [flagOpen, setFlagOpen] = useState(false);
  const [description, setDescription] = useState("");

  const refresh = async () => {
    try {
      setInvoice(await getSharedInvoice(token));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    let active = true;
    getSharedInvoice(token)
      .then((data) => { if (active) setInvoice(data); })
      .catch((requestError) => { if (active) setError(requestError.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token]);

  const submit = async (action) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      setNotice("Your response has been recorded.");
      setFlagOpen(false);
      setDescription("");
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <div className="mx-auto max-w-3xl p-8 text-slate-500">Loading shared invoice…</div>;
  if (!invoice) return <div className="mx-auto max-w-3xl p-8 text-red-700">{error || "Shared invoice unavailable."}</div>;

  return (
    <main className="mx-auto max-w-4xl space-y-5 p-5 sm:p-8">
      <header className="rounded-2xl bg-blue-700 p-6 text-white">
        <p className="text-sm text-blue-100">Shared GST invoice</p>
        <h1 className="mt-1 text-2xl font-bold">{invoice.invoice_number}</h1>
        <p className="mt-2 text-sm">{invoice.seller_name} → {invoice.customer_name} · {invoice.invoice_date}</p>
      </header>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-green-50 p-3 text-sm text-green-700">{notice}</p>}
      <section className="rounded-2xl border bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <div className="grid gap-4 sm:grid-cols-2">
          <div><h2 className="font-semibold">Supplier</h2><p>{invoice.seller_name}</p><p className="text-sm text-slate-500">{invoice.seller_gstin || "GSTIN not provided"} · {invoice.seller_state}</p><p className="whitespace-pre-line text-sm text-slate-500">{invoice.seller_address}</p></div>
          <div><h2 className="font-semibold">Customer</h2><p>{invoice.customer_name}</p><p className="text-sm text-slate-500">{invoice.customer_gstin || "GSTIN not provided"} · Place of supply: {invoice.place_of_supply_state}</p><p className="whitespace-pre-line text-sm text-slate-500">{invoice.customer_address}</p></div>
        </div>
        <div className="mt-5 overflow-x-auto">
          <table className="w-full min-w-[560px] text-left text-sm"><thead className="bg-slate-50 text-xs uppercase dark:bg-slate-800"><tr><th className="p-3">Description</th><th className="p-3 text-right">Qty</th><th className="p-3 text-right">Rate</th><th className="p-3 text-right">Taxable</th><th className="p-3 text-right">Tax</th><th className="p-3 text-right">Total</th></tr></thead>
            <tbody>{invoice.items.map((item) => <tr key={item.id} className="border-b dark:border-slate-800"><td className="p-3">{item.description}</td><td className="p-3 text-right">{item.quantity}</td><td className="p-3 text-right">{item.gst_rate}%</td><td className="p-3 text-right">{money(item.taxable_value)}</td><td className="p-3 text-right">{money(item.total_gst)}</td><td className="p-3 text-right">{money(item.line_total)}</td></tr>)}</tbody>
          </table>
        </div>
        <dl className="ml-auto mt-5 grid max-w-sm grid-cols-2 gap-2 text-sm"><dt>Taxable amount</dt><dd className="text-right">{money(invoice.summary.taxable_total)}</dd><dt>CGST</dt><dd className="text-right">{money(invoice.summary.cgst_total)}</dd><dt>SGST</dt><dd className="text-right">{money(invoice.summary.sgst_total)}</dd><dt>IGST</dt><dd className="text-right">{money(invoice.summary.igst_total)}</dd><dt>Total GST</dt><dd className="text-right">{money(invoice.summary.total_gst)}</dd><dt className="font-bold">Grand total</dt><dd className="text-right font-bold">{money(invoice.summary.grand_total)}</dd></dl>
      </section>
      <section className="rounded-2xl border bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <h2 className="font-semibold">Review this invoice</h2>
        <p className="mt-1 text-sm text-slate-500">Verify the details or report a discrepancy to the issuer.</p>
        <div className="mt-4 flex flex-wrap gap-3">
          <button disabled={busy} onClick={() => submit(() => verifySharedInvoice(token))} className="inline-flex items-center gap-2 rounded-lg bg-green-600 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50"><CheckCircle2 size={17} /> Verify & Accept</button>
          <button disabled={busy} onClick={() => setFlagOpen((open) => !open)} className="inline-flex items-center gap-2 rounded-lg border border-amber-300 px-4 py-2.5 text-sm font-semibold text-amber-800 disabled:opacity-50"><AlertCircle size={17} /> Flag Discrepancy</button>
        </div>
        {flagOpen && <form className="mt-4 space-y-3" onSubmit={(event) => { event.preventDefault(); if (!description.trim()) return; submit(() => reportSharedDiscrepancy(token, { discrepancy_type: "recipient_report", field_name: null, expected_value: null, actual_value: null, description: description.trim() })); }}>
          <label className="block text-sm font-medium">Describe the mismatch<textarea required value={description} onChange={(event) => setDescription(event.target.value)} rows={3} className="mt-2 w-full rounded-lg border px-3 py-2 dark:border-slate-700 dark:bg-slate-800" /></label>
          <button disabled={busy} className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Submitting…" : "Submit discrepancy"}</button>
        </form>}
      </section>
    </main>
  );
}

export default SharedInvoice;
