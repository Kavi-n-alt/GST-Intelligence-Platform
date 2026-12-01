import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  createTemplate,
  deleteTemplate,
  listTemplates,
  updateTemplate,
} from "../services/api";

const presets = [
  { key: "standard", name: "Standard GST Invoice", rate: 18, description: "For most taxable goods and services." },
  { key: "reduced", name: "Reduced GST Invoice", rate: 5, description: "For eligible goods and services at 5%." },
  { key: "zero", name: "Zero-rated Invoice", rate: 0, description: "For zero-rated or exempt supplies." },
];

const emptyItem = () => ({
  description: "",
  hsn_sac: "",
  quantity: "1",
  unit_price: "",
  discount_amount: "0",
  gst_rate: "18",
});

const emptyForm = () => ({
  name: "",
  description: "",
  seller_state: "Tamil Nadu",
  place_of_supply_state: "Tamil Nadu",
  items: [emptyItem()],
});

const inputClass =
  "w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-2 focus:ring-indigo-200 dark:border-slate-600 dark:bg-slate-800 dark:text-white";

function templatePayload(form) {
  return {
    name: form.name,
    description: form.description || null,
    seller_state: form.seller_state,
    place_of_supply_state: form.place_of_supply_state,
    items: form.items.map((item) => ({
      description: item.description,
      hsn_sac: item.hsn_sac || null,
      quantity: item.quantity,
      unit_price: item.unit_price,
      discount_amount: item.discount_amount || "0",
      gst_rate: item.gst_rate,
    })),
  };
}

