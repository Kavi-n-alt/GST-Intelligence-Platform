
import {
  LayoutDashboard,
  FileText,
  FilePlus2,
  Files,
  ContactRound,
  ArrowLeftRight,
  Settings,
  HelpCircle,
  Building2,
  X,
  PanelLeftClose,
  PanelLeftOpen,
} from "lucide-react";

const navigation = [
  { label: "Overview", icon: LayoutDashboard },
  { label: "Create Invoice", icon: FilePlus2 },
  { label: "All Invoices", icon: Files },
  { label: "Customers", icon: ContactRound },
  { label: "Templates", icon: FileText },
  { label: "Reconciliation", icon: ArrowLeftRight },
];

function Sidebar({
  activePage,
  onNavigate,
  isOpen,
  onClose,
  isCollapsed,
  onToggleCollapse,
  userRole,
}) {
  const visibleNavigation = userRole === "customer"
    ? [{ label: "My Bills", icon: Files }]
    : navigation;

  return (
    <>
      {isOpen && (
        <button
          className="fixed inset-0 z-40 bg-slate-950/50 lg:hidden"
          onClick={onClose}
          aria-label="Close sidebar"
        />
      )}

      <aside
        className={`workspace-sidebar fixed inset-y-0 left-0 z-50 flex w-64 flex-col border-r border-slate-200 bg-white transition-all duration-200 dark:border-slate-800 dark:bg-slate-900 lg:static ${
          isCollapsed ? "lg:w-20" : "lg:w-64"
        } ${isOpen ? "translate-x-0" : "-translate-x-full"} lg:translate-x-0`}
      >
        <div
          className={`flex h-16 shrink-0 items-center border-b border-slate-100 dark:border-slate-800 ${
            isCollapsed
              ? "justify-center px-2"
              : "gap-3 px-6"
          }`}
        >
          <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-blue-700 text-white">
            <Building2 size={23} />
          </div>

          {!isCollapsed && (
            <div className="min-w-0">
              <h1 className="text-base font-bold tracking-tight text-slate-900 dark:text-slate-100">
                GST Intelligence
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Invoices &amp; records
              </p>
            </div>
          )}

          <button
            className="ml-auto text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 lg:hidden"
            onClick={onClose}
            aria-label="Close navigation"
          >
            <X size={20} />
          </button>

          <button
            className="ml-auto hidden rounded-lg p-2 text-slate-500 transition hover:bg-slate-100 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100 lg:block"
            onClick={onToggleCollapse}
            aria-label={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            title={isCollapsed ? "Expand sidebar" : "Collapse sidebar"}
          >
            {isCollapsed ? (
              <PanelLeftOpen size={19} />
            ) : (
              <PanelLeftClose size={19} />
            )}
          </button>
        </div>

        <div className={isCollapsed ? "px-2 pt-5" : "px-4 pt-5"}>
          {!isCollapsed && (
            <p className="mb-2 px-3 text-[11px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
              Menu
            </p>
          )}

          <nav className="space-y-1">
            {visibleNavigation.map(({ label, icon: Icon }) => (
              <button
                key={label}
                title={isCollapsed ? label : undefined}
                onClick={() => {
                  onNavigate(label);
                  onClose();
                }}
                className={`flex w-full items-center gap-3 rounded-md py-2.5 text-sm font-medium transition ${
                  isCollapsed ? "justify-center px-2" : "px-3"
                } ${
                  activePage === label
                    ? "bg-blue-50 text-blue-700 dark:bg-blue-500/15 dark:text-blue-400"
                    : "text-slate-500 hover:bg-slate-50 hover:text-slate-900 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-100"
                }`}
              >
                <Icon size={19} className="shrink-0" />
                {!isCollapsed && <span>{label}</span>}
              </button>
            ))}
          </nav>
        </div>

        <div
          className={`mt-auto space-y-1 border-t border-slate-100 dark:border-slate-800 ${
            isCollapsed ? "p-2" : "p-3"
          }`}
        >
          {userRole !== "customer" && <button
            title={isCollapsed ? "Settings" : undefined}
            onClick={() => onNavigate("Settings")}
            className={`flex w-full items-center gap-3 rounded-lg py-3 text-sm text-slate-500 hover:bg-slate-50 dark:text-slate-400 dark:hover:bg-slate-800 ${
              isCollapsed ? "justify-center px-2" : "px-3"
            }`}
          >
            <Settings size={19} className="shrink-0" />
            {!isCollapsed && "Settings"}
          </button>}

          <button
            title={isCollapsed ? "Help & Support" : undefined}
            onClick={() => onNavigate("Help & Support")}
            className={`flex w-full items-center gap-3 rounded-lg py-3 text-sm text-slate-500 hover:bg-slate-50 dark:text-slate-400 dark:hover:bg-slate-800 ${
              isCollapsed ? "justify-center px-2" : "px-3"
            }`}
          >
            <HelpCircle size={19} className="shrink-0" />
            {!isCollapsed && "Help & Support"}
          </button>

          <div
            className={`mt-3 flex items-center rounded-xl bg-slate-50 dark:bg-slate-800 ${
              isCollapsed ? "justify-center p-2" : "gap-3 p-3"
            }`}
            title={isCollapsed ? "GST workspace" : undefined}
          >
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300">
              <Building2 size={17} />
            </div>

            {!isCollapsed && (
              <div className="min-w-0">
                <p className="text-sm font-semibold text-slate-800 dark:text-slate-100">
                  {userRole === "customer" ? "Customer account" : "GST workspace"}
                </p>
                <p className="text-xs text-slate-400 dark:text-slate-500">
                  {userRole === "customer" ? "Shared invoices" : "Business records"}
                </p>
              </div>
            )}
          </div>
        </div>
      </aside>
    </>
  );
}

export default Sidebar;
