import { useEffect, useMemo, useRef, useState } from "react";
import { Bot, Copy, Download, Eye, Pencil, RefreshCw, Save, Share2, ShieldCheck, X } from "lucide-react";
import {
  downloadAdjustmentNotePdf,
  downloadInvoiceDocument,
  downloadInvoicePdf,
  extractInvoiceDocument,
  getInvoiceById,
  getInvoiceRevisions,
  getAgentRun,
  issueAdjustmentNote,
  listDocumentExtractions,
  listInvoiceDocuments,
  listInvoices,
  listReferenceReconciliations,
  reconcileInvoice,
  reconcileInvoiceReference,
  recordInvoicePayment,
  reviseInvoice,
  shareInvoice,
  startAgentRun,
  uploadInvoiceDocument,
  verifyInvoice,
} from "../services/api";

const money = (value) => new Intl.NumberFormat("en-IN", {
  style: "currency", currency: "INR", minimumFractionDigits: 2,
}).format(Number(value || 0));
const statuses = ["all", "pending", "shared", "verified", "disputed", "resolved"];

function numericCandidate(value, maxDecimals) {
  const normalized = String(value ?? "")
    .replace(/^(?:INR\s*|₹\s*)/i, "")
    .replace(/,/g, "")
    .replace(/%$/, "")
    .trim();
  const pattern = new RegExp(`^\\d+(?:\\.\\d{1,${maxDecimals}})?$`);
  return pattern.test(normalized) ? normalized : "";
}

