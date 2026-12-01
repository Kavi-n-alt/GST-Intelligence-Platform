import { useEffect, useState } from "react";
import {
  AlertCircle,
  CircleCheck,
  Clock3,
  FileText,
  Plus,
  TrendingUp,
} from "lucide-react";
import StatCard from "../components/StatCard";
import { listInvoices } from "../services/api";

const money = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency",
  currency: "INR",
  minimumFractionDigits: 2,
}).format(Number(value || 0));

function Dashboard({ onCreateInvoice, onNavigate }) {
  const [invoices, setInvoices] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    listInvoices()
      .then((data) => {
        if (active) setInvoices(data);
      })
      .catch((requestError) => {
        if (active) setError(requestError.message);
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const revenueCents = invoices.reduce((sum, invoice) => {
    const [whole = "0", fraction = ""] = String(invoice.grand_total || 0).split(".");
    return sum + BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2));
  }, 0n);
  const pendingCount = invoices.filter((invoice) => invoice.status === "pending").length;
  const resolvedCount = invoices.filter((invoice) =>
    ["verified", "resolved"].includes(invoice.status)
  ).length;

  return (
    <div className="mx-auto max-w-7xl space-y-8 p-5 sm:p-8">
      <section className="flex flex-col justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-slate-100">
            Invoice activity
          </h2>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Live invoice activity from your saved records.
          </p>
        </div>
        <button onClick={onCreateInvoice} className="inline-flex items-center justify-center gap-2 rounded-md bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800">
          <Plus size={18} /> Create New Invoice
        </button>
      </section>

      {error && <p role="alert" className="rounded-lg bg-red-50 p-4 text-sm text-red-700">{error}</p>}

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatCard title="Total Invoices" value={loading ? "…" : String(invoices.length)} note="Saved invoices" icon={FileText} />
        <StatCard title="Total Value" value={loading ? "…" : money(Number(revenueCents) / 100)} note="Invoice grand totals" icon={TrendingUp} />
        <StatCard title="Pending" value={loading ? "…" : String(pendingCount)} note="Awaiting verification" icon={Clock3} />
        <StatCard title="Verified / Resolved" value={loading ? "…" : String(resolvedCount)} note="Completed reviews" icon={CircleCheck} />
      </section>

      <section className="grid gap-5 lg:grid-cols-3">
        <div className="rounded-lg border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900 lg:col-span-2">
          <p className="text-sm font-medium text-blue-700 dark:text-blue-400">GST invoicing and review</p>
          <h3 className="mt-2 text-xl font-semibold text-slate-900 dark:text-slate-100">Keep your invoices and reviews in one place.</h3>
          <p className="mt-2 text-sm leading-6 text-slate-600 dark:text-slate-300">Create an invoice, share it with a customer, and review recorded differences from one workspace.</p>
          <button onClick={onCreateInvoice} className="mt-5 inline-flex items-center gap-2 rounded-md bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800"><Plus size={17} /> Create an invoice</button>
        </div>
        <button onClick={() => onNavigate("Reconciliation")} className="rounded-lg border border-slate-200 bg-slate-50 p-6 text-left transition hover:border-slate-300 dark:border-slate-700 dark:bg-slate-900 dark:hover:border-slate-600">
          <AlertCircle size={22} className="text-amber-700 dark:text-amber-400" />
          <h3 className="mt-4 font-semibold text-slate-900 dark:text-slate-100">Review discrepancies</h3>
          <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">Run GST checks and resolve flagged differences.</p>
        </button>
      </section>

      <section className="overflow-hidden rounded-lg border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-100 p-5 dark:border-slate-800">
          <div>
            <h3 className="font-semibold text-slate-900 dark:text-slate-100">Recent Invoices</h3>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">Newest saved invoices</p>
          </div>
          <button onClick={() => onNavigate("All Invoices")} className="rounded-md border border-slate-200 px-3 py-2 text-sm dark:border-slate-700 dark:text-slate-300">View all</button>
        </div>
        {loading ? (
          <p className="p-8 text-center text-sm text-slate-500">Loading invoices…</p>
        ) : invoices.length === 0 ? (
          <p className="p-8 text-center text-sm text-slate-500">No invoices saved yet. Create your first invoice to see live metrics.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[600px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800 dark:text-slate-300">
                <tr><th className="px-5 py-3">Invoice</th><th className="px-5 py-3">Customer</th><th className="px-5 py-3">Date</th><th className="px-5 py-3">Amount</th><th className="px-5 py-3">Status</th></tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {invoices.slice(0, 5).map((invoice) => (
                  <tr key={invoice.id}>
                    <td className="px-5 py-4 font-medium text-blue-700 dark:text-blue-400">{invoice.invoice_number}</td>
                    <td className="px-5 py-4">{invoice.customer_name}</td>
                    <td className="px-5 py-4">{invoice.invoice_date}</td>
                    <td className="px-5 py-4 font-semibold">{money(invoice.grand_total)}</td>
                    <td className="px-5 py-4 capitalize">{invoice.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}

export default Dashboard;