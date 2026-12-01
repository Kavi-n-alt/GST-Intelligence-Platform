import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { login, register } from "../services/api";

function Auth() {
  const [mode, setMode] = useState("login");
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [accountRole, setAccountRole] = useState("seller");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const navigate = useNavigate();

  const submit = async (event) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      const result = mode === "register"
        ? await register({ full_name: fullName, email, password, role: accountRole })
        : await login({ email, password });
      localStorage.setItem("gst-access-token", result.access_token);
      localStorage.setItem("gst-user", JSON.stringify(result.user));
      localStorage.setItem("gst-user-role", result.user.role || "seller");
      navigate(
        result.user.role === "customer" ? "/recipient/invoices" : "/dashboard",
        { replace: true },
      );
    } catch (requestError) {
      setError(requestError.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto max-w-lg p-5 sm:p-8">
      <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-700 dark:bg-slate-900">
        <h1 className="text-2xl font-bold text-slate-900 dark:text-slate-100">{mode === "register" ? "Create your account" : "Sign in"}</h1>
        <p className="mt-2 text-sm text-slate-500 dark:text-slate-400">
          {mode === "register"
            ? "Choose an account for the invoices you create or receive."
            : "Sign in to your invoice workspace or customer bills."}
        </p>
        {error && <p role="alert" className="mt-4 rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
        <form onSubmit={submit} className="mt-5 space-y-4">
          {mode === "register" && <label className="block text-sm font-medium text-slate-700 dark:text-slate-300">Full name<input required value={fullName} onChange={(event) => setFullName(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" /></label>}
          {mode === "register" && (
            <label className="block text-sm font-medium text-slate-700 dark:text-slate-300">
              Account type
              <select
                value={accountRole}
                onChange={(event) => setAccountRole(event.target.value)}
                className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100"
              >
                <option value="seller">Seller — create and manage invoices</option>
                <option value="customer">Customer — receive and review shared invoices</option>
              </select>
              {accountRole === "customer" && (
                <span className="mt-1 block text-xs font-normal text-slate-500 dark:text-slate-400">
                  You will need the share link and the email address the seller used on the invoice.
                </span>
              )}
            </label>
          )}
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-300">Email<input required type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" /></label>
          <label className="block text-sm font-medium text-slate-700 dark:text-slate-300">Password<input required type="password" minLength="8" autoComplete={mode === "register" ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} className="mt-2 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-100" /></label>
          <button disabled={busy} className="w-full rounded-lg bg-blue-600 px-4 py-3 text-sm font-semibold text-white disabled:opacity-50">{busy ? "Please wait…" : mode === "register" ? "Create account" : "Sign in"}</button>
        </form>
        <button onClick={() => { setError(""); setMode((value) => value === "login" ? "register" : "login"); }} className="mt-4 text-sm text-blue-700 dark:text-blue-400">
          {mode === "login" ? "New here? Create an account" : "Already registered? Sign in"}
        </button>
        <p className="mt-4 text-sm text-slate-500 dark:text-slate-400"><Link to="/settings" className="text-blue-700 dark:text-blue-400">Back to settings</Link></p>
      </section>
    </main>
  );
}

export default Auth;
