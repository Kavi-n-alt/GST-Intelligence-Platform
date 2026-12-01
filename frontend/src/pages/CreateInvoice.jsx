
import { useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  Save,
  Plus,
  Trash2,
  FileText,
  Eye,
  Calculator,
  LoaderCircle,
  AlertCircle,
  CheckCircle2,
} from "lucide-react";
import {
  calculateInvoiceGst,
  createInvoice,
  getBusinesses,
  getCustomers,
  getTemplate,
} from "../services/api";
import { useSearchParams } from "react-router-dom";

const INDIAN_STATES = [
  "Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar",
  "Chhattisgarh", "Goa", "Gujarat", "Haryana", "Himachal Pradesh",
  "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh",
  "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
  "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu",
  "Telangana", "Tripura", "Uttar Pradesh", "Uttarakhand",
  "West Bengal", "Andaman and Nicobar Islands", "Chandigarh",
  "Dadra and Nagar Haveli and Daman and Diu", "Delhi",
  "Jammu and Kashmir", "Ladakh", "Lakshadweep", "Puducherry",
];

const formatMoney = (value) =>
  new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  }).format(Number(value || 0));

function InvoicePreview({ invoice, calculation }) {
  const summary = calculation?.summary;
  const calculatedItems = calculation?.items || [];

  return (
    <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-700 dark:bg-slate-900">
      <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-700">
        <div>
          <h2 className="font-semibold text-slate-900 dark:text-slate-100">
            Live Invoice Preview
          </h2>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Tax amounts are returned by the backend calculator
          </p>
        </div>
        <Eye className="text-blue-600" size={21} />
      </div>

      <div className="overflow-x-auto bg-slate-100 p-3 dark:bg-slate-950 sm:p-5">
        <div className="mx-auto min-h-[700px] w-full max-w-[650px] bg-white p-6 text-slate-800 shadow-md sm:p-10">
          <div className="flex flex-wrap items-start justify-between gap-4 border-b-2 border-blue-600 pb-5">
            <div>
              <h2 className="text-xl font-bold text-blue-700">
                {invoice.sellerName || "Your Business Name"}
              </h2>
              <p className="mt-2 max-w-xs whitespace-pre-line text-xs text-slate-500">
                {invoice.sellerAddress || "Your business address"}
              </p>
              <p className="mt-2 text-xs text-slate-600">
                GSTIN: {invoice.sellerGSTIN || "Not provided"}
              </p>
            </div>

            <div className="text-right">
              <h1 className="text-2xl font-bold tracking-wide">INVOICE</h1>
              <p className="mt-2 text-xs text-slate-500">
                Invoice No: {invoice.invoiceNumber || "—"}
              </p>
              <p className="mt-1 text-xs text-slate-500">
                Date: {invoice.invoiceDate || "—"}
              </p>
            </div>
          </div>

          <div className="mt-7">
            <p className="text-xs font-bold uppercase tracking-wider text-slate-400">
              Bill To
            </p>
            <h3 className="mt-2 font-semibold">
              {invoice.customerName || "Customer Name"}
            </h3>
            <p className="mt-1 whitespace-pre-line text-xs text-slate-500">
              {invoice.customerAddress || "Customer billing address"}
            </p>
            <p className="mt-2 text-xs text-slate-600">
              GSTIN: {invoice.customerGSTIN || "Not provided"}
            </p>
          </div>

          <div className="mt-8 overflow-x-auto">
            <table className="w-full min-w-[480px] text-left text-xs">
              <thead className="bg-slate-100 text-slate-600">
                <tr>
                  <th className="p-2">Description</th>
                  <th className="p-2 text-right">Qty</th>
                  <th className="p-2 text-right">Price</th>
                  <th className="p-2 text-right">GST</th>
                  <th className="p-2 text-right">Taxable Value</th>
                </tr>
              </thead>

              <tbody className="divide-y divide-slate-100">
                {invoice.items.map((item, index) => {
                  const result = calculatedItems[index];

                  return (
                    <tr key={item.id}>
                      <td className="p-2">
                        {item.description || "Item description"}
                      </td>
                      <td className="p-2 text-right">{item.quantity || 0}</td>
                      <td className="p-2 text-right">
                        {formatMoney(item.price)}
                      </td>
                      <td className="p-2 text-right">{item.gstRate}%</td>
                      <td className="p-2 text-right font-medium">
                        {result
                          ? formatMoney(result.taxable_value)
                          : "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="ml-auto mt-8 max-w-xs space-y-3 text-sm">
            {summary ? (
              <>
                <div className="flex justify-between text-slate-500">
                  <span>Taxable Amount</span>
                  <span>{formatMoney(summary.taxable_total)}</span>
                </div>

                {calculation.tax_mode === "intra" ? (
                  <>
                    <div className="flex justify-between text-slate-500">
                      <span>CGST</span>
                      <span>{formatMoney(summary.cgst_total)}</span>
                    </div>
                    <div className="flex justify-between text-slate-500">
                      <span>SGST</span>
                      <span>{formatMoney(summary.sgst_total)}</span>
                    </div>
                  </>
                ) : (
                  <div className="flex justify-between text-slate-500">
                    <span>IGST</span>
                    <span>{formatMoney(summary.igst_total)}</span>
                  </div>
                )}

                <div className="flex justify-between text-slate-500">
                  <span>Total GST</span>
                  <span>{formatMoney(summary.total_gst)}</span>
                </div>

                <div className="flex justify-between border-t-2 border-blue-600 pt-3 text-base font-bold">
                  <span>Grand Total</span>
                  <span>{formatMoney(summary.grand_total)}</span>
                </div>
              </>
            ) : (
              <p className="text-right text-xs text-slate-400">
                Complete valid item details to calculate the invoice.
              </p>
            )}
          </div>

          <div className="mt-16 border-t border-slate-200 pt-4 text-center text-[10px] text-slate-400">
            Preview only · Final invoice subject to GST validation
          </div>
        </div>
      </div>
    </section>
  );
}

function CreateInvoice() {
  const [searchParams] = useSearchParams();
  const template = searchParams.get("template");
  const savedTemplateId = searchParams.get("savedTemplate");
  const templatePreset = {
    standard: { description: "Taxable goods or services", gstRate: 18 },
    reduced: { description: "Reduced-rate goods or services", gstRate: 5 },
    zero: { description: "Zero-rated goods or services", gstRate: 0 },
  }[template] || { description: "", gstRate: 18 };
  const [invoice, setInvoice] = useState({
    invoiceNumber: "INV-2026-001",
    invoiceDate: new Date().toISOString().slice(0, 10),
    sellerState: "Tamil Nadu",
    placeOfSupplyState: "Tamil Nadu",
    taxMode: "auto",
    overrideReason: "",
    sellerName: "",
    sellerGSTIN: "",
    sellerAddress: "",
    customerName: "",
    customerEmail: "",
    customerGSTIN: "",
    customerAddress: "",
    items: [
      {
        id: 1,
        description: templatePreset.description,
        hsnSac: "",
        quantity: "1",
        price: "0",
        discountAmount: "0",
        gstRate: templatePreset.gstRate,
      },
    ],
  });

  const [calculation, setCalculation] = useState(null);
  const [calculationStatus, setCalculationStatus] = useState("idle");
  const [calculationError, setCalculationError] = useState("");
  const [saveStatus, setSaveStatus] = useState("idle");
  const [saveError, setSaveError] = useState("");
  const [savedInvoiceId, setSavedInvoiceId] = useState("");
  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState("");

  const updateField = (field, value) => {
    setInvoice((current) => ({
      ...current,
      [field]: value,
    }));
  };

  useEffect(() => {
    if (!localStorage.getItem("gst-access-token")) return;
    let active = true;
    const loadProfile = async () => {
      try {
        const businesses = await getBusinesses();
        if (!active || businesses.length === 0) return;
        const business = businesses[0];
        setInvoice((current) => ({
          ...current,
          sellerName: current.sellerName || business.business_name,
          sellerGSTIN: current.sellerGSTIN || business.gstin || "",
          sellerState: business.state || current.sellerState,
          sellerAddress: current.sellerAddress || business.address || "",
        }));
        const savedCustomers = await getCustomers(business.id);
        if (active) setCustomers(savedCustomers);
      } catch (error) {
        if (active) setSaveError(`Could not load your business profile: ${error.message}`);
      }
    };
    loadProfile();
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (!savedTemplateId) return;
    let active = true;
    getTemplate(savedTemplateId)
      .then((savedTemplate) => {
        if (!active) return;
        setInvoice((current) => ({
          ...current,
          sellerState: savedTemplate.seller_state || current.sellerState,
          placeOfSupplyState: savedTemplate.place_of_supply_state || current.placeOfSupplyState,
          items: savedTemplate.items.map((item, index) => ({
            id: index + 1,
            description: item.description,
            hsnSac: item.hsn_sac || "",
            quantity: String(item.quantity),
            price: String(item.unit_price),
            discountAmount: String(item.discount_amount || "0"),
            gstRate: Number(item.gst_rate),
          })),
        }));
      })
      .catch((error) => {
        if (active) setSaveError(`Could not load invoice template: ${error.message}`);
      });
    return () => {
      active = false;
    };
  }, [savedTemplateId]);

  const updateItem = (id, field, value) => {
    setInvoice((current) => ({
      ...current,
      items: current.items.map((item) =>
        item.id === id ? { ...item, [field]: value } : item
      ),
    }));
  };

  const addItem = () => {
    setInvoice((current) => ({
      ...current,
      items: [
        ...current.items,
        {
          id: Date.now(),
          description: "",
          hsnSac: "",
          quantity: "1",
          price: "0",
          discountAmount: "0",
          gstRate: 18,
        },
      ],
    }));
  };

  const removeItem = (id) => {
    setInvoice((current) => ({
      ...current,
      items:
        current.items.length > 1
          ? current.items.filter((item) => item.id !== id)
          : current.items,
    }));
  };

  const isIntraState =
    invoice.sellerState === invoice.placeOfSupplyState;

  const effectiveTaxMode =
    invoice.taxMode === "auto"
      ? isIntraState
        ? "intra"
        : "inter"
      : invoice.taxMode;

  const requestPayload = useMemo(() => ({
    seller_state: invoice.sellerState,
    place_of_supply_state: invoice.placeOfSupplyState,
    tax_mode: effectiveTaxMode,
    items: invoice.items.map((item) => ({
      description: item.description.trim(),
      hsn_sac: item.hsnSac.trim() || null,
      quantity: String(item.quantity),
      unit_price: String(item.price),
      discount_amount: String(item.discountAmount || "0"),
      gst_rate: String(item.gstRate),
    })),
  }), [
    invoice.sellerState,
    invoice.placeOfSupplyState,
    invoice.items,
    effectiveTaxMode,
  ]);

  const inputClass =
    "mt-2 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";

  const labelClass =
    "text-sm font-medium text-slate-700 dark:text-slate-300";

  // Validate input before sending it to the backend.
  const itemsAreValid = invoice.items.every((item) => {
    const quantity = Number(item.quantity);
    const price = Number(item.price);

    return (
      item.description.trim().length > 0 &&
      item.description.trim().length <= 250 &&
      item.quantity !== "" &&
      item.price !== "" &&
      Number.isFinite(quantity) &&
      quantity > 0 &&
      Number.isFinite(price) &&
      price >= 0
    );
  });

  // Ask FastAPI to calculate whenever valid invoice items or tax settings change.
  useEffect(() => {
    if (!itemsAreValid) return;

    const controller = new AbortController();

    const timer = setTimeout(async () => {
      setCalculationStatus("loading");
      setCalculationError("");

      try {
        const data = await calculateInvoiceGst(requestPayload, controller.signal);
        setCalculation(data);
        setCalculationStatus("success");
      } catch (error) {
        if (error.name === "AbortError") return;

        setCalculation(null);
        setCalculationStatus("error");
        setCalculationError(
          error.message === "Failed to fetch"
            ? "Cannot connect to the backend. Make sure FastAPI is running at localhost:8000."
            : error.message
        );
      }
    }, 400);

    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [requestPayload, itemsAreValid]);

  const visibleCalculation = itemsAreValid ? calculation : null;
  const visibleCalculationStatus = itemsAreValid ? calculationStatus : "idle";

  const handleSave = async () => {
    setSaveError("");
    setSavedInvoiceId("");
    if (!invoice.invoiceNumber.trim() || !invoice.sellerName.trim() || !invoice.customerName.trim()) {
      setSaveError("Invoice number, seller name, and customer name are required.");
      return;
    }
    setSaveStatus("loading");
    try {
      const saved = await createInvoice({
        ...requestPayload,
        invoice_number: invoice.invoiceNumber.trim(),
        invoice_date: invoice.invoiceDate,
        seller_name: invoice.sellerName.trim(),
        seller_gstin: invoice.sellerGSTIN.trim() || null,
        seller_address: invoice.sellerAddress.trim() || null,
        customer_name: invoice.customerName.trim(),
        customer_id: selectedCustomerId || null,
        customer_email: invoice.customerEmail.trim() || null,
        customer_gstin: invoice.customerGSTIN.trim() || null,
        customer_address: invoice.customerAddress.trim() || null,
        override_reason: invoice.overrideReason.trim() || null,
      });
      setSavedInvoiceId(saved.id);
      setSaveStatus("success");
    } catch (error) {
      setSaveStatus("error");
      setSaveError(error.message);
    }
  };

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-5 sm:p-8">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-sm text-slate-400">
            <FileText size={16} />
            Invoices / Create Invoice
          </div>

          <h1 className="mt-2 text-2xl font-bold text-slate-900 dark:text-slate-100">
            Create New Invoice
          </h1>

          <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
            Enter your business, customer and invoice details.
          </p>
        </div>

        <button
          onClick={() => window.history.back()}
          className="flex items-center gap-2 rounded-lg border border-slate-200 px-4 py-2.5 text-sm dark:border-slate-700 dark:text-slate-300"
        >
          <ArrowLeft size={16} />
          Back
        </button>
      </div>

      {/* Invoice Information */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
        <h2 className="font-semibold text-slate-900 dark:text-slate-100">
          Invoice Information
        </h2>

        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <label className={labelClass}>
            Invoice Number
            <input
              className={inputClass}
              value={invoice.invoiceNumber}
              onChange={(e) =>
                updateField("invoiceNumber", e.target.value)
              }
            />
          </label>

          <label className={labelClass}>
            Invoice Date
            <input
              type="date"
              className={inputClass}
              value={invoice.invoiceDate}
              onChange={(e) =>
                updateField("invoiceDate", e.target.value)
              }
            />
          </label>
        </div>
      </section>

      {/* Seller and Customer */}
      <section className="grid gap-5 lg:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
          <h2 className="font-semibold text-slate-900 dark:text-slate-100">
            Seller Details
          </h2>

          <div className="mt-5 space-y-4">
            <label className={labelClass}>
              Business Name
              <input
                className={inputClass}
                placeholder="Your business name"
                value={invoice.sellerName}
                onChange={(e) =>
                  updateField("sellerName", e.target.value)
                }
              />
            </label>

            <label className={labelClass}>
              GSTIN
              <input
                className={inputClass}
                placeholder="Enter GSTIN"
                value={invoice.sellerGSTIN}
                onChange={(e) =>
                  updateField("sellerGSTIN", e.target.value)
                }
              />
            </label>

            <label className={labelClass}>
              Business Address
              <textarea
                className={inputClass}
                rows="3"
                placeholder="Enter business address"
                value={invoice.sellerAddress}
                onChange={(e) =>
                  updateField("sellerAddress", e.target.value)
                }
              />
            </label>
          </div>
        </div>

        <div className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
          <h2 className="font-semibold text-slate-900 dark:text-slate-100">
            Customer Details
          </h2>

          <div className="mt-5 space-y-4">
            {customers.length > 0 && (
              <label className={labelClass}>
                Saved Customer
                <select
                  className={inputClass}
                  value={selectedCustomerId}
                  onChange={(event) => {
                    const customerId = event.target.value;
                    setSelectedCustomerId(customerId);
                    const customer = customers.find((entry) => entry.id === customerId);
                    if (customer) {
                      setInvoice((current) => ({
                        ...current,
                        customerName: customer.customer_name,
                        customerEmail: customer.email || "",
                        customerGSTIN: customer.gstin || "",
                        customerAddress: customer.billing_address || customer.shipping_address || "",
                        placeOfSupplyState: customer.state || current.placeOfSupplyState,
                      }));
                    }
                  }}
                >
                  <option value="">Enter customer manually</option>
                  {customers.map((customer) => (
                    <option key={customer.id} value={customer.id}>
                      {customer.customer_name}{customer.email ? ` (${customer.email})` : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}

            <label className={labelClass}>
              Customer Name
              <input
                className={inputClass}
                placeholder="Customer or business name"
                value={invoice.customerName}
                onChange={(e) =>
                  updateField("customerName", e.target.value)
                }
              />
            </label>

            <label className={labelClass}>
              Customer Email
              <input
                type="email"
                className={inputClass}
                placeholder="customer@example.com"
                value={invoice.customerEmail}
                onChange={(e) => updateField("customerEmail", e.target.value)}
              />
            </label>

            <label className={labelClass}>
              Customer GSTIN (if applicable)
              <input
                className={inputClass}
                placeholder="Enter customer GSTIN"
                value={invoice.customerGSTIN}
                onChange={(e) =>
                  updateField("customerGSTIN", e.target.value)
                }
              />
            </label>

            <label className={labelClass}>
              Billing Address
              <textarea
                className={inputClass}
                rows="3"
                placeholder="Enter customer address"
                value={invoice.customerAddress}
                onChange={(e) =>
                  updateField("customerAddress", e.target.value)
                }
              />
            </label>
          </div>
        </div>
      </section>

      {/* GST Configuration */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
        <h2 className="font-semibold text-slate-900 dark:text-slate-100">
          GST Configuration
        </h2>

        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Select the seller's state and the applicable place of supply.
        </p>

        <div className="mt-5 grid gap-5 sm:grid-cols-2">
          <label className={labelClass}>
            Seller State
            <select
              className={inputClass}
              value={invoice.sellerState}
              onChange={(e) =>
                updateField("sellerState", e.target.value)
              }
            >
              {INDIAN_STATES.map((state) => (
                <option key={state} value={state}>{state}</option>
              ))}
            </select>
          </label>

          <label className={labelClass}>
            Place of Supply State
            <select
              className={inputClass}
              value={invoice.placeOfSupplyState}
              onChange={(e) =>
                updateField("placeOfSupplyState", e.target.value)
              }
            >
              {INDIAN_STATES.map((state) => (
                <option key={state} value={state}>{state}</option>
              ))}
            </select>
          </label>

          <label className={labelClass}>
            Tax Determination
            <select
              className={inputClass}
              value={invoice.taxMode}
              onChange={(e) => {
                updateField("taxMode", e.target.value);
                updateField("overrideReason", "");
              }}
            >
              <option value="auto">Automatic determination</option>
              <option value="intra">Manual: CGST + SGST</option>
              <option value="inter">Manual: IGST</option>
            </select>
          </label>

          <div className="rounded-xl bg-blue-50 p-4 dark:bg-blue-500/10">
            <p className="text-xs font-medium text-blue-700 dark:text-blue-300">
              Selected calculation type
            </p>
            <p className="mt-2 font-semibold text-blue-800 dark:text-blue-200">
              {effectiveTaxMode === "intra" ? "CGST + SGST" : "IGST"}
            </p>
          </div>
        </div>

        {invoice.taxMode !== "auto" && (
          <label className={`${labelClass} mt-5 block`}>
            Reason for manual override
            <textarea
              className={inputClass}
              rows="2"
              placeholder="Explain why the automatic determination needs to be overridden."
              value={invoice.overrideReason}
              onChange={(e) =>
                updateField("overrideReason", e.target.value)
              }
            />
          </label>
        )}

        <p className="mt-3 text-xs text-slate-400">
          State comparison is a simplified prototype rule. Actual place of
          supply must be determined using the applicable GST provisions.
          The backend currently rejects a tax mode that conflicts with the
          supplied states.
        </p>
      </section>

      {/* Products and Services */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold text-slate-900 dark:text-slate-100">
              Products & Services
            </h2>
            <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
              Add the items you are billing your customer for.
            </p>
          </div>

          <button
            onClick={addItem}
            className="flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700"
          >
            <Plus size={16} />
            Add Item
          </button>
        </div>

        <div className="mt-5 space-y-4">
          {invoice.items.map((item, index) => (
            <div
              key={item.id}
              className="grid gap-3 rounded-xl border border-slate-200 p-4 dark:border-slate-700 sm:grid-cols-2 lg:grid-cols-8"
            >
              <label className={`${labelClass} lg:col-span-2`}>
                Description
                <input
                  className={inputClass}
                  placeholder="Product or service"
                  value={item.description}
                  onChange={(e) =>
                    updateItem(item.id, "description", e.target.value)
                  }
                />
              </label>

              <label className={labelClass}>
                HSN/SAC
                <input
                  className={inputClass}
                  placeholder="Optional"
                  value={item.hsnSac}
                  onChange={(e) =>
                    updateItem(item.id, "hsnSac", e.target.value)
                  }
                />
              </label>

              <label className={labelClass}>
                Quantity
                <input
                  type="number"
                  min="0.001"
                  step="any"
                  className={inputClass}
                  value={item.quantity}
                  onChange={(e) =>
                    updateItem(item.id, "quantity", e.target.value)
                  }
                />
              </label>

              <label className={labelClass}>
                Discount (₹)
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className={inputClass}
                  value={item.discountAmount}
                  onChange={(e) =>
                    updateItem(item.id, "discountAmount", e.target.value)
                  }
                />
              </label>

              <label className={labelClass}>
                Unit Price (₹)
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  className={inputClass}
                  value={item.price}
                  onChange={(e) =>
                    updateItem(item.id, "price", e.target.value)
                  }
                />
              </label>

              <div className="flex items-end gap-2">
                <label className={`${labelClass} flex-1`}>
                  GST Rate
                  <select
                    className={inputClass}
                    value={item.gstRate}
                    onChange={(e) =>
                      updateItem(
                        item.id,
                        "gstRate",
                        Number(e.target.value)
                      )
                    }
                  >
                    {[0, 5, 12, 18, 28].map((rate) => (
                      <option key={rate} value={rate}>
                        {rate}%
                      </option>
                    ))}
                  </select>
                </label>

                <button
                  onClick={() => removeItem(item.id)}
                  disabled={invoice.items.length === 1}
                  className="mb-0.5 rounded-lg p-3 text-red-500 hover:bg-red-50 disabled:cursor-not-allowed disabled:opacity-30 dark:hover:bg-red-500/10"
                  aria-label={`Remove item ${index + 1}`}
                >
                  <Trash2 size={18} />
                </button>
              </div>
            </div>
          ))}
        </div>
      </section>

      {/* Backend Calculation Status */}
      <section className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Calculator size={19} className="text-blue-600" />
          <h2 className="font-semibold text-slate-900 dark:text-slate-100">
            Backend GST Calculation
          </h2>
        </div>

        <div className="mt-4">
          {visibleCalculationStatus === "loading" && (
            <div className="flex items-center gap-2 text-sm text-blue-600">
              <LoaderCircle size={17} className="animate-spin" />
              Calculating invoice using FastAPI...
            </div>
          )}

          {visibleCalculationStatus === "success" && (
            <div className="flex items-center gap-2 text-sm text-green-600">
              <CheckCircle2 size={17} />
              Calculation received successfully from backend.
            </div>
          )}

          {visibleCalculationStatus === "error" && (
            <div className="flex items-start gap-2 text-sm text-red-600">
              <AlertCircle size={17} className="mt-0.5 shrink-0" />
              <span>{calculationError}</span>
            </div>
          )}

          {visibleCalculationStatus === "idle" && (
            <p className="text-sm text-slate-500 dark:text-slate-400">
              Enter a description, valid quantity, and price for each item
              to calculate the invoice.
            </p>
          )}
        </div>
      </section>

      {/* Invoice Summary */}
      <section className="ml-auto max-w-md rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900">
        <h2 className="font-semibold text-slate-900 dark:text-slate-100">
          Invoice Summary
        </h2>

        {visibleCalculation?.summary ? (
          <div className="mt-5 space-y-3 text-sm">
            <div className="flex justify-between text-slate-500 dark:text-slate-400">
              <span>Taxable Amount</span>
              <span>{formatMoney(visibleCalculation.summary.taxable_total)}</span>
            </div>

            {visibleCalculation.tax_mode === "intra" ? (
              <>
                <div className="flex justify-between text-slate-500 dark:text-slate-400">
                  <span>CGST</span>
                  <span>{formatMoney(visibleCalculation.summary.cgst_total)}</span>
                </div>
                <div className="flex justify-between text-slate-500 dark:text-slate-400">
                  <span>SGST</span>
                  <span>{formatMoney(visibleCalculation.summary.sgst_total)}</span>
                </div>
              </>
            ) : (
              <div className="flex justify-between text-slate-500 dark:text-slate-400">
                <span>IGST</span>
                <span>{formatMoney(visibleCalculation.summary.igst_total)}</span>
              </div>
            )}

            <div className="flex justify-between text-slate-500 dark:text-slate-400">
              <span>Total GST</span>
              <span>{formatMoney(visibleCalculation.summary.total_gst)}</span>
            </div>

            <div className="border-t border-slate-200 pt-4 dark:border-slate-700">
              <div className="flex justify-between text-base font-bold text-slate-900 dark:text-slate-100">
                <span>Grand Total</span>
                <span>{formatMoney(visibleCalculation.summary.grand_total)}</span>
              </div>
            </div>
          </div>
        ) : (
          <p className="mt-4 text-sm text-slate-500 dark:text-slate-400">
            The summary will appear after the backend calculation succeeds.
          </p>
        )}

        <button
          type="button"
          onClick={handleSave}
          disabled={!itemsAreValid || saveStatus === "loading" || calculationStatus !== "success"}
          className="mt-6 flex w-full items-center justify-center gap-2 rounded-lg bg-blue-600 px-4 py-3 text-sm font-semibold text-white disabled:cursor-not-allowed disabled:opacity-60"
        >
          {saveStatus === "loading" ? (
            <LoaderCircle size={17} className="animate-spin" />
          ) : (
            <Save size={17} />
          )}
          {saveStatus === "loading" ? "Saving Invoice..." : "Save Invoice"}
        </button>

        {saveStatus === "success" && (
          <p role="status" className="mt-3 text-center text-sm text-green-700">
            Invoice saved successfully (ID: {savedInvoiceId}).
          </p>
        )}
        {saveError && (
          <p role="alert" className="mt-3 text-center text-sm text-red-600">
            {saveError}
          </p>
        )}
      </section>

      {/* Live Invoice Preview */}
      <InvoicePreview
        invoice={invoice}
        calculation={visibleCalculation}
      />
    </div>
  );
}

export default CreateInvoice;
