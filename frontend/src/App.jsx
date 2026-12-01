import { useEffect, useState } from "react";
import CreateInvoice from "./pages/CreateInvoice";
import {
  BrowserRouter,
  Routes,
  Route,
  Navigate,
  useNavigate,
  useLocation,
} from "react-router-dom";

import Sidebar from "./components/Sidebar";
import Header from "./components/Header";
import Dashboard from "./pages/Dashboard";
import Invoices from "./pages/Invoices";
import SharedInvoice from "./pages/SharedInvoice";
import Reconciliation from "./pages/Reconciliation";
import Settings from "./pages/Settings";
import Templates from "./pages/Templates";
import Help from "./pages/Help";
import Auth from "./pages/Auth";
import Customers from "./pages/Customers";
import CustomerInvoices from "./pages/CustomerInvoices";

function RequireAuth({ children, sellerOnly = false, customerOnly = false }) {
  if (!localStorage.getItem("gst-access-token")) {
    return <Navigate to="/login" replace />;
  }
  const role = localStorage.getItem("gst-user-role") || "seller";
  if (sellerOnly && role === "customer") {
    return <Navigate to="/recipient/invoices" replace />;
  }
  if (customerOnly && role !== "customer" && role !== "both") {
    return <Navigate to="/dashboard" replace />;
  }
  return children;
}

const routeByLabel = {
  Overview: "/dashboard",
  "Create Invoice": "/invoices/create",
  "All Invoices": "/invoices",
  Customers: "/customers",
  Templates: "/templates",
  Reconciliation: "/reconciliation",
  Settings: "/settings",
  "Help & Support": "/help",
  "My Bills": "/recipient/invoices",
};

function AppLayout({ theme, onToggleTheme }) {
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const navigate = useNavigate();
  const location = useLocation();
  const userRole = localStorage.getItem("gst-user-role") || "seller";

  useEffect(() => {
    const handleExpiredSession = () => {
      localStorage.removeItem("gst-user-role");
      navigate("/login", { replace: true });
    };
    window.addEventListener("gst-auth-expired", handleExpiredSession);
    return () => window.removeEventListener("gst-auth-expired", handleExpiredSession);
  }, [navigate]);

  const currentPage =
    Object.entries(routeByLabel).find(
      ([, path]) => path === location.pathname
    )?.[0] || "Overview";

  const handleNavigation = (page) => {
    navigate(routeByLabel[page] || "/dashboard");
    setSidebarCollapsed(false);
  };

  return (
    <div className="min-h-screen bg-slate-50 transition-colors dark:bg-slate-950">
      <div className="flex min-h-screen">
        <Sidebar
          activePage={currentPage}
          onNavigate={handleNavigation}
          userRole={userRole}
          isOpen={sidebarOpen}
          onClose={() => setSidebarOpen(false)}
          isCollapsed={sidebarCollapsed}
          onToggleCollapse={() => setSidebarCollapsed((current) => !current)}
        />

        <main className="min-w-0 flex-1">
          <Header
            activePage={currentPage}
            userRole={userRole}
            onMenuClick={() => setSidebarOpen(true)}
            theme={theme}
            onToggleTheme={onToggleTheme}
          />

          <Routes>
            <Route
              path="/dashboard"
              element={
                <RequireAuth sellerOnly>
                  <Dashboard
                    onCreateInvoice={() => navigate("/invoices/create")}
                    onNavigate={handleNavigation}
                  />
                </RequireAuth>
              }
            />

            <Route
              path="/invoices/create"
              element={<RequireAuth sellerOnly><CreateInvoice /></RequireAuth>}
            />

            <Route path="/invoices" element={<RequireAuth sellerOnly><Invoices /></RequireAuth>} />
            <Route path="/customers" element={<RequireAuth sellerOnly><Customers /></RequireAuth>} />
            <Route path="/templates" element={<RequireAuth sellerOnly><Templates /></RequireAuth>} />
            <Route path="/reconciliation" element={<RequireAuth sellerOnly><Reconciliation /></RequireAuth>} />
            <Route path="/settings" element={<RequireAuth sellerOnly><Settings /></RequireAuth>} />
            <Route path="/recipient/invoices" element={<RequireAuth customerOnly><CustomerInvoices /></RequireAuth>} />
            <Route path="/help" element={<Help />} />
            <Route path="/login" element={<Auth />} />
            <Route path="/shared/:token" element={<SharedInvoice />} />

            <Route path="*" element={<Navigate to="/dashboard" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

function App() {
  const [theme, setTheme] = useState(() => {
    const savedTheme = localStorage.getItem("gst-theme");

    if (savedTheme) return savedTheme;

    return window.matchMedia("(prefers-color-scheme: dark)").matches
      ? "dark"
      : "light";
  });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", theme === "dark");
    localStorage.setItem("gst-theme", theme);
  }, [theme]);

  const toggleTheme = () => {
    setTheme((current) => (current === "dark" ? "light" : "dark"));
  };

  return (
    <BrowserRouter>
      <AppLayout theme={theme} onToggleTheme={toggleTheme} />
    </BrowserRouter>
  );
}

export default App;