function Invoices() {
  const nextReferenceItemId = useRef(2);
  const [invoices, setInvoices] = useState([]);
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [selected, setSelected] = useState(null);
  const [revisions, setRevisions] = useState([]);
  const [revisionDraft, setRevisionDraft] = useState(null);
  const [revisionReason, setRevisionReason] = useState("");
  const [editingInvoice, setEditingInvoice] = useState(false);
  const [savingRevision, setSavingRevision] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [downloadingPdf, setDownloadingPdf] = useState(false);
  const [documents, setDocuments] = useState([]);
  const [documentExtractions, setDocumentExtractions] = useState([]);
  const [extractingDocumentId, setExtractingDocumentId] = useState("");
  const [referenceRuns, setReferenceRuns] = useState([]);
  const [documentFile, setDocumentFile] = useState(null);
  const [documentCategory, setDocumentCategory] = useState("supporting");
  const [referenceDocumentId, setReferenceDocumentId] = useState("");
  const [referenceValues, setReferenceValues] = useState({
    invoice_number: "",
    customer_name: "",
    total_gst: "",
    grand_total: "",
  });
  const [referenceItems, setReferenceItems] = useState([{
    id: 1,
    description: "",
    hsn_sac: "",
    quantity: "1",
    unit_price: "",
    discount_amount: "0.00",
    gst_rate: "18",
  }]);
  const [amountTolerance, setAmountTolerance] = useState("0.00");
  const [quantityTolerance, setQuantityTolerance] = useState("0");
  const [paymentDraft, setPaymentDraft] = useState({
    amount: "",
    paid_on: new Date().toISOString().slice(0, 10),
    method: "bank_transfer",
    reference: "",
  });
  const [recordingPayment, setRecordingPayment] = useState(false);
  const [noteDraft, setNoteDraft] = useState(null);
  const [noteInvoiceChoice, setNoteInvoiceChoice] = useState("");
  const [issuingNote, setIssuingNote] = useState(false);
  const [agentRun, setAgentRun] = useState(null);
  const [agentDocumentIds, setAgentDocumentIds] = useState([]);
  const [agentUseReference, setAgentUseReference] = useState(false);
  const [agentApproveReference, setAgentApproveReference] = useState(false);
  const [runningAgentReview, setRunningAgentReview] = useState(false);
  const [loadingAgentRun, setLoadingAgentRun] = useState(false);

  const refresh = async () => {
    setLoading(true);
    try {
      setInvoices(await listInvoices());
      setError("");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    let active = true;
    listInvoices()
      .then((data) => { if (active) setInvoices(data); })
      .catch((requestError) => { if (active) setError(requestError.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, []);

  const filtered = useMemo(() => invoices.filter((invoice) => {
    const matchesText = `${invoice.invoice_number} ${invoice.customer_name} ${invoice.seller_name}`.toLowerCase().includes(search.toLowerCase());
    return matchesText && (statusFilter === "all" || invoice.status === statusFilter);
  }), [invoices, search, statusFilter]);

  const openInvoice = async (id) => {
    setError("");
    setNoteDraft(null);
    setNoteInvoiceChoice("");
    try {
      const [invoice, savedDocuments, savedExtractions, savedRuns, savedRevisions] = await Promise.all([
        getInvoiceById(id),
        listInvoiceDocuments(id),
        listDocumentExtractions(id),
        listReferenceReconciliations(id),
        getInvoiceRevisions(id),
      ]);
      setSelected(invoice);
      setRevisions(savedRevisions);
      setEditingInvoice(false);
      setRevisionDraft(null);
      setRevisionReason("");
      setDocuments(savedDocuments);
      setAgentDocumentIds([]);
      setAgentRun(null);
      setAgentUseReference(false);
      setAgentApproveReference(false);
      setDocumentExtractions(savedExtractions);
      setReferenceRuns(savedRuns);
      setReferenceDocumentId("");
      setReferenceValues({ invoice_number: "", customer_name: "", total_gst: "", grand_total: "" });
      setReferenceItems([{
        id: 1,
        description: "",
        hsn_sac: "",
        quantity: "1",
        unit_price: "",
        discount_amount: "0.00",
        gst_rate: "18",
      }]);
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const beginRevision = () => {
    setRevisionDraft({
      invoice_number: selected.invoice_number,
      invoice_date: selected.invoice_date,
      seller_name: selected.seller_name,
      seller_gstin: selected.seller_gstin || "",
      seller_state: selected.seller_state,
      seller_address: selected.seller_address || "",
      customer_name: selected.customer_name,
      customer_gstin: selected.customer_gstin || "",
      customer_email: selected.customer_email || "",
      customer_address: selected.customer_address || "",
      customer_id: selected.saved_customer_ids?.[0] || null,
      place_of_supply_state: selected.place_of_supply_state,
      override_reason: selected.override_reason || "",
      items: selected.items.map((item) => ({
        description: item.description,
        hsn_sac: item.hsn_sac || "",
        quantity: String(item.quantity),
        unit_price: String(item.unit_price),
        discount_amount: String(item.discount_amount),
        gst_rate: String(item.gst_rate),
      })),
    });
    setRevisionReason("");
    setEditingInvoice(true);
    setError("");
    setNotice("");
  };
  const updateRevisionField = (field, value) => {
    setRevisionDraft((current) => ({ ...current, [field]: value }));
  };
  const updateRevisionItem = (index, field, value) => {
    setRevisionDraft((current) => ({
      ...current,
      items: current.items.map((item, itemIndex) => (
        itemIndex === index ? { ...item, [field]: value } : item
      )),
    }));
  };
  const submitRevision = async (event) => {
    event.preventDefault();
    if (!revisionReason.trim()) {
      setError("Enter why this invoice is being revised.");
      return;
    }
    setError("");
    setNotice("");
    setSavingRevision(true);
    try {
      const result = await reviseInvoice(selected.id, {
        ...revisionDraft,
        tax_mode: revisionDraft.seller_state.trim().toLowerCase()
          === revisionDraft.place_of_supply_state.trim().toLowerCase() ? "intra" : "inter",
        expected_version: selected.version,
        revision_reason: revisionReason.trim(),
      });
      setEditingInvoice(false);
      setNotice(
        `Saved revision v${result.version}. Previous share links were deactivated; share the revised invoice again.`,
      );
      await refresh();
      await openInvoice(selected.id);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSavingRevision(false);
    }
  };
  const runAction = async (action, successMessage) => {
    setError("");
    setNotice("");
    try {
      const result = await action();
      if (result?.share_path) {
        const link = `${window.location.origin}${result.share_path}`;
        await navigator.clipboard.writeText(link);
        setNotice(`Share link copied: ${link}`);
      } else {
        setNotice(successMessage);
      }
      await refresh();
      if (selected) await openInvoice(selected.id);
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const beginAdjustmentNote = (noteType) => {
    setError("");
    setNotice("");
    setNoteDraft({
      note_number: "",
      note_type: noteType,
      reason: noteType === "credit" ? "goods_returned" : "undercharged",
      description: "",
      issue_date: new Date().toISOString().slice(0, 10),
      tax_reduction_claimed: false,
      tax_incidence_passed: false,
      annual_return_not_furnished: false,
      allocations: [{
        invoice_id: selected.id,
        invoice_number: selected.invoice_number,
        lines: selected.items.map((item) => ({
          source_item_id: item.id,
          description: item.description,
          quantity: String(item.quantity),
          unit_price: String(item.unit_price),
          discount_amount: String(item.discount_amount),
          taxable_value: String(item.taxable_value),
          gst_rate: String(item.gst_rate),
        })),
      }],
    });
  };
  const addNoteAllocation = async (invoiceId) => {
    if (!invoiceId || noteDraft?.allocations.some((allocation) => allocation.invoice_id === invoiceId)) {
      return;
    }
    setError("");
    try {
      const invoice = await getInvoiceById(invoiceId);
      setNoteDraft((current) => current && ({
        ...current,
        allocations: [...current.allocations, {
          invoice_id: invoice.id,
          invoice_number: invoice.invoice_number,
          lines: invoice.items.map((item) => ({
            source_item_id: item.id,
            description: item.description,
            quantity: String(item.quantity),
            unit_price: String(item.unit_price),
            discount_amount: String(item.discount_amount),
            taxable_value: String(item.taxable_value),
            gst_rate: String(item.gst_rate),
          })),
        }],
      }));
      setNoteInvoiceChoice("");
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const updateNoteLine = (allocationIndex, lineIndex, field, value) => {
    setNoteDraft((current) => ({
      ...current,
      allocations: current.allocations.map((allocation, currentAllocationIndex) => (
        currentAllocationIndex !== allocationIndex ? allocation : {
          ...allocation,
          lines: allocation.lines.map((line, currentLineIndex) => (
            currentLineIndex === lineIndex ? { ...line, [field]: value } : line
          )),
        }
      )),
    }));
  };
  const submitPayment = async (event) => {
    event.preventDefault();
    if (!selected) return;
    setError("");
    setNotice("");
    setRecordingPayment(true);
    try {
      await recordInvoicePayment(selected.id, paymentDraft);
      setPaymentDraft((current) => ({ ...current, amount: "", reference: "" }));
      setNotice("Payment recorded in the invoice audit history.");
      await refresh();
      await openInvoice(selected.id);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setRecordingPayment(false);
    }
  };
  const submitAdjustmentNote = async (event) => {
    event.preventDefault();
    if (!noteDraft) return;
    setError("");
    setNotice("");
    setIssuingNote(true);
    try {
      const result = await issueAdjustmentNote({
        ...noteDraft,
        allocations: noteDraft.allocations.map((allocation) => ({
          invoice_id: allocation.invoice_id,
          lines: allocation.lines.map((line) => ({
            source_item_id: line.source_item_id,
            quantity: line.quantity,
            unit_price: line.unit_price,
            discount_amount: line.discount_amount,
            taxable_value: line.taxable_value,
          })),
        })),
      });
      setNoteDraft(null);
      setNotice(`${result.note_type === "credit" ? "Credit" : "Debit"} note ${result.note_number} issued for ${money(result.summary.grand_total)}.`);
      await refresh();
      await openInvoice(selected.id);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setIssuingNote(false);
    }
  };
  const downloadPdf = async () => {
    setError("");
    setDownloadingPdf(true);
    try {
      const pdf = await downloadInvoicePdf(selected.id);
      const url = URL.createObjectURL(pdf);
      const link = document.createElement("a");
      link.href = url;
      link.download = `invoice-${selected.invoice_number.replace(/[^A-Za-z0-9._-]/g, "-")}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setDownloadingPdf(false);
    }
  };
  const downloadAdjustmentPdf = async (entry) => {
    setError("");
    try {
      const pdf = await downloadAdjustmentNotePdf(entry.id);
      const url = URL.createObjectURL(pdf);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${entry.note_type}-note-${entry.note_number.replace(/[^A-Za-z0-9._-]/g, "-")}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const uploadDocument = async (event) => {
    event.preventDefault();
    if (!documentFile || !selected) return;
    const formElement = event.currentTarget;
    setError("");
    setNotice("");
    try {
      await uploadInvoiceDocument(selected.id, documentFile, documentCategory);
      setDocuments(await listInvoiceDocuments(selected.id));
      setDocumentFile(null);
      formElement.reset();
      setNotice("Reference document uploaded.");
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const extractDocument = async (savedDocument) => {
    if (!selected) return;
    setError("");
    setNotice("");
    setExtractingDocumentId(savedDocument.id);
    try {
      const result = await extractInvoiceDocument(selected.id, savedDocument.id);
      setDocumentExtractions((current) => [result, ...current]);
      setNotice(result.status === "no_text"
        ? "No supported fields were recognized; review the original document."
        : "Document fields extracted. Review the evidence before using them.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setExtractingDocumentId("");
    }
  };
  const applyExtractedCandidates = (savedDocument, extraction) => {
    const extractedItems = extraction.fields.filter(
      (field) => field.field_name.startsWith("line_item_"),
    );
    if (extractedItems.length === 0) return;
    const nextId = nextReferenceItemId.current;
    const rows = extractedItems.map((field, index) => {
      const value = field.value;
      return {
        id: nextId + index,
        description: String(value.description || ""),
        hsn_sac: String(value.hsn_sac || ""),
        quantity: numericCandidate(value.quantity, 3),
        unit_price: numericCandidate(value.unit_price, 2),
        discount_amount: numericCandidate(value.discount_amount, 2),
        gst_rate: numericCandidate(value.gst_rate, 2),
      };
    });
    nextReferenceItemId.current += rows.length;
    const valuesByName = Object.fromEntries(
      extraction.fields
        .filter((field) => ["total_gst", "grand_total"].includes(field.field_name))
        .map((field) => [field.field_name, numericCandidate(field.value, 2)]),
    );
    setReferenceItems(rows);
    setReferenceValues((current) => ({ ...current, ...valuesByName }));
    setReferenceDocumentId(savedDocument.id);
    setNotice(
      "Candidates loaded for comparison. Verify every value and confirm the discount for each item (enter 0 if none). Nothing is reconciled until you submit.",
    );
  };
  const downloadDocument = async (savedDocument) => {
    setError("");
    try {
      const blob = await downloadInvoiceDocument(selected.id, savedDocument.id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = savedDocument.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const compareReference = async (event) => {
    event.preventDefault();
    const values = Object.fromEntries(
      Object.entries(referenceValues).filter(([, value]) => value.trim()),
    );
    if (Object.keys(values).length === 0) {
      if (!referenceItems.some((item) => item.description.trim())) {
        setError("Enter reference header values or at least one reference line item.");
        return;
      }
    }
    if (referenceItems.some((item) =>
      item.description.trim() && (
        !item.quantity || !item.unit_price || !item.discount_amount || !item.gst_rate
      )
    )) {
      setError("Complete quantity, unit price, discount (enter 0 if none), and GST rate for each reference item.");
      return;
    }
    setError("");
    setNotice("");
    try {
      const result = await reconcileInvoiceReference(selected.id, {
        ...values,
        ...(referenceItems.some((item) => item.description.trim())
          ? {
              items: referenceItems
                .filter((item) => item.description.trim())
                .map(({ description, hsn_sac, quantity, unit_price, discount_amount, gst_rate }) => ({
                  description: description.trim(),
                  hsn_sac: hsn_sac.trim() || null,
                  quantity,
                  unit_price,
                  discount_amount,
                  gst_rate,
                })),
            }
          : {}),
        amount_tolerance: amountTolerance,
        quantity_tolerance: quantityTolerance,
        ...(referenceDocumentId ? { document_id: referenceDocumentId } : {}),
      });
      const fuzzyMatches = result.item_matches.filter(
        (match) => match.match_method === "description_fuzzy",
      );
      const reconciliationNotice = result.matched
        ? fuzzyMatches.length
          ? `${result.fields_compared} reference fields matched; review ${fuzzyMatches.length} fuzzy item match(es) below.`
          : `${result.fields_compared} reference fields matched.`
        : `${result.mismatches_found} mismatch(es) recorded; review the evidence below.`;
      setNotice(result.fuzzy_matching_skipped
        ? `${reconciliationNotice} Fuzzy matching was skipped for this large item set; review unmatched lines.`
        : reconciliationNotice);
      await refresh();
      await openInvoice(selected.id);
    } catch (requestError) {
      setError(requestError.message);
    }
  };
  const runAgentReview = async () => {
    if (!selected || runningAgentReview) return;
    setError("");
    setNotice("");
    const enteredReferenceValues = Object.values(referenceValues).some((value) => value.trim());
    const enteredReferenceItems = referenceItems.some((item) => item.description.trim());
    if (agentUseReference && !enteredReferenceValues && !enteredReferenceItems) {
      setError("Enter reference header values or at least one reference line item before including reconciliation.");
      return;
    }
    setRunningAgentReview(true);
    setAgentRun(null);
    try {
      const payload = {
        document_ids: agentDocumentIds,
        max_steps: 6,
        ...(agentUseReference ? {
          reference_values: {
            ...Object.fromEntries(
              Object.entries(referenceValues).filter(([, value]) => value.trim()),
            ),
            ...(referenceItems.some((item) => item.description.trim())
              ? {
                  items: referenceItems
                    .filter((item) => item.description.trim())
                    .map(({ description, hsn_sac, quantity, unit_price, discount_amount, gst_rate }) => ({
                      description: description.trim(),
                      hsn_sac: hsn_sac.trim() || null,
                      quantity,
                      unit_price,
                      discount_amount,
                      gst_rate,
                    })),
                }
              : {}),
            amount_tolerance: amountTolerance,
            quantity_tolerance: quantityTolerance,
            ...(referenceDocumentId ? { document_id: referenceDocumentId } : {}),
          },
          reconciliation_approved: agentApproveReference,
        } : {}),
      };
      const started = await startAgentRun(selected.id, payload);
      setAgentRun(started);
      setNotice("Agent review finished. Review each step, evidence, and recommendation below.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setRunningAgentReview(false);
    }
  };
  const reloadAgentRun = async () => {
    if (!agentRun?.id) return;
    setLoadingAgentRun(true);
    setError("");
    try {
      setAgentRun(await getAgentRun(agentRun.id));
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setLoadingAgentRun(false);
    }
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-5 sm:p-8">
      <header className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">All Invoices</h1>
          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">Search and manage invoices saved in the database.</p>
        </div>
        <div className="flex flex-wrap gap-2">
          <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search invoice or customer" className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
          <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)} className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm capitalize dark:border-slate-700 dark:bg-slate-900">
            {statuses.map((status) => <option key={status} value={status}>{status}</option>)}
          </select>
        </div>
      </header>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {notice && <p role="status" className="break-all rounded-lg bg-green-50 p-3 text-sm text-green-700">{notice}</p>}
      <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
        {loading ? <p className="p-8 text-center text-sm text-slate-500">Loading invoices…</p> : filtered.length === 0 ? <p className="p-8 text-center text-sm text-slate-500">No invoices match this search and status.</p> : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[700px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase text-slate-500 dark:bg-slate-800"><tr><th className="px-5 py-4">Invoice</th><th className="px-5 py-4">Customer</th><th className="px-5 py-4">Date</th><th className="px-5 py-4">Total</th><th className="px-5 py-4">Status</th><th className="px-5 py-4">Details</th></tr></thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {filtered.map((invoice) => <tr key={invoice.id}>
                  <td className="px-5 py-4 font-medium">{invoice.invoice_number}</td><td className="px-5 py-4">{invoice.customer_name}</td><td className="px-5 py-4">{invoice.invoice_date}</td><td className="px-5 py-4">{money(invoice.grand_total)}</td><td className="px-5 py-4 capitalize">{invoice.status}</td>
                  <td className="px-5 py-4"><button onClick={() => openInvoice(invoice.id)} className="inline-flex items-center gap-1 rounded-md border px-3 py-1.5 dark:border-slate-700"><Eye size={15} /> Open</button></td>
                </tr>)}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {selected && <div className="fixed inset-0 z-[70] flex items-center justify-center bg-slate-950/60 p-4" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) setSelected(null); }}>
        <section role="dialog" aria-modal="true" aria-labelledby="invoice-detail-title" className="max-h-[90vh] w-full max-w-3xl overflow-y-auto rounded-2xl bg-white p-5 shadow-xl dark:bg-slate-900 sm:p-7">
          <div className="flex items-start justify-between gap-4">
            <div><h2 id="invoice-detail-title" className="text-xl font-bold">{selected.invoice_number}</h2><p className="mt-1 text-sm text-slate-500">{selected.seller_name} → {selected.customer_name} · {selected.invoice_date} · {selected.status}</p></div>
            <button onClick={() => setSelected(null)} aria-label="Close invoice details"><X /></button>
          </div>
          <div className="mt-5 overflow-x-auto">
            <table className="w-full min-w-[500px] text-left text-sm">
              <thead className="bg-slate-50 text-xs uppercase dark:bg-slate-800"><tr><th className="p-2">Item</th><th className="p-2 text-right">Qty</th><th className="p-2 text-right">Rate</th><th className="p-2 text-right">Taxable</th><th className="p-2 text-right">GST</th><th className="p-2 text-right">Total</th></tr></thead>
              <tbody>{selected.items.map((item) => <tr key={item.id} className="border-b dark:border-slate-800"><td className="p-2">{item.description}</td><td className="p-2 text-right">{item.quantity}</td><td className="p-2 text-right">{item.gst_rate}%</td><td className="p-2 text-right">{money(item.taxable_value)}</td><td className="p-2 text-right">{money(item.total_gst)}</td><td className="p-2 text-right">{money(item.line_total)}</td></tr>)}</tbody>
            </table>
          </div>
          <dl className="ml-auto mt-5 grid max-w-sm grid-cols-2 gap-2 text-sm">
            <dt>Taxable amount</dt><dd className="text-right">{money(selected.summary.taxable_total)}</dd>
            <dt>CGST</dt><dd className="text-right">{money(selected.summary.cgst_total)}</dd>
            <dt>SGST</dt><dd className="text-right">{money(selected.summary.sgst_total)}</dd>
            <dt>IGST</dt><dd className="text-right">{money(selected.summary.igst_total)}</dd>
            <dt>Total GST</dt><dd className="text-right">{money(selected.summary.total_gst)}</dd>
            <dt className="font-bold">Grand total</dt><dd className="text-right font-bold">{money(selected.summary.grand_total)}</dd>
          </dl>
          {selected.accounting && (
            <section className="ml-auto mt-4 max-w-sm rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800">
              <h3 className="font-semibold">Balance &amp; adjustments</h3>
              <dl className="mt-2 grid grid-cols-2 gap-1">
                <dt>Credit notes</dt><dd className="text-right">{money(selected.accounting.credit_notes_total)}</dd>
                <dt>Debit notes</dt><dd className="text-right">{money(selected.accounting.debit_notes_total)}</dd>
                <dt>Payments</dt><dd className="text-right">{money(selected.accounting.payments_total)}</dd>
                <dt className="font-semibold">Outstanding</dt><dd className="text-right font-semibold">{money(selected.accounting.outstanding_balance)}</dd>
                <dt>Payment status</dt><dd className="text-right capitalize">{selected.accounting.payment_status.replaceAll("_", " ")}</dd>
              </dl>
            </section>
          )}
          {selected.discrepancies?.length > 0 && <div className="mt-5"><h3 className="font-semibold">Discrepancies</h3>{selected.discrepancies.map((issue) => <p key={issue.id} className="mt-2 text-sm">{issue.description} <span className="capitalize text-slate-500">({issue.status})</span></p>)}</div>}
          <section className="mt-6 border-t pt-4 dark:border-slate-800">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-semibold">Payments &amp; adjustment notes</h3>
                <p className="mt-1 text-xs text-slate-500">Entries are append-only; source invoice values remain unchanged.</p>
              </div>
              {!noteDraft && (
                <div className="flex gap-2">
                  <button type="button" onClick={() => beginAdjustmentNote("credit")} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700">Issue credit note</button>
                  <button type="button" onClick={() => beginAdjustmentNote("debit")} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700">Issue debit note</button>
                </div>
              )}
            </div>
            <form onSubmit={submitPayment} className="mt-4 grid gap-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-800 sm:grid-cols-2">
              <label className="text-xs text-slate-600 dark:text-slate-300">Payment amount
                <input required min="0.01" step="0.01" type="number" value={paymentDraft.amount} onChange={(event) => setPaymentDraft((current) => ({ ...current, amount: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
              </label>
              <label className="text-xs text-slate-600 dark:text-slate-300">Received on
                <input required type="date" value={paymentDraft.paid_on} onChange={(event) => setPaymentDraft((current) => ({ ...current, paid_on: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
              </label>
              <label className="text-xs text-slate-600 dark:text-slate-300">Method
                <select value={paymentDraft.method} onChange={(event) => setPaymentDraft((current) => ({ ...current, method: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900">
                  {["bank_transfer", "upi", "cash", "card", "cheque", "other"].map((method) => <option key={method} value={method}>{method.replaceAll("_", " ")}</option>)}
                </select>
              </label>
              <label className="text-xs text-slate-600 dark:text-slate-300">Reference (optional)
                <input maxLength="120" value={paymentDraft.reference} onChange={(event) => setPaymentDraft((current) => ({ ...current, reference: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
              </label>
              <button type="submit" disabled={recordingPayment} className="rounded-lg bg-blue-600 px-3 py-2 text-sm text-white disabled:opacity-60 sm:col-span-2">{recordingPayment ? "Recording payment…" : "Record payment"}</button>
            </form>
            {(selected.accounting?.payments?.length > 0 || selected.accounting?.adjustments?.length > 0) && (
              <ul className="mt-3 space-y-2 text-sm">
                {selected.accounting.adjustments.map((entry) => (
                  <li key={entry.id} className="rounded-lg border p-3 dark:border-slate-700">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span>
                        <span className="font-medium capitalize">{entry.note_type} note {entry.note_number}</span>
                        <span> · {entry.reason.replaceAll("_", " ")} · {entry.issue_date} · {money(entry.grand_total)}</span>
                      </span>
                      <button type="button" onClick={() => downloadAdjustmentPdf(entry)} className="inline-flex items-center gap-1 text-xs text-blue-600"><Download size={13} /> Note PDF</button>
                    </div>
                  </li>
                ))}
                {selected.accounting.payments.map((entry) => (
                  <li key={entry.id} className="rounded-lg border p-3 dark:border-slate-700">
                    <span className="font-medium">{money(entry.amount)}</span>
                    <span> · {entry.paid_on} · {entry.method.replaceAll("_", " ")}{entry.reference ? ` · ${entry.reference}` : ""}</span>
                  </li>
                ))}
              </ul>
            )}
            {noteDraft && (
              <form onSubmit={submitAdjustmentNote} className="mt-4 space-y-4 rounded-lg border p-4 dark:border-slate-700">
                <div className="flex items-center justify-between gap-2">
                  <h4 className="font-semibold capitalize">{noteDraft.note_type} note</h4>
                  <button type="button" onClick={() => setNoteDraft(null)} className="text-sm text-slate-500">Cancel</button>
                </div>
                <p className="text-xs text-amber-700 dark:text-amber-300">Issuing a note records an immutable adjustment and changes the receivable balance. It does not file GST returns or determine tax treatment.</p>
                <div className="grid gap-3 sm:grid-cols-2">
                  <label className="text-xs text-slate-600 dark:text-slate-300">Note number (max 16 characters)
                    <input required maxLength="16" value={noteDraft.note_number} onChange={(event) => setNoteDraft((current) => ({ ...current, note_number: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
                  </label>
                  <label className="text-xs text-slate-600 dark:text-slate-300">Issue date
                    <input required type="date" value={noteDraft.issue_date} onChange={(event) => setNoteDraft((current) => ({ ...current, issue_date: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
                  </label>
                  <label className="text-xs text-slate-600 dark:text-slate-300">Reason
                    <select value={noteDraft.reason} onChange={(event) => setNoteDraft((current) => ({ ...current, reason: event.target.value }))} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900">
                      {(noteDraft.note_type === "credit"
                        ? [["overcharged", "Overcharged value or tax"], ["goods_returned", "Goods returned"], ["goods_deficient", "Goods/services deficient"]]
                        : [["undercharged", "Undercharged value or tax"]]
                      ).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                    </select>
                  </label>
                  <label className="text-xs text-slate-600 dark:text-slate-300 sm:col-span-2">Reason details
                    <textarea required maxLength="2000" value={noteDraft.description} onChange={(event) => setNoteDraft((current) => ({ ...current, description: event.target.value }))} className="mt-1 min-h-16 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900" />
                  </label>
                </div>
                <div className="flex flex-wrap items-end gap-2">
                  <label className="text-xs text-slate-600 dark:text-slate-300">Add another source invoice
                    <select value={noteInvoiceChoice} onChange={(event) => { setNoteInvoiceChoice(event.target.value); void addNoteAllocation(event.target.value); }} className="mt-1 block rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-900">
                      <option value="">Select invoice</option>
                      {invoices.filter((invoice) => !noteDraft.allocations.some((allocation) => allocation.invoice_id === invoice.id)).map((invoice) => (
                        <option key={invoice.id} value={invoice.id}>{invoice.invoice_number} · {invoice.customer_name}</option>
                      ))}
                    </select>
                  </label>
                  <span className="text-xs text-slate-500">The server verifies recipient, financial year, and tax treatment.</span>
                </div>
                {noteDraft.allocations.map((allocation, allocationIndex) => (
                  <fieldset key={allocation.invoice_id} className="space-y-2 rounded-lg bg-slate-50 p-3 dark:bg-slate-800">
                    <legend className="px-1 text-sm font-medium">{allocation.invoice_number}</legend>
                    {allocation.lines.map((line, lineIndex) => (
                      <div key={line.source_item_id} className="grid gap-2 rounded border bg-white p-3 dark:border-slate-700 dark:bg-slate-900 sm:grid-cols-2">
                        <p className="text-sm font-medium sm:col-span-2">{line.description} · GST {line.gst_rate}%</p>
                        {[
                          ["quantity", "Quantity", "0.001"],
                          ["unit_price", "Adjustment unit price", "0.01"],
                          ["discount_amount", "Discount", "0.01"],
                          ["taxable_value", "Taxable value", "0.01"],
                        ].map(([field, label, step]) => (
                          <label key={field} className="text-xs text-slate-600 dark:text-slate-300">{label}
                            <input required min={field === "quantity" ? "0.001" : "0"} step={step} type="number" value={line[field]} onChange={(event) => updateNoteLine(allocationIndex, lineIndex, field, event.target.value)} className="mt-1 w-full rounded border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                          </label>
                        ))}
                      </div>
                    ))}
                    {noteDraft.allocations.length > 1 && (
                      <button type="button" onClick={() => setNoteDraft((current) => ({
                        ...current,
                        allocations: current.allocations.filter((_, index) => index !== allocationIndex),
                      }))} className="text-xs text-red-600">Remove this allocation</button>
                    )}
                  </fieldset>
                ))}
                {noteDraft.note_type === "credit" && (
                  <div className="space-y-2 rounded-lg border p-3 text-xs dark:border-slate-700">
                    <label className="flex items-start gap-2">
                      <input type="checkbox" checked={noteDraft.tax_reduction_claimed} onChange={(event) => setNoteDraft((current) => ({ ...current, tax_reduction_claimed: event.target.checked }))} />
                      Claim output-tax reduction for this credit note (requires the applicable legal conditions).
                    </label>
                    {noteDraft.tax_reduction_claimed && (
                      <>
                        <label className="flex items-start gap-2">
                          <input type="checkbox" checked={noteDraft.tax_incidence_passed === false} onChange={(event) => setNoteDraft((current) => ({ ...current, tax_incidence_passed: !event.target.checked }))} />
                          I confirm the tax and interest incidence was not passed to another person.
                        </label>
                        <label className="flex items-start gap-2">
                          <input type="checkbox" checked={noteDraft.annual_return_not_furnished} onChange={(event) => setNoteDraft((current) => ({ ...current, annual_return_not_furnished: event.target.checked }))} />
                          I confirm the relevant annual return had not been furnished before this note's issue date.
                        </label>
                      </>
                    )}
                  </div>
                )}
                <button type="submit" disabled={issuingNote} className="rounded-lg bg-blue-600 px-3 py-2 text-sm text-white disabled:opacity-60">{issuingNote ? "Issuing note…" : `Issue ${noteDraft.note_type} note`}</button>
              </form>
            )}
          </section>
          <section className="mt-6 border-t pt-4 dark:border-slate-800">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="font-semibold">Revision history</h3>
                <p className="text-xs text-slate-500">Current version: {selected.version}</p>
              </div>
              {!editingInvoice && !["verified", "resolved"].includes(selected.status) && (
                <button onClick={beginRevision} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm dark:border-slate-700">
                  <Pencil size={15} /> Correct &amp; resubmit
                </button>
              )}
            </div>
            {revisions.length === 0 ? (
              <p className="mt-3 text-sm text-slate-500">No prior versions recorded.</p>
            ) : (
              <ol className="mt-3 space-y-2">
                {revisions.map((revision) => (
                  <li key={revision.id} className="rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800">
                    <p className="font-medium">Version {revision.version} · {money(revision.snapshot.summary.grand_total)}</p>
                    <p className="text-slate-600 dark:text-slate-300">{revision.reason}</p>
                    <p className="text-xs text-slate-500">{new Date(revision.created_at).toLocaleString()} · {revision.snapshot.items.length} line item(s)</p>
                  </li>
                ))}
              </ol>
            )}
            {editingInvoice && revisionDraft && (
              <form onSubmit={submitRevision} className="mt-4 space-y-4 rounded-xl bg-slate-50 p-4 dark:bg-slate-800">
                <p className="text-sm text-slate-600 dark:text-slate-300">
                  Enter corrected values. The server recalculates all GST amounts, archives this version, and invalidates existing share links.
                </p>
                <div className="grid gap-3 sm:grid-cols-2">
                  {[
                    ["invoice_number", "Invoice number", "text"],
                    ["invoice_date", "Invoice date", "date"],
                    ["seller_name", "Seller name", "text"],
                    ["seller_gstin", "Seller GSTIN", "text"],
                    ["seller_state", "Seller state", "text"],
                    ["seller_address", "Seller address", "text"],
                    ["customer_name", "Customer name", "text"],
                    ["customer_gstin", "Customer GSTIN", "text"],
                    ["customer_email", "Customer email", "email"],
                    ["customer_address", "Customer address", "text"],
                    ["place_of_supply_state", "Place of supply state", "text"],
                  ].map(([field, label, type]) => (
                    <label key={field} className="text-xs text-slate-600 dark:text-slate-300">
                      {label}
                      <input
                        required={["invoice_number", "invoice_date", "seller_name", "seller_state", "customer_name", "place_of_supply_state"].includes(field)}
                        type={type}
                        value={revisionDraft[field]}
                        onChange={(event) => updateRevisionField(field, event.target.value)}
                        className="mt-1 w-full rounded-lg border bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
                      />
                    </label>
                  ))}
                </div>
                <div>
                  <div className="flex items-center justify-between">
                    <h4 className="text-sm font-semibold">Corrected line items</h4>
                    <button
                      type="button"
                      onClick={() => setRevisionDraft((current) => ({
                        ...current,
                        items: [...current.items, {
                          description: "",
                          hsn_sac: "",
                          quantity: "1",
                          unit_price: "0.00",
                          discount_amount: "0.00",
                          gst_rate: "18",
                        }],
                      }))}
                      className="text-sm text-indigo-600 hover:underline dark:text-indigo-400"
                    >
                      Add item
                    </button>
                  </div>
                  {revisionDraft.items.map((item, index) => (
                    <div key={`revision-item-${index}`} className="mt-3 rounded-lg border bg-white p-3 dark:border-slate-700 dark:bg-slate-900">
                      <div className="grid gap-2 sm:grid-cols-3">
                        {[
                          ["description", "Description", "text"],
                          ["hsn_sac", "HSN/SAC", "text"],
                          ["quantity", "Quantity", "number"],
                          ["unit_price", "Unit price", "number"],
                          ["discount_amount", "Discount", "number"],
                          ["gst_rate", "GST rate (%)", "number"],
                        ].map(([field, label, type]) => (
                          <label key={field} className="text-xs text-slate-600 dark:text-slate-300">
                            {label}
                            <input
                              required={field !== "hsn_sac"}
                              type={type}
                              min={type === "number" ? (field === "quantity" ? "0.001" : "0") : undefined}
                              step={field === "quantity" ? "0.001" : type === "number" ? "0.01" : undefined}
                              value={item[field]}
                              onChange={(event) => updateRevisionItem(index, field, event.target.value)}
                              className="mt-1 w-full rounded-lg border bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
                            />
                          </label>
                        ))}
                      </div>
                      {revisionDraft.items.length > 1 && (
                        <button
                          type="button"
                          onClick={() => setRevisionDraft((current) => ({
                            ...current,
                            items: current.items.filter((_, itemIndex) => itemIndex !== index),
                          }))}
                          className="mt-2 text-xs text-red-600 hover:underline"
                        >
                          Remove item
                        </button>
                      )}
                    </div>
                  ))}
                </div>
                <label className="block text-xs text-slate-600 dark:text-slate-300">
                  Reason for revision
                  <textarea
                    required
                    maxLength={1000}
                    value={revisionReason}
                    onChange={(event) => setRevisionReason(event.target.value)}
                    className="mt-1 min-h-20 w-full rounded-lg border bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-900"
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  <button type="submit" disabled={savingRevision} className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm text-white disabled:opacity-60">
                    <Save size={15} /> {savingRevision ? "Saving revision…" : "Save revision"}
                  </button>
                  <button type="button" disabled={savingRevision} onClick={() => setEditingInvoice(false)} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700">
                    Cancel
                  </button>
                </div>
              </form>
            )}
          </section>
          <section className="mt-6 border-t pt-4 dark:border-slate-800">
            <h3 className="font-semibold">Reference Documents</h3>
            <form onSubmit={uploadDocument} className="mt-3 flex flex-wrap items-end gap-2">
              <label className="text-xs text-slate-500">
                PDF, JPEG, or PNG (max 10 MB)
                <input type="file" accept="application/pdf,image/jpeg,image/png" required onChange={(event) => setDocumentFile(event.target.files?.[0] || null)} className="mt-1 block max-w-full text-xs" />
              </label>
              <select value={documentCategory} onChange={(event) => setDocumentCategory(event.target.value)} className="rounded-lg border px-2 py-2 text-sm dark:border-slate-700 dark:bg-slate-800">
                <option value="purchase_order">Purchase order</option>
                <option value="quotation">Quotation</option>
                <option value="supporting">Supporting</option>
              </select>
              <button type="submit" disabled={!documentFile} className="rounded-lg border px-3 py-2 text-sm disabled:opacity-50 dark:border-slate-700">Upload</button>
            </form>
            {documents.length > 0 ? (
              <ul className="mt-3 divide-y text-sm dark:divide-slate-800">
                {documents.map((savedDocument) => {
                  const latestExtraction = documentExtractions.find(
                    (entry) => entry.document_id === savedDocument.id,
                  );
                  return (
                    <li key={savedDocument.id} className="py-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>{savedDocument.filename} <span className="text-xs capitalize text-slate-500">({savedDocument.category})</span></span>
                        <div className="flex gap-3">
                          <button
                            onClick={() => extractDocument(savedDocument)}
                            disabled={extractingDocumentId === savedDocument.id}
                            className="text-blue-600 disabled:opacity-50"
                          >
                            {extractingDocumentId === savedDocument.id ? "Extracting…" : "Extract fields"}
                          </button>
                          <button onClick={() => downloadDocument(savedDocument)} className="inline-flex items-center gap-1 text-blue-600"><Download size={14} /> Download</button>
                        </div>
                      </div>
                      {latestExtraction && (
                        <div className="mt-2 rounded-lg bg-slate-50 p-3 text-xs dark:bg-slate-800">
                          <p className="font-medium">
                            {latestExtraction.status === "no_text" ? "No fields recognized" : "Extracted candidates"}
                            {" · "}{latestExtraction.extraction_method}
                            {" · Rule score: "}
                            {latestExtraction.overall_confidence == null ? "n/a" : `${Math.round(latestExtraction.overall_confidence * 100)}%`}
                          </p>
                          <p className="mt-1 text-slate-500">{latestExtraction.confidence_note}</p>
                          {latestExtraction.fields.length > 0 && (
                            <ul className="mt-2 space-y-1">
                              {latestExtraction.fields.map((field, index) => {
                                const displayedValue = typeof field.value === "string"
                                  ? field.value
                                  : Object.entries(field.value).map(([key, value]) => `${key}: ${value}`).join(", ");
                                const fieldLabel = field.field_name.startsWith("ai_candidate:")
                                  ? `AI candidate · ${field.field_name.slice("ai_candidate:".length)}`
                                  : field.field_name;
                                const confidenceLabel = field.confidence_basis === "local_model_estimate"
                                  ? "local model estimate"
                                  : "rule score";
                                return (
                                  <li key={`${field.field_name}-${index}`}>
                                    <span className="font-medium">{fieldLabel}:</span> {displayedValue}
                                    <span className="text-slate-500"> · {confidenceLabel} {Math.round(field.confidence * 100)}%</span>
                                    <span className="text-slate-500"> · evidence: {field.evidence}</span>
                                  </li>
                                );
                              })}
                            </ul>
                          )}
                          {latestExtraction.missing_fields.length > 0 && (
                            <p className="mt-2 text-amber-700 dark:text-amber-300">
                              Not found: {latestExtraction.missing_fields.join(", ")}
                            </p>
                          )}
                          {latestExtraction.unsupported_fields.length > 0 && (
                            <p className="mt-1 text-slate-500">
                              Not extracted: {latestExtraction.unsupported_fields.join(", ")}. Confirm values against the source.
                            </p>
                          )}
                          {["purchase_order", "quotation"].includes(savedDocument.category)
                            && latestExtraction.fields.some((field) => field.field_name.startsWith("line_item_"))
                            && <button
                              type="button"
                              onClick={() => applyExtractedCandidates(savedDocument, latestExtraction)}
                              className="mt-2 font-medium text-indigo-600 hover:underline dark:text-indigo-400"
                            >
                              Load candidates into comparison
                            </button>}
                        </div>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : <p className="mt-3 text-xs text-slate-500">No reference documents uploaded.</p>}
            <form onSubmit={compareReference} className="mt-5 border-t pt-4 dark:border-slate-800">
              <h4 className="text-sm font-semibold">Compare invoice with reference values</h4>
              <p className="mt-1 text-xs text-slate-500">Use reviewed extraction candidates above or enter values manually. Confirm every value before comparing.</p>
              <div className="mt-3 grid gap-3 sm:grid-cols-2">
                <select aria-label="Reference document" value={referenceDocumentId} onChange={(event) => setReferenceDocumentId(event.target.value)} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800">
                  <option value="">No attached source document</option>
                  {documents.filter((entry) => ["purchase_order", "quotation"].includes(entry.category)).map((entry) => (
                    <option key={entry.id} value={entry.id}>{entry.filename}</option>
                  ))}
                </select>
                <input aria-label="Reference invoice number" placeholder="Reference invoice number" value={referenceValues.invoice_number} onChange={(event) => setReferenceValues((current) => ({ ...current, invoice_number: event.target.value }))} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                <input aria-label="Reference customer name" placeholder="Reference customer name" value={referenceValues.customer_name} onChange={(event) => setReferenceValues((current) => ({ ...current, customer_name: event.target.value }))} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                <input aria-label="Reference total GST" type="number" min="0" step="0.01" placeholder="Reference total GST" value={referenceValues.total_gst} onChange={(event) => setReferenceValues((current) => ({ ...current, total_gst: event.target.value }))} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                <input aria-label="Reference grand total" type="number" min="0" step="0.01" placeholder="Reference grand total" value={referenceValues.grand_total} onChange={(event) => setReferenceValues((current) => ({ ...current, grand_total: event.target.value }))} className="rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                <label className="text-xs text-slate-500">Amount tolerance (₹)
                  <input aria-label="Amount tolerance" type="number" min="0" step="0.01" value={amountTolerance} onChange={(event) => setAmountTolerance(event.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                </label>
                <label className="text-xs text-slate-500">Quantity tolerance
                  <input aria-label="Quantity tolerance" type="number" min="0" step="0.001" value={quantityTolerance} onChange={(event) => setQuantityTolerance(event.target.value)} className="mt-1 w-full rounded-lg border px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-800" />
                </label>
              </div>
              <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                <h5 className="text-sm font-medium">Reference line items</h5>
                <button type="button" onClick={() => setReferenceItems((current) => [...current, {
                  id: nextReferenceItemId.current++,
                  description: "",
                  hsn_sac: "",
                  quantity: "1",
                  unit_price: "",
                  discount_amount: "0.00",
                  gst_rate: "18",
                }])} className="text-sm text-blue-600">Add item</button>
              </div>
              <div className="mt-2 space-y-2">
                {referenceItems.map((item, index) => (
                  <div key={item.id} className="grid gap-2 rounded-lg border p-3 dark:border-slate-700 sm:grid-cols-3">
                    <input aria-label={`Reference item ${index + 1} description`} placeholder="Description" value={item.description} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, description: event.target.value } : row))} className="rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
                    <input aria-label={`Reference item ${index + 1} HSN/SAC`} placeholder="HSN/SAC (optional)" value={item.hsn_sac} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, hsn_sac: event.target.value } : row))} className="rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
                    <input aria-label={`Reference item ${index + 1} quantity`} type="number" min="0.001" step="0.001" placeholder="Quantity" value={item.quantity} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, quantity: event.target.value } : row))} className="rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
                    <input aria-label={`Reference item ${index + 1} unit price`} type="number" min="0" step="0.01" placeholder="Unit price" value={item.unit_price} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, unit_price: event.target.value } : row))} className="rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
                    <input aria-label={`Reference item ${index + 1} discount`} type="number" min="0" step="0.01" placeholder="Discount (0 if none)" value={item.discount_amount} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, discount_amount: event.target.value } : row))} className="rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800" />
                    <div className="flex gap-2">
                      <select aria-label={`Reference item ${index + 1} GST rate`} value={item.gst_rate} onChange={(event) => setReferenceItems((current) => current.map((row) => row.id === item.id ? { ...row, gst_rate: event.target.value } : row))} className="min-w-0 flex-1 rounded border px-2 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-800">
                        {[0, 5, 12, 18, 28].map((rate) => <option key={rate} value={rate}>{rate}% GST</option>)}
                      </select>
                      {referenceItems.length > 1 && <button type="button" onClick={() => setReferenceItems((current) => current.filter((row) => row.id !== item.id))} aria-label={`Remove reference item ${index + 1}`} className="px-2 text-red-600">Remove</button>}
                    </div>
                  </div>
                ))}
              </div>
              <button type="submit" className="mt-3 rounded-lg border px-3 py-2 text-sm dark:border-slate-700">Compare values</button>
            </form>
            {referenceRuns.length > 0 && (
              <div className="mt-5 border-t pt-4 dark:border-slate-800">
                <h4 className="text-sm font-semibold">Reconciliation evidence</h4>
                {referenceRuns.map((run) => (
                  <article key={run.id} className="mt-3 rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-800/60">
                    <p className="font-medium">{run.source_document_name} · {run.mismatch_count} mismatch(es)</p>
                    {run.item_matches?.map((match) => (
                      <p key={`${run.id}-${match.reference_item_number}`} className="mt-2 text-xs text-slate-600 dark:text-slate-300">
                        Reference item {match.reference_item_number}: "{match.reference_description}" {"->"} "{match.invoice_description}" · {match.match_method === "description_fuzzy"
                          ? `fuzzy match ${Math.round(Number(match.similarity_score) * 100)}% · human review required`
                          : match.match_method === "hsn_sac" ? "matched by HSN/SAC" : "matched by description"}
                      </p>
                    ))}
                    <p className="mt-1 text-xs text-slate-500">{run.fields_compared} fields checked · {run.created_at ? new Date(run.created_at).toLocaleString() : ""}</p>
                    {run.findings.map((finding) => (
                      <p key={finding.id} className="mt-2 border-t pt-2 dark:border-slate-700">
                        <span className="font-medium">{finding.field_name}</span>
                        <span className="ml-2 rounded bg-amber-100 px-2 py-0.5 text-xs text-amber-800">{finding.severity} · human review</span>
                        <span className="mt-1 block text-xs text-slate-600 dark:text-slate-300">
                          Reference: {finding.reference_value} · Invoice: {finding.invoice_value}
                          {finding.difference_amount !== null ? ` · Difference: ₹${finding.difference_amount}` : ""}
                          {finding.quantity_difference !== null ? ` · Quantity difference: ${finding.quantity_difference}` : ""}
                        </span>
                      </p>
                    ))}
                  </article>
                ))}
              </div>
            )}
          </section>
          <section className="mt-6 border-t pt-4 dark:border-slate-800">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h3 className="flex items-center gap-2 font-semibold"><Bot size={18} /> Agent Review</h3>
                <p className="mt-1 max-w-2xl text-xs text-slate-500">
                  The supervisor chooses registered specialists based on the current invoice and prior results. Financial values are never changed by agents.
                </p>
              </div>
              {agentRun && (
                <button type="button" onClick={reloadAgentRun} disabled={loadingAgentRun} className="rounded-lg border px-3 py-2 text-xs disabled:opacity-50 dark:border-slate-700">
                  {loadingAgentRun ? "Loading…" : "Reload saved run"}
                </button>
              )}
            </div>
            {documents.length > 0 && (
              <fieldset className="mt-4">
                <legend className="text-xs font-medium text-slate-600 dark:text-slate-300">Documents to extract (leave all unchecked to use all attached documents)</legend>
                <div className="mt-2 flex flex-wrap gap-3">
                  {documents.map((document) => (
                    <label key={document.id} className="inline-flex items-center gap-2 text-xs">
                      <input
                        type="checkbox"
                        checked={agentDocumentIds.includes(document.id)}
                        onChange={(event) => setAgentDocumentIds((current) => (
                          event.target.checked
                            ? [...current, document.id]
                            : current.filter((id) => id !== document.id)
                        ))}
                      />
                      {document.filename}
                    </label>
                  ))}
                </div>
              </fieldset>
            )}
            <label className="mt-4 flex items-start gap-2 text-xs">
              <input
                type="checkbox"
                checked={agentUseReference}
                onChange={(event) => {
                  setAgentUseReference(event.target.checked);
                  if (!event.target.checked) setAgentApproveReference(false);
                }}
              />
              <span>Include the reference values currently entered above in this agent review.</span>
            </label>
            {agentUseReference && (
              <label className="mt-2 flex items-start gap-2 rounded-lg border border-amber-300 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-700 dark:bg-amber-950/30 dark:text-amber-200">
                <input
                  type="checkbox"
                  checked={agentApproveReference}
                  onChange={(event) => setAgentApproveReference(event.target.checked)}
                />
                <span>
                  <strong>Explicitly approve reconciliation writes.</strong> The existing comparison can save reconciliation/findings, create discrepancies, and update invoice workflow status. It will not change invoice financial values.
                </span>
              </label>
            )}
            <button
              type="button"
              onClick={runAgentReview}
              disabled={runningAgentReview}
              className="mt-4 inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-3 py-2 text-sm font-semibold text-white disabled:opacity-60"
            >
              <Bot size={16} className={runningAgentReview ? "animate-pulse" : ""} />
              {runningAgentReview ? "Review running…" : "Run Agent Review"}
            </button>
            {agentRun && (
              <div className="mt-4 space-y-3 rounded-xl bg-slate-50 p-4 dark:bg-slate-800/60">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <p className="text-sm font-semibold">Run {agentRun.id}</p>
                    <p className="text-xs text-slate-500">
                      {agentRun.execution_mode.replaceAll("_", " ")} · {agentRun.step_count} step(s) · stop: {agentRun.stop_reason?.replaceAll("_", " ") || "in progress"}
                    </p>
                  </div>
                  <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${agentRun.status === "completed" ? "bg-green-100 text-green-800" : agentRun.status === "failed" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-800"}`}>
                    {agentRun.status.replaceAll("_", " ")}
                  </span>
                </div>
                {agentRun.final_report && (
                  <div className="rounded-lg border bg-white p-3 text-sm dark:border-slate-700 dark:bg-slate-900">
                    <p>{agentRun.final_report.summary}</p>
                    <p className="mt-2 text-xs text-slate-500">Human review required · Financial invoice data changed: no</p>
                    {agentRun.final_report.recommendations?.length > 0 && (
                      <ul className="mt-3 space-y-2">
                        {agentRun.final_report.recommendations.map((recommendation, index) => (
                          <li key={`${recommendation.code}-${index}`} className="rounded bg-indigo-50 p-2 text-xs dark:bg-indigo-500/10">
                            <strong>{recommendation.code.replaceAll("_", " ")}:</strong> {recommendation.summary}
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                )}
                <ol className="space-y-2">
                  {agentRun.steps.map((step) => (
                    <li key={`${step.index}-${step.specialist}`} className="rounded-lg border bg-white p-3 text-xs dark:border-slate-700 dark:bg-slate-900">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <strong>{step.index}. {step.specialist.replaceAll("_", " ")}</strong>
                        <span className="capitalize text-slate-500">{step.status.replaceAll("_", " ")} · {step.planning_mode.replaceAll("_", " ")}</span>
                      </div>
                      <p className="mt-1">{step.result.summary}</p>
                      {step.result.findings?.length > 0 && (
                        <ul className="mt-2 space-y-2">
                          {step.result.findings.map((finding, findingIndex) => (
                            <li key={`${finding.finding_type}-${findingIndex}`} className="border-l-2 border-amber-400 pl-2">
                              <strong>{finding.severity} · {finding.finding_type.replaceAll("_", " ")}</strong>
                              <p>{finding.summary}</p>
                              {finding.facts?.map((fact, factIndex) => <p key={factIndex} className="mt-1 text-slate-500">{fact}</p>)}
                              <p className="mt-1 text-slate-400">
                                Evidence: {finding.evidence?.map((reference) => `${reference.kind} ${reference.reference_id}${reference.field_name ? ` (${reference.field_name})` : ""}`).join(", ") || "none"}
                              </p>
                            </li>
                          ))}
                        </ul>
                      )}
                    </li>
                  ))}
                </ol>
                {agentRun.evidence_references?.length > 0 && (
                  <details className="text-xs">
                    <summary className="cursor-pointer font-medium">Evidence references ({agentRun.evidence_references.length})</summary>
                    <ul className="mt-2 max-h-40 space-y-1 overflow-auto text-slate-500">
                      {agentRun.evidence_references.map((reference, index) => (
                        <li key={`${reference.kind}-${reference.reference_id}-${index}`}>
                          {reference.kind} · {reference.reference_id}{reference.field_name ? ` · ${reference.field_name}` : ""}
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
              </div>
            )}
          </section>
          <div className="mt-6 flex flex-wrap gap-2 border-t pt-4 dark:border-slate-800">
            <button onClick={downloadPdf} disabled={downloadingPdf} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm disabled:opacity-60 dark:border-slate-700"><Download size={16} /> {downloadingPdf ? "Preparing PDF..." : "Download PDF"}</button>
            <button onClick={() => runAction(() => shareInvoice(selected.id), "")} className="inline-flex items-center gap-2 rounded-lg bg-blue-600 px-3 py-2 text-sm text-white"><Share2 size={16} /> Share bill</button>
            <button onClick={() => runAction(() => verifyInvoice(selected.id), "Invoice verified.")} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm dark:border-slate-700"><ShieldCheck size={16} /> Verify</button>
            <button onClick={() => runAction(() => reconcileInvoice(selected.id), "Reconciliation complete.")} className="inline-flex items-center gap-2 rounded-lg border px-3 py-2 text-sm dark:border-slate-700"><RefreshCw size={16} /> Reconcile</button>
            <span className="ml-auto inline-flex items-center gap-1 self-center text-xs text-slate-400"><Copy size={13} /> Sharing copies a public recipient link</span>
          </div>
        </section>
      </div>}
    </div>
  );
}

export default Invoices;
