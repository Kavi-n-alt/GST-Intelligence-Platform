const API_BASE_URL =
  import.meta.env.VITE_API_URL || "http://localhost:8000";

async function request(path, options = {}) {
  const { responseType, ...fetchOptions } = options;
  const token = localStorage.getItem("gst-access-token");
  const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
  const response = await fetch(`${API_BASE_URL}${path}`, {
    headers: {
      ...(!isFormData ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    },
    ...fetchOptions,
  });

  if (responseType === "blob" && response.ok) {
    return response.blob();
  }

  let data;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    if (response.status === 401 && token) {
      localStorage.removeItem("gst-access-token");
      localStorage.removeItem("gst-user");
      localStorage.removeItem("gst-user-role");
      window.dispatchEvent(new Event("gst-auth-expired"));
    }
    const detail =
      data && typeof data.detail === "string"
        ? data.detail
        : data?.detail
        ? JSON.stringify(data.detail)
        : `Request failed with status ${response.status}`;
    throw new Error(detail);
  }

  return data;
}

export function calculateInvoiceGst(payload, signal) {
  return request("/api/v1/invoices/calculate", {
    method: "POST",
    body: JSON.stringify(payload),
    signal,
  });
}

export function createInvoice(payload) {
  return request("/api/v1/invoices", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listInvoices() {
  return request("/api/v1/invoices", {
    method: "GET",
  });
}

export function claimCustomerInvoice(shareToken) {
  return request("/api/v1/customer/invoices/claim", {
    method: "POST",
    body: JSON.stringify({ share_token: shareToken }),
  });
}

export function listCustomerInvoices() {
  return request("/api/v1/customer/invoices");
}

export function getInvoiceById(invoiceId) {
  return request(`/api/v1/invoices/${invoiceId}`, {
    method: "GET",
  });
}

export function recordInvoicePayment(invoiceId, payload) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/payments`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function issueAdjustmentNote(payload) {
  return request("/api/v1/adjustment-notes", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function downloadAdjustmentNotePdf(noteId) {
  return request(`/api/v1/adjustment-notes/${encodeURIComponent(noteId)}/pdf`, {
    responseType: "blob",
  });
}

export function getInvoiceRevisions(invoiceId) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/revisions`);
}

export function reviseInvoice(invoiceId, payload) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function downloadInvoicePdf(invoiceId) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/pdf`, {
    method: "GET",
    responseType: "blob",
  });
}

export function listInvoiceDocuments(invoiceId) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/documents`);
}

export function listDocumentExtractions(invoiceId) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/extractions`);
}

export function extractInvoiceDocument(invoiceId, documentId) {
  return request(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/documents/${encodeURIComponent(documentId)}/extract`,
    { method: "POST" },
  );
}

export function uploadInvoiceDocument(invoiceId, file, category) {
  const form = new FormData();
  form.append("file", file);
  form.append("category", category);
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/documents`, {
    method: "POST",
    body: form,
  });
}

export function downloadInvoiceDocument(invoiceId, documentId) {
  return request(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/documents/${encodeURIComponent(documentId)}`,
    { responseType: "blob" },
  );
}

export function register(payload) {
  return request("/api/v1/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function login(payload) {
  return request("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getBusinesses() {
  return request("/api/v1/businesses");
}

export function getCustomers(businessId) {
  const query = businessId ? `?business_id=${encodeURIComponent(businessId)}` : "";
  return request(`/api/v1/customers${query}`);
}

export function createCustomer(payload) {
  return request("/api/v1/customers", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateCustomer(customerId, payload) {
  return request(`/api/v1/customers/${encodeURIComponent(customerId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteCustomer(customerId) {
  return request(`/api/v1/customers/${encodeURIComponent(customerId)}`, {
    method: "DELETE",
  });
}

export function listTemplates() {
  return request("/api/v1/templates");
}

export function createTemplate(payload) {
  return request("/api/v1/templates", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getTemplate(templateId) {
  return request(`/api/v1/templates/${encodeURIComponent(templateId)}`);
}

export function updateTemplate(templateId, payload) {
  return request(`/api/v1/templates/${encodeURIComponent(templateId)}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function deleteTemplate(templateId) {
  return request(`/api/v1/templates/${encodeURIComponent(templateId)}`, {
    method: "DELETE",
  });
}

export function saveBusiness(payload) {
  return request("/api/v1/businesses", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateBusiness(id, payload) {
  return request(`/api/v1/businesses/${id}`, {
    method: "PUT",
    body: JSON.stringify(payload),
  });
}

export function shareInvoice(invoiceId) {
  return request(`/api/v1/invoices/${invoiceId}/share`, { method: "POST" });
}

export function getSharedInvoice(token) {
  return request(`/api/v1/shared/${encodeURIComponent(token)}`);
}

export function verifyInvoice(invoiceId, discrepancy) {
  return request(`/api/v1/invoices/${invoiceId}/verify`, {
    method: "POST",
    body: discrepancy ? JSON.stringify(discrepancy) : undefined,
  });
}

export function verifySharedInvoice(shareToken) {
  return request(`/api/v1/shared/${encodeURIComponent(shareToken)}/verify`, {
    method: "POST",
  });
}

export function reportDiscrepancy(invoiceId, payload) {
  return request(`/api/v1/invoices/${invoiceId}/discrepancies`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reportSharedDiscrepancy(shareToken, payload) {
  return request(`/api/v1/shared/${encodeURIComponent(shareToken)}/discrepancies`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function reconcileInvoice(invoiceId) {
  return request(`/api/v1/invoices/${invoiceId}/reconcile`, { method: "POST" });
}

export function reconcileInvoiceReference(invoiceId, payload) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/reconcile-reference`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function listReferenceReconciliations(invoiceId) {
  return request(
    `/api/v1/invoices/${encodeURIComponent(invoiceId)}/reference-reconciliations`,
  );
}

export function listDiscrepancies() {
  return request("/api/v1/discrepancies");
}

export function listAuditEvents(invoiceId, limit = 50) {
  const params = new URLSearchParams({ limit: String(limit) });
  if (invoiceId) params.set("invoice_id", invoiceId);
  return request(`/api/v1/audit-events?${params.toString()}`);
}

export function startAgentRun(invoiceId, payload) {
  return request(`/api/v1/invoices/${encodeURIComponent(invoiceId)}/agent-runs`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function getAgentRun(runId) {
  return request(`/api/v1/agent-runs/${encodeURIComponent(runId)}`, {
    method: "GET",
  });
}

export function resolveDiscrepancy(discrepancyId, payload) {
  return request(`/api/v1/discrepancies/${discrepancyId}/resolve`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function respondToDiscrepancy(discrepancyId, comment) {
  return request(`/api/v1/discrepancies/${encodeURIComponent(discrepancyId)}/respond`, {
    method: "POST",
    body: JSON.stringify({ comment }),
  });
}