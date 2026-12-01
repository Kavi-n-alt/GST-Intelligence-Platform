import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ContactRound, Pencil, Plus, Trash2 } from "lucide-react";
import {
  createCustomer,
  deleteCustomer,
  getBusinesses,
  getCustomers,
  updateCustomer,
} from "../services/api";

const emptyForm = {
  business_id: "",
  customer_name: "",
  gstin: "",
  email: "",
  phone: "",
  billing_address: "",
  shipping_address: "",
  state: "",
};

function Customers() {
  const [businesses, setBusinesses] = useState([]);
  const [customers, setCustomers] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [editingId, setEditingId] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    const initialize = async () => {
      try {
        const profiles = await getBusinesses();
        if (!active) return;
        setBusinesses(profiles);
        if (profiles.length === 0) {
          setCustomers([]);
          return;
        }
        const businessId = profiles[0].id;
        setForm((current) => ({ ...current, business_id: businessId }));
        const savedCustomers = await getCustomers(businessId);
        if (active) setCustomers(savedCustomers);
      } catch (loadError) {
        if (active) setError(loadError.message);
      } finally {
        if (active) setLoading(false);
      }
    };
    initialize();
    return () => {
      active = false;
    };
  }, []);

  const changeBusiness = async (businessId) => {
    setForm((current) => ({ ...current, business_id: businessId }));
    setError("");
    try {
      setCustomers(await getCustomers(businessId));
    } catch (loadError) {
      setError(loadError.message);
    }
  };

  const resetForm = () => {
    setEditingId("");
    setForm((current) => ({ ...emptyForm, business_id: current.business_id }));
  };

  const submitCustomer = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    const payload = {
      ...form,
      gstin: form.gstin.trim() || null,
      email: form.email.trim() || null,
      phone: form.phone.trim() || null,
      billing_address: form.billing_address.trim() || null,
      shipping_address: form.shipping_address.trim() || null,
      state: form.state.trim() || null,
    };
    try {
      if (editingId) {
        await updateCustomer(editingId, payload);
      } else {
        await createCustomer(payload);
      }
      setCustomers(await getCustomers(form.business_id));
      resetForm();
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setSaving(false);
    }
  };

  const editCustomer = (customer) => {
    setEditingId(customer.id);
    setForm({
      business_id: customer.business_id,
      customer_name: customer.customer_name,
      gstin: customer.gstin || "",
      email: customer.email || "",
      phone: customer.phone || "",
      billing_address: customer.billing_address || "",
      shipping_address: customer.shipping_address || "",
      state: customer.state || "",
    });
  };

  const removeCustomer = async (customerId) => {
    if (!window.confirm("Remove this saved customer? Existing invoice details will remain unchanged.")) return;
    setError("");
    try {
      await deleteCustomer(customerId);
      setCustomers(await getCustomers(form.business_id));
      if (editingId === customerId) resetForm();
    } catch (deleteError) {
      setError(deleteError.message);
    }
  };

  const inputClass =
    "mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2.5 text-sm text-slate-800 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100";
  const labelClass = "text-sm font-medium text-slate-700 dark:text-slate-300";

  return (
    <div className="mx-auto max-w-7xl space-y-6 p-5 sm:p-8">
      <header>
        <div className="flex items-center gap-2 text-sm text-slate-400">
          <ContactRound size={16} />
          Workspace / Customers
        </div>
        <h1 className="mt-2 text-2xl font-bold text-slate-900 dark:text-slate-100">
          Customers
        </h1>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Save customer details once and reuse them when creating invoices.
        </p>
      </header>

      {error && (
        <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-500/10 dark:text-red-300">
          {error}
        </p>
      )}

      {businesses.length === 0 && !loading ? (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
          <p className="text-sm text-slate-600 dark:text-slate-300">
            Add a business profile before managing its customers.
          </p>
          <Link className="mt-4 inline-flex rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white" to="/settings">
            Go to Settings
          </Link>
        </section>
      ) : (
        <>
          <form onSubmit={submitCustomer} className="rounded-2xl border border-slate-200 bg-white p-5 dark:border-slate-700 dark:bg-slate-900 sm:p-6">
            <div className="flex items-center justify-between gap-3">
              <h2 className="font-semibold text-slate-900 dark:text-slate-100">
                {editingId ? "Edit Customer" : "Add Customer"}
              </h2>
              {editingId && (
                <button type="button" onClick={resetForm} className="text-sm text-slate-500 hover:text-slate-900 dark:hover:text-slate-100">
                  Cancel
                </button>
              )}
            </div>
            <div className="mt-5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              <label className={labelClass}>
                Business
                <select
                  className={inputClass}
                  value={form.business_id}
                  onChange={(event) => changeBusiness(event.target.value)}
                  required
                >
                  {businesses.map((business) => (
                    <option key={business.id} value={business.id}>{business.business_name}</option>
                  ))}
                </select>
              </label>
              <label className={labelClass}>
                Customer name
                <input className={inputClass} value={form.customer_name} onChange={(event) => setForm({ ...form, customer_name: event.target.value })} required maxLength={200} />
              </label>
              <label className={labelClass}>
                GSTIN
                <input className={inputClass} value={form.gstin} onChange={(event) => setForm({ ...form, gstin: event.target.value.toUpperCase() })} maxLength={15} />
              </label>
              <label className={labelClass}>
                Email
                <input type="email" className={inputClass} value={form.email} onChange={(event) => setForm({ ...form, email: event.target.value })} />
              </label>
              <label className={labelClass}>
                Phone
                <input type="tel" className={inputClass} value={form.phone} onChange={(event) => setForm({ ...form, phone: event.target.value })} />
              </label>
              <label className={labelClass}>
                State
                <input className={inputClass} value={form.state} onChange={(event) => setForm({ ...form, state: event.target.value })} maxLength={100} />
              </label>
              <label className={`${labelClass} sm:col-span-2`}>
                Billing address
                <textarea className={inputClass} rows={2} value={form.billing_address} onChange={(event) => setForm({ ...form, billing_address: event.target.value })} />
              </label>
              <label className={labelClass}>
                Shipping address
                <textarea className={inputClass} rows={2} value={form.shipping_address} onChange={(event) => setForm({ ...form, shipping_address: event.target.value })} />
              </label>
            </div>
            <button type="submit" disabled={saving} className="mt-5 inline-flex items-center gap-2 rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-60">
              <Plus size={16} />
              {saving ? "Saving..." : editingId ? "Save Changes" : "Add Customer"}
            </button>
          </form>

          <section className="overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-700 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 p-5 dark:border-slate-800">
              <h2 className="font-semibold text-slate-900 dark:text-slate-100">Saved Customers</h2>
              {businesses.length > 1 && (
                <select className={inputClass + " mt-0 w-auto"} value={form.business_id} onChange={(event) => changeBusiness(event.target.value)}>
                  {businesses.map((business) => <option key={business.id} value={business.id}>{business.business_name}</option>)}
                </select>
              )}
            </div>
            {loading ? (
              <p className="p-6 text-sm text-slate-500">Loading customers...</p>
            ) : customers.length === 0 ? (
              <p className="p-6 text-sm text-slate-500 dark:text-slate-400">No customers saved for this business yet.</p>
            ) : (
              <ul className="divide-y divide-slate-100 dark:divide-slate-800">
                {customers.map((customer) => (
                  <li key={customer.id} className="flex flex-wrap items-center justify-between gap-4 p-5">
                    <div className="min-w-0">
                      <p className="font-medium text-slate-900 dark:text-slate-100">{customer.customer_name}</p>
                      <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
                        {[customer.email, customer.gstin, customer.state].filter(Boolean).join(" · ") || "No contact or GST details"}
                      </p>
                    </div>
                    <div className="flex gap-2">
                      <button type="button" onClick={() => editCustomer(customer)} className="rounded-lg p-2 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800" aria-label={`Edit ${customer.customer_name}`}>
                        <Pencil size={17} />
                      </button>
                      <button type="button" onClick={() => removeCustomer(customer.id)} className="rounded-lg p-2 text-red-600 hover:bg-red-50 dark:hover:bg-red-500/10" aria-label={`Delete ${customer.customer_name}`}>
                        <Trash2 size={17} />
                      </button>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </div>
  );
}

export default Customers;
