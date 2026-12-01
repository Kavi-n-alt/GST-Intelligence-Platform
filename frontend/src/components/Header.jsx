import {
  Bell,
  Building2,
  ChevronDown,
  Menu,
  Moon,
  Sun,
} from "lucide-react";
import { Link } from "react-router-dom";

function Header({ activePage, onMenuClick, theme, onToggleTheme, userRole }) {
  const isDark = theme === "dark";

  return (
    <header className="workspace-header flex h-16 items-center justify-between border-b border-slate-200 bg-white px-5 transition-colors dark:border-slate-700 dark:bg-slate-900 sm:px-8">
      <div className="flex items-center gap-3">
        <button
          onClick={onMenuClick}
          className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800 lg:hidden"
          aria-label="Open navigation"
        >
          <Menu size={21} />
        </button>

        <div>
          <p className="text-xs text-slate-500 dark:text-slate-400">
            GST workspace
          </p>
          <h2 className="text-sm font-semibold text-slate-800 dark:text-slate-100">
            {activePage}
          </h2>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={onToggleTheme}
          className="rounded-md p-2 text-slate-600 transition hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
          aria-label={`Switch to ${isDark ? "light" : "dark"} mode`}
          title={`Switch to ${isDark ? "light" : "dark"} mode`}
        >
          {isDark ? <Sun size={20} /> : <Moon size={20} />}
        </button>

        <button
          className="relative rounded-md p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
          aria-label="Notifications"
        >
          <Bell size={20} />
        </button>

        <Link
          to={!localStorage.getItem("gst-access-token") ? "/login" : userRole === "customer" ? "/recipient/invoices" : "/settings"}
          className="hidden h-9 items-center gap-2 rounded-lg border border-slate-200 px-3 text-sm text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800 sm:flex"
        >
          <Building2 size={16} />
          {!localStorage.getItem("gst-access-token") ? "Sign in" : userRole === "customer" ? "My Bills" : "My Business"}
          <ChevronDown size={15} />
        </Link>
      </div>
    </header>
  );
}

export default Header;