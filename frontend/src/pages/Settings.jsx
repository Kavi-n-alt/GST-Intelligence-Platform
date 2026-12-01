import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { getBusinesses, saveBusiness, updateBusiness } from "../services/api";

const emptyProfile = { business_name: "", gstin: "", state: "", address: "", phone: "" };

function Settings() {
  const [profile, setProfile] = useState(emptyProfile);
  const [loading, setLoading] = useState(Boolean(localStorage.getItem("gst-access-token")));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [isSignedIn, setIsSignedIn] = useState(Boolean(localStorage.getItem("gst-access-token")));

  useEffect(() => {
    if (!isSignedIn) return;
    getBusinesses()
      .then((businesses) => {
        if (businesses[0]) setProfile({ ...emptyProfile, ...businesses[0] });
      })
      .catch((requestError) => setError(requestError.message))
      .finally(() => setLoading(false));
  }, [isSignedIn]);

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload = { ...profile, gstin: profile.gstin.trim() || null };
      if (profile.id) {
        await updateBusiness(profile.id, payload);
      } else {
        setProfile(await saveBusiness(payload));
      }
      setNotice("Business profile saved. It will be used to prefill new invoices.");
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };
  const update = (field, value) => setProfile((current) => ({ ...current, [field]: value }));

  return (
    <main className="mx-auto max-w-3xl space-y-5 p-5 sm:p-8">
      <header><h1 className="text-2xl font-bold">Settings</h1><p className="mt-1 text-sm text-slate-500">Account and seller business profile.</p></header>
      {!isSignedIn ? <section className="rounded-2xl border bg-white p-6 dark:border-slate-700 dark:bg-slate-900"><h2 className="font-semibold">Sign in to manage your business</h2><p className="mt-2 text-sm text-slate-500">Create an account or sign in to save your profile and associate invoices with your workspace.</p><Link to="/login" className="mt-4 inline-block rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white">Sign in or register</Link></section> : (
        <section className="rounded-2xl border bg-white p-6 dark:border-slate-700 dark:bg-slate-900">
          <div className="flex items-center justify-between"><h2 className="font-semibold">Business profile</h2>{loading && <span className="text-sm text-slate-500">Loading…</span>}</div>
          {error && <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
          {notice && <p role="status" className="mt-4 rounded-lg bg-green-50 p-3 text-sm text-green-700">{notice}</p>}
          <form onSubmit={submit} className="mt-5 grid gap-4 sm:grid-cols-2">
            <label className="text-sm font-medium">Business name<input required value={profile.business_name} onChange={(event) => update("business_name", event.target.value)} className="mt-2 w-full rounded-lg border px-3 py-2.5 dark:border-slate-700 dark:bg-slate-800" /></label>
            <label className="text-sm font-medium">GSTIN (15 characters)<input maxLength="15" value={profile.gstin} onChange={(event) => update("gstin", event.target.value.toUpperCase())} className="mt-2 w-full rounded-lg border px-3 py-2.5 uppercase dark:border-slate-700 dark:bg-slate-800" /></label>
            <label className="text-sm font-medium">State<input required value={profile.state} onChange={(event) => update("state", event.target.value)} className="mt-2 w-full rounded-lg border px-3 py-2.5 dark:border-slate-700 dark:bg-slate-800" /></label>
            <label className="text-sm font-medium">Phone<input value={profile.phone || ""} onChange={(event) => update("phone", event.target.value)} className="mt-2 w-full rounded-lg border px-3 py-2.5 dark:border-slate-700 dark:bg-slate-800" /></label>
            <label className="text-sm font-medium sm:col-span-2">Address<textarea rows="3" value={profile.address || ""} onChange={(event) => update("address", event.target.value)} className="mt-2 w-full rounded-lg border px-3 py-2.5 dark:border-slate-700 dark:bg-slate-800" /></label>
            <button disabled={busy} className="rounded-lg bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white disabled:opacity-50 sm:col-span-2">{busy ? "Saving…" : "Save business profile"}</button>
          </form>
          <button onClick={() => { localStorage.removeItem("gst-access-token"); localStorage.removeItem("gst-user"); setIsSignedIn(false); setProfile(emptyProfile); }} className="mt-5 text-sm text-red-700">Sign out</button>
        </section>
      )}
    </main>
  );
}

export default Settings;
