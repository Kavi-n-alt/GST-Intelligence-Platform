const steps = [
  ["Create an invoice", "Sign in, enter the seller and customer details, choose the seller state and place of supply, then add line items. The server recalculates the GST before saving."],
  ["Check the tax", "Intra-state supplies use CGST and SGST; inter-state supplies use IGST. Supported preset slabs are 0%, 5%, 12%, 18%, and 28%. Confirm the correct place of supply and rate for your transaction."],
  ["Share it with your customer", "Open an invoice and choose Share bill to copy a private link. The recipient can review the tax breakdown, accept the invoice, or report a discrepancy."],
  ["Compare and resolve", "Run reconciliation to check tax arithmetic and compare invoice values with a purchase order or quotation. Review the evidence, respond to discrepancies, and record a resolution."],
  ["Correct and resubmit", "For pending, shared, or disputed invoices, choose Correct & resubmit. Enter a reason and corrected details; the server recalculates GST and keeps the previous version in history. Existing share links are invalidated, so share the revised invoice again. Recipients can accept the revised version to close earlier reported discrepancies. Verified and resolved invoices cannot be edited."],
];

function Help() {
  return (
    <main className="help-page">
      <header className="help-intro">
        <p className="help-kicker">A practical guide</p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-900 dark:text-slate-100">
          Working with GST invoices
        </h1>
        <p className="mt-2 max-w-2xl text-sm leading-6 text-slate-600 dark:text-slate-300">
          A short guide to preparing an invoice, checking it, and keeping a clear record of what happened.
        </p>
      </header>

      <ol className="help-steps">
        {steps.map(([title, description], index) => (
          <li key={title} className="help-step">
            <span className="help-step-number">{String(index + 1).padStart(2, "0")}</span>
            <div>
              <h2 className="font-semibold text-slate-900 dark:text-slate-100">{title}</h2>
              <p className="mt-1 text-sm leading-6 text-slate-600 dark:text-slate-300">{description}</p>
            </div>
          </li>
        ))}
      </ol>

      <aside className="help-note">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-100">A note on GST checks</h2>
        <p className="mt-1 text-sm leading-6 text-slate-600 dark:text-slate-300">
          These are rule-based checks, not a legal determination, GSTN verification, or GST return filing. Confirm statutory classification and place-of-supply rules for your transaction.
        </p>
      </aside>
    </main>
  );
}

export default Help;