export default function Templates() {
  const [templates, setTemplates] = useState([]);
  const [form, setForm] = useState(emptyForm);
  const [editingId, setEditingId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const hasToken = Boolean(localStorage.getItem("gst-access-token"));

  useEffect(() => {
    let active = true;
    if (!localStorage.getItem("gst-access-token")) return undefined;
    listTemplates()
      .then((rows) => {
        if (active) setTemplates(rows);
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

  function updateField(key, value) {
    setForm((current) => ({ ...current, [key]: value }));
  }

  function updateItem(index, key, value) {
    setForm((current) => ({
      ...current,
      items: current.items.map((item, itemIndex) =>
        itemIndex === index ? { ...item, [key]: value } : item,
      ),
    }));
  }

  function editTemplate(template) {
    setEditingId(template.id);
    setForm({
      name: template.name,
      description: template.description || "",
      seller_state: template.seller_state,
      place_of_supply_state: template.place_of_supply_state,
      items: template.items.map((item) => ({
        description: item.description,
        hsn_sac: item.hsn_sac || "",
        quantity: String(item.quantity),
        unit_price: String(item.unit_price),
        discount_amount: String(item.discount_amount || 0),
        gst_rate: String(item.gst_rate),
      })),
    });
    setError("");
    setNotice("");
  }

  function cancelEdit() {
    setEditingId(null);
    setForm(emptyForm());
    setError("");
  }

  async function refreshTemplates() {
    setTemplates(await listTemplates());
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    setNotice("");
    try {
      if (editingId) {
        await updateTemplate(editingId, templatePayload(form));
      } else {
        await createTemplate(templatePayload(form));
      }
      await refreshTemplates();
      setNotice(editingId ? "Template updated." : "Template saved.");
      setEditingId(null);
      setForm(emptyForm());
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(template) {
    if (!window.confirm(`Delete "${template.name}"?`)) return;
    setError("");
    setNotice("");
    try {
      await deleteTemplate(template.id);
      await refreshTemplates();
      if (editingId === template.id) cancelEdit();
      setNotice("Template deleted.");
    } catch (requestError) {
      setError(requestError.message);
    }
  }

  return (
    <main className="mx-auto max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
      <header className="mb-8">
        <p className="text-sm font-semibold uppercase tracking-wide text-indigo-600 dark:text-indigo-400">
          Invoice setup
        </p>
        <h1 className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">Invoice templates</h1>
        <p className="mt-2 text-slate-600 dark:text-slate-300">
          Start with a GST rate preset or save reusable line items for your business.
        </p>
      </header>

      <section className="mb-10 grid gap-4 md:grid-cols-3">
        {presets.map((preset) => (
          <article key={preset.name} className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
            <h2 className="font-semibold text-slate-900 dark:text-white">{preset.name}</h2>
            <p className="mt-2 text-sm text-slate-600 dark:text-slate-300">{preset.description}</p>
            <p className="mt-4 text-2xl font-bold text-indigo-600 dark:text-indigo-400">{preset.rate}% GST</p>
            <Link
              to={`/invoices/create?template=${preset.key}`}
              className="mt-5 inline-flex rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              Use preset
            </Link>
          </article>
        ))}
      </section>

      <section className="grid gap-8 lg:grid-cols-[minmax(0,1.3fr)_minmax(18rem,0.7fr)]">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
          <div className="mb-5 flex items-center justify-between gap-3">
            <h2 className="text-xl font-semibold text-slate-900 dark:text-white">Saved templates</h2>
            {hasToken && (
              <button
                type="button"
                onClick={cancelEdit}
                className="rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-600 dark:text-slate-200 dark:hover:bg-slate-800"
              >
                New template
              </button>
            )}
          </div>
          {!hasToken ? (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              <Link className="font-medium text-indigo-600 hover:underline dark:text-indigo-400" to="/login">
                Sign in
              </Link>{" "}
              to create and manage your saved templates.
            </p>
          ) : loading ? (
            <p className="text-sm text-slate-600 dark:text-slate-300">Loading saved templates…</p>
          ) : templates.length === 0 ? (
            <p className="text-sm text-slate-600 dark:text-slate-300">No saved templates yet. Create one using the form.</p>
          ) : (
            <ul className="space-y-3">
              {templates.map((template) => (
                <li key={template.id} className="rounded-lg border border-slate-200 p-4 dark:border-slate-700">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <h3 className="font-semibold text-slate-900 dark:text-white">{template.name}</h3>
                      <p className="mt-1 text-sm text-slate-600 dark:text-slate-300">
                        {template.description || `${template.items.length} reusable line item(s)`}
                      </p>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Link
                        to={`/invoices/create?savedTemplate=${encodeURIComponent(template.id)}`}
                        className="rounded-md bg-indigo-600 px-3 py-1.5 text-sm font-medium text-white hover:bg-indigo-700"
                      >
                        Use
                      </Link>
                      <button type="button" onClick={() => editTemplate(template)} className="rounded-md border border-slate-300 px-3 py-1.5 text-sm text-slate-700 dark:border-slate-600 dark:text-slate-200">
                        Edit
                      </button>
                      <button type="button" onClick={() => handleDelete(template)} className="rounded-md border border-rose-300 px-3 py-1.5 text-sm text-rose-700 dark:border-rose-800 dark:text-rose-300">
                        Delete
                      </button>
                    </div>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </div>

        {hasToken && (
          <form onSubmit={handleSubmit} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-700 dark:bg-slate-900">
            <h2 className="text-xl font-semibold text-slate-900 dark:text-white">
              {editingId ? "Edit template" : "Create template"}
            </h2>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
              Template name
              <input required maxLength={120} className={`${inputClass} mt-1`} value={form.name} onChange={(event) => updateField("name", event.target.value)} />
            </label>
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
              Description
              <input maxLength={500} className={`${inputClass} mt-1`} value={form.description} onChange={(event) => updateField("description", event.target.value)} />
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
                Seller state
                <input required minLength={2} className={`${inputClass} mt-1`} value={form.seller_state} onChange={(event) => updateField("seller_state", event.target.value)} />
              </label>
              <label className="block text-sm font-medium text-slate-700 dark:text-slate-200">
                Place of supply
                <input required minLength={2} className={`${inputClass} mt-1`} value={form.place_of_supply_state} onChange={(event) => updateField("place_of_supply_state", event.target.value)} />
              </label>
            </div>
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h3 className="font-medium text-slate-900 dark:text-white">Reusable items</h3>
                <button type="button" onClick={() => updateField("items", [...form.items, emptyItem()])} className="text-sm font-medium text-indigo-600 hover:underline dark:text-indigo-400">
                  Add item
                </button>
              </div>
              {form.items.map((item, index) => (
                <fieldset key={index} className="space-y-2 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
                  <legend className="px-1 text-xs text-slate-500 dark:text-slate-400">Item {index + 1}</legend>
                  <input required placeholder="Description" aria-label={`Item ${index + 1} description`} className={inputClass} value={item.description} onChange={(event) => updateItem(index, "description", event.target.value)} />
                  <input placeholder="HSN/SAC (optional)" aria-label={`Item ${index + 1} HSN/SAC`} className={inputClass} value={item.hsn_sac} onChange={(event) => updateItem(index, "hsn_sac", event.target.value)} />
                  <div className="grid grid-cols-2 gap-2">
                    <input required type="number" min="0.001" step="0.001" aria-label={`Item ${index + 1} quantity`} placeholder="Quantity" className={inputClass} value={item.quantity} onChange={(event) => updateItem(index, "quantity", event.target.value)} />
                    <input required type="number" min="0" step="0.01" aria-label={`Item ${index + 1} unit price`} placeholder="Unit price" className={inputClass} value={item.unit_price} onChange={(event) => updateItem(index, "unit_price", event.target.value)} />
                    <input type="number" min="0" step="0.01" aria-label={`Item ${index + 1} discount`} placeholder="Discount" className={inputClass} value={item.discount_amount} onChange={(event) => updateItem(index, "discount_amount", event.target.value)} />
                    <select aria-label={`Item ${index + 1} GST rate`} className={inputClass} value={item.gst_rate} onChange={(event) => updateItem(index, "gst_rate", event.target.value)}>
                      {[0, 5, 12, 18, 28].map((rate) => <option key={rate} value={rate}>{rate}% GST</option>)}
                    </select>
                  </div>
                  {form.items.length > 1 && (
                    <button type="button" onClick={() => updateField("items", form.items.filter((_, itemIndex) => itemIndex !== index))} className="text-xs font-medium text-rose-700 hover:underline dark:text-rose-300">
                      Remove item
                    </button>
                  )}
                </fieldset>
              ))}
            </div>
            {error && <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">{error}</p>}
            {notice && <p role="status" className="text-sm text-emerald-700 dark:text-emerald-300">{notice}</p>}
            <button disabled={saving} className="w-full rounded-lg bg-indigo-600 px-4 py-2.5 font-medium text-white hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-60">
              {saving ? "Saving…" : editingId ? "Update template" : "Save template"}
            </button>
            {editingId && (
              <button type="button" onClick={cancelEdit} className="w-full rounded-lg border border-slate-300 px-4 py-2 text-sm font-medium text-slate-700 dark:border-slate-600 dark:text-slate-200">
                Cancel editing
              </button>
            )}
          </form>
        )}
      </section>
      {error && !hasToken && <p role="alert" className="mt-4 text-sm text-rose-700 dark:text-rose-300">{error}</p>}
      {notice && !hasToken && <p role="status" className="mt-4 text-sm text-emerald-700 dark:text-emerald-300">{notice}</p>}
    </main>
  );
}
