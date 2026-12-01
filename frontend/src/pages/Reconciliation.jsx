import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";
import { listAuditEvents, listDiscrepancies, listInvoices, reconcileInvoice, resolveDiscrepancy, respondToDiscrepancy } from "../services/api";

function Reconciliation() {
  const [invoices, setInvoices] = useState([]);
  const [issues, setIssues] = useState([]);
  const [auditEvents, setAuditEvents] = useState([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [responses, setResponses] = useState({});

  const refresh = async () => {
    setLoading(true);
    setError("");
    try {
      const [invoiceRows, issueRows, auditRows] = await Promise.all([
        listInvoices(),
        listDiscrepancies(),
        listAuditEvents(),
      ]);
      setInvoices(invoiceRows);
      setIssues(issueRows);
      setAuditEvents(auditRows);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    let active = true;
    Promise.all([listInvoices(), listDiscrepancies(), listAuditEvents()])
      .then(([invoiceRows, issueRows, auditRows]) => {
        if (active) {
          setInvoices(invoiceRows);
          setIssues(issueRows);
          setAuditEvents(auditRows);
        }
      })
      .catch((requestError) => { if (active) setError(requestError.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const runReconciliation = async (invoiceId) => {
    setBusyId(invoiceId);
    setError("");
    setNotice("");
    try {
      const result = await reconcileInvoice(invoiceId);
      setNotice(result.reconciled ? "Invoice passed all reconciliation checks." : `${result.discrepancies_found} mismatch(es) recorded.`);
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusyId("");
    }
  };
  const closeIssue = async (issueId, status) => {
    setBusyId(issueId);
    setError("");
    try {
      await resolveDiscrepancy(issueId, { status, comment: `Marked ${status} from reconciliation workspace.` });
      setNotice(`Discrepancy ${status}.`);
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusyId("");
    }
  };
  const sendResponse = async (event, issueId) => {
    event.preventDefault();
    const comment = responses[issueId]?.trim();
    if (!comment) return;
    setBusyId(issueId);
    setError("");
    setNotice("");
    try {
      await respondToDiscrepancy(issueId, comment);
      setResponses((current) => ({ ...current, [issueId]: "" }));
      setNotice("Seller response added to the audit trail.");
      await refresh();
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusyId("");
    }
  };

  return (
    <main className="mx-auto max-w-7xl space-y-7 p-5 sm:p-8">
      <header><h1 className="text-2xl font-bold">GST Reconciliation</h1><p className="mt-1 text-sm text-slate-500">Run rule-based checks, review mismatches, and record resolution decisions.</p></header>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="rounded-lg bg-green-50 p-3 text-sm text-green-700">{notice}</p>}
      <section className="rounded-2xl border bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <h2 className="font-semibold">Invoices to reconcile</h2>
        {loading ? <p className="mt-4 text-sm text-slate-500">Loading…</p> : invoices.length === 0 ? <p className="mt-4 text-sm text-slate-500">No invoices available.</p> : <ul className="mt-3 divide-y dark:divide-slate-800">
          {invoices.map((invoice) => <li key={invoice.id} className="flex flex-wrap items-center justify-between gap-3 py-3"><div><p className="font-medium">{invoice.invoice_number} · {invoice.customer_name}</p><p className="text-sm text-slate-500">Status: <span className="capitalize">{invoice.status}</span></p></div><button disabled={busyId === invoice.id} onClick={() => runReconciliation(invoice.id)} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700"><RefreshCw size={15} className={busyId === invoice.id ? "animate-spin" : ""} /> Run checks</button></li>)}
        </ul>}
      </section>
      <section className="space-y-4">
        <div><h2 className="text-lg font-semibold">Discrepancies & audit trail</h2><p className="mt-1 text-sm text-slate-500">Every report and decision is retained in history.</p></div>
        {!loading && issues.length === 0 ? <div className="rounded-2xl border bg-white p-6 text-sm text-slate-500 dark:border-slate-700 dark:bg-slate-900">No discrepancies have been recorded.</div> : issues.map((issue) => <article key={issue.id} className="rounded-2xl border bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
          <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="font-semibold">{issue.invoice_number} · {issue.field_name || issue.discrepancy_type}</p><p className="mt-1 text-sm text-slate-600 dark:text-slate-300">{issue.description}</p><p className="mt-1 text-xs text-slate-500">Expected: {issue.expected_value || "—"} · Actual: {issue.actual_value || "—"}</p></div><span className={`rounded-full px-3 py-1 text-xs font-semibold capitalize ${issue.status === "open" ? "bg-amber-100 text-amber-800" : "bg-green-100 text-green-800"}`}>{issue.status}</span></div>
          {issue.explanation && <section className="mt-4 rounded-lg bg-indigo-50 p-4 text-sm dark:bg-indigo-500/10">
            <h3 className="font-semibold">Evidence-based explanation · deterministic</h3>
            <p className="mt-1">{issue.explanation.summary}</p>
            <ul className="mt-2 list-inside list-disc space-y-1 text-slate-600 dark:text-slate-300">
              {issue.explanation.facts.map((fact, index) => <li key={`${issue.id}-fact-${index}`}>{fact}</li>)}
            </ul>
            {issue.explanation.source_document && <p className="mt-2 text-xs text-slate-500">Source: {issue.explanation.source_document}</p>}
            {issue.explanation.missing_values.length > 0 && <p className="mt-2 text-xs text-amber-700 dark:text-amber-300">Not provided: {issue.explanation.missing_values.join(", ")}</p>}
            <p className="mt-2 text-xs text-slate-500">{issue.explanation.review_guidance} No invoice values were changed.</p>
          </section>}
          <div className="mt-4 border-t pt-3 dark:border-slate-800"><h3 className="text-xs font-semibold uppercase tracking-wide text-slate-500">History</h3>{issue.history.length === 0 ? <p className="mt-2 text-sm text-slate-500">No audit entries.</p> : issue.history.map((entry, index) => <p key={entry.id || `${entry.action}-${index}`} className="mt-2 text-sm"><span className="font-medium capitalize">{entry.action}</span>{entry.actor_user_id ? ` · user ${entry.actor_user_id}` : ""} · {entry.comment || "No comment"} <span className="text-xs text-slate-400">{entry.created_at ? new Date(entry.created_at).toLocaleString() : ""}</span></p>)}</div>
          {issue.status === "open" && <>
            <form onSubmit={(event) => sendResponse(event, issue.id)} className="mt-4 flex flex-wrap gap-2">
              <input aria-label="Seller response" value={responses[issue.id] || ""} onChange={(event) => setResponses((current) => ({ ...current, [issue.id]: event.target.value }))} maxLength={2000} placeholder="Add a response to the audit trail" className="min-w-[220px] flex-1 rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
              <button type="submit" disabled={busyId === issue.id || !responses[issue.id]?.trim()} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700">Respond</button>
            </form>
            <div className="mt-3 flex gap-2"><button disabled={busyId === issue.id} onClick={() => closeIssue(issue.id, "resolved")} className="rounded-lg bg-green-600 px-3 py-2 text-sm font-semibold text-white disabled:opacity-50">Resolve</button><button disabled={busyId === issue.id} onClick={() => closeIssue(issue.id, "rejected")} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700">Reject</button></div>
          </>}
        </article>)}
      </section>
      <section className="rounded-2xl border bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <h2 className="font-semibold">Recent invoice activity</h2>
        <p className="mt-1 text-sm text-slate-500">Append-only records of key invoice, document, reconciliation, and dispute actions.</p>
        {auditEvents.length === 0 ? (
          <p className="mt-4 text-sm text-slate-500">No activity has been recorded yet.</p>
        ) : (
          <ol className="mt-4 divide-y dark:divide-slate-800">
            {auditEvents.map((event) => {
              const details = Object.entries(event.details || {})
                .filter(([, value]) => value !== null && value !== undefined)
                .map(([key, value]) => `${key}: ${value}`)
                .join(" · ");
              return (
                <li key={event.id} className="py-3">
                  <p className="font-medium capitalize">{event.action.replace(/\./g, " ")}</p>
                  <p className="mt-1 text-xs text-slate-500">
                    {event.invoice_number || "Account activity"} · {event.created_at ? new Date(event.created_at).toLocaleString() : ""}
                  </p>
                  {details && <p className="mt-1 text-xs text-slate-500">{details}</p>}
                </li>
              );
            })}
          </ol>
        )}
      </section>
    </main>
  );
}

export default Reconciliation;
